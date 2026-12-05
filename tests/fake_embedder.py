"""Gerador de embeddings falso e determinístico, e consumidor falso da fila `embed` (tarefa 6.3 de `document-index`).

Dois pedaços, nenhum baixa modelo, usa rede, torch ou `sentence_transformers`:

- `FakeEmbedder`: o mesmo texto dá o mesmo vetor (768 floats por padrão, norma 1, arredondados a 32 bits para que
  base64 ida e volta devolva exatamente os mesmos valores); textos diferentes dão vetores diferentes; um reordenador
  falso com pontuação determinística (o produto escalar dos vetores falsos); e modos de falha injetáveis
  (`slow`, `error`, `invalid`) para o resto da suíte provar a degradação sem o modelo real (FR-034, US6 cenário 5).
  Os nomes de modelo são inventados de propósito (`fake-*`): não se parecem com nenhum modelo real.
- `FakeEmbedWorker`: lê a fila `embed` e as duas filas RPC do `FakeBroker` (`tests/fake_amqp.py`), com as filas RPC
  atendidas primeiro, e publica `batch_embedded`/`batch_failed` no exchange de eventos, com a ordem do contrato
  (evento confirmado ANTES do ack da mensagem de origem), nova tentativa pela fila `retry` e `dead` ao fim das
  tentativas. NÃO é o worker real (tarefa 6.4): é o dublê que a API e os testes de ponta a ponta usam.

O fake do broker não tem o exchange padrão nem Direct Reply-To, então as respostas de RPC não passam por ele: ficam em
`FakeEmbedWorker.rpc_replies` (com `reply_to` e `correlation_id` do pedido) para o teste entregar à API como quiser.

Os eventos são montados SEM o validador do contrato (`build_*` recusaria um vetor com NaN): o modo `invalid` precisa
produzir exatamente o que um worker defeituoso produziria, para a API provar que recusa.
"""
from __future__ import annotations

import base64
import hashlib
import math
import struct
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Callable

from artigo2md.embedding import contract
from artigo2md.embedding import topology as embed_topology
from artigo2md.embedding.contract import ContractError, ModelRef

DEFAULT_DIMENSION = 768  # a dimensão do modelo escolhido (plan.md, "dimensão 768"); o fake só a usa como padrão
FAKE_EMBEDDING_MODEL = ModelRef("fake-embedder", "fake-revision-1", DEFAULT_DIMENSION)
FAKE_RERANKER_MODEL = ModelRef("fake-reranker", "fake-revision-1")

FAILURE_MODES = ("slow", "error", "invalid")
EMBED_VARIANTS = ("nan", "short", "missing", "wrong_model")
RERANK_VARIANTS = ("nan", "missing", "wrong_ids", "wrong_model")
OPERATIONS = ("batch", "query", "rerank")


class FakeInferenceError(RuntimeError):
    """Falha injetada no modo `error` (vira `inference_failed` no consumidor falso)."""


def _to_float32(value: float) -> float:
    return struct.unpack("<f", struct.pack("<f", value))[0]


def _normalized_vector(text: str, dimension: int) -> list[float]:
    raw = hashlib.shake_256(text.encode("utf-8", "surrogatepass")).digest(dimension * 4)
    values = [int.from_bytes(raw[i:i + 4], "little") / 2**32 * 2.0 - 1.0 for i in range(0, dimension * 4, 4)]
    norm = math.sqrt(sum(v * v for v in values))
    return [_to_float32(v / norm) for v in values]


@dataclass
class EmbedOutput:
    """O que o modelo falso devolve: o modelo que gerou e um vetor por texto."""

    model: ModelRef
    vectors: list[list[float]]


@dataclass
class RerankOutput:
    model: ModelRef
    scores: list[tuple[int, float]]


@dataclass
class _Failure:
    mode: str
    times: int | None  # `None` = sempre
    variant: str | None
    delay: float
    ops: tuple[str, ...]


class FakeEmbedder:
    """Modelo de embeddings e reordenador falsos. Nada aqui é inferência: tudo é função do texto."""

    def __init__(
        self,
        dimension: int = DEFAULT_DIMENSION,
        *,
        model: ModelRef | None = None,
        reranker: ModelRef | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.dimension = dimension
        self.model = model or ModelRef(FAKE_EMBEDDING_MODEL.name, FAKE_EMBEDDING_MODEL.revision, dimension)
        self.reranker = reranker or FAKE_RERANKER_MODEL
        self.sleep = sleep or (lambda seconds: None)  # o teste liga isto ao `FakeClock.advance`, se quiser
        self.slept: list[float] = []
        self.calls: list[tuple[str, int]] = []  # (operação, tamanho) de cada chamada
        self._failures: list[_Failure] = []

    # ── falhas injetáveis ──
    def fail(self, mode: str, *, times: int | None = 1, variant: str | None = None, delay: float = 1.0,
             ops: tuple[str, ...] = OPERATIONS) -> None:
        """Programa uma falha para as próximas `times` chamadas das operações `ops` (`times=None` = sempre)."""
        if mode not in FAILURE_MODES:
            raise ValueError(f"modo de falha desconhecido: {mode}")
        if mode == "invalid" and variant not in (*EMBED_VARIANTS, *RERANK_VARIANTS):
            raise ValueError("o modo `invalid` exige uma variante conhecida")
        if not set(ops) <= set(OPERATIONS):
            raise ValueError("operação desconhecida")
        self._failures.append(_Failure(mode, times, variant, delay, tuple(ops)))

    def clear_failures(self) -> None:
        self._failures.clear()

    def _take(self, op: str) -> list[_Failure]:
        taken = []
        for failure in list(self._failures):
            if op not in failure.ops:
                continue
            taken.append(failure)
            if failure.times is not None:
                failure.times -= 1
                if failure.times <= 0:
                    self._failures.remove(failure)
        return taken

    def _apply_slow_and_error(self, failures: list[_Failure]) -> None:
        for failure in failures:
            if failure.mode == "slow":
                self.slept.append(failure.delay)
                self.sleep(failure.delay)
        if any(f.mode == "error" for f in failures):
            raise FakeInferenceError("falha injetada no gerador de embeddings falso")

    # ── operações ──
    def vector(self, text: str) -> list[float]:
        """O vetor determinístico de um texto (sem passar pelos modos de falha)."""
        return _normalized_vector(text, self.dimension)

    def embed_batch(self, texts: list[str]) -> EmbedOutput:
        return self._embed("batch", texts)

    def embed_query(self, text: str) -> EmbedOutput:
        return self._embed("query", [text])

    def _embed(self, op: str, texts: list[str]) -> EmbedOutput:
        self.calls.append((op, len(texts)))
        failures = self._take(op)
        self._apply_slow_and_error(failures)
        output = EmbedOutput(self.model, [self.vector(t) for t in texts])
        for failure in failures:
            if failure.mode != "invalid":
                continue
            if failure.variant == "nan":
                output.vectors[0] = [float("nan"), *output.vectors[0][1:]]
            elif failure.variant == "short":
                output.vectors[0] = output.vectors[0][:-1]
            elif failure.variant == "missing":
                output.vectors = output.vectors[:-1]
            elif failure.variant == "wrong_model":
                output.model = ModelRef("fake-outro-modelo", self.model.revision, self.model.dimension)
        return output

    def score(self, query: str, passage: str) -> float:
        """Pontuação determinística do reordenador: o produto escalar dos vetores falsos (a mesma frase vale ~1)."""
        q, p = self.vector(query), self.vector(passage)
        return _to_float32(sum(a * b for a, b in zip(q, p)))

    def rerank(self, query: str, passages: list[tuple[int, str]]) -> RerankOutput:
        self.calls.append(("rerank", len(passages)))
        failures = self._take("rerank")
        self._apply_slow_and_error(failures)
        output = RerankOutput(self.reranker, [(ident, self.score(query, text)) for ident, text in passages])
        for failure in failures:
            if failure.mode != "invalid":
                continue
            if failure.variant == "nan":
                output.scores[0] = (output.scores[0][0], float("nan"))
            elif failure.variant == "missing":
                output.scores = output.scores[:-1]
            elif failure.variant == "wrong_ids":
                output.scores[0] = (output.scores[0][0] + 10_000_000, output.scores[0][1])
            elif failure.variant == "wrong_model":
                output.model = ModelRef("fake-outro-reordenador", self.reranker.revision)
        return output


# ── consumidor falso ──────────────────────────────────────────────────────────────────────────────────────────────
def _raw_embedding(values: list[float]) -> str:
    """Base64 de floats de 32 bits SEM conferir finitude (para o modo `invalid` produzir o que um defeito produziria)."""
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode("ascii")


@dataclass
class RpcReply:
    reply_to: str
    correlation_id: str
    body: bytes


@dataclass
class FakeEmbedWorker:
    """Consumidor falso: atende RPC primeiro, depois um lote de `embed` por passo."""

    broker: Any
    embedder: FakeEmbedder = field(default_factory=FakeEmbedder)
    topology: embed_topology.Topology = embed_topology.REAL
    max_attempts: int = 3
    retry_delay: float = 30.0
    declare: bool = True
    rpc_replies: list[RpcReply] = field(default_factory=list)
    batches_seen: list[tuple[int, int, int]] = field(default_factory=list)  # (run_id, batch_index, attempt)
    embedded: int = 0
    retried: int = 0
    failed: int = 0
    refused: int = 0

    def __post_init__(self) -> None:
        self.connection = self.broker.connection()
        self.channel = self.connection.channel()
        if self.declare:
            embed_topology.declare(self.channel, self.topology)
        self.channel.confirm_delivery()
        self.channel.basic_qos(prefetch_count=1)
        self._rpc_inbox: list[tuple[str, Any, Any, bytes]] = []
        self._embed_inbox: list[tuple[Any, Any, bytes]] = []
        for queue in (self.topology.queue_rpc_embed_query, self.topology.queue_rpc_rerank):
            self.channel.basic_consume(queue, self._on_rpc(queue))
        self.channel.basic_consume(self.topology.queue_embed, self._on_embed)

    # ── recepção ──
    def _on_rpc(self, queue: str):
        def callback(ch, method, props, body):
            self._rpc_inbox.append((queue, method, props, body))
        return callback

    def _on_embed(self, ch, method, props, body):
        self._embed_inbox.append((method, props, body))

    # ── laço ──
    def step(self) -> bool:
        """Um passo: todas as consultas RPC pendentes, depois no máximo um lote. `True` se fez algo."""
        # O fake só expira mensagens ao inspecionar a fila (a cabeça); o broker real devolveria a mensagem da fila
        # `retry` à fila `embed` sozinho. Inspecionar aqui antes de despachar reproduz isso.
        self.broker.depth(self.topology.queue_retry)
        self.connection.process_data_events(0)
        worked = False
        while self._rpc_inbox:
            self._serve_rpc(*self._rpc_inbox.pop(0))
            worked = True
        if self._embed_inbox:
            self._serve_batch(*self._embed_inbox.pop(0))
            worked = True
        return worked

    def run(self, max_steps: int = 1000) -> int:
        """Roda até não haver mais nada; devolve o número de passos que trabalharam."""
        done = 0
        for _ in range(max_steps):
            if not self.step():
                break
            done += 1
        return done

    # ── lotes ──
    def _publish_event(self, key: str, message: dict) -> None:
        body = contract.encode(message, max_bytes=contract.MAX_EVENT_BYTES)
        props = SimpleNamespace(content_type=contract.CONTENT_TYPE, delivery_mode=2, headers=None, expiration=None)
        self.channel.basic_publish(self.topology.exchange_events, key, body, props, mandatory=True)

    def _publish_to(self, exchange: str, key: str, body: bytes, expiration: str | None = None) -> None:
        props = SimpleNamespace(content_type=contract.CONTENT_TYPE, delivery_mode=2, headers=None,
                                expiration=expiration)
        self.channel.basic_publish(exchange, key, body, props, mandatory=True)

    def _serve_batch(self, method, props, body: bytes) -> None:
        try:
            batch = contract.parse_index_batch(body)
        except ContractError:
            self.refused += 1  # não há a quem atribuir o evento (sem `run_nonce` confiável): vai direto a `dead`
            self._publish_to(self.topology.exchange_dead, embed_topology.RK_DEAD, body)
            self.channel.basic_ack(method.delivery_tag)
            return
        self.batches_seen.append((batch.run_id, batch.batch_index, batch.attempt))
        if (batch.model.name, batch.model.revision, batch.model.dimension) != (
                self.embedder.model.name, self.embedder.model.revision, self.embedder.model.dimension):
            self._fail_batch(method, batch, body, "model_mismatch", "O modelo pedido não é o carregado.")
            return
        started = self.broker.clock()
        try:
            output = self.embedder.embed_batch([c.text for c in batch.chunks])
        except FakeInferenceError:
            self._retry_or_fail(method, batch, body)
            return
        seconds = max(0.0, self.broker.clock() - started)
        vectors = [{"ordinal": c.ordinal, "embedding": _raw_embedding(v)}
                   for c, v in zip(batch.chunks, output.vectors)]
        message = {
            "schema_version": contract.SCHEMA_VERSION, "type": contract.TYPE_BATCH_EMBEDDED,
            "run_id": batch.run_id, "run_nonce": batch.run_nonce, "batch_index": batch.batch_index,
            "batch_count": batch.batch_count, "attempt": batch.attempt,
            "model": {"name": output.model.name, "revision": output.model.revision,
                      "dimension": output.model.dimension},
            "vectors": vectors, "seconds": seconds,
        }
        self._publish_event(contract.ROUTING_KEYS[contract.TYPE_BATCH_EMBEDDED], message)  # confirmado ANTES do ack
        self.channel.basic_ack(method.delivery_tag)
        self.embedded += 1

    def _retry_or_fail(self, method, batch: contract.IndexBatch, body: bytes) -> None:
        if batch.attempt < self.max_attempts:
            retry = contract.build_index_batch(batch.run_id, batch.run_nonce, batch.batch_index, batch.batch_count,
                                               batch.model, batch.chunks, batch.attempt + 1)
            self._publish_to(self.topology.exchange_retry, embed_topology.RK_EMBED,
                             contract.encode(retry, max_bytes=contract.MAX_INDEX_BATCH_BYTES),
                             expiration=str(int(self.retry_delay * 1000)))
            self.channel.basic_ack(method.delivery_tag)
            self.retried += 1
            return
        self._fail_batch(method, batch, body, "inference_failed", "A geração dos vetores falhou.")

    def _fail_batch(self, method, batch: contract.IndexBatch, body: bytes, code: str, message: str) -> None:
        event = contract.build_batch_failed(batch.run_id, batch.run_nonce, batch.batch_index, batch.attempt,
                                            code, message)
        self._publish_to(self.topology.exchange_dead, embed_topology.RK_DEAD, body)
        self._publish_event(contract.ROUTING_KEYS[contract.TYPE_BATCH_FAILED], event)
        self.channel.basic_ack(method.delivery_tag)
        self.failed += 1

    # ── RPC ──
    def _reply(self, props, message: dict) -> None:
        body = contract.encode(message, max_bytes=contract.MAX_RPC_RESPONSE_BYTES)
        self.rpc_replies.append(RpcReply(getattr(props, "reply_to", ""), getattr(props, "correlation_id", ""), body))

    def _rpc_error(self, props, code: str, message: str) -> None:
        self._reply(props, contract.build_rpc_error(code, message))

    def _serve_rpc(self, queue: str, method, props, body: bytes) -> None:
        try:
            if queue == self.topology.queue_rpc_embed_query:
                self._serve_embed_query(props, body)
            else:
                self._serve_rerank(props, body)
        except ContractError as exc:
            code = exc.code if exc.code in contract.RPC_ERROR_CODES else "invalid_message"
            self._rpc_error(props, code, "A mensagem não segue o contrato.")
        except FakeInferenceError:
            self._rpc_error(props, "inference_failed", "A geração dos vetores falhou.")
        self.channel.basic_ack(method.delivery_tag)

    def _serve_embed_query(self, props, body: bytes) -> None:
        request = contract.parse_embed_query(body)
        if request.model != self.embedder.model:
            self._rpc_error(props, "model_mismatch", "O modelo pedido não é o carregado.")
            return
        output = self.embedder.embed_query(request.query)
        values = output.vectors[0] if output.vectors else []
        message = {
            "schema_version": contract.SCHEMA_VERSION, "type": contract.TYPE_EMBED_QUERY_RESULT,
            "model": {"name": output.model.name, "revision": output.model.revision,
                      "dimension": output.model.dimension},
            "embedding": _raw_embedding(values),
        }
        self._reply(props, message)

    def _serve_rerank(self, props, body: bytes) -> None:
        request = contract.parse_rerank(body)
        if (request.model.name, request.model.revision) != (self.embedder.reranker.name,
                                                            self.embedder.reranker.revision):
            self._rpc_error(props, "model_mismatch", "O reordenador pedido não é o carregado.")
            return
        output = self.embedder.rerank(request.query, [(p.id, p.text) for p in request.passages])
        message = {
            "schema_version": contract.SCHEMA_VERSION, "type": contract.TYPE_RERANK_RESULT,
            "model": {"name": output.model.name, "revision": output.model.revision},
            "scores": [{"id": ident, "score": score} for ident, score in output.scores],
        }
        # `allow_nan=False` em `encode` recusaria a pontuação NaN do modo `invalid`: aqui ela PRECISA sair
        raw = contract.json.dumps(message, ensure_ascii=False, separators=(",", ":"), allow_nan=True)
        self.rpc_replies.append(RpcReply(getattr(props, "reply_to", ""), getattr(props, "correlation_id", ""),
                                         raw.encode("utf-8")))


# ── filho de inferência falso (para o serviço do worker, tarefa 6.4) ──────────────────────────────────────────────
class FakeChild:
    """Implementa a interface `InferenceChild` de `embedding/service.py` por cima de um `FakeEmbedder`.

    `alive` começa falso (filho frio, o portão de memória vale) e fica verdadeiro depois da primeira chamada que
    funcionou. `crash(times)` programa mortes: a chamada seguinte levanta `ChildCrashed` e o filho volta a `alive=False`.
    """

    def __init__(self, embedder: FakeEmbedder | None = None, seconds: float = 0.25) -> None:
        from artigo2md.embedding.service import ChildCrashed, ChildError  # noqa: F401 - atributos de conveniência

        self.embedder = embedder or FakeEmbedder()
        self.seconds = seconds
        self.alive = False
        self.killed = False
        self.shut_down = False
        self.calls: list[str] = []
        self._crashes = 0

    def crash(self, times: int = 1) -> None:
        self._crashes = times

    def _enter(self, op: str) -> None:
        from artigo2md.embedding.service import ChildCrashed

        self.calls.append(op)
        if self._crashes:
            self._crashes -= 1
            self.alive = False
            raise ChildCrashed()
        self.alive = True

    def run_batch(self, batch, tick):
        from artigo2md.embedding.service import ChildError

        self._enter("batch")
        if batch.model != self.embedder.model:
            raise ChildError("model_mismatch")
        try:
            output = self.embedder.embed_batch([c.text for c in batch.chunks])
        except FakeInferenceError:
            raise ChildError("inference_failed") from None
        return output.model, [(c.ordinal, v) for c, v in zip(batch.chunks, output.vectors)], self.seconds

    def embed_query(self, request, tick):
        from artigo2md.embedding.service import ChildError

        self._enter("embed_query")
        if request.model != self.embedder.model:
            raise ChildError("model_mismatch")
        try:
            output = self.embedder.embed_query(request.query)
        except FakeInferenceError:
            raise ChildError("inference_failed") from None
        return output.model, (output.vectors[0] if output.vectors else [])

    def rerank(self, request, tick):
        from artigo2md.embedding.service import ChildError

        self._enter("rerank")
        if (request.model.name, request.model.revision) != (self.embedder.reranker.name,
                                                            self.embedder.reranker.revision):
            raise ChildError("model_mismatch")
        try:
            output = self.embedder.rerank(request.query, [(p.id, p.text) for p in request.passages])
        except FakeInferenceError:
            raise ChildError("inference_failed") from None
        return output.model, output.scores

    def kill(self) -> None:
        self.killed = True
        self.alive = False

    def shutdown(self) -> None:
        self.shut_down = True
