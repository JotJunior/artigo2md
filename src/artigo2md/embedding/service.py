"""Processo principal do `embed-worker`: consome `embed` e as filas RPC, sem carregar modelo (FR-006, FR-043).

Este módulo é LEVE: só biblioteca padrão mais os módulos da fila (`jobqueue.amqp`, `jobqueue.memory`, que importam
`pika` e `psutil` só dentro das funções que os usam). Ele NUNCA importa `torch`, `sentence_transformers`,
`transformers`, `docling` nem `pymupdf4llm`: a inferência roda num processo filho `spawn` (`model_process.py`, tarefa
6.5), atrás da interface `InferenceChild` abaixo. Não abre conexão com o banco nem lê arquivos do acervo: recebe só
texto (FR-006). Toda mensagem de log ou de erro é fixa, em português, e NUNCA contém texto de trecho ou de consulta
(FR-040); o `reason` que o filho devolve não é repassado, só o `code`.

## Ordem de garantia de cada lote (contracts/queue-index.md)

validar contrato → (portão de RAM) → filho → evento publicado COM confirmação → `ack` da mensagem de origem.
Qualquer falha de publicação ou de conexão antes do `ack` deixa o lote sem `ack` e ele é reentregue.

- Falha passageira (`inference_failed`, `worker_crashed`) com tentativas restantes: cópia com `attempt + 1` na fila
  `retry` (atraso por `expiration`) e `ack`; ao fim das tentativas: mensagem original em `dead`, evento
  `batch_failed` e `ack`.
- Falha definitiva (`invalid_message`, `unsupported_schema_version`, `model_mismatch`, `model_unavailable`): vai
  direto a `dead` (com `batch_failed` quando há a quem atribuir: `run_id` e `run_nonce` válidos).
- `low_memory`: `nack` com requeue, SEM contar tentativa (o portão adia, não descarta, FR-043). Como a reentrega
  chega com `redelivered` ligada, o serviço lembra do que ele mesmo devolveu (`_requeued`) para não confundir isso com
  uma queda. Limite honesto: se OUTRA instância devolveu o lote, a reentrega conta como tentativa.
- Entrega com `redelivered` que o serviço não devolveu = sinal de queda anterior: conta como tentativa falha
  `worker_crashed`, sem rodar o lote (assim um lote que derruba o processo não entra em laço).
- Morte do filho com o lote em andamento: tentativa falha `worker_crashed`.

## RPC (`embed_query`, `rerank`)

Atendido ANTES de qualquer lote (as filas RPC primeiro, entre um lote e outro). Entrega at-most-once: um pedido que
derrubou o filho, que chegou `redelivered` ou que chegou sem `reply_to`/`correlation_id` é descartado (`ack`, sem
resposta), NUNCA recolocado na fila; a API não recebe resposta no prazo e degrada (FR-017). Falha tratável vira
`rpc_error` com código estável. A resposta vai ao exchange padrão com a routing key igual ao `reply_to`
(Direct Reply-To), `correlation_id` do pedido, não persistente; se o solicitante já foi embora (mensagem não roteável)
a resposta é descartada sem erro.

O mínimo de memória do portão vem da medição da tarefa 12.1 (ver `settings.py`); a concorrência é uma só (`prefetch_count=1`).
"""
from __future__ import annotations

import json
import signal
import sys
import threading
import time
from typing import Any, Callable, Protocol

from ..jobqueue import amqp
from ..jobqueue.memory import RECHECK_SECONDS, MemoryGate, Reservation
from ..jobqueue.schema import utc_now_iso
from . import contract, topology
from .contract import ContractError, ModelRef
from .settings import EXIT_CREDENTIALS, EXIT_FAILURE, EXIT_OK, EXIT_TOPOLOGY, EmbedSettings
from .topology import TopologyMismatch

# Constantes e utilitários espelhados de `jobqueue/slot.py`. NÃO se importa `jobqueue.slot` daqui: ele carrega
# `jobqueue.contract`, que importa `router`/`pdfscan` (pypdfium2), e este processo deve ficar leve (FR-006).
# `tests/test_embedding_service.py` confere que os valores continuam iguais aos do slot.
BACKOFF_START = 1.0
BACKOFF_MAX = 15.0
CODE_HEADER = "x-artigo2md-code"
REASON_HEADER = "x-artigo2md-reason"
ATTEMPTS_HEADER = "x-artigo2md-attempts"
FAILED_AT_HEADER = "x-artigo2md-failed-at"
BROKER_DOWN = (
    "RabbitMQ inacessível em {host}:{port}. Para subir a infraestrutura: sh stack/up.sh "
    "(requer Docker; veja stack/.env.example). Nova tentativa em {delay:g} s."
)


class CredentialsRefused(Exception):
    """O broker recusou as credenciais (código de saída 4). `message` nunca contém valor de credencial."""

    def __init__(self, origin: str):
        self.message = (
            "O RabbitMQ recusou as credenciais. Revise RABBITMQ_DEFAULT_USER e RABBITMQ_DEFAULT_PASS "
            f"(origem: {origin})."
        )
        super().__init__(self.message)


def default_log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _quiet_close(connection: Any) -> None:
    try:
        connection.close()
    except Exception:
        pass


POLL_SECONDS = 1.0
MAIN_POLL_SECONDS = 0.2
SIGNALS = (signal.SIGINT, signal.SIGTERM)

READY = "ready"
RECONNECTING = "reconnecting"
STOPPED = "stopped"

# Mensagens fixas por código (português, sem texto de trecho nem erro bruto): `batch_failed.message` e `rpc_error`.
CODE_MESSAGES = {
    "invalid_message": "A mensagem não segue o contrato da fila de indexação.",
    "unsupported_schema_version": "A versão do contrato da mensagem não é suportada.",
    "model_mismatch": "O modelo pedido não é o carregado neste worker.",
    "model_unavailable": "Os pesos do modelo não estão disponíveis no cache local.",
    "inference_failed": "A geração dos vetores falhou.",
    "worker_crashed": "O processo de inferência encerrou durante o lote.",
}
MSG_LOW_MEMORY = "Memória livre insuficiente para o modelo de embeddings; nova verificação em {delay:g} s."
MSG_RPC_DISCARDED = "Pedido de consulta descartado ({reason}); a busca degrada sem esta parte."
_NONCE_RE = contract.RUN_NONCE_RE


class ChildError(Exception):
    """Erro tratável do filho de inferência. `code` é um código estável; o texto do filho nunca é repassado."""

    def __init__(self, code: str, reason: str = ""):
        super().__init__(code)
        self.code = code
        self.reason = reason


class ChildCrashed(Exception):
    """O filho morreu com um pedido em andamento."""


class InferenceChild(Protocol):  # a implementação real é o `model_process` (tarefa 6.5); os testes usam um filho falso
    @property
    def alive(self) -> bool: ...

    def run_batch(self, batch: contract.IndexBatch, tick: Callable[[], None]) -> tuple[
        ModelRef, list[tuple[int, list[float]]], float]: ...

    def embed_query(self, request: contract.EmbedQuery, tick: Callable[[], None]) -> tuple[ModelRef, list[float]]: ...

    def rerank(self, request: contract.RerankRequest, tick: Callable[[], None]) -> tuple[
        ModelRef, list[tuple[int, float]]]: ...

    def kill(self) -> None: ...

    def shutdown(self) -> None: ...


def _same_model(a: ModelRef, b: ModelRef, *, dimension: bool) -> bool:
    same = a.name == b.name and a.revision == b.revision
    return same and a.dimension == b.dimension if dimension else same


def _peek_run(body: bytes) -> tuple[int, str, int, int] | None:
    """(`run_id`, `run_nonce`, `batch_index`, `attempt`) de um corpo que não validou, só se for seguro e válido."""
    try:
        if len(body) > contract.MAX_INDEX_BATCH_BYTES or contract.json_depth(body) > contract.MAX_JSON_DEPTH:
            return None
        obj = json.loads(body.decode("utf-8"))
        run_id, nonce = obj.get("run_id"), obj.get("run_nonce")
        index, attempt = obj.get("batch_index", 0), obj.get("attempt", 1)
    except (ValueError, AttributeError, RecursionError):
        return None

    def is_int(value: Any, low: int) -> bool:
        return isinstance(value, int) and not isinstance(value, bool) and low <= value <= 2**31 - 1

    if is_int(run_id, 1) and isinstance(nonce, str) and _NONCE_RE.match(nonce) and is_int(index, 0) \
            and is_int(attempt, 1):
        return run_id, nonce, index, attempt
    return None


class EmbedService:
    def __init__(
        self,
        settings: EmbedSettings,
        child: InferenceChild,
        *,
        gate: MemoryGate | None = None,
        connect: Callable[[EmbedSettings], Any] | None = None,
        properties: Callable[..., Any] | None = None,
        log: Callable[[str], None] | None = None,
        clock: Callable[[], float] = time.monotonic,
        wait: Callable[[float], Any] | None = None,
        poll_interval: float = POLL_SECONDS,
    ):
        self.settings = settings
        self.child = child
        self.topology = settings.topology
        self.gate = gate or MemoryGate(settings.min_free_memory_mb)
        self._connect = connect or amqp.open_connection
        self._properties = properties or amqp.make_properties
        self._log = log or default_log
        self._clock = clock
        self._poll_interval = poll_interval
        self._stop = threading.Event()
        self._wait = wait or self._stop.wait
        self.state = RECONNECTING
        self.fatal: BaseException | None = None
        self._conn: Any = None
        self._channel: Any = None
        self._tags: dict[str, str] = {}  # fila -> consumer_tag
        self._rpc_inbox: list[tuple[str, Any, Any, bytes]] = []
        self._delivery: tuple[Any, Any, bytes] | None = None
        self._requeued: set[tuple[int, int, int]] = set()
        self._embed_resume_at = 0.0
        self._next_attempt_at = 0.0
        self._backoff = BACKOFF_START

    # ── controle externo ────────────────────────────────────────────────────────────────────────
    def request_stop(self) -> None:
        self._stop.set()

    def run(self, install_signals: bool = True) -> int:
        previous = {}
        if install_signals and threading.current_thread() is threading.main_thread():
            for sig in SIGNALS:
                previous[sig] = signal.signal(sig, lambda *_args: self.request_stop())
        try:
            while self.state != STOPPED:
                self.step()
        finally:
            for sig, handler in previous.items():
                signal.signal(sig, handler)
            self._kill_child()
        return self._exit_code()

    def _exit_code(self) -> int:
        error = self.fatal
        if error is None:
            return EXIT_OK
        if isinstance(error, CredentialsRefused):
            self._log(error.message)
            return EXIT_CREDENTIALS
        if isinstance(error, TopologyMismatch):
            self._log(error.message)
            return EXIT_TOPOLOGY
        self._log(f"Erro inesperado no worker de embeddings ({type(error).__name__}).")
        return EXIT_FAILURE

    def _kill_child(self) -> None:
        try:
            self.child.kill()
            self.child.shutdown()
        except Exception:  # o encerramento nunca falha por causa do filho
            pass

    # ── laço ────────────────────────────────────────────────────────────────────────────────────
    def step(self) -> None:
        """Uma iteração (no máximo uma espera de `poll_interval` s fora de um lote)."""
        if self.state == STOPPED:
            return
        try:
            if self._stop.is_set():
                self._finish()
            elif self.state == RECONNECTING:
                self._step_reconnecting()
            else:
                self._step_ready()
        except (CredentialsRefused, TopologyMismatch) as exc:
            self.fatal = exc
            self._drop_connection()
            self.state = STOPPED
        except Exception as exc:
            if not amqp.is_connection_problem(exc):
                self.fatal = exc
                self._drop_connection()
                self.state = STOPPED
                return
            self._lost_connection()

    def _lost_connection(self) -> None:
        self._drop_connection()
        self.state = RECONNECTING
        self._next_attempt_at = self._clock()

    def _step_reconnecting(self) -> None:
        remaining = self._next_attempt_at - self._clock()
        if remaining > 0:
            self._wait(min(remaining, self._poll_interval))
            return
        try:
            self._open()
        except TopologyMismatch:
            raise
        except Exception as exc:
            if amqp.is_auth_error(exc):
                raise CredentialsRefused(self.settings.credentials.origin) from None
            if not amqp.is_connection_problem(exc):
                raise
            delay = self._backoff
            self._backoff = min(self._backoff * 2, BACKOFF_MAX)
            self._next_attempt_at = self._clock() + delay
            self._log(BROKER_DOWN.format(host=self.settings.host, port=self.settings.port, delay=delay))
            return
        self._backoff = BACKOFF_START
        self.state = READY

    def _open(self) -> None:
        connection = self._connect(self.settings)
        try:
            channel = connection.channel()
            channel.basic_qos(prefetch_count=1)
            channel.confirm_delivery()
            topology.declare(channel, self.topology)
            self._tags = {}
            self._conn, self._channel = connection, channel
            for queue in (self.topology.queue_rpc_embed_query, self.topology.queue_rpc_rerank):
                self._tags[queue] = channel.basic_consume(queue, self._on_rpc(queue))
            self._tags[self.topology.queue_embed] = channel.basic_consume(self.topology.queue_embed, self._on_batch)
        except BaseException:
            self._conn = self._channel = None
            self._tags = {}
            _quiet_close(connection)
            raise

    def _drop_connection(self) -> None:
        """Fecha a conexão sem `ack`: o broker devolve à fila o que estava em andamento."""
        conn = self._conn
        self._conn = self._channel = None
        self._tags = {}
        self._delivery = None
        self._rpc_inbox = []
        if conn is not None:
            _quiet_close(conn)

    def _finish(self) -> None:
        if self._conn is not None:
            try:
                for queue in list(self._tags):
                    self._cancel(queue)
            except Exception as exc:
                if not amqp.is_connection_problem(exc):
                    raise
        self._drop_connection()
        self.state = STOPPED

    # ── recepção ────────────────────────────────────────────────────────────────────────────────
    def _on_rpc(self, queue: str) -> Callable:
        def callback(_channel, method, properties, body) -> None:
            self._rpc_inbox.append((queue, method, properties, body))
        return callback

    def _on_batch(self, _channel, method, properties, body) -> None:
        if self._delivery is not None:  # não ocorre com prefetch 1; devolve por segurança
            self._channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
            return
        self._delivery = (method, properties, body)

    def _cancel(self, queue: str) -> None:
        """Para de consumir uma fila; devolve à fila o que já havia chegado e não foi processado."""
        tag = self._tags.pop(queue, None)
        pending = []
        if queue == self.topology.queue_embed and self._delivery is not None:
            pending.append(self._delivery[0].delivery_tag)
            self._delivery = None
        if tag is not None:
            for method, _props, _body in self._channel.basic_cancel(tag) or []:
                pending.append(method.delivery_tag)
        for delivery_tag in pending:
            self._channel.basic_nack(delivery_tag=delivery_tag, requeue=True)

    def _tick(self) -> None:
        self._conn.process_data_events(time_limit=0)

    # ── ready ───────────────────────────────────────────────────────────────────────────────────
    def _step_ready(self) -> None:
        if self.topology.queue_embed not in self._tags and self._clock() >= self._embed_resume_at:
            self._tags[self.topology.queue_embed] = self._channel.basic_consume(
                self.topology.queue_embed, self._on_batch)
        busy = bool(self._rpc_inbox) or self._delivery is not None
        self._conn.process_data_events(time_limit=0 if busy else self._poll_interval)
        while self._rpc_inbox:  # as filas RPC primeiro, sempre
            self._serve_rpc(*self._rpc_inbox.pop(0))
        if self._delivery is not None:
            delivery, self._delivery = self._delivery, None
            self._serve_batch(*delivery)

    # ── portão de memória ───────────────────────────────────────────────────────────────────────
    def _acquire_memory(self) -> tuple[bool, Reservation | None]:
        """Só o carregamento do modelo (filho frio) consulta o portão; `0` MB o desliga (padrão medido em 12.1: `settings.DEFAULT_MIN_FREE_MEMORY_MB`)."""
        if self.child.alive or self.settings.min_free_memory_mb <= 0:
            return True, None
        result = self.gate.try_acquire()
        if not result.allowed:
            self._log(MSG_LOW_MEMORY.format(delay=RECHECK_SECONDS))
            return False, None
        return True, result.reservation

    # ── lotes ───────────────────────────────────────────────────────────────────────────────────
    def _publish(self, exchange: str, routing_key: str, body: bytes, properties: Any) -> None:
        """Publica com confirmação do broker e `mandatory`; recusa ou não roteável levanta (sem `ack`)."""
        self._channel.basic_publish(exchange=exchange, routing_key=routing_key, body=body,
                                    properties=properties, mandatory=True)

    def _publish_event(self, message: dict) -> None:
        self._publish(self.topology.exchange_events, contract.ROUTING_KEYS[message["type"]],
                      contract.encode(message, max_bytes=contract.MAX_EVENT_BYTES), self._properties())

    def _serve_batch(self, method: Any, _properties: Any, body: bytes) -> None:
        tag = method.delivery_tag
        try:
            batch = contract.parse_index_batch(body)
        except ContractError as exc:
            self._refuse(tag, body, exc.code)
            return
        key = (batch.run_id, batch.batch_index, batch.attempt)
        own_requeue = key in self._requeued
        self._requeued.discard(key)
        if bool(getattr(method, "redelivered", False)) and not own_requeue:
            self._attempt_failed(tag, body, batch, "worker_crashed")  # sinal de queda anterior: sem rodar o lote
            return
        allowed, reservation = self._acquire_memory()
        if not allowed:
            self._requeued.add(key)
            self._channel.basic_nack(delivery_tag=tag, requeue=True)
            self._cancel(self.topology.queue_embed)
            self._embed_resume_at = self._clock() + RECHECK_SECONDS
            return
        try:
            model, vectors, seconds = self.child.run_batch(batch, self._tick)
        except ChildCrashed:
            self._attempt_failed(tag, body, batch, "worker_crashed")
            return
        except ChildError as exc:
            self._attempt_failed(tag, body, batch, exc.code if exc.code in contract.BATCH_FAILED_CODES
                                 else "inference_failed")
            return
        except Exception as exc:
            if amqp.is_connection_problem(exc):
                raise
            self._attempt_failed(tag, body, batch, "inference_failed")
            return
        finally:
            if reservation is not None:
                reservation.release()
        code = self._check_result(batch, model, vectors)
        if code is not None:
            self._attempt_failed(tag, body, batch, code)
            return
        try:
            event = contract.build_batch_embedded(
                batch.run_id, batch.run_nonce, batch.batch_index, batch.batch_count, batch.attempt, model,
                [contract.Vector(ordinal, values) for ordinal, values in vectors], seconds)
            encoded = contract.encode(event, max_bytes=contract.MAX_EVENT_BYTES)
        except ContractError:  # vetor não finito, tamanho errado, número fora do domínio: resposta ruim do filho
            self._attempt_failed(tag, body, batch, "inference_failed")
            return
        self._publish(self.topology.exchange_events, contract.ROUTING_KEYS[contract.TYPE_BATCH_EMBEDDED], encoded,
                      self._properties())  # confirmado ANTES do ack
        self._channel.basic_ack(delivery_tag=tag)

    @staticmethod
    def _check_result(batch: contract.IndexBatch, model: ModelRef, vectors: list) -> str | None:
        if not isinstance(model, ModelRef) or not _same_model(model, batch.model, dimension=True):
            return "model_mismatch"
        try:
            ordinals = [ordinal for ordinal, _values in vectors]
        except (TypeError, ValueError):
            return "inference_failed"
        if sorted(ordinals) != sorted(c.ordinal for c in batch.chunks):
            return "inference_failed"
        return None

    def _attempt_failed(self, tag: int, body: bytes, batch: contract.IndexBatch, code: str) -> None:
        """Tentativa falha: passageira com tentativas restantes → `retry`; senão → `dead` + `batch_failed`."""
        if contract.ERROR_CODES[code] and batch.attempt < self.settings.max_attempts:
            copy = contract.build_index_batch(batch.run_id, batch.run_nonce, batch.batch_index, batch.batch_count,
                                              batch.model, batch.chunks, batch.attempt + 1)
            expiration = str(max(1, round(self.settings.retry_delay * 1000)))
            self._publish(self.topology.exchange_retry, topology.RK_EMBED,
                          contract.encode(copy, max_bytes=contract.MAX_INDEX_BATCH_BYTES),
                          self._properties(expiration=expiration))
        else:
            self._dead(body, code, batch.attempt, (batch.run_id, batch.run_nonce, batch.batch_index))
        self._channel.basic_ack(delivery_tag=tag)

    def _refuse(self, tag: int, body: bytes, code: str) -> None:
        """Corpo que não validou: vai a `dead`; só vira `batch_failed` se `run_id` e `run_nonce` forem seguros."""
        peeked = _peek_run(body)
        self._dead(body, code, peeked[3] if peeked else 1, peeked[:3] if peeked else None)
        self._channel.basic_ack(delivery_tag=tag)

    def _dead(self, body: bytes, code: str, attempt: int, run: tuple[int, str, int] | None) -> None:
        headers = {CODE_HEADER: code, REASON_HEADER: CODE_MESSAGES[code], ATTEMPTS_HEADER: attempt,
                   FAILED_AT_HEADER: utc_now_iso()}
        self._publish(self.topology.exchange_dead, topology.RK_DEAD, body, self._properties(headers=headers))
        if run is not None:
            run_id, nonce, index = run
            self._publish_event(contract.build_batch_failed(run_id, nonce, index, attempt, code,
                                                            CODE_MESSAGES[code]))

    # ── RPC ─────────────────────────────────────────────────────────────────────────────────────
    def _serve_rpc(self, queue: str, method: Any, properties: Any, body: bytes) -> None:
        tag = method.delivery_tag
        reply_to = getattr(properties, "reply_to", None)
        correlation_id = getattr(properties, "correlation_id", None)
        if not (isinstance(reply_to, str) and reply_to and isinstance(correlation_id, str) and correlation_id):
            self._log(MSG_RPC_DISCARDED.format(reason="sem destino de resposta"))
            self._channel.basic_ack(delivery_tag=tag)
            return
        if bool(getattr(method, "redelivered", False)):  # pode ter derrubado o processo: nunca recolocado
            self._log(MSG_RPC_DISCARDED.format(reason="reentrega"))
            self._channel.basic_ack(delivery_tag=tag)
            return
        reply = self._rpc_reply(queue, body)
        if reply is not None:
            try:
                self._publish("", reply_to, contract.encode(reply, max_bytes=contract.MAX_RPC_RESPONSE_BYTES),
                              self._properties(correlation_id=correlation_id, delivery_mode=1))
            except Exception as exc:
                if not amqp.is_publish_refused(exc):
                    raise
                self._log(MSG_RPC_DISCARDED.format(reason="solicitante ausente"))
        self._channel.basic_ack(delivery_tag=tag)

    def _rpc_error(self, code: str) -> dict:
        code = code if code in contract.RPC_ERROR_CODES else "inference_failed"
        return contract.build_rpc_error(code, CODE_MESSAGES[code])

    def _rpc_reply(self, queue: str, body: bytes) -> dict | None:
        """A resposta do RPC, um `rpc_error`, ou `None` (descartar sem responder: o filho morreu)."""
        is_query = queue == self.topology.queue_rpc_embed_query
        try:
            request = contract.parse_embed_query(body) if is_query else contract.parse_rerank(body)
        except ContractError as exc:
            return self._rpc_error(exc.code)
        allowed, reservation = self._acquire_memory()
        if not allowed:
            self._log(MSG_RPC_DISCARDED.format(reason="memória insuficiente"))
            return None
        try:
            if is_query:
                model, values = self.child.embed_query(request, self._tick)
            else:
                model, scores = self.child.rerank(request, self._tick)
        except ChildCrashed:
            self._log(MSG_RPC_DISCARDED.format(reason="o processo de inferência encerrou"))
            return None
        except ChildError as exc:
            return self._rpc_error(exc.code)
        except Exception as exc:
            if amqp.is_connection_problem(exc):
                raise
            return self._rpc_error("inference_failed")
        finally:
            if reservation is not None:
                reservation.release()
        try:
            if is_query:
                if not isinstance(model, ModelRef) or not _same_model(model, request.model, dimension=True):
                    return self._rpc_error("model_mismatch")
                return contract.build_embed_query_result(model, values)
            if not isinstance(model, ModelRef) or not _same_model(model, request.model, dimension=False):
                return self._rpc_error("model_mismatch")
            if sorted(i for i, _s in scores) != sorted(p.id for p in request.passages):
                return self._rpc_error("inference_failed")
            return contract.build_rerank_result(model, scores)
        except (ContractError, TypeError, ValueError):  # resposta ruim do filho: nunca chega adiante
            return self._rpc_error("inference_failed")

