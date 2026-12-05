"""Impressão digital de conteúdo do índice (feature document-index, tarefa 7.4.1; SC-007, FR-033).

Utilitário de TESTE: lê um banco (só `SELECT`; nenhuma escrita) e devolve contagens por tabela do índice e, por
projeto, o número de trechos e um hash SHA-256 determinístico do conteúdo. Dois estados iguais do índice têm a mesma
impressão digital; qualquer trecho a mais, a menos ou alterado (texto, página, deslocamento, vetor, run) a muda.

Determinismo: as linhas são lidas em ordem total fixa (`project_id, document_id, run_id, ordinal`) e serializadas em
JSON canônico (chaves ordenadas, sem espaços). O vetor entra como texto do próprio Postgres (`embedding::text`).
Não depende de relógio nem de ids de instante: só de colunas de conteúdo.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

INDEX_TABLES = (
    "projects", "documents", "embedding_models", "index_requests", "index_runs", "index_documents", "chunks",
    "project_index_settings", "index_removals", "index_removal_confirmations", "project_deletion_audit",
)

_CHUNK_ROWS = (
    "SELECT project_id, document_id, run_id, ordinal, page_kind, page_start, page_end, char_start, char_end, "
    "text, search_text, embedding::text AS embedding FROM chunks "
    "ORDER BY project_id, document_id, run_id, ordinal"
)
_INDEX_DOCUMENT_ROWS = (
    "SELECT project_id, document_id, active_run_id, absent_at IS NOT NULL AS absent FROM index_documents "
    "ORDER BY project_id, document_id"
)


@dataclass(frozen=True)
class Fingerprint:
    """Contagens por tabela, por projeto `(trechos, hash)` e um hash geral do conteúdo do índice."""

    counts: dict[str, int]
    per_project: dict[int, tuple[int, str]]
    overall: str


def _digest(rows: list[dict]) -> str:
    hasher = hashlib.sha256()
    for row in rows:
        hasher.update(json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))
        hasher.update(b"\n")
    return hasher.hexdigest()


async def compute(connection) -> Fingerprint:
    """Impressão digital do banco da `connection` (asyncpg). Só leitura."""
    counts = {table: await connection.fetchval(f"SELECT count(*) FROM {table}") for table in INDEX_TABLES}
    chunks = [dict(row) for row in await connection.fetch(_CHUNK_ROWS)]
    pointers = [dict(row) for row in await connection.fetch(_INDEX_DOCUMENT_ROWS)]
    by_project: dict[int, list[dict]] = {}
    for row in chunks:
        by_project.setdefault(row["project_id"], []).append(row)
    per_project = {pid: (len(rows), _digest(rows)) for pid, rows in sorted(by_project.items())}
    overall = _digest([{"counts": counts}, {"chunks": [_digest(chunks)]}, {"pointers": [_digest(pointers)]}])
    return Fingerprint(counts=counts, per_project=per_project, overall=overall)


async def compute_for(settings, database: str | None = None) -> Fingerprint:
    """Abre uma conexão só de leitura lógica (nenhum comando de escrita é emitido) e calcula a impressão digital."""
    import asyncpg

    connection = await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user, password=settings.password,
        database=database or settings.database, timeout=10,
    )
    try:
        return await compute(connection)
    finally:
        await connection.close()


async def populate_known_index(settings) -> None:
    """Povoa o banco com dados CONHECIDOS e determinísticos: 2 projetos, 3 documentos, 3 + 2 + 1 trechos com vetores.

    Usado só em bancos temporários criados pelo teste (o "índice real simulado"); nunca no banco real da stack."""
    from index_support import (
        MODEL_NAME,
        MODEL_REVISION,
        eligible_document,
        index_document,
        project_with_source,
    )

    from artigo2md.store import Store

    async with await Store.open(settings) as store:
        model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        for name, plan in (("real-a", (("a.md", 3), ("b.md", 2))), ("real-b", (("c.md", 1),))):
            project, source = await project_with_source(store, name)
            request = await store.create_index_request(project.id, "full_load", len(plan))
            for path, count in plan:
                document, job = await eligible_document(store, project.id, source.id, path)
                await index_document(
                    store, request.id, document.id, job.id, model.id, count, prefix=f"{name}-{path}",
                    nonce=f"nonce-{name}-{path}-0000000",
                )
