"""Erros novos do índice, projeto arquivado e registro do modelo vigente (document-index, tarefa 8.1).

Sem banco: o `FakeStore` reproduz o repositório (a paridade é conferida em tests/test_fake_store_parity.py).
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi.testclient import TestClient

from artigo2md.api import errors
from artigo2md.api.app import create_app
from artigo2md.api.deps import Services, index_router
from artigo2md.api.errors import ERRORS, INDEX_REMOVAL_REQUIRED_TEMPLATE, ApiError, error_body
from artigo2md.api.index_support import ensure_project_writable
from artigo2md.api.settings import ApiSettings

CONTRACT = Path(__file__).resolve().parent.parent / "docs" / "specs" / "document-index" / "contracts" / "http-index.md"
NEW_CODES = {
    "index_removal_confirmation_required": 409,
    "index_removal_confirmation_invalid": 409,
    "index_sample_required": 409,
    "index_full_load_not_confirmed": 409,
    "project_archived": 409,
    "index_test_scope": 503,
    "search_unavailable": 503,
    "index_queue_unavailable": 503,
    "search_busy": 503,
}


def _settings(env: dict[str, str] | None = None) -> ApiSettings:
    return ApiSettings.from_env(env or {}, Path("/nonexistent-cwd-for-tests"))


def _contract_rows() -> dict[str, tuple[int, str]]:
    text = CONTRACT.read_text(encoding="utf-8")
    return {code: (int(status), message)
            for code, status, message in re.findall(r"^\| `([a-z_]+)` \| (\d{3}) \| \"(.+?)\"", text, re.M)}


def test_index_error_codes_are_exactly_the_contract_codes():
    assert errors.INDEX_ERROR_CODES == frozenset(NEW_CODES)
    assert set(NEW_CODES) <= set(_contract_rows())


@pytest.mark.parametrize(("code", "status"), sorted(NEW_CODES.items()))
def test_each_new_code_has_the_contract_status_and_a_portuguese_message_without_content(code, status):
    spec = ERRORS[code]
    assert spec.status == status
    documented_status, documented_message = _contract_rows()[code]
    assert documented_status == status
    if code == "index_removal_confirmation_required":
        # A tabela traz o modelo com as contagens; o padrão do `ERRORS` não pode sair com chaves soltas.
        assert documented_message == INDEX_REMOVAL_REQUIRED_TEMPLATE
        assert "{" not in spec.message
        assert INDEX_REMOVAL_REQUIRED_TEMPLATE.format(documents=3, chunks=40).startswith("A operação removeria 3 ")
    else:
        assert spec.message == documented_message
    assert "{" not in spec.message and "}" not in spec.message
    for forbidden in ("Traceback", "asyncpg", "/Users", "token"):
        assert forbidden not in spec.message


def test_new_codes_produce_the_single_error_body_shape():
    body = error_body("project_archived")
    assert body == {"error": {"code": "project_archived", "message": ERRORS["project_archived"].message}}
    assert ApiError("index_queue_unavailable").status == 503


def test_index_queue_unavailable_does_not_reuse_the_conversion_queue_message():
    assert "conversão" not in ERRORS["index_queue_unavailable"].message
    assert "indexação" in ERRORS["index_queue_unavailable"].message
    assert ERRORS["index_queue_unavailable"].message != ERRORS["broker_unavailable"].message


# ── projeto arquivado ───────────────────────────────────────────────────────────
def _app_with_write_and_read_routes(store: FakeStore):
    application = create_app(_settings(), store=store)
    router = index_router()

    @router.get("/v1/projects/{project_id}/index/probe")
    async def read_status(project_id: int) -> dict[str, str]:
        project = await store.get_project(project_id)  # leitura de status: não chama a verificação de arquivado
        return {"status": project.status}

    @router.post("/v1/projects/{project_id}/index/probe")
    async def write(project_id: int) -> dict[str, bool]:
        await ensure_project_writable(store, project_id)
        return {"written": True}

    @router.delete("/v1/projects/{project_id}/index/probe")
    async def clear(project_id: int) -> dict[str, bool]:
        await ensure_project_writable(store, project_id, allow_archived=True)  # block-010: saída permitida
        return {"cleared": True}

    application.include_router(router)
    return application


def test_archived_project_refuses_index_writes_but_allows_status_and_the_two_exits():
    store = FakeStore(index_scope="real")
    project = asyncio.run(store.create_project("Acervo"))
    asyncio.run(store.archive_project(project.id))
    with TestClient(_app_with_write_and_read_routes(store), base_url="http://127.0.0.1") as client:
        path = f"/v1/projects/{project.id}/index/probe"
        refused = client.post(path, json={})
        assert refused.status_code == 409
        assert refused.json() == error_body("project_archived")
        assert client.get(path).json() == {"status": "archived"}
        assert client.request("DELETE", path).json() == {"cleared": True}


def test_active_project_accepts_index_writes_and_unarchive_restores_them():
    store = FakeStore(index_scope="real")
    project = asyncio.run(store.create_project("Acervo"))
    asyncio.run(store.archive_project(project.id))
    asyncio.run(store.unarchive_project(project.id))
    with TestClient(_app_with_write_and_read_routes(store), base_url="http://127.0.0.1") as client:
        assert client.post(f"/v1/projects/{project.id}/index/probe", json={}).json() == {"written": True}


def test_missing_project_is_404_not_archived():
    store = FakeStore(index_scope="real")
    with TestClient(_app_with_write_and_read_routes(store), base_url="http://127.0.0.1") as client:
        response = client.post("/v1/projects/999/index/probe", json={})
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "not_found"


# ── modelo vigente em embedding_models ──────────────────────────────────────────
def test_current_model_is_registered_once_and_reused():
    store = FakeStore(index_scope="real")
    services = Services(_settings(), store=store)
    first = asyncio.run(services.get_embedding_model())
    second = asyncio.run(services.get_embedding_model())
    assert second is first
    config = services.settings.index
    assert (first.name, first.revision, first.dimension) == (config.embedding_model, config.embedding_revision, 768)
    assert len(store._state.embedding_models) == 1


def test_a_second_api_instance_reuses_the_row_already_registered():
    store = FakeStore(index_scope="real")
    first = asyncio.run(Services(_settings(), store=store).get_embedding_model())
    again = asyncio.run(Services(_settings(), store=store).get_embedding_model())
    assert again.id == first.id and len(store._state.embedding_models) == 1


def test_a_failure_to_register_is_not_cached_and_the_next_call_retries():
    class Flaky(FakeStore):
        calls = 0

        async def register_embedding_model(self, name, revision, dimension=768):
            Flaky.calls += 1
            if Flaky.calls == 1:
                from artigo2md.store.errors import DatabaseUnavailableError
                raise DatabaseUnavailableError("fora")
            return await super().register_embedding_model(name, revision, dimension)

    services = Services(_settings(), store=Flaky(index_scope="real"))
    with pytest.raises(Exception):
        asyncio.run(services.get_embedding_model())
    assert asyncio.run(services.get_embedding_model()).name == services.settings.index.embedding_model


def test_changed_model_variables_register_a_different_row():
    store = FakeStore(index_scope="real")
    base = asyncio.run(Services(_settings(), store=store).get_embedding_model())
    env = {"ARTIGO2MD_EMBEDDING_MODEL": "dono/outro-modelo", "ARTIGO2MD_EMBEDDING_REVISION": "a" * 40}
    other = asyncio.run(Services(_settings(env), store=store).get_embedding_model())
    assert other.id != base.id and other.name == "dono/outro-modelo"
