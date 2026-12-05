"""Cliente RPC da busca (`contracts/queue-index.md` §RPC `embed_query`, §RPC `rerank` e §Limites e validação do RPC;
feature `document-index`, tarefa 9.1; FR-017, FR-040; research.md Decision 2).

Uma `BlockingConnection` do pika confinada a UMA thread (o pika não é thread-safe), com `confirm_delivery()` e
`mandatory=True`, como as demais publicadoras da API. A thread consome o pseudo-fila `amq.rabbitmq.reply-to`
(Direct Reply-To, `auto_ack`) e publica cada pedido no exchange padrão, com routing key igual ao nome da fila RPC
(`topology_for_scope`: nome nunca montado à mão), `reply_to = amq.rabbitmq.reply-to`, `correlation_id` aleatório,
`expiration` igual ao prazo e mensagem NÃO persistente. Entrega at-most-once: sem resposta no prazo a API não reenvia
(FR-017) e a parte da busca vira `unavailable`.

Toda resposta é conferida ANTES de ser usada (dec-032): `correlation_id` em espera (tardia ou órfã é descartada),
`type`, modelo (nome, revisão e, na vetorização, dimensão), vetor com `dimension × 4` bytes e floats finitos, conjunto de
`id` igual ao enviado e pontuações finitas — tudo isso em `embedding.contract.parse_rpc_response`. Qualquer falha
(resposta inválida, `rpc_error`, prazo, fila fora) vira `RpcUnavailable` com um `code` fechado e uma mensagem FIXA em
português deste módulo: o texto livre do worker (`rpc_error.message`) nunca é copiado para o cliente nem para o log.

Não importa `pika` (carregado sob demanda por `jobqueue.amqp`) nem as bibliotecas de modelo.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import logging
import queue
import secrets
import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from ..embedding import contract, topology as index_topology
from ..jobqueue import amqp

logger = logging.getLogger("artigo2md.api")

REPLY_TO = "amq.rabbitmq.reply-to"  # fonte: https://www.rabbitmq.com/docs/direct-reply-to
DEFAULT_TIMEOUT_SECONDS = 3.0
BACKOFF_START_SECONDS = 1.0
BACKOFF_MAX_SECONDS = 30.0
_POLL_IDLE_SECONDS = 1.0
_POLL_BUSY_SECONDS = 0.02  # com pedido em espera a thread olha a conexão com frequência
_STOP = object()

# Código fechado -> mensagem fixa em português (nunca o texto do worker).
UNAVAILABLE_MESSAGES: dict[str, str] = {
    "not_connected": "A fila de consultas do índice não está disponível no momento.",
    "publish_failed": "A fila de consultas do índice recusou o pedido.",
    "timeout": "O worker de embeddings não respondeu no prazo.",
    "invalid_response": "O worker de embeddings devolveu uma resposta inválida.",
    "invalid_message": "O worker de embeddings recusou o pedido da consulta.",
    "unsupported_schema_version": "O worker de embeddings não aceita a versão do pedido.",
    "model_mismatch": "O modelo carregado no worker de embeddings não é o vigente.",
    "model_unavailable": "Os pesos do modelo não estão disponíveis no worker de embeddings.",
    "inference_failed": "O worker de embeddings falhou ao processar a consulta.",
    "request_too_large": "O pedido excede o tamanho permitido para a fila de consultas.",
    "stopped": "O cliente de consultas foi encerrado.",
}


class RpcUnavailable(Exception):
    """A parte da busca que depende do worker não pôde ser atendida. `code` é de um conjunto fechado e `reason` é a
    mensagem fixa dele (português); nenhum texto vindo do worker entra aqui."""

    def __init__(self, code: str) -> None:
        if code not in UNAVAILABLE_MESSAGES:
            code = "invalid_response"
        super().__init__(UNAVAILABLE_MESSAGES[code])
        self.code = code
        self.reason = UNAVAILABLE_MESSAGES[code]


@dataclass
class _Pending:
    future: "concurrent.futures.Future[Any]"
    expected_type: str
    expected_model: contract.ModelRef
    expected_ids: frozenset[int] | None


def _default_connect(settings: Any) -> Any:
    return amqp.open_connection(settings.with_resolved_host())


class RpcClient:
    """Cliente de `embed_query` e `rerank` com thread própria. `start()` conecta em segundo plano; a API sobe sem broker.

    `timeout` é o prazo de cada RPC (`ARTIGO2MD_SEARCH_RPC_TIMEOUT`, padrão 3 s). `topology` padrão = escopo real."""

    def __init__(
        self,
        settings: Any,
        *,
        topology: index_topology.Topology | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        backoff_start: float = BACKOFF_START_SECONDS,
        backoff_max: float = BACKOFF_MAX_SECONDS,
        connect: Callable[[Any], Any] | None = None,
    ) -> None:
        self._settings = settings
        self._topology = topology if topology is not None else index_topology.topology_for_scope("real")
        self._timeout = float(timeout)
        self._backoff_start = backoff_start
        self._backoff_max = backoff_max
        self._connect = connect or _default_connect
        self._work: queue.Queue[Any] = queue.Queue()
        self._pending: dict[str, _Pending] = {}
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._connected = threading.Event()
        self._thread: threading.Thread | None = None

    # ── estado ──────────────────────────────────────────────────────────────────
    @property
    def connected(self) -> bool:
        return self._connected.is_set()

    @property
    def topology(self) -> index_topology.Topology:
        return self._topology

    def start(self) -> None:
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, name="artigo2md-rpc", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 5.0) -> None:
        self._stop.set()
        self._work.put(_STOP)
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout)
        self._connected.clear()
        self._fail_all("stopped")

    # ── API assíncrona ──────────────────────────────────────────────────────────
    async def embed_query(self, model: contract.ModelRef, query: str) -> tuple[float, ...]:
        """Vetor da consulta. `model` leva nome, revisão e dimensão vigentes; a resposta é conferida contra ele."""
        try:
            message = contract.build_embed_query(model, query)
        except contract.ContractError:
            raise RpcUnavailable("invalid_message") from None
        result = await self._call(
            self._topology.queue_rpc_embed_query, message, contract.TYPE_EMBED_QUERY_RESULT, model, None
        )
        assert isinstance(result, contract.EmbedQueryResult)
        return result.values

    async def rerank(
        self, model: contract.ModelRef, query: str, passages: Sequence[tuple[int, str]]
    ) -> dict[int, float]:
        """Pontuação por `chunks.id`. A resposta precisa trazer exatamente os `id` enviados."""
        try:
            message = contract.build_rerank(model, query, [{"id": ident, "text": text} for ident, text in passages])
        except contract.ContractError:
            raise RpcUnavailable("invalid_message") from None
        ids = frozenset(ident for ident, _ in passages)
        result = await self._call(self._topology.queue_rpc_rerank, message, contract.TYPE_RERANK_RESULT, model, ids)
        assert isinstance(result, contract.RerankResult)
        return {ident: score for ident, score in result.scores}

    async def _call(
        self, target_queue: str, message: Mapping[str, Any], expected_type: str, model: contract.ModelRef,
        expected_ids: frozenset[int] | None,
    ) -> Any:
        try:
            body = contract.encode(message, max_bytes=contract.MAX_RPC_REQUEST_BYTES)
        except contract.ContractError:
            raise RpcUnavailable("request_too_large") from None
        if not self.connected:
            raise RpcUnavailable("not_connected")  # sem esperar
        correlation_id = secrets.token_hex(16)
        future: concurrent.futures.Future[Any] = concurrent.futures.Future()
        with self._lock:
            self._pending[correlation_id] = _Pending(future, expected_type, model, expected_ids)
        self._work.put((correlation_id, target_queue, body))
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout=self._timeout + 0.25)
        except (asyncio.TimeoutError, TimeoutError):
            raise RpcUnavailable("timeout") from None
        finally:
            with self._lock:  # resposta tardia: sem pedido em espera, é descartada no callback
                self._pending.pop(correlation_id, None)

    # ── thread ──────────────────────────────────────────────────────────────────
    def _fail_all(self, code: str) -> None:
        with self._lock:
            pending, self._pending = list(self._pending.values()), {}
        for item in pending:
            self._settle(item.future, error=RpcUnavailable(code))
        while True:
            try:
                self._work.get_nowait()
            except queue.Empty:
                return

    @staticmethod
    def _settle(future: "concurrent.futures.Future[Any]", *, result: Any = None, error: Exception | None = None) -> None:
        try:
            if error is not None:
                future.set_exception(error)
            else:
                future.set_result(result)
        except concurrent.futures.InvalidStateError:
            pass  # já resolvido ou cancelado

    def _on_reply(self, _channel: Any, _method: Any, properties: Any, body: bytes) -> None:
        """Callback do Direct Reply-To (roda dentro de `process_data_events`, na thread do cliente)."""
        correlation_id = getattr(properties, "correlation_id", None)
        if not isinstance(correlation_id, str):
            return
        with self._lock:
            item = self._pending.pop(correlation_id, None)
        if item is None:
            return  # tardia ou órfã: descartada sem efeito
        try:
            reply = contract.parse_rpc_response(
                body, item.expected_type, expected_model=item.expected_model, expected_ids=item.expected_ids
            )
        except contract.ContractError:
            self._settle(item.future, error=RpcUnavailable("invalid_response"))
            return
        except Exception:  # nunca derruba a thread; nada do corpo vai ao log
            self._settle(item.future, error=RpcUnavailable("invalid_response"))
            return
        if isinstance(reply, contract.RpcError):
            self._settle(item.future, error=RpcUnavailable(reply.code))  # só o `code`; `message` é descartada
            return
        self._settle(item.future, result=reply)

    def _run(self) -> None:
        delay = self._backoff_start
        while not self._stop.is_set():
            connection = None
            try:
                connection = self._connect(self._settings)
                channel = connection.channel()
                index_topology.declare(channel, self._topology)
                channel.confirm_delivery()
                channel.basic_consume(REPLY_TO, on_message_callback=self._on_reply, auto_ack=True)
            except Exception as exc:
                self._close(connection)
                logger.warning("O cliente de consultas não conseguiu conectar ao broker (%s); nova tentativa em %.0f s.",
                               type(exc).__name__, delay)
                self._fail_all("not_connected")
                if self._stop.wait(delay):
                    return
                delay = min(delay * 2, self._backoff_max)
                continue
            delay = self._backoff_start
            self._connected.set()
            try:
                self._serve(connection, channel)
            finally:
                self._connected.clear()
                self._close(connection)
                self._fail_all("not_connected")  # o consumidor do reply-to morreu: nenhuma resposta chegaria

    def _serve(self, connection: Any, channel: Any) -> None:
        while not self._stop.is_set():
            with self._lock:
                busy = bool(self._pending)
            try:
                item = self._work.get(timeout=_POLL_BUSY_SECONDS if busy else _POLL_IDLE_SECONDS)
            except queue.Empty:
                item = None
            try:
                connection.process_data_events(time_limit=0)
            except Exception as exc:
                logger.warning("A conexão do cliente de consultas com o broker caiu (%s).", type(exc).__name__)
                if item is not None and item is not _STOP:
                    self._reject(item[0], "not_connected")
                return
            if item is None:
                continue
            if item is _STOP:
                return
            correlation_id, target_queue, body = item
            with self._lock:
                alive = correlation_id in self._pending
            if not alive:
                continue  # o prazo estourou antes de a thread pegar o pedido
            try:
                channel.basic_publish(
                    exchange="",
                    routing_key=target_queue,
                    body=body,
                    properties=amqp.make_properties(
                        expiration=str(max(1, int(self._timeout * 1000))), correlation_id=correlation_id,
                        delivery_mode=1, reply_to=REPLY_TO,
                    ),
                    mandatory=True,
                )
            except Exception as exc:
                if amqp.is_publish_refused(exc):
                    self._reject(correlation_id, "publish_failed")
                    continue  # o canal segue utilizável
                logger.warning("Falha ao publicar na fila de consultas (%s).", type(exc).__name__)
                self._reject(correlation_id, "not_connected")
                return  # reconecta

    def _reject(self, correlation_id: str, code: str) -> None:
        with self._lock:
            item = self._pending.pop(correlation_id, None)
        if item is not None:
            self._settle(item.future, error=RpcUnavailable(code))

    @staticmethod
    def _close(connection: Any) -> None:
        if connection is None:
            return
        try:
            connection.close()
        except Exception:  # fechar uma conexão já morta não é erro
            pass
