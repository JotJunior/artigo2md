"""Amostra e carga completa (document-index, tarefa 8.6; US4 cenários 1 a 9, SC-008; FR-024 a FR-026; block-009, dec-058).

Sem banco, sem rede e sem modelo: `FakeStore` + corretor AMQP falso (harness `World` de test_index_service.py).
"""
from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient
from index_support import basis
from test_index_service import World

from artigo2md.api.app import create_app
from artigo2md.api.index_actions import SAMPLE_SIZE, propose_sample
from artigo2md.store.models import IndexSampleFact

PAGES = ["Texto da primeira página sobre redes neurais.", "Segunda página com outro assunto."]


@pytest.fixture
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


def client_for(world: World) -> TestClient:
    app = create_app(world.services.settings, store=world.store, index_broker=world.publisher)
    return TestClient(app, base_url="http://127.0.0.1")


def add_documents(world: World, count: int) -> list:
    async def build():
        return [await world.document(f"doc{number:02d}", PAGES * (number % 3 + 1)) for number in range(count)]

    return asyncio.run(build())


def finish_runs(world: World, request_id: int, *, fail: set[int] | None = None) -> None:
    """Faz o papel do worker: vetores e conclusão das runs abertas do pedido (ou falha das indicadas)."""

    async def run():
        for item in sorted(world.store._state.index_runs.values(), key=lambda r: r.id):
            if item.request_id != request_id or item.status not in ("pending", "running"):
                continue
            if fail and item.document_id in fail:
                await world.store.fail_index_run(item.id, "batch_timeout", "Os lotes não chegaram no prazo.")
                continue
            if item.status == "pending":
                await world.store.start_index_run(item.id)
            chunks = await world.store.list_index_chunks(item.id)
            if chunks:
                await world.store.write_index_vectors(item.id, [(c.ordinal, basis(c.ordinal)) for c in chunks])
            await world.store.complete_index_run(item.id)

    asyncio.run(run())


def states(world: World, project_id: int) -> dict[int, str]:
    async def read():
        model = await world.services.get_embedding_model()
        return {s.document_id: s.state for s in await world.store.list_index_documents(project_id, model.id)}

    return asyncio.run(read())


def runs_of(world: World, document_id: int) -> list:
    return [r for r in world.store._state.index_runs.values() if r.document_id == document_id]


# ── proposta ────────────────────────────────────────────────────────────────────
def test_proposal_picks_one_per_size_band_preferring_new_engines_and_is_deterministic():
    facts = [IndexSampleFact(i, "docling" if i % 2 else "markitdown", i * 100) for i in range(1, 21)]
    first = propose_sample(facts)
    assert first == propose_sample(list(reversed(facts)))
    assert len(first) == SAMPLE_SIZE == 5
    sizes = sorted(i * 100 for i in first)
    assert sizes[0] <= 400 and sizes[-1] >= 1600  # cobre as faixas pequena e grande
    assert {("docling" if i % 2 else "markitdown") for i in first} == {"docling", "markitdown"}


def test_proposal_returns_every_document_when_there_are_at_most_five():
    facts = [IndexSampleFact(i, "docling", 10) for i in (7, 3, 5)]
    assert propose_sample(facts) == [3, 5, 7]


def test_proposal_route_reports_eligible_size_and_full_load_flag(world):
    docs = add_documents(world, 8)
    with client_for(world) as client:
        body = client.get(f"/v1/projects/{world.project.id}/index/sample-proposal").json()
    assert set(body) == {"document_ids", "size", "eligible", "is_full_load"}
    assert body["size"] == 5 and body["eligible"] == 8 and body["is_full_load"] is False
    assert len(body["document_ids"]) == 5 and set(body["document_ids"]) <= {d.id for d in docs}


def test_proposal_is_full_load_when_eligible_does_not_exceed_the_sample_size(world):
    add_documents(world, 5)
    with client_for(world) as client:
        body = client.get(f"/v1/projects/{world.project.id}/index/sample-proposal").json()
    assert body["eligible"] == 5 and body["is_full_load"] is True and len(body["document_ids"]) == 5


def test_not_eligible_documents_are_not_proposed(world):
    docs = add_documents(world, 6)
    asyncio.run(world.document("sem-mapa", PAGES, page_map="none"))
    with client_for(world) as client:
        body = client.get(f"/v1/projects/{world.project.id}/index/sample-proposal").json()
    assert body["eligible"] == 6 and len(body["document_ids"]) == 5 and set(body["document_ids"]) <= {d.id for d in docs}


# ── POST sample (SC-008) ────────────────────────────────────────────────────────
def test_sample_indexes_only_the_proposed_documents_and_nothing_else(world):
    docs = add_documents(world, 9)
    with client_for(world) as client:
        response = client.post(f"/v1/projects/{world.project.id}/index/sample")
        assert response.status_code == 202
        body = response.json()
        status = client.get(f"/v1/projects/{world.project.id}/index").json()
    assert body["kind"] == "sample" and body["document_count"] == 5 and body["is_full_load"] is False
    sampled = {item.document_id for item in world.store._state.index_runs.values()}
    assert len(sampled) == 5 and sampled <= {d.id for d in docs}
    assert all(state == "pending" for doc_id, state in states(world, world.project.id).items() if doc_id not in sampled)
    assert status["current_request"] == {"id": body["request_id"], "kind": "sample", "done": 0, "total": 5}
    assert status["full_load_confirmed_at"] is None
    assert world.broker.queues  # os lotes foram publicados


def test_sample_with_chosen_documents_indexes_exactly_those(world):
    docs = add_documents(world, 8)
    chosen = [docs[1].id, docs[4].id]
    with client_for(world) as client:
        response = client.post(f"/v1/projects/{world.project.id}/index/sample", json={"document_ids": chosen})
    assert response.status_code == 202 and response.json()["document_count"] == 2
    assert {r.document_id for r in world.store._state.index_runs.values()} == set(chosen)


@pytest.mark.parametrize("payload", [
    {"document_ids": [999999]}, {"document_ids": "1"}, {"document_ids": [True]}, {"document_ids": [1, 1]},
    {"document_ids": list(range(1, 102))}, {"outro": 1},
])
def test_sample_with_invalid_documents_is_422_citing_the_field_never_the_value(world, payload):
    add_documents(world, 8)
    with client_for(world) as client:
        response = client.post(f"/v1/projects/{world.project.id}/index/sample", json=payload)
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
    assert "999999" not in response.json()["error"]["message"]
    assert not world.store._state.index_runs and not world.store._state.index_requests.keys() - {world.request.id}


def test_sample_with_a_not_eligible_document_is_422(world):
    add_documents(world, 8)
    broken = asyncio.run(world.document("sem-mapa", PAGES, page_map="none"))
    with client_for(world) as client:
        response = client.post(f"/v1/projects/{world.project.id}/index/sample", json={"document_ids": [broken.id]})
    assert response.status_code == 422 and "document_ids" in response.json()["error"]["message"]


def test_sample_in_progress_is_409_invalid_transition_and_keeps_running(world):
    add_documents(world, 9)
    with client_for(world) as client:
        first = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        again = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert again.status_code == 409 and again.json()["error"]["code"] == "invalid_transition"
    assert world.store._state.index_settings[world.project.id].sample_request_id == first["request_id"]
    assert len({r.request_id for r in world.store._state.index_runs.values()}) == 1


def test_new_sample_after_a_finished_one_replaces_the_current_without_discarding_the_indexed(world):
    add_documents(world, 12)
    with client_for(world) as client:
        first = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        finish_runs(world, first["request_id"])
        indexed_before = {d for d, s in states(world, world.project.id).items() if s == "indexed"}
        second = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert second.status_code == 202 and second.json()["request_id"] != first["request_id"]
    settings = world.store._state.index_settings[world.project.id]
    assert settings.sample_request_id == second.json()["request_id"]
    after = states(world, world.project.id)
    assert all(after[d] == "indexed" for d in indexed_before)  # nada descartado
    assert all(len(runs_of(world, d)) == 1 for d in indexed_before)  # nem reindexado


def test_sample_of_a_small_project_is_the_full_load_and_confirms_it(world):
    docs = add_documents(world, 3)
    with client_for(world) as client:
        body = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        status = client.get(f"/v1/projects/{world.project.id}/index").json()
    assert body["is_full_load"] is True and body["document_count"] == 3
    assert {r.document_id for r in world.store._state.index_runs.values()} == {d.id for d in docs}
    assert status["full_load_confirmed_at"] is not None


def test_sample_after_the_full_load_is_accepted_too(world):
    add_documents(world, 8)
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        finish_runs(world, sample["request_id"])
        full = client.post(f"/v1/projects/{world.project.id}/index/full-load",
                           json={"confirm": True, "sample_request_id": sample["request_id"]}).json()
        finish_runs(world, full["request_id"])
        again = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert again.status_code == 202 and again.json()["document_count"] == 0  # tudo já indexado: no-op (FR-009)
    assert world.store._state.index_settings[world.project.id].sample_request_id == again.json()["request_id"]


def test_sample_without_eligible_documents_and_without_the_queue_are_refused_without_a_request(world):
    with client_for(world) as client:
        empty = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert empty.status_code == 409 and empty.json()["error"]["code"] == "invalid_transition"
    add_documents(world, 8)
    app = create_app(world.services.settings, store=world.store)  # sem publicadora do índice
    with TestClient(app, base_url="http://127.0.0.1") as client:
        down = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert down.status_code == 503 and down.json()["error"]["code"] == "index_queue_unavailable"
    assert set(world.store._state.index_requests) == {world.request.id}


def test_sample_refuses_an_archived_project_and_an_unknown_one(world):
    add_documents(world, 8)
    with client_for(world) as client:
        assert client.post("/v1/projects/9999/index/sample").status_code == 404
        asyncio.run(world.store.archive_project(world.project.id))
        archived = client.post(f"/v1/projects/{world.project.id}/index/sample")
        full = client.post(f"/v1/projects/{world.project.id}/index/full-load", json={"confirm": True,
                                                                                 "sample_request_id": 1})
    assert archived.status_code == 409 and archived.json()["error"]["code"] == "project_archived"
    assert full.status_code == 409 and full.json()["error"]["code"] == "project_archived"
    assert not world.store._state.index_runs


# ── GET sample ──────────────────────────────────────────────────────────────────
def test_sample_result_is_404_without_a_sample_and_measured_from_the_runs(world):
    add_documents(world, 12)
    with client_for(world) as client:
        assert client.get(f"/v1/projects/{world.project.id}/index/sample").status_code == 404
        body = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        running = client.get(f"/v1/projects/{world.project.id}/index/sample").json()
        assert running["finished"] is False and running["request_id"] == body["request_id"]
        sampled = sorted({r.document_id for r in world.store._state.index_runs.values()})
        finish_runs(world, body["request_id"], fail={sampled[0]})
        done = client.get(f"/v1/projects/{world.project.id}/index/sample").json()
    assert done["finished"] is True and done["documents"] == 5 and done["indexed"] == 4 and done["failed"] == 1
    assert done["failure_rate"] == pytest.approx(0.2)
    assert set(done["measured"]) == {"seconds", "bytes", "chunks"} and done["measured"]["chunks"] > 0
    assert done["measured"]["bytes"] > 0 and done["measured"]["seconds"] >= 0
    estimate = done["full_load_estimate"]
    assert estimate["label"] == "estimativa derivada do medido" and estimate["documents"] == 7
    assert estimate["bytes"] == int(done["measured"]["bytes"] * 7 / 5)
    assert set(done) == {"request_id", "finished", "documents", "indexed", "failed", "failure_rate", "measured",
                         "full_load_estimate"}


# ── POST full-load ──────────────────────────────────────────────────────────────
def full_load(client, world, sample_id, **extra):
    return client.post(f"/v1/projects/{world.project.id}/index/full-load",
                       json={"confirm": True, "sample_request_id": sample_id, **extra})


def test_full_load_without_confirmation_or_with_a_wrong_sample_is_422_and_indexes_nothing_more(world):
    add_documents(world, 12)
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        finish_runs(world, sample["request_id"])
        base = f"/v1/projects/{world.project.id}/index/full-load"
        for payload in ({}, {"confirm": False, "sample_request_id": sample["request_id"]},
                        {"confirm": "true", "sample_request_id": sample["request_id"]},
                        {"confirm": True}, {"confirm": True, "sample_request_id": True},
                        {"confirm": True, "sample_request_id": sample["request_id"] + 50},
                        {"confirm": True, "sample_request_id": sample["request_id"], "extra": 1}):
            response = client.post(base, json=payload)
            assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
        assert client.post(base).status_code == 422
    assert {r.request_id for r in world.store._state.index_runs.values()} == {sample["request_id"]}
    assert world.store._state.index_settings[world.project.id].full_load_confirmed_at is None


def test_full_load_without_a_finished_sample_is_409_index_sample_required(world):
    add_documents(world, 12)
    with client_for(world) as client:
        none = full_load(client, world, 1)
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        running = full_load(client, world, sample["request_id"])  # amostra ainda em curso
    for response in (none, running):
        assert response.status_code == 409 and response.json()["error"]["code"] == "index_sample_required"
    assert {r.request_id for r in world.store._state.index_runs.values()} == {sample["request_id"]}


def test_full_load_indexes_only_the_eligible_outside_the_sample_without_reindexing_it(world):
    docs = add_documents(world, 12)
    asyncio.run(world.document("sem-mapa", PAGES, page_map="none"))
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        in_sample = {r.document_id for r in world.store._state.index_runs.values()}
        finish_runs(world, sample["request_id"])
        response = full_load(client, world, sample["request_id"])
        status = client.get(f"/v1/projects/{world.project.id}/index").json()
    assert response.status_code == 202
    body = response.json()
    assert body["kind"] == "full_load" and body["document_count"] == 7
    outside = {d.id for d in docs} - in_sample
    assert {r.document_id for r in world.store._state.index_runs.values() if r.request_id == body["request_id"]} == outside
    assert all(len(runs_of(world, d)) == 1 for d in in_sample)  # a amostra não foi reindexada
    assert status["full_load_confirmed_at"] is not None and status["counts"]["not_eligible"] == 1


def test_full_load_repeated_returns_the_same_request_without_new_runs(world):
    add_documents(world, 12)
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        finish_runs(world, sample["request_id"])
        first = full_load(client, world, sample["request_id"]).json()
        runs_before = len(world.store._state.index_runs)
        requests_before = len(world.store._state.index_requests)
        again = full_load(client, world, sample["request_id"])
        invalid = client.post(f"/v1/projects/{world.project.id}/index/full-load",
                              json={"confirm": False, "sample_request_id": sample["request_id"]})
    assert again.status_code == 202 and again.json() == first
    assert len(world.store._state.index_runs) == runs_before and len(world.store._state.index_requests) == requests_before
    assert invalid.status_code == 422  # as validações valem antes de devolver o pedido existente


def test_full_load_after_a_small_project_sample_returns_that_sample_request(world):
    add_documents(world, 3)
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
        finish_runs(world, sample["request_id"])
        again = full_load(client, world, sample["request_id"])
    assert again.status_code == 202
    assert again.json() == {"request_id": sample["request_id"], "kind": "sample", "document_count": 3}
