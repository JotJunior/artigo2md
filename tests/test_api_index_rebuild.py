"""`POST /v1/projects/{id}/index/rebuild` (document-index, tarefa 10.3; FR-008, FR-009, FR-027, FR-031; US5; block-009).

Sem banco, sem rede e sem modelo: `FakeStore` + corretor AMQP falso (harness `World` de test_index_service.py).
"""
from __future__ import annotations

import asyncio

import pytest
from test_api_index_sample import PAGES, add_documents, client_for, finish_runs, runs_of, states
from test_index_service import World

TOKEN, DOCS, CHUNKS = "X-Index-Removal-Token", "X-Index-Removal-Documents", "X-Index-Removal-Chunks"


@pytest.fixture
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


def rebuild_path(world) -> str:
    return f"/v1/projects/{world.project.id}/index/rebuild"


def indexed_world(world, count: int = 3):
    """Projeto com `count` documentos aptos totalmente indexados (a amostra é a carga completa)."""
    docs = add_documents(world, count)
    with client_for(world) as client:
        reply = client.post(f"/v1/projects/{world.project.id}/index/sample")
    assert reply.status_code == 202
    finish_runs(world, reply.json()["request_id"])
    assert set(states(world, world.project.id).values()) == {"indexed"}
    return docs


def post(world, token=None, documents=None, chunks=None, path=None):
    headers = {}
    if token is not None:
        headers[TOKEN] = token
    if documents is not None:
        headers[DOCS] = str(documents)
    if chunks is not None:
        headers[CHUNKS] = str(chunks)
    with client_for(world) as client:
        return client.post(path or rebuild_path(world), headers=headers)


def scope(world):
    return asyncio.run(world.store.lock_index_removal_scope(world.project.id))


def test_rebuild_without_confirmation_refuses_and_changes_nothing(world):
    indexed_world(world)
    before = (scope(world), len(world.store._state.index_runs), len(world.store._state.index_requests))
    reply = post(world)
    assert reply.status_code == 409
    body = reply.json()
    assert body["error"]["code"] == "index_removal_confirmation_required"
    confirmation = body["confirmation"]
    assert (confirmation["operation"], confirmation["documents"]) == ("rebuild_index", 3)
    assert confirmation["chunks"] == scope(world).chunks
    assert (scope(world), len(world.store._state.index_runs), len(world.store._state.index_requests)) == before
    events = [e.event_type for e in asyncio.run(world.store.list_events(world.project.id, limit=500))]
    assert "index_removal_refused" in events and "index_removed" not in events


def test_valid_confirmation_starts_a_rebuild_request_and_registers_the_removal(world):
    indexed_world(world)
    data = post(world).json()["confirmation"]
    reply = post(world, data["token"], data["documents"], data["chunks"])
    assert reply.status_code == 202
    body = reply.json()
    assert set(body) == {"request_id", "document_count"} and body["document_count"] == 3
    request = world.store._state.index_requests[body["request_id"]]
    assert request.kind == "rebuild" and request.document_count == 3
    assert len([r for r in world.store._state.index_runs.values() if r.request_id == body["request_id"]]) == 3
    [row] = world.store._state.index_removals.values()
    assert (row.operation, row.documents_count, row.origin) == ("rebuild_index", 3, "api")
    # o token é de uso único: o mesmo pedido repetido não tem confirmação nova a consumir
    again = post(world, data["token"], data["documents"], data["chunks"])
    assert again.status_code == 202 and again.json()["request_id"] == body["request_id"]  # idempotente (block-009)
    assert len([r for r in world.store._state.index_requests.values() if r.kind == "rebuild"]) == 1


def test_repeating_the_request_while_one_runs_returns_the_existing_one_before_the_guard(world):
    indexed_world(world)
    data = post(world).json()["confirmation"]
    first = post(world, data["token"], data["documents"], data["chunks"]).json()
    tokens_before = dict(world.store._state.removal_confirmations)
    repeated = post(world)  # sem cabeçalho nenhum
    assert repeated.status_code == 202 and repeated.json() == first
    assert world.store._state.removal_confirmations == tokens_before  # não emitiu confirmação nem consumiu token
    events = [e.event_type for e in asyncio.run(world.store.list_events(world.project.id, limit=500))]
    assert events.count("index_removal_refused") == 1  # só a recusa inicial


def test_old_chunks_stay_searchable_and_the_swap_is_atomic_per_document(world):
    docs = indexed_world(world, 2)
    old_runs = {d.id: runs_of(world, d.id)[0] for d in docs}
    old_chunks = scope(world).chunks
    assert old_chunks > 0
    data = post(world).json()["confirmation"]
    request_id = post(world, data["token"], data["documents"], data["chunks"]).json()["request_id"]

    async def visible():
        model = await world.services.get_embedding_model()
        hits = await world.store.search_index_text(world.project.id, "redes", model.id, 50)
        return model, {h.chunk.run_id for h in hits}, {h.chunk.document_id for h in hits}

    # durante a reindexação: runs novas abertas, mas só os trechos das runs ATIVAS (antigas) aparecem na busca
    model, run_ids, document_ids = asyncio.run(visible())
    assert run_ids == {r.id for r in old_runs.values()} and document_ids == {d.id for d in docs}
    assert scope(world).chunks == old_chunks  # nenhum documento com metade dos trechos
    assert set(states(world, world.project.id).values()) == {"in_progress"}
    finish_runs(world, request_id)
    # depois: cada documento aponta para a run nova e os trechos antigos sumiram juntos
    _, run_ids, _ = asyncio.run(visible())
    assert run_ids.isdisjoint({r.id for r in old_runs.values()}) and len(run_ids) == 2
    assert scope(world).chunks == old_chunks
    assert set(states(world, world.project.id).values()) == {"indexed"}


def test_nothing_indexed_is_a_409_invalid_transition_and_consumes_no_token(world):
    add_documents(world, 3)
    reply = post(world)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "invalid_transition"
    assert world.store._state.removal_confirmations == {}


def test_a_token_of_another_operation_does_not_start_the_rebuild(world):
    indexed_world(world)
    with client_for(world) as client:
        refusal = client.delete(f"/v1/projects/{world.project.id}/index").json()["confirmation"]
    reply = post(world, refusal["token"], refusal["documents"], refusal["chunks"])
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "index_removal_confirmation_invalid"
    assert reply.json()["confirmation"]["operation"] == "rebuild_index"
    assert len([r for r in world.store._state.index_requests.values() if r.kind == "rebuild"]) == 0


def test_archived_project_refuses_the_rebuild_with_project_archived(world):
    indexed_world(world)
    asyncio.run(world.store.archive_project(world.project.id))
    reply = post(world)
    assert reply.status_code == 409 and reply.json()["error"]["code"] == "project_archived"
    assert world.store._state.removal_confirmations == {}


def test_without_a_queue_publisher_the_rebuild_is_503_before_any_guard_work(tmp_path):
    instance = World(tmp_path, with_broker=False)
    try:
        add_documents(instance, 2)
        reply = post(instance)
        assert reply.status_code == 503 and reply.json()["error"]["code"] == "index_queue_unavailable"
        assert instance.store._state.removal_confirmations == {}
    finally:
        instance.close()


def test_model_swap_rebuild_never_mixes_vectors_of_two_models(world):
    """Troca do modelo configurado: o documento fica `outdated`, o rebuild passa pela trava e a busca por sentido
    nunca devolve vetores de um modelo na consulta do outro, antes, durante nem depois da troca atômica."""
    from index_support import basis

    from artigo2md.api.app import create_app
    from artigo2md.api.settings import (
        DATA_DIR_HOST_VAR,
        DATA_DIR_MOUNT_VAR,
        EMBEDDING_MODEL_VAR,
        EMBEDDING_REVISION_VAR,
        ApiSettings,
    )
    from fastapi.testclient import TestClient

    indexed_world(world, 2)
    old_model = asyncio.run(world.services.get_embedding_model())
    new_settings = ApiSettings.from_env({
        DATA_DIR_HOST_VAR: "/Users/teste/dados", DATA_DIR_MOUNT_VAR: str(world.mount),
        EMBEDDING_MODEL_VAR: "modelo-novo/de-teste", EMBEDDING_REVISION_VAR: "a" * 40,  # commit de teste (40 hex), não é um modelo real
    }, world.mount)
    app = create_app(new_settings, store=world.store, index_broker=world.publisher)

    async def hits(model_id):
        found = await world.store.search_index_vector(world.project.id, basis(0), model_id, 50)
        return {h.chunk.run_id for h in found}

    with TestClient(app, base_url="http://127.0.0.1") as client:
        status = client.get(f"/v1/projects/{world.project.id}/index").json()
        assert status["counts"]["outdated"] == 2  # modelo diferente do dos trechos ativos
        refusal = client.post(rebuild_path(world))
        assert refusal.status_code == 409 and refusal.json()["confirmation"]["operation"] == "rebuild_index"
        data = refusal.json()["confirmation"]
        reply = client.post(rebuild_path(world), headers={TOKEN: data["token"], DOCS: str(data["documents"]),
                                                            CHUNKS: str(data["chunks"])})
    assert reply.status_code == 202
    new_model = asyncio.run(app.state.services.get_embedding_model())
    assert new_model.id != old_model.id
    old_runs = {r.id for r in world.store._state.index_runs.values() if r.embedding_model_id == old_model.id}
    assert asyncio.run(hits(old_model.id)) <= old_runs and asyncio.run(hits(old_model.id))  # antigos ainda aparecem
    assert asyncio.run(hits(new_model.id)) == set()  # nenhum vetor do modelo novo antes da troca
    finish_runs(world, reply.json()["request_id"])
    new_runs = {r.id for r in world.store._state.index_runs.values() if r.embedding_model_id == new_model.id}
    assert asyncio.run(hits(new_model.id)) and asyncio.run(hits(new_model.id)) <= new_runs
    assert asyncio.run(hits(old_model.id)) == set()  # os trechos do modelo antigo saíram com a troca
    assert set(states_for(world, new_model.id).values()) == {"indexed"}


def states_for(world, model_id):
    async def read():
        return {s.document_id: s.state for s in await world.store.list_index_documents(world.project.id, model_id)}

    return asyncio.run(read())


def test_pages_constant_is_used_so_the_search_word_exists():
    assert "redes" in PAGES[0]
