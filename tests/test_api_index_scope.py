"""A API recusa servir um banco marcado como índice de teste (feature document-index, tarefa 7.2.3; FR-033).

As rotas do índice e da busca nascem nas fases 8–10; aqui a guarda é provada pelo contrato que todas elas seguem:
`index_router()` (depende de `require_real_index`) e a recusa de montar a API se uma rota `index`/`search` ficar sem
ela. Cada rota REGISTRADA com a guarda (hoje, as rotas de sonda do teste; amanhã, as reais, descobertas pelo
roteador `/v1`) responde 503 `index_test_scope` com marca `test`, funciona com marca `real` e falha fechada com
marca ausente. Sem banco: o `FakeStore` reproduz a marca.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi import APIRouter
from fastapi.testclient import TestClient

from artigo2md.api.app import create_app
from artigo2md.api.deps import index_router
from artigo2md.api.errors import ERRORS
from artigo2md.api.routes import assert_index_routes_guarded, build_v1_router, iter_api_routes
from artigo2md.api.settings import ApiSettings
from artigo2md.store import errors as store_errors

# Mensagem do contrato (http-index.md §Erros novos).
TEST_SCOPE_MESSAGE = "Este banco está marcado como índice de teste e não pode ser usado pelo app."
# Prefixo `/probe`: as rotas reais do índice (fases 8 a 10) ocupam `/v1/projects/{id}/index...`; a sonda não colide.
PROBE_ROUTES = (
    ("GET", "/v1/probe/projects/1/index"),
    ("GET", "/v1/probe/projects/1/index/documents"),
    ("POST", "/v1/probe/documents/1/index"),
    ("PATCH", "/v1/probe/projects/1/index/settings"),
    ("GET", "/v1/probe/projects/1/search"),
)


def _settings():
    return ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))


def _app(store: FakeStore):
    """App com o roteador `/v1` real e rotas de sonda criadas pelo mesmo `index_router()` das rotas do índice."""
    application = create_app(_settings(), store=store)
    probe = index_router()
    for method, path in PROBE_ROUTES:
        async def handler() -> dict[str, bool]:
            return {"served": True}

        probe.add_api_route(path, handler, methods=[method])
    application.include_router(probe)
    return application


def _call(client: TestClient, method: str, path: str):
    return client.request(method, path, json={} if method in ("POST", "PATCH") else None)


@pytest.mark.parametrize(("method", "path"), PROBE_ROUTES)
def test_each_index_route_answers_503_index_test_scope_when_the_database_is_marked_as_test(method, path):
    with TestClient(_app(FakeStore(index_scope="test")), base_url="http://127.0.0.1") as client:
        response = _call(client, method, path)
    assert response.status_code == 503
    assert response.json() == {"error": {"code": "index_test_scope", "message": TEST_SCOPE_MESSAGE}}
    assert ERRORS["index_test_scope"].message == TEST_SCOPE_MESSAGE


@pytest.mark.parametrize(("method", "path"), PROBE_ROUTES)
def test_each_index_route_is_served_when_the_database_is_real(method, path):
    with TestClient(_app(FakeStore(index_scope="real")), base_url="http://127.0.0.1") as client:
        response = _call(client, method, path)
    assert response.status_code == 200 and response.json() == {"served": True}


@pytest.mark.parametrize("scope", [None, "talvez"])
@pytest.mark.parametrize(("method", "path"), PROBE_ROUTES[:2])
def test_missing_or_unreadable_mark_fails_closed_without_store_text(scope, method, path):
    with TestClient(_app(FakeStore(index_scope=scope)), base_url="http://127.0.0.1") as client:
        response = _call(client, method, path)
    body = response.json()
    assert response.status_code == 503 and body["error"]["code"] == "database_unavailable"
    assert "marca" not in body["error"]["message"]


def test_the_mark_is_read_on_every_request_so_a_database_prepared_as_test_stops_being_served():
    store = FakeStore(index_scope="real")
    with TestClient(_app(store), base_url="http://127.0.0.1") as client:
        assert _call(client, "GET", "/v1/probe/projects/1/index").status_code == 200
        store._state.index_scope = "test"  # o preparo do banco de teste troca a marca com a API no ar
        assert _call(client, "GET", "/v1/probe/projects/1/index").status_code == 503
        store._state.index_scope = "real"
        assert _call(client, "GET", "/v1/probe/projects/1/index").status_code == 200


def test_routes_that_do_not_touch_the_index_are_not_blocked_by_a_test_mark():
    with TestClient(_app(FakeStore(index_scope="test")), base_url="http://127.0.0.1") as client:
        assert client.get("/health").status_code == 200
        assert client.get("/v1/status").status_code == 200


def test_the_v1_router_has_no_unguarded_index_or_search_route_today():
    """Rotas reais do índice (fases 8–10) entram pelo mesmo roteador: sem a guarda a montagem da API falha."""
    router = build_v1_router()
    paths = {route.path for route in iter_api_routes(router)}
    assert "/status" in paths or "/v1/status" in paths  # a varredura enxerga as rotas incluídas (não é vácua)
    assert len(paths) > 20
    assert_index_routes_guarded(router)

    inner = APIRouter()
    inner.add_api_route("/projects/{project_id}/index", lambda: None, methods=["GET"])
    outer = APIRouter(prefix="/v1")
    outer.include_router(inner)
    with pytest.raises(RuntimeError, match="require_real_index"):
        assert_index_routes_guarded(outer)


def test_an_index_or_search_route_without_the_guard_is_refused_at_assembly():
    for path in ("/projects/{project_id}/index", "/projects/{project_id}/search", "/index"):
        unguarded = APIRouter(prefix="/v1")
        unguarded.add_api_route(path, lambda: None, methods=["GET"])
        with pytest.raises(RuntimeError, match="require_real_index"):
            assert_index_routes_guarded(unguarded)
    guarded = index_router(prefix="/v1")
    guarded.add_api_route("/projects/{project_id}/index", lambda: None, methods=["GET"])
    assert_index_routes_guarded(guarded)
    other = APIRouter(prefix="/v1")
    other.add_api_route("/projects/{project_id}/reindexed", lambda: None, methods=["GET"])  # segmento diferente
    assert_index_routes_guarded(other)


def test_index_scope_errors_from_the_store_never_reach_the_client_as_text():
    class Exploding(FakeStore):
        async def get_index_scope(self):
            raise store_errors.IndexScopeError("texto interno com dados do banco")

    with TestClient(_app(Exploding()), base_url="http://127.0.0.1") as client:
        response = _call(client, "GET", "/v1/probe/projects/1/index")
    assert response.status_code == 503 and "texto interno" not in response.text
