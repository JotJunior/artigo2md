"""Degradação explícita, semáforo e `statement_timeout` da busca (document-index, tarefa 9.3; FR-017, SC-011).

Mesmo cenário de tests/test_api_search.py (`World`): `FakeStore` + dublê do cliente RPC. Cada parte que falha vira
`unavailable` com aviso em português; só as duas falhas juntas dão 503 `search_unavailable`; semáforo cheio dá 503
`search_busy` sem consultar banco nem worker.
"""
from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from index_support import basis
from test_api_search import RESULT_KEYS, StubRpc, World, ok  # noqa: F401

from artigo2md.api.app import create_app
from artigo2md.api.rpc import RpcClient, RpcUnavailable
from artigo2md.api.search_service import WARNING_KEYWORD, WARNING_RERANK, WARNING_SEMANTIC
from artigo2md.api.settings import ApiSettings
from artigo2md.store import errors as store_errors


def settings_with(**env) -> ApiSettings:
    return ApiSettings.from_env(dict(env), Path("/nonexistent-cwd-for-tests"))


@pytest.fixture()
def world():
    return World()


def test_embedder_stopped_gives_only_exact_word_results_and_no_semantic_score(world):  # SC-011
    world.rpc.embed_error = "not_connected"
    body = ok(world.search({"query": "contrato"}))
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok"
    assert WARNING_SEMANTIC in body["warnings"]
    assert body["results"] and all(r["match"] == "keyword" for r in body["results"])
    assert all(r["scores"]["semantic"] is None for r in body["results"])
    assert all("contrato" in r["text"].lower() for r in body["results"])  # só palavra exata; nada por sentido


def test_embedder_stopped_does_not_try_the_reranker_and_says_so(world):
    world.rpc.embed_error = "timeout"
    body = ok(world.search({"query": "contrato"}))
    assert world.rpc.reranked == []  # sem esperar um segundo prazo do mesmo worker
    assert body["rerank"] == "unavailable" and WARNING_RERANK in body["warnings"]
    assert all(r["reranked"] is False and r["scores"]["rerank"] is None for r in body["results"])


def test_real_rpc_client_without_a_broker_degrades_the_same_way(world):  # ponta a ponta com o cliente de verdade
    world.rpc = RpcClient(SimpleNamespace(), timeout=0.2, connect=lambda s: (_ for _ in ()).throw(OSError("fora")),
                          backoff_start=0.01, backoff_max=0.05)  # nunca inicia: `not_connected`
    started = time.monotonic()
    body = ok(world.search({"query": "contrato"}))
    assert time.monotonic() - started < 1.0
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok" and body["results"]


@pytest.mark.parametrize("code", ["invalid_response", "model_mismatch", "inference_failed", "publish_failed"])
def test_any_failed_rpc_is_a_degradation_never_a_500(world, code):
    world.rpc.embed_error = code
    reply = world.search({"query": "contrato"})
    assert reply.status_code == 200 and reply.json()["semantic"] == "unavailable"


def test_query_vector_outside_the_contract_is_treated_as_unavailable(world):
    world.rpc.vectors["contrato"] = [0.1] * 10  # dimensão errada: nunca chega ao banco
    body = ok(world.search({"query": "contrato"}))
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok"
    world.rpc.vectors["contrato"] = [float("nan")] + [0.0] * 767
    assert ok(world.search({"query": "contrato"}))["semantic"] == "unavailable"


def test_reranker_stopped_returns_the_fused_order_with_the_indicator(world):
    world.rpc.vectors["avaliação"] = basis(2, 1.0, other=3, other_weight=0.5)
    fused = ok(world.search({"query": "avaliação", "rerank_top_n": 0}))["results"]
    world.rpc.rerank_error = "timeout"
    body = ok(world.search({"query": "avaliação"}))
    assert body["rerank"] == "unavailable" and body["semantic"] == "ok" and body["keyword"] == "ok"
    assert WARNING_RERANK in body["warnings"]
    assert [r["chunk_id"] for r in body["results"]] == [r["chunk_id"] for r in fused]  # ordem combinada
    assert all(r["reranked"] is False and r["scores"]["rerank"] is None for r in body["results"])


@pytest.mark.parametrize("scores", [
    lambda passages: {ident: float("nan") for ident, _ in passages},          # pontuação não finita
    lambda passages: {ident: 1.0 for ident, _ in passages[:-1]},               # faltou um id
    lambda passages: {**{ident: 1.0 for ident, _ in passages}, 999_999: 1.0},  # sobrou um id
])
def test_reranker_answer_that_does_not_check_out_is_unavailable(world, scores):
    async def bad_rerank(model, query, passages):
        return scores(list(passages))

    world.rpc.rerank = bad_rerank
    world.rpc.vectors["avaliação"] = basis(2)
    body = ok(world.search({"query": "avaliação", "rerank_top_n": 3}))
    assert body["rerank"] == "unavailable" and all(r["reranked"] is False for r in body["results"])


def test_keyword_failure_leaves_only_semantic_results_with_a_warning(world):
    world.store.inject_failure("search_index_text", store_errors.DatabaseUnavailableError("fora"))
    world.rpc.vectors["tabela"] = basis(1)
    body = ok(world.search({"query": "tabela"}))
    assert body["keyword"] == "unavailable" and body["semantic"] == "ok"
    assert WARNING_KEYWORD in body["warnings"]
    assert body["results"] and all(r["match"] == "semantic" and r["scores"]["keyword"] is None
                                   for r in body["results"])


def test_semantic_sql_failure_leaves_only_exact_word_results(world):
    world.store.inject_failure("search_index_vector", store_errors.DatabaseUnavailableError("timeout"))
    body = ok(world.search({"query": "contrato"}))
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok" and WARNING_SEMANTIC in body["warnings"]


def test_both_parts_failing_is_503_search_unavailable(world):
    world.store.inject_failure("search_index_text", store_errors.StoreDatabaseError("x"))
    world.store.inject_failure("search_index_vector", store_errors.DatabaseUnavailableError("y"))
    reply = world.search({"query": "contrato"})
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "search_unavailable"


def test_exact_word_failing_and_embedder_stopped_is_503_search_unavailable(world):
    world.rpc.embed_error = "not_connected"
    world.store.inject_failure("search_index_text", store_errors.DatabaseUnavailableError("fora"))
    reply = world.search({"query": "contrato"})
    assert reply.status_code == 503 and reply.json()["error"]["code"] == "search_unavailable"


def test_no_hits_on_either_part_is_still_a_normal_answer(world):
    world.rpc.embed_error = "not_connected"
    body = ok(world.search({"query": "palavraquenaoexiste"}))
    assert body["results"] == [] and body["keyword"] == "ok" and body["semantic"] == "unavailable"


# ── statement_timeout ───────────────────────────────────────────────────────────────────────────────────────────
def _spy(store):
    calls = {"text": [], "vector": []}
    original_text, original_vector = store.search_index_text, store.search_index_vector

    async def text(*args, **kwargs):
        calls["text"].append(kwargs)
        return await original_text(*args, **kwargs)

    async def vector(*args, **kwargs):
        calls["vector"].append(kwargs)
        return await original_vector(*args, **kwargs)

    store.search_index_text, store.search_index_vector = text, vector
    return calls


def test_both_sql_queries_receive_the_default_statement_timeout(world):
    calls = _spy(world.store)
    ok(world.search({"query": "contrato"}))
    assert calls["text"][0]["statement_timeout_ms"] == 1000 and calls["vector"][0]["statement_timeout_ms"] == 1000


def test_statement_timeout_is_configurable_by_environment(world):
    calls = _spy(world.store)
    app = create_app(settings_with(ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT="250"), store=world.store, rpc_client=world.rpc)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.post(f"/v1/projects/{world.project.id}/search", json={"query": "contrato"}).status_code == 200
    assert calls["text"][0]["statement_timeout_ms"] == 250 and calls["vector"][0]["statement_timeout_ms"] == 250


def test_sql_timeout_counts_as_failure_of_that_part_only(world):
    # o banco real devolve `QueryCanceledError`, que o store traduz para `DatabaseUnavailableError` (store/repository.py)
    world.store.inject_failure("search_index_vector", store_errors.DatabaseUnavailableError("prazo da consulta"))
    body = ok(world.search({"query": "contrato"}))
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok"


# ── semáforo ────────────────────────────────────────────────────────────────────────────────────────────────────
def test_full_semaphore_answers_search_busy_without_touching_database_or_worker(world):
    release = asyncio.Event()
    entered = asyncio.Event()
    original = world.rpc.embed_query

    async def slow_embed(model, query):
        entered.set()
        await release.wait()
        return await original(model, query)

    world.rpc.embed_query = slow_embed
    calls = _spy(world.store)
    app = create_app(settings_with(ARTIGO2MD_SEARCH_MAX_CONCURRENT="1", ARTIGO2MD_SEARCH_QUEUE_WAIT="150"),
                     store=world.store, rpc_client=world.rpc)

    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
            url = f"/v1/projects/{world.project.id}/search"
            first = asyncio.create_task(client.post(url, json={"query": "contrato"}))
            await asyncio.wait_for(entered.wait(), 5)
            started = time.monotonic()
            busy = await client.post(url, json={"query": "contrato"})
            waited = time.monotonic() - started
            release.set()
            done = await first
            again = await client.post(url, json={"query": "contrato"})  # a vaga foi devolvida
            return busy, waited, done, again

    busy, waited, done, again = asyncio.run(scenario())
    assert busy.status_code == 503 and busy.json()["error"]["code"] == "search_busy"
    assert 0.1 <= waited < 2.0  # esperou a vaga por ~150 ms e desistiu
    assert done.status_code == 200 and again.status_code == 200
    assert len(world.rpc.embedded) == 2 and len(calls["text"]) == 2  # o pedido recusado não chegou ao worker nem ao banco


def test_semaphore_is_released_when_the_search_fails(world):
    world.store.inject_failure("search_index_text", store_errors.StoreDatabaseError("x"), times=2)
    world.store.inject_failure("search_index_vector", store_errors.StoreDatabaseError("y"), times=2)
    app = create_app(settings_with(ARTIGO2MD_SEARCH_MAX_CONCURRENT="1", ARTIGO2MD_SEARCH_QUEUE_WAIT="100"),
                     store=world.store, rpc_client=world.rpc)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        url = f"/v1/projects/{world.project.id}/search"
        assert client.post(url, json={"query": "contrato"}).status_code == 503
        assert client.post(url, json={"query": "contrato"}).status_code == 503  # `search_unavailable`, não `search_busy`
        assert client.post(url, json={"query": "contrato"}).status_code == 200


def test_zero_vector_chunk_never_breaks_the_fusion(world):
    # trecho com vetor nulo: a distância de cosseno é NaN no banco (e no fake); a busca o ignora em vez de dar 500
    from index_support import eligible_document
    from test_api_search import index_texts

    async def add():
        request = await world.store.create_index_request(world.project.id, "full_load", 1)
        document, job = await eligible_document(world.store, world.project.id, 1, "/pdfs/nulo.pdf")
        await index_texts(world.store, request.id, document, job, world.model.id,
                          [("trecho com vetor nulo sobre contrato", [0.0] * 768)])
    asyncio.run(add())
    world.rpc.vectors["contrato"] = basis(0)
    body = ok(world.search({"query": "contrato"}))
    assert body["semantic"] == "ok" and body["results"]
