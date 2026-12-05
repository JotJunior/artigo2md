"""Indexar documento, retry e configurações do índice (document-index, tarefa 8.7; FR-009, FR-010, FR-023, FR-032,
FR-036, SC-009; block-009, block-010). Sem banco, sem rede e sem modelo (harness `World` de test_index_service.py)."""
from __future__ import annotations

import asyncio

import pytest
from test_api_index_sample import PAGES, add_documents, client_for, finish_runs, runs_of, states
from test_index_service import World

from artigo2md.store.models import PageMapRecord


@pytest.fixture
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


def confirm_sample(world: World, client) -> dict:
    sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
    finish_runs(world, sample["request_id"])
    return sample


def full_load(world: World, client, sample: dict) -> dict:
    body = client.post(f"/v1/projects/{world.project.id}/index/full-load",
                       json={"confirm": True, "sample_request_id": sample["request_id"]}).json()
    finish_runs(world, body["request_id"])
    return body


# ── POST /documents/{id}/index ──────────────────────────────────────────────────
def test_document_outside_the_sample_is_refused_before_the_full_load_and_accepted_after(world):
    docs = add_documents(world, 12)
    with client_for(world) as client:
        sample = confirm_sample(world, client)
        in_sample = {r.document_id for r in world.store._state.index_runs.values()}
        outside = next(d for d in docs if d.id not in in_sample)
        refused = client.post(f"/v1/documents/{outside.id}/index")
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "index_full_load_not_confirmed"
        assert not runs_of(world, outside.id)
        full_load(world, client, sample)
        # com a carga completa o documento já foi indexado: idempotente
        again = client.post(f"/v1/documents/{outside.id}/index")
    assert again.status_code == 200 and again.json()["status"] == "succeeded"


def test_document_already_indexed_with_current_result_returns_200_with_the_active_run_and_opens_nothing(world):
    docs = add_documents(world, 3)  # projeto pequeno: a amostra é a carga completa
    with client_for(world) as client:
        confirm_sample(world, client)
        pointer = world.store._state.index_documents[docs[0].id]
        runs_before = len(world.store._state.index_runs)
        requests_before = len(world.store._state.index_requests)
        response = client.post(f"/v1/documents/{docs[0].id}/index")
    assert response.status_code == 200
    assert response.json() == {"run_id": pointer.active_run_id, "status": "succeeded"}
    assert len(world.store._state.index_runs) == runs_before and len(world.store._state.index_requests) == requests_before


def test_new_document_after_the_full_load_opens_a_run_and_a_repeat_returns_the_existing_one(world):
    add_documents(world, 3)
    with client_for(world) as client:
        confirm_sample(world, client)
        (extra,) = add_documents_named(world, ["novo"])
        first = client.post(f"/v1/documents/{extra.id}/index")
        second = client.post(f"/v1/documents/{extra.id}/index")
    assert first.status_code == 202 and first.json()["status"] in ("pending", "running")
    assert set(first.json()) == {"request_id", "run_id", "status"}
    assert second.status_code == 202 and second.json() == first.json()
    assert len(runs_of(world, extra.id)) == 1
    assert world.store._state.index_requests[first.json()["request_id"]].kind == "document"


def add_documents_named(world: World, names: list[str]) -> list:
    async def build():
        return [await world.document(name, PAGES) for name in names]

    return asyncio.run(build())


def test_outdated_document_is_reindexed_and_a_not_eligible_one_is_409_saying_to_reprocess(world):
    docs = add_documents(world, 3)
    with client_for(world) as client:
        confirm_sample(world, client)

        async def new_conversion():
            job = await world.store.create_job(docs[0].id, "auto")
            await world.store.start_job(job.id)
            await world.store.complete_job(job.id, f"/saida/{docs[0].id}.md", "docling",
                                           __import__("index_support").QUALITY, "ok",
                                           page_map=world.store._state.results[min(world.store._state.results)].page_map)

        asyncio.run(new_conversion())
        assert states(world, world.project.id)[docs[0].id] == "outdated"
        reindex = client.post(f"/v1/documents/{docs[0].id}/index")
        broken = add_documents_named(world, ["sem-mapa"])[0]
        asyncio.run(_drop_map(world, broken.id))
        refused = client.post(f"/v1/documents/{broken.id}/index")
    assert reindex.status_code == 202
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "invalid_transition"
    assert "precisa ser reprocessado" in refused.json()["error"]["message"]


async def _drop_map(world: World, document_id: int) -> None:
    from dataclasses import replace

    state = world.store._state
    job_id = max(j.id for j in state.jobs.values() if j.document_id == document_id)
    state.results[job_id] = replace(state.results[job_id], page_map_status=None, page_map=None)


def test_document_index_unknown_archived_and_queue_down(world):
    docs = add_documents(world, 3)
    with client_for(world) as client:
        assert client.post("/v1/documents/99999/index").status_code == 404
        confirm_sample(world, client)
        (extra,) = add_documents_named(world, ["novo"])
        asyncio.run(world.store.archive_project(world.project.id))
        archived = client.post(f"/v1/documents/{extra.id}/index")
        asyncio.run(world.store.unarchive_project(world.project.id))
    assert archived.status_code == 409 and archived.json()["error"]["code"] == "project_archived"
    from fastapi.testclient import TestClient

    from artigo2md.api.app import create_app

    with TestClient(create_app(world.services.settings, store=world.store), base_url="http://127.0.0.1") as client:
        down = client.post(f"/v1/documents/{extra.id}/index")
    assert down.status_code == 503 and down.json()["error"]["code"] == "index_queue_unavailable"
    assert not runs_of(world, extra.id) and docs


# ── POST retry ──────────────────────────────────────────────────────────────────
def fail_sample_documents(world: World, client, count_failed: int) -> tuple[dict, list[int]]:
    sample = client.post(f"/v1/projects/{world.project.id}/index/sample").json()
    sampled = sorted({r.document_id for r in world.store._state.index_runs.values()})
    failing = sampled[:count_failed]
    finish_runs(world, sample["request_id"], fail=set(failing))
    return sample, failing


def test_retry_all_failed_reprocesses_only_those_and_one_failure_does_not_block_the_others(world):
    add_documents(world, 12)
    with client_for(world) as client:
        _, failing = fail_sample_documents(world, client, 2)
        response = client.post(f"/v1/projects/{world.project.id}/index/retry")
        assert response.status_code == 202 and response.json()["document_count"] == 2
        request_id = response.json()["request_id"]
        assert {r.document_id for r in world.store._state.index_runs.values() if r.request_id == request_id} == set(failing)
        finish_runs(world, request_id, fail={failing[0]})  # SC-009: um falho de novo, o outro conclui
        final = states(world, world.project.id)
    assert final[failing[0]] == "failed" and final[failing[1]] == "indexed"
    assert world.store._state.index_requests[request_id].kind == "retry"


def test_retry_with_explicit_documents_rejects_the_ones_that_are_not_failed_and_over_the_cap(world):
    docs = add_documents(world, 12)
    with client_for(world) as client:
        _, failing = fail_sample_documents(world, client, 2)
        base = f"/v1/projects/{world.project.id}/index/retry"
        not_failed = client.post(base, json={"document_ids": [failing[0], docs[-1].id]})
        over = client.post(base, json={"document_ids": list(range(1, 102))})
        exactly = client.post(base, json={"document_ids": [failing[0]]})
        unknown = client.post(base, json={"extra": 1})
    assert not_failed.status_code == 422 and "document_ids" in not_failed.json()["error"]["message"]
    assert over.status_code == 422 and "document_ids" in over.json()["error"]["message"]
    assert exactly.status_code == 202 and exactly.json()["document_count"] == 1
    assert unknown.status_code == 422


def test_retry_with_exactly_100_ids_is_not_refused_for_the_cap(world):
    add_documents(world, 3)
    with client_for(world) as client:
        response = client.post(f"/v1/projects/{world.project.id}/index/retry", json={"document_ids": list(range(1, 101))})
    assert response.status_code == 422 and "aceita no máximo" not in response.json()["error"]["message"]


def test_retry_repeated_while_in_progress_returns_the_same_request_without_new_runs(world):
    add_documents(world, 12)
    with client_for(world) as client:
        _, failing = fail_sample_documents(world, client, 2)
        base = f"/v1/projects/{world.project.id}/index/retry"
        first = client.post(base).json()
        runs_before = len(world.store._state.index_runs)
        again = client.post(base)
        explicit = client.post(base, json={"document_ids": failing})
    assert again.status_code == 202 and again.json() == first
    assert explicit.status_code == 202 and explicit.json() == first
    assert len(world.store._state.index_runs) == runs_before
    assert all(len(runs_of(world, d)) == 2 for d in failing)  # nenhuma tentativa a mais


def test_retry_without_failed_documents_is_409_and_archived_is_409_project_archived(world):
    add_documents(world, 3)
    with client_for(world) as client:
        confirm_sample(world, client)
        none = client.post(f"/v1/projects/{world.project.id}/index/retry")
        asyncio.run(world.store.archive_project(world.project.id))
        archived = client.post(f"/v1/projects/{world.project.id}/index/retry")
        missing = client.post("/v1/projects/9999/index/retry")
    assert none.status_code == 409 and none.json()["error"]["code"] == "invalid_transition"
    assert archived.status_code == 409 and archived.json()["error"]["code"] == "project_archived"
    assert missing.status_code == 404


# ── PATCH settings ──────────────────────────────────────────────────────────────
def test_auto_index_can_be_turned_off_and_on_and_returns_the_status_object(world):
    add_documents(world, 3)
    with client_for(world) as client:
        base = f"/v1/projects/{world.project.id}/index"
        off = client.patch(f"{base}/settings", json={"auto_index": False})
        assert off.status_code == 200 and off.json()["auto_index"] is False
        assert off.json() == client.get(base).json()
        on = client.patch(f"{base}/settings", json={"auto_index": True})
    assert on.status_code == 200 and on.json()["auto_index"] is True
    assert set(on.json()) == {"project_id", "embedding_model", "counts", "searchable_chunks", "auto_index",
                              "full_load_confirmed_at", "current_request"}


@pytest.mark.parametrize("payload", [{}, {"auto_index": "false"}, {"auto_index": 1}, {"auto_index": None},
                                     {"auto_index": True, "extra": 1}])
def test_patch_settings_with_a_wrong_type_or_unknown_field_is_422_citing_the_field(world, payload):
    add_documents(world, 3)
    with client_for(world) as client:
        response = client.patch(f"/v1/projects/{world.project.id}/index/settings", json=payload)
    assert response.status_code == 422 and response.json()["error"]["code"] == "validation_failed"
    assert world.store._state.index_settings.get(world.project.id) is None


def test_patch_settings_on_archived_project_is_409_and_unknown_is_404(world):
    with client_for(world) as client:
        assert client.patch("/v1/projects/9999/index/settings", json={"auto_index": True}).status_code == 404
        asyncio.run(world.store.archive_project(world.project.id))
        archived = client.patch(f"/v1/projects/{world.project.id}/index/settings", json={"auto_index": True})
    assert archived.status_code == 409 and archived.json()["error"]["code"] == "project_archived"
