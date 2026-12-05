"""Apoio dos testes do índice (tarefas 4.4 e 4.5): documentos aptos, trechos e vetores determinísticos.

Usado pelos testes de integração do repositório, pelos de paridade fake x banco e pelos do FakeStore. Sem rede,
sem disco e sem relógio externo; os vetores são dados de teste (um 1.0 numa posição), nunca saída de modelo.
"""
from __future__ import annotations

from artigo2md.store.models import (
    EMBEDDING_DIMENSION,
    ChunkInput,
    PageMapEntryRecord,
    PageMapRecord,
    QualityRecord,
)

QUALITY = QualityRecord(90.0, True, 1, 1, 1200.0, ())
PAGE_MAP_PRESENT = PageMapRecord(
    "present", 2, (PageMapEntryRecord(0, 100, (1,), "content", "engine"),), (), ()
)
PAGE_MAP_UNAVAILABLE = PageMapRecord("unavailable", warnings=("sem mapa",))
MODEL_NAME = "modelo-de-teste"
MODEL_REVISION = "rev-0001"


async def eligible_document(store, project_id: int, source_id: int, path: str, page_map: str = "present"):
    """Documento com um job concluído e resultado; `page_map` ∈ present|unavailable|none."""
    document, _ = await store.add_document(project_id, source_id, path)
    job = await store.create_job(document.id, "auto")
    await store.start_job(job.id)
    given = {"present": PAGE_MAP_PRESENT, "unavailable": PAGE_MAP_UNAVAILABLE, "none": None}[page_map]
    await store.complete_job(job.id, f"/saida/{document.id}.md", "docling", QUALITY, "ok", page_map=given)
    return document, job


async def project_with_source(store, name: str):
    project = await store.create_project(name)
    source = await store.add_source(project.id, "folder", "in_place", "/pdfs")
    return project, source


def make_chunks(count: int, prefix: str = "trecho") -> list[ChunkInput]:
    return [
        ChunkInput(
            ordinal=i, page_kind="page", page_start=1, page_end=1, char_start=i * 10, char_end=i * 10 + 9,
            text=f"{prefix} {i} sobre redes neurais", search_text=f"{prefix} {i} sobre redes neurais",
        )
        for i in range(count)
    ]


def basis(index: int, weight: float = 1.0, other: int | None = None, other_weight: float = 0.0) -> list[float]:
    """Vetor de 768 posições com `weight` em `index` e, opcionalmente, `other_weight` em `other`."""
    values = [0.0] * EMBEDDING_DIMENSION
    values[index] = weight
    if other is not None:
        values[other] = other_weight
    return values


async def index_document(store, request_id: int, document_id: int, job_id: int, model_id: int, count: int,
                         *, prefix: str = "trecho", nonce: str = "nonce-de-teste-0001"):
    """Run completa: abre, grava trechos, inicia, grava vetores (`basis(i)`) e conclui. Devolve o `IndexSwap`."""
    run = await store.open_index_run(request_id, document_id, job_id, model_id, nonce, chunk_count=count, batch_count=1)
    if count:
        await store.add_index_chunks(run.id, make_chunks(count, prefix))
    await store.start_index_run(run.id)
    if count:
        await store.write_index_vectors(run.id, [(i, basis(i)) for i in range(count)])
    return await store.complete_index_run(run.id)
