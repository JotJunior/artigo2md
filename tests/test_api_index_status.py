"""Status e listagem do índice (document-index, tarefa 8.5; US3 cenários 1 a 3 e 5; FR-016, FR-020 a FR-022).

Sem banco: o `FakeStore` reproduz o repositório (paridade em tests/test_fake_store_parity.py).
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi.testclient import TestClient
from index_support import eligible_document, index_document, make_chunks, project_with_source

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings

PROJECT_COUNT_KEYS = {"total", "eligible", "indexed", "failed", "pending", "in_progress", "outdated",
                      "not_eligible", "absent"}


def _settings() -> ApiSettings:
    return ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))


def _client(store: FakeStore) -> TestClient:
    return TestClient(create_app(_settings(), store=store), base_url="http://127.0.0.1")


async def _model(store: FakeStore):
    config = _settings().index
    return await store.register_embedding_model(config.embedding_model, config.embedding_revision)


async def _six_documents(store: FakeStore):
    """3 indexados, 1 falho, 1 em andamento (interrompido), 1 sem mapa — US3 cenário 1."""
    project, source = await project_with_source(store, "Acervo")
    model = await _model(store)
    request = await store.create_index_request(project.id, "full_load", 5)
    docs = {}
    for name in ("a", "b", "c"):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/{name}.pdf")
        await index_document(store, request.id, document.id, job.id, model.id, 2)
        docs[name] = document
    failed, failed_job = await eligible_document(store, project.id, source.id, "/pdfs/falho.pdf")
    run = await store.open_index_run(request.id, failed.id, failed_job.id, model.id, "nonce-falho-0001",
                                     chunk_count=1, batch_count=1)
    await store.add_index_chunks(run.id, make_chunks(1))
    await store.fail_index_run(run.id, "batch_timeout", "A indexação demorou demais e foi interrompida.")
    docs["falho"] = failed
    running, running_job = await eligible_document(store, project.id, source.id, "/pdfs/andamento.pdf")
    open_run = await store.open_index_run(request.id, running.id, running_job.id, model.id, "nonce-curso-0001",
                                          chunk_count=3, batch_count=1)
    await store.add_index_chunks(open_run.id, make_chunks(2))  # processo morto depois de gravar parte dos trechos
    await store.start_index_run(open_run.id)
    docs["andamento"] = running
    docs["sem_mapa"], _ = await eligible_document(store, project.id, source.id, "/pdfs/sem-mapa.pdf",
                                                  page_map="none")
    return project, docs


def _make() -> tuple[FakeStore, object, dict]:
    store = FakeStore(index_scope="real")
    project, docs = asyncio.run(_six_documents(store))
    return store, project, docs


def test_six_documents_in_five_categories_each_in_exactly_one():
    store, project, _ = _make()
    with _client(store) as client:
        body = client.get(f"/v1/projects/{project.id}/index").json()
    assert body["project_id"] == project.id
    assert body["counts"] == {"total": 6, "eligible": 5, "indexed": 3, "failed": 1, "pending": 0,
                              "in_progress": 1, "outdated": 0, "not_eligible": 1, "absent": 0}
    counts = body["counts"]
    assert set(counts) == PROJECT_COUNT_KEYS
    assert counts["eligible"] == sum(counts[k] for k in ("indexed", "failed", "pending", "in_progress", "outdated"))
    assert counts["total"] == counts["eligible"] + counts["not_eligible"] + counts["absent"]
    assert body["searchable_chunks"] == 6  # só as três runs concluídas (2 trechos cada)
    assert body["auto_index"] is True and body["full_load_confirmed_at"] is None
    assert body["embedding_model"]["dimension"] == 768
    assert set(body["embedding_model"]) == {"name", "revision", "dimension"}
    assert set(body) == {"project_id", "embedding_model", "counts", "searchable_chunks", "auto_index",
                         "full_load_confirmed_at", "current_request"}


def test_interrupted_document_is_in_progress_not_indexed_and_counts_come_from_stored_state():
    store, project, docs = _make()
    with _client(store) as client:
        listing = client.get(f"/v1/projects/{project.id}/index/documents", params={"state": "in_progress"}).json()
    assert [d["document_id"] for d in listing["documents"]] == [docs["andamento"].id]
    item = listing["documents"][0]
    assert item["state"] == "in_progress" and item["chunk_count"] == 0 and item["indexed_job_id"] is None
    assert listing["total"] == 1


def test_failed_document_carries_portuguese_reason_instant_and_attempts_without_raw_error():
    store, project, docs = _make()
    with _client(store) as client:
        body = client.get(f"/v1/projects/{project.id}/index/documents", params={"state": "failed"}).json()
    [item] = body["documents"]
    assert item["document_id"] == docs["falho"].id and item["state"] == "failed"
    assert item["message"] == "A indexação demorou demais e foi interrompida."
    assert item["failed_at"] is not None and item["attempts"] == 0
    assert item["path"] == "/pdfs/falho.pdf"
    assert set(item) == {"document_id", "path", "state", "reason", "message", "attempts", "failed_at",
                         "indexed_job_id", "chunk_count"}


def test_not_eligible_document_has_the_reason_and_says_it_needs_reprocessing():
    store, project, docs = _make()
    with _client(store) as client:
        [item] = client.get(f"/v1/projects/{project.id}/index/documents", params={"state": "not_eligible"}
                            ).json()["documents"]
    assert item["document_id"] == docs["sem_mapa"].id
    assert item["reason"] == "no_page_map" and "precisa ser reprocessado" in item["message"]
    assert item["failed_at"] is None


def test_indexed_document_shows_job_and_chunk_count_and_empty_document_is_indexed_with_zero_chunks():
    store, project, docs = _make()

    async def add_empty():
        model = await _model(store)
        source = (await store.list_sources(project.id))[0]
        request = await store.create_index_request(project.id, "document", 1)
        document, job = await eligible_document(store, project.id, source.id, "/pdfs/vazio.pdf")
        await index_document(store, request.id, document.id, job.id, model.id, 0)
        return document, job

    empty, empty_job = asyncio.run(add_empty())
    with _client(store) as client:
        items = {d["document_id"]: d
                 for d in client.get(f"/v1/projects/{project.id}/index/documents").json()["documents"]}
    assert items[empty.id]["state"] == "indexed" and items[empty.id]["chunk_count"] == 0
    assert items[empty.id]["indexed_job_id"] == empty_job.id
    assert items[docs["a"].id]["chunk_count"] == 2


def test_absent_document_is_listed_with_the_indicator_and_not_filtered():
    store, project, docs = _make()
    asyncio.run(store.set_index_document_absent(docs["a"].id, True))
    with _client(store) as client:
        status = client.get(f"/v1/projects/{project.id}/index").json()
        listing = client.get(f"/v1/projects/{project.id}/index/documents").json()
    assert status["counts"]["absent"] == 1 and status["counts"]["indexed"] == 2 and status["counts"]["total"] == 6
    states = {d["document_id"]: d["state"] for d in listing["documents"]}
    assert states[docs["a"].id] == "absent" and len(states) == 6


def test_current_request_shows_done_over_total_and_is_null_without_a_request_in_progress():
    store = FakeStore(index_scope="real")
    project, source = asyncio.run(project_with_source(store, "Acervo"))
    with _client(store) as client:
        assert client.get(f"/v1/projects/{project.id}/index").json()["current_request"] is None

        async def open_request():
            model = await _model(store)
            request = await store.create_index_request(project.id, "sample", 2)
            first, job = await eligible_document(store, project.id, source.id, "/pdfs/1.pdf")
            second, _ = await eligible_document(store, project.id, source.id, "/pdfs/2.pdf")
            await index_document(store, request.id, first.id, job.id, model.id, 1)
            return request

        request = asyncio.run(open_request())
        body = client.get(f"/v1/projects/{project.id}/index").json()
        assert body["current_request"] == {"id": request.id, "kind": "sample", "done": 1, "total": 2}


def test_request_closes_when_every_run_is_final_and_current_request_goes_back_to_null():
    store = FakeStore(index_scope="real")
    project, source = asyncio.run(project_with_source(store, "Acervo"))

    async def run_all():
        model = await _model(store)
        request = await store.create_index_request(project.id, "sample", 1)
        document, job = await eligible_document(store, project.id, source.id, "/pdfs/1.pdf")
        await index_document(store, request.id, document.id, job.id, model.id, 1)

    asyncio.run(run_all())
    with _client(store) as client:
        assert client.get(f"/v1/projects/{project.id}/index").json()["current_request"] is None


def test_auto_index_and_full_load_confirmation_are_read_from_the_settings():
    store = FakeStore(index_scope="real")
    project, _ = asyncio.run(project_with_source(store, "Acervo"))
    asyncio.run(store.update_index_settings(project.id, auto_index=False, confirm_full_load=True))
    with _client(store) as client:
        body = client.get(f"/v1/projects/{project.id}/index").json()
    assert body["auto_index"] is False and body["full_load_confirmed_at"] is not None


# ── paginação ───────────────────────────────────────────────────────────────────
def _many(count: int):
    store = FakeStore(index_scope="real")

    async def build():
        project, source = await project_with_source(store, "Grande")
        for number in range(count):
            await eligible_document(store, project.id, source.id, f"/pdfs/{number:03d}.pdf")
        return project

    return store, asyncio.run(build())


def test_pagination_defaults_orders_by_document_id_and_walks_without_repeating_or_skipping():
    store, project = _many(7)
    with _client(store) as client:
        base = f"/v1/projects/{project.id}/index/documents"
        first = client.get(base).json()
        assert (first["limit"], first["offset"], first["total"]) == (100, 0, 7)
        ids = [d["document_id"] for d in first["documents"]]
        assert ids == sorted(ids) and len(ids) == 7
        walked: list[int] = []
        for offset in (0, 3, 6):
            page = client.get(base, params={"limit": 3, "offset": offset}).json()
            assert page["total"] == 7 and page["offset"] == offset
            walked += [d["document_id"] for d in page["documents"]]
        assert walked == ids
        assert client.get(base, params={"offset": 50}).json()["documents"] == []
        assert client.get(base, params={"limit": 500}).status_code == 200


def test_total_counts_after_the_state_filter():
    store, project, _ = _make()
    with _client(store) as client:
        body = client.get(f"/v1/projects/{project.id}/index/documents",
                          params={"state": "indexed", "limit": 2}).json()
    assert body["total"] == 3 and len(body["documents"]) == 2


@pytest.mark.parametrize(("params", "field"), [
    ({"limit": "0"}, "limit"), ({"limit": "501"}, "limit"), ({"limit": "abc"}, "limit"), ({"limit": "-1"}, "limit"),
    ({"offset": "-1"}, "offset"), ({"offset": "x"}, "offset"), ({"state": "inventado"}, "state"),
])
def test_invalid_parameters_are_422_citing_the_field_and_never_the_value(params, field):
    store, project, _ = _make()
    with _client(store) as client:
        response = client.get(f"/v1/projects/{project.id}/index/documents", params=params)
    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "validation_failed" and field in error["message"]
    value = list(params.values())[0]
    if not value.lstrip("-").isdigit():  # números pequenos aparecem nos limites citados; texto enviado nunca
        assert value not in error["message"].replace(field, "")


# ── erros e guarda ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("suffix", ["/index", "/index/documents"])
def test_unknown_project_is_404_and_test_scope_is_503(suffix):
    store = FakeStore(index_scope="real")
    with _client(store) as client:
        response = client.get(f"/v1/projects/999{suffix}")
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found"
    project = asyncio.run(store.create_project("Acervo"))
    marked = FakeStore(index_scope="test")
    project_test = asyncio.run(marked.create_project("Acervo"))
    with _client(marked) as client:
        response = client.get(f"/v1/projects/{project_test.id}{suffix}")
        assert response.status_code == 503 and response.json()["error"]["code"] == "index_test_scope"
    assert project.id == project_test.id


@pytest.mark.parametrize("suffix", ["/index", "/index/documents"])
def test_database_down_is_503_database_unavailable(suffix):
    from artigo2md.store.errors import DatabaseUnavailableError

    store = FakeStore(index_scope="real")
    project = asyncio.run(store.create_project("Acervo"))
    store.inject_failure("get_index_scope", DatabaseUnavailableError("fora"), times=1)
    with _client(store) as client:
        response = client.get(f"/v1/projects/{project.id}{suffix}")
    assert response.status_code == 503 and response.json()["error"]["code"] == "database_unavailable"


def test_archived_project_still_serves_status_and_listing_reads():
    store, project, _ = _make()
    asyncio.run(store.archive_project(project.id))
    with _client(store) as client:
        assert client.get(f"/v1/projects/{project.id}/index").status_code == 200
        assert client.get(f"/v1/projects/{project.id}/index/documents").status_code == 200


def test_project_without_documents_has_zero_counts_and_empty_listing():
    store = FakeStore(index_scope="real")
    project = asyncio.run(store.create_project("Vazio"))
    with _client(store) as client:
        body = client.get(f"/v1/projects/{project.id}/index").json()
        listing = client.get(f"/v1/projects/{project.id}/index/documents").json()
    assert body["counts"] == dict.fromkeys(PROJECT_COUNT_KEYS, 0)
    assert listing == {"documents": [], "total": 0, "limit": 100, "offset": 0}
