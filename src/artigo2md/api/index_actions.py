"""Ações em lote do índice por pedido (feature `document-index`, tarefas 8.6 e 8.7).

- `start_request_documents`: abre uma run por documento (via `IndexService.start_document`) dentro de um pedido já criado
  e fecha o pedido ao fim. A falha de um documento nunca impede os demais (SC-009); se a fila de indexação cai no meio,
  as runs seguintes ficam `failed` com `index_queue_unavailable` e o pedido ainda fecha.
- `propose_sample`: amostra pequena e variada por faixa de tamanho do Markdown e por motor do resultado (FR-024),
  determinística (mesmo estado, mesma proposta).

Não importa `artigo2md.embedding.*`, `torch` nem bibliotecas de modelo (isolamento da API, FR-029).
"""
from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from .errors import ApiError
from .index_service import STATUS_INDEXED_EMPTY, STATUS_STARTED, IndexOutcome, IndexService

logger = logging.getLogger("artigo2md.api")

SAMPLE_SIZE = 5  # tamanho padrão da amostra (contracts/http-index.md §sample-proposal; FR-024)
MAX_DOCUMENT_IDS = 100  # teto de `document_ids` em sample e retry (research.md Decision 8)

ELIGIBLE_STATES = ("pending", "failed", "outdated", "indexed", "in_progress")  # aptos (data-model.md §Categoria)
TO_INDEX_STATES = ("pending", "failed", "outdated")  # aptos que ainda precisam de run (os demais já têm ou estão em curso)


def propose_sample(facts: Sequence[Any], size: int = SAMPLE_SIZE) -> list[int]:
    """Até `size` documentos variados: ordena por tamanho do Markdown, divide em `size` faixas contíguas e escolhe um por
    faixa, preferindo um motor ainda não escolhido (senão o do meio da faixa). Com `size` ou menos aptos, todos."""
    ordered = sorted(facts, key=lambda fact: (fact.markdown_chars, fact.document_id))
    if len(ordered) <= size:
        return sorted(fact.document_id for fact in ordered)
    total = len(ordered)
    chosen: list[Any] = []
    engines: set[str] = set()
    for band in range(size):
        low, high = band * total // size, (band + 1) * total // size
        members = ordered[low:high]
        pick = next((fact for fact in members if fact.engine not in engines), members[len(members) // 2])
        chosen.append(pick)
        engines.add(pick.engine)
    return sorted(fact.document_id for fact in chosen)


async def start_request_documents(services: Any, request_id: int, document_ids: Sequence[int]) -> list[IndexOutcome]:
    """Inicia a indexação de cada documento no pedido e fecha o pedido. Devolve os desfechos na ordem recebida.

    Se nenhuma run chegou a ser publicada por causa da fila fora do ar, repete o 503 `index_queue_unavailable` (as runs
    já ficaram `failed`); com ao menos uma publicada, devolve normalmente e a falha fica no status dos demais."""
    store = await services.get_store()
    service = IndexService(services)
    outcomes: list[IndexOutcome] = []
    queue_error: ApiError | None = None
    try:
        for document_id in document_ids:
            try:
                outcomes.append(await service.start_document(document_id, request_id))
            except ApiError as exc:
                if exc.code != "index_queue_unavailable":
                    raise
                queue_error = queue_error or exc
    finally:
        await _finish(store, request_id)
    if queue_error is not None and not any(o.status in (STATUS_STARTED, STATUS_INDEXED_EMPTY) for o in outcomes):
        raise queue_error
    return outcomes


async def _finish(store: Any, request_id: int) -> None:
    """Fecha o pedido com o total de runs que ele de fato criou (documento que deixou de ser apto no meio do laço
    reduz o previsto; ver `finish_index_request`)."""
    runs = await store.list_index_request_document_ids(request_id)
    try:
        await store.finish_index_request(request_id, expected_runs=len(runs))
    except Exception as exc:  # fechar o pedido nunca derruba a resposta; o varredor de prazo cobre o resto
        logger.warning("Não foi possível fechar o pedido de indexação (%s).", type(exc).__name__)
