"""Serviço da busca híbrida (`contracts/http-index.md` §POST search; feature `document-index`, tarefas 9.2 e 9.3;
FR-001, FR-011 a FR-019, SC-011; research.md Decision 8; dec-032, dec-050, dec-058).

Fluxo (plan.md §Fluxos principais 2):

1. vaga no semáforo de buscas simultâneas (`ARTIGO2MD_SEARCH_MAX_CONCURRENT`); sem vaga em
   `ARTIGO2MD_SEARCH_QUEUE_WAIT` → 503 `search_busy`, SEM tocar no banco nem no worker;
2. projeto existente e ativo (404 / 409 `project_archived`) e categoria de cada documento (uma consulta): dela saem a
   cobertura (`indexed`/`eligible`), o nome, `absent` e `outdated` de cada trecho, e a conferência de `document_ids`;
3. em paralelo: consulta textual (texto normalizado por `indexing/normalize.py`, `websearch_to_tsquery`) e
   `embed_query` seguido da consulta vetorial (só o modelo vigente e só a run ativa — a SQL está no `store`);
4. fusão RRF (`indexing/fusion.py`), reordenação por RPC dos `N` primeiros e montagem do resultado.

Degradação explícita (FR-017): cada parte que falha (SQL com timeout/erro, worker fora, resposta inválida) vira
`unavailable`, com aviso fixo em português em `warnings`; nunca se simula resultado. Só quando as DUAS partes falham a
resposta é 503 `search_unavailable`. A consulta do usuário é SEMPRE parâmetro posicional (FR-018): nunca entra em SQL,
em nome de fila nem em log.

Decisões desta implementação (os artefatos não as fixavam; operacionais, `[PROPOSTA]`):

- Pontuação semântica exposta = `1 − distância de cosseno` (similaridade: maior é melhor, como a pontuação de palavra
  exata). O RRF usa só a POSIÇÃO; a pontuação é guardada como veio e nunca é misturada com a outra.
- Se a vetorização falhou por falta do worker (`not_connected`, `timeout`, `publish_failed`), a reordenação NÃO é
  tentada (o mesmo processo atende as duas filas RPC): é `unavailable` sem esperar outro prazo de 3 s.
- Reordenação pedida com zero resultados: `rerank = not_requested` (não havia o que reordenar).
- `document_absent` e `outdated` saem da categoria do documento (precedência de data-model.md §Categoria): documento
  `absent` nunca sai também como `outdated`.
- Falha do banco ao ler as categorias (primeira consulta) é a falha normal de banco (503 `database_unavailable`): sem
  banco não há parte nenhuma a degradar.
"""
from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Any

from ..embedding import contract
from ..indexing import fusion
from ..indexing.normalize import normalize_text
from ..indexing.vectors import EMBEDDING_DIMENSION
from ..store import errors as store_errors
from .errors import ApiError
from .index_support import ensure_project_writable
from .rpc import RpcUnavailable

logger = logging.getLogger("artigo2md.api")

MAX_RERANK_PASSAGE_CHARS = contract.MAX_TEXT_CODE_POINTS
INDEX_CANDIDATES = fusion.CANDIDATES_PER_PART  # 50 por parte (== `store.repository.INDEX_CANDIDATES`)
MAX_INDEX_QUERY_CHARS = contract.MAX_QUERY_CHARS  # 1000 (== `store.repository.MAX_INDEX_QUERY_CHARS`)
NOT_ELIGIBLE_STATES = ("not_eligible", "absent")
RPC_DOWN_CODES = frozenset({"not_connected", "timeout", "publish_failed", "stopped"})

WARNING_SEMANTIC = (
    "A busca por sentido não está disponível agora; mostrando apenas os resultados por palavra exata."
)
WARNING_KEYWORD = (
    "A busca por palavra exata não está disponível agora; mostrando apenas os resultados por sentido."
)
WARNING_RERANK = "A reordenação não está disponível agora; os resultados seguem a ordem combinada."
MESSAGE_FOREIGN_DOCUMENT = "O campo document_ids tem um documento que não pertence ao projeto."


@dataclass(frozen=True)
class SearchRequest:
    query: str
    document_ids: tuple[int, ...] | None = None
    limit: int = fusion.DEFAULT_LIMIT
    rerank_top_n: int = fusion.DEFAULT_RERANK_TOP_N


@dataclass(frozen=True)
class _Part:
    """Resultado de uma parte da busca: `hits` ou `None` (indisponível); `rpc_down` marca falta do worker."""

    hits: list[Any] | None
    rpc_down: bool = False


def _is_outdated(document: Any) -> bool:
    """Trecho `outdated` (FR-009, FR-035): o documento está `outdated` ou está sendo reindexado (`in_progress`) com a run
    ativa ainda de outro resultado/modelo. Os trechos antigos seguem pesquisáveis, marcados, até a troca atômica do
    ponteiro; `absent` nunca sai também como `outdated` (precedência de data-model.md §Categoria)."""
    return document.state == "outdated" or (document.state == "in_progress" and document.stale_active)


def _document_name(path: str) -> str:
    """Último componente do caminho do documento (contracts/http-index.md §POST search)."""
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


def similarity(distance: float) -> float:
    """Pontuação semântica exposta: `1 − distância de cosseno`."""
    return 1.0 - distance


class SearchService:
    def __init__(self, services: Any) -> None:
        self._services = services

    # ── semáforo (9.3.2) ────────────────────────────────────────────────────────
    async def search(self, project_id: int, request: SearchRequest) -> dict[str, Any]:
        services = self._services
        semaphore = services.search_semaphore
        wait = services.settings.index.search_queue_wait_ms / 1000.0
        try:
            await asyncio.wait_for(semaphore.acquire(), timeout=wait)
        except (asyncio.TimeoutError, TimeoutError):
            raise ApiError("search_busy") from None
        try:
            return await self._search(project_id, request)
        finally:
            semaphore.release()

    # ── fluxo ───────────────────────────────────────────────────────────────────
    async def _search(self, project_id: int, request: SearchRequest) -> dict[str, Any]:
        services = self._services
        store = await services.get_store()
        await ensure_project_writable(store, project_id)  # 404 / 409 `project_archived` (FR-035); FR-001: rota = projeto
        model = await services.get_embedding_model()
        states = await store.list_index_documents(project_id, model.id)
        by_document = {item.document_id: item for item in states}
        if request.document_ids is not None and any(i not in by_document for i in request.document_ids):
            raise ApiError("validation_failed", MESSAGE_FOREIGN_DOCUMENT)
        coverage = {
            "indexed": sum(1 for item in states if item.state == "indexed"),
            "eligible": sum(1 for item in states if item.state not in NOT_ELIGIBLE_STATES),
        }

        config = services.settings.index
        keyword, semantic = await asyncio.gather(
            self._keyword(store, project_id, model.id, request, config.search_statement_timeout_ms),
            self._semantic(store, project_id, model, request, config),
        )
        if keyword.hits is None and semantic.hits is None:
            raise ApiError("search_unavailable")

        warnings: list[str] = []
        if semantic.hits is None:
            warnings.append(WARNING_SEMANTIC)
        if keyword.hits is None:
            warnings.append(WARNING_KEYWORD)

        chunks: dict[int, Any] = {}
        for hit in (semantic.hits or []):
            chunks[hit.chunk.id] = hit.chunk
        for hit in (keyword.hits or []):
            chunks.setdefault(hit.chunk.id, hit.chunk)
        fused = fusion.reciprocal_rank_fusion(
            [fusion.Ranked(h.chunk.id, similarity(h.distance)) for h in (semantic.hits or [])],
            [fusion.Ranked(h.chunk.id, h.rank) for h in (keyword.hits or [])],
        )

        top_n = request.rerank_top_n if fused else 0
        rerank_scores: dict[int, float] | None = None
        if top_n > 0 and not semantic.rpc_down:
            rerank_scores = await self._rerank(model_ref=self._reranker_ref(), query=request.query,
                                               fused=fused[:top_n], chunks=chunks)
        try:
            assembled = fusion.assemble_results(
                fused, rerank_scores, rerank_top_n=top_n, limit=request.limit
            )
        except fusion.FusionError:  # reordenação que não confere: tratada como indisponível, nunca finge
            assembled = fusion.assemble_results(fused, None, rerank_top_n=top_n, limit=request.limit)
        if assembled.rerank == fusion.RERANK_UNAVAILABLE:
            warnings.append(WARNING_RERANK)

        results = [self._result(item, chunks[item.id], by_document.get(chunks[item.id].document_id))
                   for item in assembled.items]
        return {
            "results": results,
            "coverage": coverage,
            "keyword": "unavailable" if keyword.hits is None else "ok",
            "semantic": "unavailable" if semantic.hits is None else "ok",
            "rerank": assembled.rerank,
            "warnings": warnings,
        }

    # ── partes ──────────────────────────────────────────────────────────────────
    async def _keyword(self, store: Any, project_id: int, model_id: int, request: SearchRequest,
                       timeout_ms: int) -> _Part:
        normalized = normalize_text(request.query)[:MAX_INDEX_QUERY_CHARS].strip()
        if not normalized:
            return _Part([])  # nada que procurar por palavra exata (só marcas combinantes): zero resultados, parte ok
        try:
            hits = await store.search_index_text(
                project_id, normalized, model_id, INDEX_CANDIDATES,
                document_ids=request.document_ids, statement_timeout_ms=timeout_ms,
            )
        except store_errors.StoreError as exc:
            logger.warning("A busca por palavra exata falhou (%s).", type(exc).__name__)
            return _Part(None)
        return _Part(hits)

    async def _semantic(self, store: Any, project_id: int, model: Any, request: SearchRequest, config: Any) -> _Part:
        client = self._services.rpc_client
        if client is None:
            return _Part(None, rpc_down=True)
        ref = contract.ModelRef(model.name, model.revision, EMBEDDING_DIMENSION)
        try:
            vector = await client.embed_query(ref, request.query)
        except RpcUnavailable as exc:
            logger.warning("A vetorização da consulta falhou (%s).", exc.code)
            return _Part(None, rpc_down=exc.code in RPC_DOWN_CODES)
        if len(vector) != EMBEDDING_DIMENSION or not all(math.isfinite(v) for v in vector):
            logger.warning("A vetorização da consulta devolveu um vetor fora do contrato.")
            return _Part(None)
        try:
            hits = await store.search_index_vector(
                project_id, vector, model.id, INDEX_CANDIDATES,
                document_ids=request.document_ids, statement_timeout_ms=config.search_statement_timeout_ms,
            )
        except store_errors.StoreError as exc:
            logger.warning("A busca por sentido falhou (%s).", type(exc).__name__)
            return _Part(None)
        finite = [h for h in hits if math.isfinite(h.distance)]  # vetor nulo no banco dá distância NaN: não ranqueia
        return _Part(finite)

    def _reranker_ref(self) -> contract.ModelRef:
        config = self._services.settings.index
        return contract.ModelRef(config.reranker_model, config.reranker_revision)

    async def _rerank(self, *, model_ref: contract.ModelRef, query: str, fused: list[Any],
                      chunks: dict[int, Any]) -> dict[int, float] | None:
        client = self._services.rpc_client
        if client is None:
            return None
        passages = [(item.id, chunks[item.id].text[:MAX_RERANK_PASSAGE_CHARS]) for item in fused]
        try:
            return await client.rerank(model_ref, query, passages)
        except RpcUnavailable as exc:
            logger.warning("A reordenação falhou (%s).", exc.code)
            return None

    # ── montagem ────────────────────────────────────────────────────────────────
    @staticmethod
    def _result(item: Any, chunk: Any, document: Any | None) -> dict[str, Any]:
        unknown = chunk.page_kind == "unknown"
        return {
            "chunk_id": chunk.id,
            "document_id": chunk.document_id,
            "document_name": _document_name(document.path) if document is not None else "",
            "page_kind": chunk.page_kind,
            "page_start": None if unknown else chunk.page_start,
            "page_end": None if unknown else chunk.page_end,
            "char_start": chunk.char_start,
            "char_end": chunk.char_end,
            "text": chunk.text,
            "match": item.match,
            "scores": {
                "semantic": item.semantic_score,
                "keyword": item.keyword_score,
                "fused": item.fused_score,
                "rerank": item.rerank_score,
            },
            "reranked": item.reranked,
            "outdated": document is not None and _is_outdated(document),
            "document_absent": document is not None and document.state == "absent",
        }
