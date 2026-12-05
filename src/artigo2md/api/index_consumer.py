"""Consumo dos eventos do worker de embeddings e troca atômica da run (`contracts/queue-index.md`; tarefa 8.4).

`IndexEventHandler.handle(body)` recebe o CORPO de uma mensagem de `artigo2md.index.events` (`batch_embedded` ou
`batch_failed`) e decide, sem acesso ao AMQP, entre aplicar no banco e descartar de propósito. A política é a de
`api/consumer.py`: evento recusado recebe `ack` e é descartado com registro em português que NUNCA inclui o corpo;
SÓ banco indisponível levanta `TransientStoreError` (a mesma mensagem é repetida depois de um recuo, sem `ack`).

Validações, nesta ordem (dec-032; toda resposta é conferida antes de usada):

1. identidade (`contract.peek_event`): tipo, `run_id` e `run_nonce` bem formados; run existente;
2. `run_nonce` igual ao GRAVADO na run (comparação em tempo constante) e run `pending`/`running`; qualquer falha aqui
   só descarta: quem não prova ser o dono da run não consegue mudar o estado dela;
3. só depois disso o corpo inteiro é validado. Conteúdo recusado (corpo fora do contrato, modelo diferente do vigente,
   `batch_count` diferente do gravado, `ordinal` faltando ou sobrando, tamanho ou float inválido) marca a run `failed`
   com `batch_refused`;
4. duplicata (todos os vetores do lote já gravados) é no-op, mas ainda tenta concluir a run: um reinício entre a
   gravação e a conclusão não pode deixar a run presa.

Conclusão: sem nenhum trecho sem vetor, UMA transação faz `succeeded`, troca do ponteiro `active_run_id`, remoção dos
trechos da run anterior e o evento de histórico `index_succeeded`. `batch_failed` grava a mensagem FIXA em português
associada ao `code` (FR-040): o texto livre do worker nunca é repassado. O prazo `ARTIGO2MD_INDEX_BATCH_TIMEOUT` conta
da última atividade da run (início ou último evento válido); `sweep_timeouts` falha a que passou dele com
`batch_timeout`, liberando a nova tentativa.

Nunca importa `torch`, `sentence_transformers` nem `artigo2md.embedding.model_process`.
"""
from __future__ import annotations

import hmac
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from ..embedding import contract, topology as index_topology
from ..store import errors as store_errors
from .broker import EventConsumer
from .consumer import TransientStoreError, _is_transient

logger = logging.getLogger("artigo2md.api")

OPEN_STATUSES = ("pending", "running")
ERROR_BATCH_REFUSED = "batch_refused"
ERROR_BATCH_TIMEOUT = "batch_timeout"

MESSAGE_BATCH_REFUSED = "O lote de vetores recebido não confere com a indexação pedida. Tente indexar de novo."
MESSAGE_BATCH_TIMEOUT = "A indexação demorou mais que o prazo sem receber resultados. Tente indexar de novo."
MESSAGE_SUCCEEDED = "Documento indexado."
# Mensagens fixas por `code` de `batch_failed` (contracts/queue-index.md §Códigos); o texto do worker NUNCA entra.
BATCH_FAILED_MESSAGES = {
    "invalid_message": "O serviço de indexação recusou o pedido por formato inválido. Tente indexar de novo.",
    "unsupported_schema_version": "O serviço de indexação não suporta esta versão do pedido. Atualize o app.",
    "model_mismatch": "O modelo carregado no serviço de indexação não é o configurado. Confira o modelo e tente de novo.",
    "model_unavailable": "Os pesos do modelo de indexação não estão disponíveis. Baixe os modelos e tente de novo.",
    "inference_failed": "O modelo de indexação falhou ao processar o documento. Tente indexar de novo.",
    "worker_crashed": "O serviço de indexação parou durante o processamento. Tente indexar de novo.",
}
MESSAGE_BATCH_FAILED_FALLBACK = "O serviço de indexação não conseguiu processar o documento. Tente indexar de novo."


@dataclass(frozen=True)
class EventOutcome:
    """`applied` (gravado) ou `discarded` (descarte intencional, com o motivo)."""

    action: str
    reason: str = ""

    @property
    def applied(self) -> bool:
        return self.action == "applied"


def _discard(reason: str) -> EventOutcome:
    return EventOutcome("discarded", reason)


def _applied(reason: str) -> EventOutcome:
    return EventOutcome("applied", reason)


def expected_ordinals(batch_index: int, batch_count: int, chunk_count: int, batch_size: int) -> list[int]:
    """Ordinais que o lote `batch_index` de uma run de `chunk_count` trechos DEVE trazer (cortes de `batch_size`)."""
    if batch_count != -(-chunk_count // batch_size) or not 0 <= batch_index < batch_count:
        return []
    return list(range(batch_index * batch_size, min((batch_index + 1) * batch_size, chunk_count)))


class IndexEventHandler:
    def __init__(self, services: Any, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._services = services
        self._clock = clock
        self._activity: dict[int, float] = {}  # run_id -> instante (relógio monotônico) da última atividade válida

    # ── entrada ─────────────────────────────────────────────────────────────────
    async def handle(self, body: bytes) -> EventOutcome:
        try:
            return await self._handle(body)
        except TransientStoreError:
            raise
        except Exception as exc:
            if _is_transient(exc):
                raise TransientStoreError from exc
            # Só o tipo vai ao log: a mensagem do driver pode trazer texto sensível (FR-040).
            logger.error("Evento de indexação descartado por erro inesperado no tratamento (%s).", type(exc).__name__)
            return _discard("erro-inesperado")

    async def _handle(self, body: bytes) -> EventOutcome:
        if not isinstance(body, (bytes, bytearray)) or len(body) > contract.MAX_EVENT_BYTES:
            logger.warning("Evento de indexação descartado: corpo acima do tamanho máximo permitido.")
            return _discard("corpo-grande")
        identity = contract.peek_event(bytes(body))
        if identity is None or identity.type not in (contract.TYPE_BATCH_EMBEDDED, contract.TYPE_BATCH_FAILED):
            logger.warning("Evento de indexação descartado: fora do contrato.")
            return _discard("fora-do-contrato")
        if identity.run_id is None or identity.run_nonce is None:
            logger.warning("Evento de indexação descartado: sem run ou sem nonce válidos.")
            return _discard("fora-do-contrato")
        store = await self._services.get_store()
        try:
            run = await store.get_index_run(identity.run_id)
        except store_errors.IndexRunNotFoundError:
            logger.warning("Evento de indexação descartado: run inexistente.")
            return _discard("run-inexistente")
        if not hmac.compare_digest(identity.run_nonce.encode(), (run.run_nonce or "").encode()):
            logger.warning("Evento de indexação descartado: nonce diferente do gravado na run.")
            return _discard("nonce-diferente")
        if run.status not in OPEN_STATUSES:
            logger.info("Evento de indexação descartado: a run já está encerrada.")
            return _discard("run-final")
        self._activity[run.id] = self._clock()
        if identity.type == contract.TYPE_BATCH_FAILED:
            return await self._batch_failed(store, run, bytes(body))
        return await self._batch_embedded(store, run, bytes(body))

    # ── batch_failed ────────────────────────────────────────────────────────────
    async def _batch_failed(self, store: Any, run: Any, body: bytes) -> EventOutcome:
        try:
            event = contract.parse_batch_failed(body)
        except contract.ContractError:
            return await self._refuse(store, run)
        message = BATCH_FAILED_MESSAGES.get(event.code, MESSAGE_BATCH_FAILED_FALLBACK)  # nunca `event.message`
        if not await self._fail(store, run, event.code, message):
            return _discard("run-final")
        return _applied("lote-falhou")

    # ── batch_embedded ──────────────────────────────────────────────────────────
    async def _batch_embedded(self, store: Any, run: Any, body: bytes) -> EventOutcome:
        try:
            event = contract.parse_batch_embedded(body)
        except contract.ContractError:
            return await self._refuse(store, run)
        model = await self._services.get_embedding_model()
        same_model = (event.model.name, event.model.revision, event.model.dimension) == (
            model.name, model.revision, model.dimension) and run.embedding_model_id == model.id
        wanted = expected_ordinals(event.batch_index, run.batch_count, run.chunk_count, _batch_size())
        if (not same_model or event.batch_count != run.batch_count or event.run_id != run.id
                or sorted(vector.ordinal for vector in event.vectors) != wanted):
            return await self._refuse(store, run)
        try:
            async with store.transaction() as tx:
                if run.status == "pending":
                    await tx.start_index_run(run.id)
                outcome = await tx.write_index_vectors(run.id, [(v.ordinal, v.values) for v in event.vectors])
        except (store_errors.InvalidIndexRunTransitionError, store_errors.IndexRunNotFoundError):
            return _discard("run-final")  # encerrada entre a leitura e a gravação
        if outcome.unknown:
            return await self._refuse(store, run)
        concluded = await self._try_complete(store, run)
        if concluded:
            return _applied("run-concluida")
        if outcome.written == 0:
            return _discard("duplicata")
        return _applied("lote-gravado")

    async def _try_complete(self, store: Any, run: Any) -> bool:
        """Conclui a run se nenhum trecho ficou sem vetor. Incompleta ou já encerrada: `False`, sem efeito."""
        try:
            async with store.transaction() as tx:
                await tx.complete_index_run(run.id)
                await tx.add_event(
                    run.project_id, "index_succeeded", MESSAGE_SUCCEEDED, document_id=run.document_id, job_id=run.job_id
                )
        except (store_errors.IndexRunIncompleteError, store_errors.InvalidIndexRunTransitionError):
            return False
        self._activity.pop(run.id, None)
        return True

    # ── falhas ──────────────────────────────────────────────────────────────────
    async def _refuse(self, store: Any, run: Any) -> EventOutcome:
        logger.warning("Lote de vetores recusado por conteúdo; a run será marcada como falha.")
        if not await self._fail(store, run, ERROR_BATCH_REFUSED, MESSAGE_BATCH_REFUSED):
            return _discard("run-final")
        return _applied("lote-recusado")

    async def _fail(self, store: Any, run: Any, code: str, message: str) -> bool:
        """`failed` + `index_failed` no histórico, juntos. `False` = a run já tinha terminado (nada a fazer)."""
        try:
            async with store.transaction() as tx:
                await tx.fail_index_run(run.id, code, message)
                await tx.add_event(
                    run.project_id, "index_failed", message, document_id=run.document_id, job_id=run.job_id
                )
        except (store_errors.InvalidIndexRunTransitionError, store_errors.IndexRunNotFoundError):
            return False
        self._activity.pop(run.id, None)
        return True

    # ── prazo (tarefa 8.4.5) ────────────────────────────────────────────────────
    async def sweep_timeouts(self, timeout_s: float, *, now: datetime | None = None) -> int:
        """Falha com `batch_timeout` as runs abertas sem atividade há mais de `timeout_s`. Devolve quantas.

        A atividade vem da memória (início da run e eventos válidos); run sem registro (a API reiniciou) usa
        `started_at`/`requested_at` do banco, de modo que nenhuma run fica presa depois de um reinício."""
        store = await self._services.get_store()
        moment = now or datetime.now(timezone.utc)
        mono = self._clock()
        failed = 0
        for run in await store.list_open_index_runs():
            seen = self._activity.get(run.id)
            if seen is not None:
                idle = mono - seen
            else:
                started = run.started_at or run.requested_at
                idle = (moment - started).total_seconds()
            if idle <= timeout_s:
                continue
            if await self._fail(store, run, ERROR_BATCH_TIMEOUT, MESSAGE_BATCH_TIMEOUT):
                failed += 1
        return failed


def _batch_size() -> int:
    from .index_service import BATCH_SIZE

    return BATCH_SIZE


class IndexEventConsumer(EventConsumer):
    """Consumidora de `artigo2md.index.events` (topologia do índice); mesma thread e política de `EventConsumer`."""

    _THREAD_NAME = "artigo2md-index-consumer"

    def __init__(self, settings: Any, dispatch: Any, loop: Any, *, topology: Any = None, **kwargs: Any) -> None:
        super().__init__(settings, dispatch, loop, retry_on=TransientStoreError, **kwargs)
        self._topology = topology if topology is not None else index_topology.topology_for_scope("real")

    def _declare(self, channel: Any) -> None:
        index_topology.declare(channel, self._topology)

    def _queue_name(self) -> str:
        return self._topology.queue_events
