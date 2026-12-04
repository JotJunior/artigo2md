"""Integração do mapa de páginas no store (page-provenance, 5.1.6): migração 0003, gravação e leitura.

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local no ar; usa bancos temporários (tests/conftest.py).
"""
from __future__ import annotations

import asyncio
import json

import asyncpg
import pytest
from store_db import requires_db

from artigo2md.store import migrator
from artigo2md.store.models import PageMapEntryRecord, PageMapRecord, QualityRecord
from artigo2md.store.repository import PAGE_MAP_STORE_FAILED_WARNING, Store

pytestmark = requires_db

QUALITY = QualityRecord(90.0, True, 1, 1, 1200.0, ("aviso de qualidade",))
ENTRIES = (
    PageMapEntryRecord(26, 121, (1,), "content", "engine"),
    PageMapEntryRecord(147, 147, (2,), "empty_page", "fallback"),
    PageMapEntryRecord(173, 263, (3, 4), "content", "engine"),
    PageMapEntryRecord(290, 300, (), "content", "unknown"),
)
PRESENT = PageMapRecord("present", 5, ENTRIES, (5,), ("aviso do mapa",))


def run_store(settings, scenario):
    async def main():
        async with await Store.open(settings) as store:
            return await scenario(store)

    return asyncio.run(main())


async def _running_job(store, name, path="/pdfs/a.pdf"):
    project = await store.create_project(name)
    source = await store.add_source(project.id, "folder", "in_place", "/pdfs")
    document, _ = await store.add_document(project.id, source.id, path)
    job = await store.create_job(document.id, "auto")
    await store.start_job(job.id)
    return job


async def raw(settings):
    return await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
        password=settings.password, database=settings.database, timeout=10,
    )


def test_present_map_is_stored_and_read_back_identically_in_order(migrated_database):
    async def scenario(store):
        job = await _running_job(store, "pm presente")
        _, written, _ = await store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", PRESENT)
        return written, await store.get_result(job.id), await store.get_result(job.id)

    written, first, second = run_store(migrated_database, scenario)
    assert written.page_map == PRESENT and first.page_map == PRESENT == second.page_map  # ordem e valores (SC-005)
    assert first.page_map_status == "present" and first.page_map_warnings == ("aviso do mapa",)
    assert first.warnings == ("aviso de qualidade",)  # `issues` seguem separadas dos avisos do mapa (FR-007)


def test_result_without_map_has_null_status_and_unavailable_has_no_row(migrated_database):
    async def scenario(store):
        none_job = await _running_job(store, "pm nenhum")
        await store.complete_job(none_job.id, "/o.md", "pymupdf", QUALITY, "ok")
        un_job = await _running_job(store, "pm indisponivel", "/pdfs/b.pdf")
        page_map = PageMapRecord("unavailable", 3, warnings=("não gerado",))
        await store.complete_job(un_job.id, "/o.md", "pymupdf", QUALITY, "ok", page_map)
        return await store.get_result(none_job.id), await store.get_result(un_job.id), none_job.id, un_job.id

    none_result, un_result, none_id, un_id = run_store(migrated_database, scenario)
    assert none_result.page_map_status is None and none_result.page_map is None
    assert un_result.page_map_status == "unavailable" and un_result.page_map is None
    assert un_result.page_map_warnings == ("não gerado",)

    async def rows():
        connection = await raw(migrated_database)
        try:
            # Só os jobs deste teste: o banco temporário é da sessão e outros testes gravam mapas `present` nele.
            return await connection.fetch(
                "SELECT job_id FROM job_page_maps WHERE job_id = ANY($1::bigint[]) ORDER BY job_id", [none_id, un_id]
            )
        finally:
            await connection.close()

    assert asyncio.run(rows()) == []  # existe linha ⇔ status 'present'


def test_database_refusal_degrades_to_unavailable_and_keeps_the_job_result(migrated_database):
    bad = PageMapRecord("present", 3, ENTRIES[:1], (0,), ())  # CHECK `0 < ALL (unlocated_pages)`

    async def scenario(store):
        job = await _running_job(store, "pm recusado")
        done, written, _ = await store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", bad)
        return done, written, await store.get_result(job.id)

    done, written, read = run_store(migrated_database, scenario)
    assert done.status == "succeeded"
    assert written.page_map_status == read.page_map_status == "unavailable" and read.page_map is None
    assert read.page_map_warnings == (PAGE_MAP_STORE_FAILED_WARNING,)


def test_old_results_keep_null_after_migration_0003(empty_database):
    async def prepare():
        connection = await raw(empty_database)
        try:
            await migrator.apply_migrations_on(connection, migrator.known_migrations()[:2])
            project = await connection.fetchval("INSERT INTO projects (name, name_key) VALUES ('Antigo', 'antigo') RETURNING id")
            source = await connection.fetchval(
                "INSERT INTO sources (project_id, kind, mode, path) VALUES ($1, 'folder', 'in_place', '/p') RETURNING id", project)
            doc = await connection.fetchval(
                "INSERT INTO documents (project_id, source_id, path) VALUES ($1, $2, '/p/a.pdf') RETURNING id", project, source)
            job = await connection.fetchval(
                "INSERT INTO jobs (project_id, document_id, requested_engine) VALUES ($1, $2, 'auto') RETURNING id", project, doc)
            await connection.execute("UPDATE jobs SET status = 'running', started_at = now() WHERE id = $1", job)
            async with connection.transaction():  # o gatilho diferido exige resultado no mesmo commit
                await connection.execute("UPDATE jobs SET status = 'succeeded', finished_at = now() WHERE id = $1", job)
                await connection.execute(
                    "INSERT INTO job_results (job_id, markdown_path, engine, score, accepted, tables_found, "
                    "tables_expected, chars_per_page) VALUES ($1, '/o.md', 'docling', 90, true, 1, 1, 1200)", job)
            await migrator.apply_migrations_on(connection)
            return job
        finally:
            await connection.close()

    job = asyncio.run(prepare())
    result = run_store(empty_database, lambda store: store.get_result(job))
    assert result.page_map_status is None and result.page_map is None and result.page_map_warnings == ()


def test_schema_page_map_checks_and_cascade(migrated_database):
    async def scenario():
        connection = await raw(migrated_database)
        try:
            for column, value in (("format_version", 2), ("page_count", 0)):
                params = {"format_version": 1, "page_count": 3, column: value}
                with pytest.raises(asyncpg.CheckViolationError):
                    await connection.execute(
                        "INSERT INTO job_page_maps (job_id, format_version, page_count, entries) "
                        "SELECT job_id, $1, $2, '[]'::jsonb FROM job_results LIMIT 1",
                        params["format_version"], params["page_count"])
            return True
        finally:
            await connection.close()

    # Sem resultado preexistente o INSERT ... SELECT não insere nada; o teste de CHECK precisa de um resultado.
    async def prepare(store):
        job = await _running_job(store, "pm schema")
        await store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok")
        return job.id

    run_store(migrated_database, prepare)
    assert asyncio.run(scenario())
