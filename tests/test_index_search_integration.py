"""Busca no Postgres real (document-index, tarefas 9.3.1 e 9.4.3): filtro de documentos, `statement_timeout` local à
transação, consultas hostis e termos exatos em português e inglês, com e sem acento, pela rota `POST /search`.

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a ISOLADA do worktree, nunca a do operador). Banco temporário por
teste (`empty_database` + migrações aplicadas aqui), nunca o da sessão compartilhada. O cliente RPC é um dublê: o que
se prova aqui é o SQL do repositório e a normalização; os modelos reais só entram com `ARTIGO2MD_SLOW=1`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest
from index_support import PAGE_MAP_PRESENT, QUALITY, basis, eligible_document, project_with_source  # noqa: F401
from store_db import requires_db
from test_api_search import StubRpc, index_texts

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings
from artigo2md.store import Store, apply_migrations
from artigo2md.store import errors as store_errors

pytestmark = requires_db

PT = ["O Sr. Guimarães assinou o contrato CPF-2024 em 12345 reais.", "Relatório de avaliação do orçamento anual."]
EN = ["Invoice INV-77 was sent to Smith on March 3.", "The quarterly budget review is attached."]


def _settings() -> ApiSettings:
    return ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))


async def _seed(store):
    config = _settings().index
    model = await store.register_embedding_model(config.embedding_model, config.embedding_revision)
    project, source = await project_with_source(store, "Acervo real")
    request = await store.create_index_request(project.id, "full_load", 2)
    docs = {}
    for name, texts, offset in (("pt", PT, 0), ("en", EN, 10)):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/{name}.pdf")
        await index_texts(store, request.id, document, job, model.id,
                          [(text, basis(offset + i)) for i, text in enumerate(texts)])
        docs[name] = document
    return project, model, docs


def _run(db, scenario):
    async def main():
        await apply_migrations(db)
        store = await Store.open(db)
        try:
            project, model, docs = await _seed(store)
            return await scenario(store, project, model, docs)
        finally:
            await store.close()
    return asyncio.run(main())


async def _post(store, project_id, body, rpc=None):
    app = create_app(_settings(), store=store, rpc_client=rpc or StubRpc())
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as client:
        return await client.post(f"/v1/projects/{project_id}/search", json=body)


def test_exact_terms_in_portuguese_and_english_are_found_with_and_without_accent(empty_database):  # 9.4.3
    cases = [  # (consulta, trecho esperado)
        ("CPF-2024", PT[0]), ("cpf-2024", PT[0]), ("12345", PT[0]),
        ("Guimarães", PT[0]), ("guimaraes", PT[0]), ("GUIMARÃES", PT[0]), ("GUIMARAES", PT[0]),
        ("avaliacao", PT[1]), ("avaliação", PT[1]), ("orcamento", PT[1]),
        ("INV-77", EN[0]), ("inv-77", EN[0]), ("Smith", EN[0]), ("SMITH", EN[0]), ("invoice", EN[0]),
        ("quarterly budget", EN[1]),
    ]

    async def scenario(store, project, model, docs):
        found = {}
        for query, expected in cases:
            reply = await _post(store, project.id, {"query": query, "rerank_top_n": 0})
            assert reply.status_code == 200, (query, reply.text)
            body = reply.json()
            found[query] = [r["text"] for r in body["results"] if r["match"] in ("keyword", "both")]
            assert body["keyword"] == "ok"
        return found

    found = _run(empty_database, scenario)
    for query, expected in cases:
        assert found[query] == [expected], (query, found[query])


def test_hostile_queries_are_plain_text_on_the_real_database(empty_database):
    hostile = ["'; DROP TABLE chunks; --", '" OR 1=1 --', "\\", "a & b | !c <-> d :* (e)", "-contrato",
               '"frase aberta', "$1 ${x} %s {0}", "x" * 1000]

    async def scenario(store, project, model, docs):
        for query in hostile:
            reply = await _post(store, project.id, {"query": query})
            assert reply.status_code == 200, (query[:30], reply.text)
        reply = await _post(store, project.id, {"query": "a\x00b"})
        assert reply.status_code == 422
        again = await _post(store, project.id, {"query": "CPF-2024", "rerank_top_n": 0})
        return again.json(), await store.get_index_status(project.id, model.id)

    body, status = _run(empty_database, scenario)
    assert any(r["match"] in ("keyword", "both") and r["text"] == PT[0] for r in body["results"])
    assert status.searchable_chunks == 4  # o índice continua inteiro: nada foi apagado nem alterado


def test_document_filter_restricts_both_sql_queries(empty_database):
    async def scenario(store, project, model, docs):
        only_en = [docs["en"].id]
        text_all = await store.search_index_text(project.id, "budget", model.id)
        text_en = await store.search_index_text(project.id, "budget", model.id, document_ids=only_en)
        text_pt = await store.search_index_text(project.id, "budget", model.id, document_ids=[docs["pt"].id])
        vector_pt = await store.search_index_vector(project.id, basis(10), model.id, 50, document_ids=[docs["pt"].id])
        vector_all = await store.search_index_vector(project.id, basis(10), model.id, 50)
        with pytest.raises(store_errors.StoreValidationError):
            await store.search_index_text(project.id, "budget", model.id, document_ids=[])
        with pytest.raises(store_errors.StoreValidationError):
            await store.search_index_text(project.id, "budget", model.id, document_ids=list(range(1, 102)))
        reply = await _post(store, project.id, {"query": "budget", "document_ids": [docs["en"].id]})
        return text_all, text_en, text_pt, vector_pt, vector_all, reply.json()

    text_all, text_en, text_pt, vector_pt, vector_all, body = _run(empty_database, scenario)
    assert len(text_all) == 1 and len(text_en) == 1 and text_pt == []  # `budget` só existe no documento em inglês
    assert {h.chunk.document_id for h in vector_pt} and len(vector_pt) == 2 and len(vector_all) == 4
    assert {r["document_id"] for r in body["results"]} == {text_en[0].chunk.document_id}


def test_statement_timeout_is_local_to_the_transaction(empty_database):
    async def scenario(store, project, model, docs):
        async with store.transaction() as session:
            await session.search_index_text(project.id, "budget", model.id, statement_timeout_ms=250)
            inside = await session._db.fetchval("SHOW statement_timeout")
            await session.search_index_vector(project.id, basis(10), model.id, 50, statement_timeout_ms=777)
            inside_vector = await session._db.fetchval("SHOW statement_timeout")
        async with store.transaction() as session:
            after = await session._db.fetchval("SHOW statement_timeout")
        with pytest.raises(store_errors.StoreValidationError):
            await store.search_index_text(project.id, "budget", model.id, statement_timeout_ms=0)
        return inside, inside_vector, after

    inside, inside_vector, after = _run(empty_database, scenario)
    assert inside == "250ms" and inside_vector == "777ms"
    assert after not in ("250ms", "777ms")  # `SET LOCAL`: volta ao padrão do servidor ao fim da transação
