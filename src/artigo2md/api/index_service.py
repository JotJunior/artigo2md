"""Serviço de indexação de UM documento (feature `document-index`, tarefa 8.3; FR-002, FR-004, FR-010, FR-040).

Fluxo de `IndexService.start_document(document_id, request_id)`:

1. **Aptidão** (block-003): o documento precisa ter resultado vigente com mapa de páginas `present`. Sem resultado,
   sem mapa ou com mapa indisponível ele NÃO é indexado e o desfecho traz o motivo (`no_result`, `no_page_map`,
   `page_map_unavailable`), os mesmos de `list_index_documents`. Nada é gravado.
2. **Serialização por documento** (FR-010): com run `pending|running` o desfecho é a run existente, sem abrir outra;
   o índice único do banco resolve a corrida de dois pedidos simultâneos (o perdedor recebe a run do vencedor).
3. **Leitura e corte** (antes de abrir a run, para gravar `chunk_count`/`batch_count`): o Markdown é lido pela abertura
   confinada de `api/export.py` e cortado por `indexing/chunker.py` com o mapa de páginas. Texto com NUL (o Postgres
   não o aceita) e Markdown ilegível viram run `failed` com `markdown_unreadable`; entradas do mapa que não conferem
   com o texto (`skipped_entries`) ou texto fora de qualquer entrada (`uncovered_gaps`) deixariam o documento
   PARCIAL, então viram run `failed` com `page_map_mismatch` (nunca se inventa página nem se indexa só uma parte).
   Páginas inválidas (`invalid_page_entries`) geram trechos `unknown`: o texto segue pesquisável, sem número.
4. **Gravação**: trechos SEM vetor, `batch_count = ceil(chunks / 32)` (0 sem conteúdo pesquisável), run `running` e
   publicação dos lotes `index_batch` com o `run_nonce` desta run (128 bits). Falha da fila marca a run `failed`
   (`index_queue_unavailable`) e levanta 503; a run nunca fica presa em `pending`.
5. **Documento sem conteúdo pesquisável**: zero trechos e zero lotes; a run é concluída na hora (troca o ponteiro e
   remove os trechos da run anterior) e o documento aparece `indexed` com `searchable_chunks = 0`.

Mensagens ao usuário são fixas, sem caminho, sem texto de trecho e sem erro bruto (FR-040). Não importa
`artigo2md.embedding.model_process`, `torch` nem bibliotecas de modelo.
"""
from __future__ import annotations

import asyncio
import logging
import secrets
from dataclasses import dataclass
from typing import Any

from ..embedding import contract
from ..indexing.chunker import ChunkingResult, chunk_markdown
from ..store import errors as store_errors
from ..store.models import ChunkInput
from . import export as export_module
from .errors import ApiError
from .index_broker import publish_index_batches

logger = logging.getLogger("artigo2md.api")

BATCH_SIZE = contract.MAX_CHUNKS  # 32 trechos por `index_batch`
WRITE_SLICE = 500  # trechos por gravação no banco

# Códigos gravados em `index_runs.error_code` por este serviço (os do worker e do consumidor estão em queue-index.md).
ERROR_MARKDOWN_UNREADABLE = "markdown_unreadable"
ERROR_PAGE_MAP_MISMATCH = "page_map_mismatch"  # [PROPOSTA — fora do contrato queue-index.md; ver tasks 8.3]
ERROR_QUEUE_UNAVAILABLE = "index_queue_unavailable"
ERROR_WRITE_FAILED = "index_write_failed"

MESSAGE_MARKDOWN_UNREADABLE = "O Markdown do documento não pôde ser lido. Converta o documento de novo."
MESSAGE_PAGE_MAP_MISMATCH = (
    "O mapa de páginas não confere com o texto do documento. Converta o documento de novo para indexá-lo."
)
MESSAGE_QUEUE_UNAVAILABLE = "A fila de indexação não estava disponível. Tente indexar de novo."
MESSAGE_WRITE_FAILED = "Não foi possível gravar os trechos do documento. Tente indexar de novo."

STATUS_STARTED = "started"
STATUS_EXISTING = "existing"
STATUS_INDEXED_EMPTY = "indexed_empty"
STATUS_NOT_ELIGIBLE = "not_eligible"
STATUS_FAILED = "failed"


@dataclass(frozen=True)
class IndexOutcome:
    """Desfecho do pedido de indexação de um documento. `run` é a run aberta (ou a existente, ou a que falhou)."""

    document_id: int
    status: str
    run: Any | None = None
    reason: str | None = None  # `not_eligible`: motivo; `failed`: `error_code` da run


def not_eligible_reason(result: Any | None) -> str | None:
    """Motivo de inaptidão do resultado vigente (mesmos tokens de `list_index_documents`), ou `None` se apto."""
    if result is None:
        return "no_result"
    status = getattr(result, "page_map_status", None)
    if status is None:
        return "no_page_map"
    if status != "present" or getattr(result, "page_map", None) is None:
        return "page_map_unavailable"
    return None


def batch_count_for(chunk_count: int) -> int:
    return -(-chunk_count // BATCH_SIZE)


def new_run_nonce() -> str:
    """128 bits aleatórios em base64 url-safe sem preenchimento (22 caracteres, `contract.RUN_NONCE_RE`)."""
    return secrets.token_urlsafe(16)


@dataclass(frozen=True)
class _Plan:
    chunks: tuple[Any, ...] = ()
    failure: tuple[str, str] | None = None  # (error_code, mensagem fixa em português)


class IndexService:
    def __init__(self, services: Any) -> None:
        self._services = services

    # ── leitura e corte ─────────────────────────────────────────────────────────
    async def _read_markdown(self, markdown_path: str) -> str | None:
        settings = self._services.settings
        try:
            raw = await asyncio.to_thread(
                export_module.read_markdown, markdown_path, settings.data_dir_host, settings.data_dir_mount
            )
            text = raw.decode("utf-8")
        except (ApiError, OSError, ValueError):  # `UnicodeDecodeError` é `ValueError`
            return None
        return None if "\0" in text else text

    async def _plan(self, result: Any) -> _Plan:
        markdown = await self._read_markdown(result.markdown_path)
        if markdown is None:
            return _Plan(failure=(ERROR_MARKDOWN_UNREADABLE, MESSAGE_MARKDOWN_UNREADABLE))
        page_map = result.page_map
        try:
            chunked: ChunkingResult = chunk_markdown(markdown, page_map.entries, page_count=page_map.page_count)
        except (TypeError, ValueError):
            return _Plan(failure=(ERROR_PAGE_MAP_MISMATCH, MESSAGE_PAGE_MAP_MISMATCH))
        if chunked.skipped_entries or chunked.uncovered_gaps:
            logger.warning(
                "Mapa de páginas inconsistente com o Markdown (%d entrada(s) puladas, %d trecho(s) de texto fora do mapa).",
                chunked.skipped_entries, chunked.uncovered_gaps,
            )
            return _Plan(failure=(ERROR_PAGE_MAP_MISMATCH, MESSAGE_PAGE_MAP_MISMATCH))
        if chunked.invalid_page_entries:
            logger.info("%d entrada(s) do mapa com página inválida: trechos gravados sem número de página.",
                        chunked.invalid_page_entries)
        if any("\0" in chunk.text or "\0" in chunk.search_text for chunk in chunked.chunks):
            return _Plan(failure=(ERROR_MARKDOWN_UNREADABLE, MESSAGE_MARKDOWN_UNREADABLE))
        return _Plan(chunks=chunked.chunks)

    # ── fluxo ───────────────────────────────────────────────────────────────────
    async def start_document(self, document_id: int, request_id: int) -> IndexOutcome:
        store = await self._services.get_store()
        result = await store.get_document_result(document_id)  # 404 se o documento não existe
        reason = not_eligible_reason(result)
        if reason is not None:
            return IndexOutcome(document_id, STATUS_NOT_ELIGIBLE, reason=reason)
        existing = await store.get_open_index_run(document_id)
        if existing is not None:
            return IndexOutcome(document_id, STATUS_EXISTING, run=existing)
        model = await self._services.get_embedding_model()
        plan = await self._plan(result)
        chunk_count = len(plan.chunks)
        batches = batch_count_for(chunk_count)
        try:
            run = await store.open_index_run(
                request_id, document_id, result.job_id, model.id, new_run_nonce(), chunk_count, batches
            )
        except store_errors.ActiveIndexRunExistsError:  # perdeu a corrida para um pedido simultâneo (FR-010)
            winner = await store.get_open_index_run(document_id)
            if winner is None:  # a run do outro pedido terminou entre as duas consultas: tenta de novo uma vez
                run = await store.open_index_run(
                    request_id, document_id, result.job_id, model.id, new_run_nonce(), chunk_count, batches
                )
            else:
                return IndexOutcome(document_id, STATUS_EXISTING, run=winner)
        if plan.failure is not None:
            code, message = plan.failure
            failed = await self._fail(store, run, code, message)
            return IndexOutcome(document_id, STATUS_FAILED, run=failed, reason=code)
        try:
            await self._write_chunks(store, run.id, plan.chunks)
            if chunk_count == 0:
                return await self._complete_empty(store, run)
            run = await store.start_index_run(run.id)
        except Exception as exc:  # a run nunca fica presa em `pending` por falha de gravação
            logger.error("Falha ao gravar os trechos de um documento (%s).", type(exc).__name__)
            await self._fail_quietly(store, run, ERROR_WRITE_FAILED, MESSAGE_WRITE_FAILED)
            raise
        messages = self._batch_messages(run, model, plan.chunks)
        try:
            await publish_index_batches(
                self._services.index_broker, messages,
                on_failure=lambda: self._fail(store, run, ERROR_QUEUE_UNAVAILABLE, MESSAGE_QUEUE_UNAVAILABLE),
            )
        except ApiError:
            raise  # 503 `index_queue_unavailable`; a run já ficou `failed`
        return IndexOutcome(document_id, STATUS_STARTED, run=run)

    # ── apoio ───────────────────────────────────────────────────────────────────
    @staticmethod
    async def _write_chunks(store: Any, run_id: int, chunks: tuple[Any, ...]) -> None:
        for start in range(0, len(chunks), WRITE_SLICE):
            await store.add_index_chunks(run_id, [
                ChunkInput(
                    c.ordinal, c.page_kind, c.page_start, c.page_end, c.char_start, c.char_end, c.text, c.search_text
                )
                for c in chunks[start:start + WRITE_SLICE]
            ])

    @staticmethod
    def _batch_messages(run: Any, model: Any, chunks: tuple[Any, ...]) -> list[dict[str, Any]]:
        ref = contract.ModelRef(model.name, model.revision, model.dimension)
        count = batch_count_for(len(chunks))
        return [
            contract.build_index_batch(
                run.id, run.run_nonce, index, count, ref,
                [contract.Chunk(c.ordinal, c.text) for c in chunks[index * BATCH_SIZE:(index + 1) * BATCH_SIZE]],
            )
            for index in range(count)
        ]

    @staticmethod
    async def _fail(store: Any, run: Any, code: str, message: str) -> Any:
        """Marca a run `failed` e grava `index_failed` no histórico, juntos."""
        async with store.transaction() as tx:
            failed = await tx.fail_index_run(run.id, code, message)
            await tx.add_event(run.project_id, "index_failed", message, document_id=run.document_id, job_id=run.job_id)
        return failed

    async def _fail_quietly(self, store: Any, run: Any, code: str, message: str) -> None:
        try:
            await self._fail(store, run, code, message)
        except Exception as exc:  # a falha original é a que importa
            logger.warning("Não foi possível marcar a run como falha (%s).", type(exc).__name__)

    @staticmethod
    async def _complete_empty(store: Any, run: Any) -> IndexOutcome:
        """Zero trechos: nada a vetorizar. Conclui na hora, trocando o ponteiro como qualquer run bem-sucedida."""
        async with store.transaction() as tx:
            await tx.start_index_run(run.id)
            swap = await tx.complete_index_run(run.id)
            await tx.add_event(
                run.project_id, "index_succeeded", "Documento sem conteúdo pesquisável indexado.",
                document_id=run.document_id, job_id=run.job_id,
            )
        return IndexOutcome(run.document_id, STATUS_INDEXED_EMPTY, run=swap.run)
