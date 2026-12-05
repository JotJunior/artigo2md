"""Pedidos de indexar, configuração do projeto e medições da amostra contra o Postgres (document-index, tarefas 8.5 e
8.6). As operações que o `FakeStore` só aproxima (`pg_column_size`, jsonb do mapa de páginas) são conferidas aqui.

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack isolada no ar; cada teste cria o próprio projeto.
"""
from __future__ import annotations

import asyncio
import secrets

import pytest
from index_support import MODEL_NAME, MODEL_REVISION, eligible_document, index_document, project_with_source
from store_db import requires_db

from artigo2md.store import errors
from artigo2md.store.repository import Store

pytestmark = requires_db


def run_store(settings, scenario):
    async def main():
        async with await Store.open(settings) as store:
            return await scenario(store)

    return asyncio.run(main())


def unique(name: str) -> str:
    """Nome de projeto único: estes testes gravam no banco de sessão compartilhado (`migrated_database`), onde outros
    arquivos usam nomes fixos (a chave do nome é minúscula e única entre projetos ativos: "Outro" colidia com "outro" de
    tests/test_store_integration.py, 13.5.2)."""
    return f"{name}-{secrets.token_hex(6)}"


def test_sample_facts_come_from_the_current_result_and_the_page_map(migrated_database):
    async def scenario(store):
        project, source = await project_with_source(store, unique("Fatos"))
        a, _ = await eligible_document(store, project.id, source.id, "/p/a.pdf")
        await eligible_document(store, project.id, source.id, "/p/sem-mapa.pdf", page_map="none")
        await eligible_document(store, project.id, source.id, "/p/indisponivel.pdf", page_map="unavailable")
        facts = await store.list_index_sample_facts(project.id)
        with pytest.raises(errors.ProjectNotFoundError):
            await store.list_index_sample_facts(2**40)
        return a, facts

    a, facts = run_store(migrated_database, scenario)
    assert [(f.document_id, f.engine, f.markdown_chars) for f in facts] == [(a.id, "docling", 100)]


def test_measures_count_chunks_and_bytes_only_of_succeeded_runs_and_the_request_closes(migrated_database):
    async def scenario(store):
        model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        project, source = await project_with_source(store, unique("Medidas"))
        request = await store.create_index_request(project.id, "sample", 3)
        ok, ok_job = await eligible_document(store, project.id, source.id, "/p/ok.pdf")
        bad, bad_job = await eligible_document(store, project.id, source.id, "/p/bad.pdf")
        await index_document(store, request.id, ok.id, ok_job.id, model.id, 4)
        run = await store.open_index_run(request.id, bad.id, bad_job.id, model.id, "nonce-medidas-01", 1, 1)
        await store.fail_index_run(run.id, "batch_timeout", "Os lotes não chegaram no prazo.")
        early = await store.finish_index_request(request.id)  # só 2 das 3 runs previstas existem
        shrunk = await store.finish_index_request(request.id, expected_runs=2)
        measures = await store.get_index_request_measures(request.id)
        latest = await store.get_latest_index_request(project.id, "sample")
        none_kind = await store.get_latest_index_request(project.id, "retry")
        members = await store.list_index_request_document_ids(request.id)
        got = await store.get_index_request(request.id)
        missing = await store.get_index_request(2**40)
        return early, shrunk, measures, latest, none_kind, members, got, missing, sorted([ok.id, bad.id])

    early, shrunk, measures, latest, none_kind, members, got, missing, ids = run_store(migrated_database, scenario)
    assert early.finished_at is None and shrunk.finished_at is not None and shrunk.document_count == 2
    assert (measures.runs, measures.succeeded, measures.failed, measures.chunks) == (2, 1, 1, 4)
    assert measures.bytes >= 4 * 768 * 4 and measures.seconds >= 0  # vetores de 768 floats + texto
    assert latest.id == shrunk.id and none_kind is None and members == ids and got.id == latest.id and missing is None


def test_settings_upsert_keeps_the_first_confirmation_and_refuses_a_foreign_sample(migrated_database):
    async def scenario(store):
        project, _ = await project_with_source(store, unique("Config"))
        other, _ = await project_with_source(store, unique("Outro"))
        foreign = await store.create_index_request(other.id, "sample", 1)
        default = await store.get_index_settings(project.id)
        with pytest.raises(errors.StoreValidationError):
            await store.update_index_settings(project.id, set_sample=True, sample_request_id=foreign.id)
        off = await store.update_index_settings(project.id, auto_index=False)
        first = await store.update_index_settings(project.id, confirm_full_load=True)
        again = await store.update_index_settings(project.id, confirm_full_load=True, auto_index=True)
        return default, off, first, again

    default, off, first, again = run_store(migrated_database, scenario)
    assert default.auto_index is True and default.updated_at is None and default.full_load_confirmed_at is None
    assert off.auto_index is False
    assert first.full_load_confirmed_at is not None and first.auto_index is False
    assert again.full_load_confirmed_at == first.full_load_confirmed_at and again.auto_index is True
