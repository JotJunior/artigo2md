"""Rotas externas do gateway (chat-gateway, tarefas 6.7.1 a 6.7.5; contrato `gateway-external-http.md`; US1, SC-001, FR-004).

A API é um servidor falso (`httpx.MockTransport`): o que se confere é o que o cliente externo RECEBE e o que o gateway ENVIA à API.
"""
from __future__ import annotations

import json
import logging

import httpx
import pytest
from starlette.testclient import TestClient

from artigo2md import __version__
from artigo2md.api.live import format_event
from artigo2md.gateway.app import create_app
from artigo2md.gateway.config import EdgeConfig

KEY = "chave-interna-0123456789-ABCDEF"
TOKEN = "a2m_gw_" + "A" * 43
UNKNOWN = "a2m_gw_" + "Z" * 43
APP_TOKEN_SHAPE = "x" * 43  # o token do app não tem o prefixo `a2m_gw_`: nunca vale aqui
SECRET = "marcador-unico-pergunta-XYZ"
CONFIG = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
AUTH = {"Authorization": f"Bearer {TOKEN}"}
JSON_AUTH = {**AUTH, "Content-Type": "application/json"}


def conversation(**override) -> dict:
    base = {
        "id": 1, "project_id": 3, "project_name": "Acervo", "title": "Prazo", "mode": "full", "created_at": "2026-12-08T10:00:00+00:00",
        "updated_at": "2026-12-08T10:00:00+00:00", "generating": False, "cost": {"status": "computed"}, "gateway_token_id": 5,
        "provider": "anthropic",
    }
    return {**base, **override}


def passage() -> dict:
    return {
        "ref": 1, "project_id": 3, "project_name": "Acervo", "document_id": 77, "document_name": "contrato.pdf", "page_kind": "page",
        "page_start": 4, "page_end": 4, "text": "O prazo é de 12 meses.", "outdated": False, "document_absent": False,
        "document_state": "current", "file_path": "/data/contrato.pdf", "markdown": "# tudo",
    }


def message(**override) -> dict:
    base = {
        "id": 10, "conversation_id": 1, "role": "assistant", "content": "O prazo é de 12 meses [1].", "status": "completed",
        "status_reason": None, "error": None, "provider": "anthropic", "model": "haiku", "usage": {"in": 1}, "cost": {"status": "computed"},
        "annotations": {
            "citations": [{"ref": 1, "start": 22, "end": 25, "status": "verified", "passage": passage()}], "numbers": [],
            "rejected_citations": 0, "unverified_numbers": 0},
        "notices": [], "proposals": [{"id": 1}], "created_at": "2026-12-08T10:00:00+00:00", "finished_at": "2026-12-08T10:00:03+00:00",
    }
    return {**base, **override}


def sse_flow() -> bytes:
    events = [
        format_event("message_started", {"conversation_id": 1, "user_message_id": 9, "message_id": 10, "model": "haiku"}),
        format_event("tool_round", {"message_id": 10, "round": 1, "calls": [{"name": "search_passages"}]}),
        format_event("text_delta", {"message_id": 10, "text": "O prazo "}),
        format_event("proposal_created", {"proposal": {"id": 1, "kind": "convert"}}),
        format_event("message_final", {"message": message()}),
    ]
    return "".join(events).encode()


class FakeApi:
    """API falsa. `routes` mapeia (método, caminho) para uma função `request -> Response`; o resto é 404 interno."""

    def __init__(self) -> None:
        self.requests: list[httpx.Request] = []
        self.routes: dict[tuple[str, str], object] = {
            ("POST", "/v1/gateway-engine/conversations"): lambda r: httpx.Response(201, json=conversation()),
            ("GET", "/v1/gateway-engine/conversations/1"): lambda r: httpx.Response(200, json=conversation()),
            ("GET", "/v1/gateway-engine/conversations/1/messages"): lambda r: httpx.Response(200, json={"messages": [message()]}),
            ("POST", "/v1/gateway-engine/conversations/1/messages"): lambda r: httpx.Response(
                200, headers={"content-type": "text/event-stream"}, content=sse_flow()),
            ("POST", "/v1/gateway-engine/access-records"): lambda r: httpx.Response(204),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        route = self.routes.get((request.method, request.url.path))
        if route is None:
            return httpx.Response(404, json={"error": {"code": "not_found", "message": "x"}})
        return route(request)  # type: ignore[operator]

    def on(self, method: str, path: str, response) -> None:
        self.routes[(method, path)] = response if callable(response) else (lambda r, _r=response: _r)

    def calls(self, path_prefix: str = "/v1/gateway-engine/conversations") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.path.startswith(path_prefix)]


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(api: FakeApi | None = None, clock: Clock | None = None, **kwargs):
    api = api or FakeApi()
    app = create_app(CONFIG, transport=httpx.MockTransport(api), clock=clock or Clock(), **kwargs)
    return TestClient(app, raise_server_exceptions=False), api, app


def error(response) -> tuple[int, str]:
    body = response.json()
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}
    return response.status_code, body["error"]["code"]


def frames(response) -> list[tuple[str, dict]]:
    out = []
    for block in response.text.split("\n\n"):
        if block.startswith("event: "):
            head, data = block.split("\n", 1)
            out.append((head[7:], json.loads(data[6:])))
    return out


# ── 6.7.1 GET /health ───────────────────────────────────────────────────────────
def test_health_needs_no_credential_touches_no_api_and_is_never_limited_or_reported():
    client, api, app = make()
    for _ in range(40):
        response = client.get("/health")
        assert response.status_code == 200
    assert response.json() == {"status": "ok", "service": "artigo2md-gateway", "version": __version__}
    assert api.requests == [] and app.state.reporter.pending() == 0
    for _ in range(30):  # a origem esgota o limite de credenciais inválidas...
        client.get("/v1/conversations/1", headers={"Authorization": "Bearer lixo"})
    assert client.get("/health").status_code == 200  # ... e /health segue de fora do limite


def test_health_with_a_foreign_origin_is_still_403_and_other_methods_are_404_unreported():
    client, _, app = make()
    assert error(client.get("/health", headers={"Origin": "https://evil.test"})) == (403, "origin_not_allowed")
    assert error(client.post("/health")) == (404, "not_found")
    assert app.state.reporter.pending() == 1  # só o POST em /health (rota inexistente); `GET /health` nunca é relatado, nem recusado por `Origin`


# ── 6.7.2 / 6.7.5 conversa completa (US1) ───────────────────────────────────────
def test_a_complete_conversation_create_get_list_and_ask_with_citations():
    client, api, _ = make()
    created = client.post("/v1/conversations", json={"project_id": 3, "title": "Prazo"}, headers=AUTH)
    assert created.status_code == 201
    body = created.json()
    assert body == {
        "id": 1, "project_id": 3, "project_name": "Acervo", "title": "Prazo", "mode": "read_only",
        "created_at": "2026-12-08T10:00:00+00:00", "updated_at": "2026-12-08T10:00:00+00:00", "generating": False}
    assert client.get("/v1/conversations/1", headers=AUTH).json() == body

    listed = client.get("/v1/conversations/1/messages?limit=20&offset=2", headers=AUTH)
    assert listed.status_code == 200
    item = listed.json()["messages"][0]
    assert not ({"provider", "model", "usage", "cost", "proposals"} & set(item))
    passage_out = item["annotations"]["citations"][0]["passage"]
    assert passage_out["document_name"] == "contrato.pdf" and passage_out["page_start"] == 4 and passage_out["text"] == "O prazo é de 12 meses."
    assert not ({"project_id", "document_id", "file_path", "markdown"} & set(passage_out))
    upstream = api.calls()[-1]
    assert dict(upstream.url.params) == {"limit": "20", "offset": "2"}

    asked = client.post("/v1/conversations/1/messages", json={"content": "Qual o prazo?"}, headers=AUTH)
    assert asked.status_code == 200 and asked.headers["content-type"].startswith("text/event-stream")
    assert asked.headers["cache-control"] == "no-cache" and asked.headers["x-accel-buffering"] == "no"
    events = frames(asked)
    assert [name for name, _ in events] == ["message_started", "tool_round", "text_delta", "message_final"]
    assert events[0][1] == {"conversation_id": 1, "user_message_id": 9, "message_id": 10}
    assert events[-1][1]["message"]["annotations"]["citations"][0]["passage"]["document_name"] == "contrato.pdf"
    assert "proposal" not in asked.text and "search_passages" not in asked.text and "haiku" not in asked.text
    assert json.loads(api.calls()[-1].content) == {"content": "Qual o prazo?"}


def test_the_gateway_builds_the_upstream_headers_from_scratch_and_never_copies_the_clients():
    client, api, _ = make()
    client.get("/v1/conversations/1", headers={
        **AUTH, "X-Gateway-Origin": "6.6.6.6", "X-Gateway-Token": "forjado", "X-Forwarded-For": "7.7.7.7", "Cookie": "a=b",
        "CF-Connecting-IP": "203.0.113.9", "X-Evil": SECRET, "Host": "interno.evil"})
    sent = api.calls()[-1]
    assert sent.headers["authorization"] == f"Bearer {KEY}" and sent.headers["x-gateway-token"] == TOKEN
    assert sent.headers["x-gateway-origin"] == "203.0.113.9" and sent.headers["host"] == "127.0.0.1"
    assert "cookie" not in sent.headers and "x-evil" not in sent.headers and "x-forwarded-for" not in sent.headers
    assert str(sent.url) == "http://api:8000/v1/gateway-engine/conversations/1"  # nenhum campo do pedido muda o destino


def test_mode_and_any_unknown_field_are_refused_and_the_api_is_not_called():
    client, api, _ = make()
    for body in [{"project_id": 3, "mode": "full"}, {"project_id": 3, "x": 1}, {"project_id": 3, "title": 5}, {"project_id": "3"},
                 {"project_id": True}, [1], "texto", None]:
        response = client.post("/v1/conversations", content=json.dumps(body), headers=JSON_AUTH)
        assert error(response) == (400, "invalid_request"), body
    assert error(client.post("/v1/conversations", content=b"{nao-json", headers=JSON_AUTH)) == (400, "invalid_request")
    assert error(client.post("/v1/conversations", content=b"", headers=JSON_AUTH)) == (400, "invalid_request")
    assert api.calls() == []


def test_a_field_out_of_the_domain_is_422_naming_only_the_field_and_the_hostile_field_name_is_never_echoed():
    client, api, _ = make()
    for body, field in [({}, "project_id"), ({"project_id": None}, "project_id"), ({"project_id": 0}, "project_id"),
                        ({"project_id": 2**63}, "project_id")]:
        response = client.post("/v1/conversations", json=body, headers=AUTH)
        assert error(response) == (422, "validation_failed") and field in response.json()["error"]["message"]
    hostile = client.post("/v1/conversations", json={"project_id": 3, SECRET: 1}, headers=AUTH)
    assert error(hostile) == (400, "invalid_request") and SECRET not in hostile.text
    missing = client.post("/v1/conversations/1/messages", json={}, headers=AUTH)
    assert error(missing) == (422, "validation_failed") and "content" in missing.json()["error"]["message"]
    assert error(client.post("/v1/conversations/1/messages", json={"content": 5}, headers=AUTH)) == (400, "invalid_request")
    assert error(client.post("/v1/conversations/1/messages", json={"content": "x", "mode": "full"}, headers=AUTH)) == (400, "invalid_request")
    assert api.calls() == []


def test_a_huge_numeric_id_in_the_path_is_a_404_without_a_server_error_and_never_reaches_the_api():
    """Regressão da revisão de segurança 9.2 (F2): `int()` de mais de 4300 dígitos levantava ValueError (500 + traceback)."""
    client, api, _ = make()
    for digits in (4301, 65):
        for method, path in (("GET", f"/v1/conversations/{'9' * digits}"), ("GET", f"/v1/conversations/{'9' * digits}/messages"),
                             ("POST", f"/v1/conversations/{'9' * digits}/messages")):
            assert error(client.request(method, path, headers=AUTH, json={"content": "x"} if method == "POST" else None)) == (404, "not_found")
    assert error(client.get(f"/v1/conversations/{'9' * 64}", headers=AUTH)) == (422, "validation_failed")  # no limite: segue o 422 do domínio
    assert api.calls() == []


def test_path_and_query_values_out_of_the_domain_never_reach_the_api():
    client, api, _ = make()
    assert error(client.get("/v1/conversations/0", headers=AUTH)) == (422, "validation_failed")
    assert error(client.get(f"/v1/conversations/{2**63}/messages", headers=AUTH)) == (422, "validation_failed")
    for query, expected in [("limit=0", 422), ("limit=501", 422), ("offset=-1", 422), ("limit=abc", 400), ("limit=1&limit=2", 400),
                            ("offset=1.5", 400), ("limit=", 400)]:
        status, _ = error(client.get(f"/v1/conversations/1/messages?{query}", headers=AUTH))
        assert status == expected, query
    assert api.calls() == []
    client.get("/v1/conversations/1/messages?limit=500&offset=0&desconhecido=1", headers=AUTH)  # parâmetro desconhecido é ignorado
    assert dict(api.calls()[-1].url.params) == {"limit": "500", "offset": "0"}
    client.get("/v1/conversations/1/messages", headers=AUTH)
    assert dict(api.calls()[-1].url.params) == {"limit": "100", "offset": "0"}


def test_a_conversation_of_another_token_is_the_api_404_passed_through_unchanged():
    client, api, _ = make()
    api.on("GET", "/v1/gateway-engine/conversations/1", httpx.Response(404, json={"error": {"code": "not_found", "message": "interno"}}))
    response = client.get("/v1/conversations/1", headers=AUTH)
    assert error(response) == (404, "not_found") and response.json()["error"]["message"] == "Recurso não encontrado."


# ── passagem fiel dos erros da API ──────────────────────────────────────────────
@pytest.mark.parametrize(("status", "code", "retry"), [
    (403, "gateway_project_not_allowed", None), (403, "gateway_cost_cap_reached", None), (403, "gateway_unpriced_limit_reached", None),
    (409, "conversation_busy", None), (409, "project_archived", None), (429, "gateway_rate_limited", "7"),
    (429, "gateway_generation_limit", None),
])
def test_api_codes_of_the_contract_pass_with_status_and_retry_after_only_where_it_exists(status, code, retry):
    client, api, _ = make()
    headers = {"Retry-After": "7"} if code in ("gateway_rate_limited", "gateway_generation_limit") else {}
    api.on("POST", "/v1/gateway-engine/conversations/1/messages", httpx.Response(
        status, json={"error": {"code": code, "message": "texto interno"}}, headers=headers))
    response = client.post("/v1/conversations/1/messages", json={"content": "oi"}, headers=AUTH)
    assert error(response) == (status, code) and response.headers.get("retry-after") == retry
    assert "texto interno" not in response.text


@pytest.mark.parametrize("failure", [
    httpx.Response(401, json={"error": {"code": "gateway_engine_key_invalid", "message": SECRET}}),
    httpx.Response(503, json={"error": {"code": "database_unavailable", "message": SECRET}}),
    httpx.Response(500, json={"error": {"code": "internal_error", "message": SECRET}}),
    httpx.Response(418, text=SECRET),
])
def test_internal_codes_and_unknown_answers_are_one_503_gateway_unavailable_and_are_reported(failure, caplog):
    caplog.set_level("INFO", logger="artigo2md.gateway")
    client, api, app = make()
    api.on("GET", "/v1/gateway-engine/conversations/1", failure)
    response = client.get("/v1/conversations/1", headers=AUTH)
    assert error(response) == (503, "gateway_unavailable") and SECRET not in response.text + caplog.text
    assert app.state.reporter.pending() == 1


def test_an_unreachable_api_is_503_for_every_route():
    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(SECRET)

    app = create_app(CONFIG, transport=httpx.MockTransport(down), clock=Clock())
    client = TestClient(app, raise_server_exceptions=False)
    for response in [
        client.post("/v1/conversations", json={"project_id": 3}, headers=AUTH), client.get("/v1/conversations/1", headers=AUTH),
        client.get("/v1/conversations/1/messages", headers=AUTH), client.post("/v1/conversations/1/messages", json={"content": "x"}, headers=AUTH),
    ]:
        assert error(response) == (503, "gateway_unavailable") and SECRET not in response.text


def test_a_projection_failure_is_503_without_the_api_text():
    client, api, _ = make()
    api.on("GET", "/v1/gateway-engine/conversations/1", httpx.Response(200, json={"id": 1, "note": SECRET}))
    response = client.get("/v1/conversations/1", headers=AUTH)
    assert error(response) == (503, "gateway_unavailable") and SECRET not in response.text


# ── 6.7.4 401 único e superfície fechada ────────────────────────────────────────
BAD_CREDENTIALS = [
    {}, {"Authorization": ""}, {"Authorization": "Bearer"}, {"Authorization": "Basic " + TOKEN}, {"Authorization": TOKEN},
    {"Authorization": f"Bearer {TOKEN}x"}, {"Authorization": f"Bearer {APP_TOKEN_SHAPE}"}, {"Authorization": "Bearer a2m_gw_curto"},
    {"Authorization": f"Bearer {TOKEN} extra"}, {"Authorization": b"Bearer a2m_gw_\xe7" + b"A" * 42},
]


def test_every_format_failure_is_the_same_401_and_never_reaches_the_api():
    client, api, _ = make()
    bodies = set()
    for index, headers in enumerate(BAD_CREDENTIALS):  # uma origem por pedido: o limite por origem não entra nesta prova
        response = client.get("/v1/conversations/1", headers={**headers, "CF-Connecting-IP": f"198.51.100.{index}"})
        assert error(response) == (401, "gateway_token_invalid"), headers
        bodies.add(response.text)
    double = client.get("/v1/conversations/1", headers=[
        ("Authorization", f"Bearer {TOKEN}"), ("Authorization", f"Bearer {TOKEN}"), ("CF-Connecting-IP", "198.51.100.200")])
    assert error(double) == (401, "gateway_token_invalid")
    assert len(bodies) == 1 and api.calls() == []  # mesma mensagem, mesmo corpo, causa não revelada


def test_an_unknown_expired_or_revoked_token_gets_the_identical_401_the_api_decided():
    client, api, _ = make()
    api.on("GET", "/v1/gateway-engine/conversations/1", httpx.Response(401, json={"error": {"code": "gateway_token_invalid", "message": "x"}}))
    unknown = client.get("/v1/conversations/1", headers={"Authorization": f"Bearer {UNKNOWN}"})
    malformed = client.get("/v1/conversations/1", headers={"Authorization": "Bearer lixo"})
    assert unknown.text == malformed.text and error(unknown) == (401, "gateway_token_invalid")


def test_fifty_requests_without_a_valid_credential_get_no_data_and_never_reach_the_provider_path():
    client, api, _ = make()
    api.on("GET", "/v1/gateway-engine/conversations/1", httpx.Response(401, json={"error": {"code": "gateway_token_invalid", "message": "x"}}))
    api.on("POST", "/v1/gateway-engine/conversations/1/messages", httpx.Response(401, json={"error": {"code": "gateway_token_invalid", "message": "x"}}))
    results = []
    for index in range(50):
        origin = {"CF-Connecting-IP": f"198.51.100.{index}"}
        kind = index % 5
        if kind == 0:
            response = client.get("/v1/conversations/1", headers=origin)
        elif kind == 1:
            response = client.get("/v1/conversations/1", headers={**origin, "Authorization": f"Bearer {UNKNOWN}"})
        elif kind == 2:
            response = client.post("/v1/conversations/1/messages", json={"content": SECRET}, headers={**origin, "Authorization": f"Bearer {UNKNOWN}"})
        elif kind == 3:
            response = client.post("/v1/conversations", json={"project_id": 3}, headers={**origin, "Authorization": f"Bearer {APP_TOKEN_SHAPE}"})
        else:
            response = client.get("/v1/conversations/1/messages", headers={**origin, "Authorization": "Bearer lixo"})
        results.append(response)
    assert all(error(r) == (401, "gateway_token_invalid") for r in results)
    assert all(("project_name" not in r.text and "content" not in r.text) for r in results)
    # só os 20 pedidos com token bem formado (mas desconhecido) chegaram à API falsa, e ela os recusou; o resto morreu na borda
    assert len(api.requests) == 20 and not any(request.method == "POST" and request.url.path == "/v1/gateway-engine/conversations" for request in api.requests)
    assert all(request.headers.get("authorization") == f"Bearer {KEY}" for request in api.requests)


def test_the_app_token_is_refused_because_it_does_not_have_the_gateway_format():
    client, api, _ = make()
    for value in [APP_TOKEN_SHAPE, "A" * 43, "a2m_" + "A" * 43]:
        assert error(client.get("/v1/conversations/1", headers={"Authorization": f"Bearer {value}"})) == (401, "gateway_token_invalid")
    assert api.calls() == []


UNKNOWN_ROUTES = [
    ("GET", "/v1/conversations"), ("DELETE", "/v1/conversations/1"), ("PUT", "/v1/conversations/1"), ("PATCH", "/v1/conversations/1"),
    ("DELETE", "/v1/conversations/1/messages"), ("POST", "/v1/conversations/1"), ("GET", "/v1/conversations/abc"),
    ("GET", "/v1/conversations/1/messages/5"), ("POST", "/v1/conversations/1/cancel"), ("POST", "/v1/conversations/1/proposals/1/confirm"),
    ("GET", "/v1/projects"), ("POST", "/v1/projects"), ("GET", "/v1/documents/1"), ("POST", "/v1/jobs"), ("POST", "/v1/convert"),
    ("GET", "/v1/gateway/tokens"), ("POST", "/v1/gateway/tokens"), ("GET", "/v1/gateway-engine/conversations/1"), ("GET", "/v1/search"),
    ("GET", "/v1/assistant/status"), ("GET", "/docs"), ("GET", "/redoc"), ("GET", "/openapi.json"), ("GET", "/"), ("GET", "/healthz"),
    ("GET", "/health/"), ("HEAD", "/v1/conversations/1"), ("OPTIONS", "/v1/conversations"),
]


@pytest.mark.parametrize(("method", "path"), UNKNOWN_ROUTES)
def test_no_other_route_exists_even_with_a_valid_looking_credential(method, path):
    client, api, _ = make()
    response = client.request(method, path, headers=AUTH)
    assert response.status_code == 404
    if method != "HEAD":
        assert error(response) == (404, "not_found")
    assert api.requests == []


def test_the_app_registers_exactly_the_five_external_routes():
    from artigo2md.gateway.routes import router

    registered = {(method, route.path) for route in router.routes for method in route.methods}
    assert registered == {
        ("GET", "/health"), ("POST", "/v1/conversations"), ("GET", "/v1/conversations/{conversation_id:boundedid}"),
        ("GET", "/v1/conversations/{conversation_id:boundedid}/messages"), ("POST", "/v1/conversations/{conversation_id:boundedid}/messages"),
    }


# ── limite por origem (E3) ──────────────────────────────────────────────────────
def test_an_origin_over_the_refusal_limit_gets_429_with_integer_retry_after_without_calling_the_api():
    clock = Clock()
    client, api, app = make(clock=clock)
    api.on("GET", "/v1/gateway-engine/conversations/1", httpx.Response(401, json={"error": {"code": "gateway_token_invalid", "message": "x"}}))
    guess = {"Authorization": f"Bearer {UNKNOWN}", "CF-Connecting-IP": "203.0.113.50"}
    for _ in range(10):
        assert error(client.get("/v1/conversations/1", headers=guess)) == (401, "gateway_token_invalid")
    called = len(api.requests)
    blocked = client.get("/v1/conversations/1", headers=guess)
    assert error(blocked) == (429, "gateway_rate_limited") and blocked.headers["retry-after"] == "60"
    assert len(api.requests) == called  # recusada sem chamar a API
    clock.now += 25.4
    assert client.get("/v1/conversations/1", headers=guess).headers["retry-after"] == "35"
    assert client.get("/v1/conversations/1", headers={**guess, "CF-Connecting-IP": "203.0.113.51"}).status_code == 401  # outra origem
    pending = [item for item in app.state.reporter._queue if item.outcome == "origin_blocked"]
    assert len(pending) == 1 and pending[0].occurrences == 2 and pending[0].origin == "203.0.113.50"


def test_a_valid_token_is_never_blocked_even_from_an_origin_that_guessed_too_much():
    client, api, app = make()
    ok = {"Authorization": f"Bearer {TOKEN}", "CF-Connecting-IP": "203.0.113.60"}
    assert client.get("/v1/conversations/1", headers=ok).status_code == 200  # a API aceitou: token validado
    for _ in range(12):  # alguém na MESMA origem erra o token
        client.get("/v1/conversations/1", headers={"Authorization": "Bearer lixo", "CF-Connecting-IP": "203.0.113.60"})
    assert error(client.get("/v1/conversations/1", headers={"Authorization": "Bearer lixo", "CF-Connecting-IP": "203.0.113.60"})) == (429, "gateway_rate_limited")
    assert client.get("/v1/conversations/1", headers=ok).status_code == 200
    assert app.state.limiter.tracked_validated() == 1


# ── registro de acesso sem conteúdo ─────────────────────────────────────────────
def test_the_gateway_reports_only_what_it_refused_alone_and_the_report_has_no_content(caplog):
    caplog.set_level(logging.DEBUG, logger="artigo2md.gateway")
    client, api, app = make()
    client.get("/v1/conversations/1", headers={"Authorization": f"Bearer {TOKEN}x", "X-Evil": SECRET})  # token_invalid (formato)
    client.get(f"/v1/segredo-{SECRET}", headers=AUTH)  # route_not_found
    client.post("/v1/conversations", content=b"x" * 70_000, headers=JSON_AUTH)  # 413
    client.post("/v1/conversations", content=SECRET, headers={**AUTH, "Content-Type": "text/plain"})  # 415
    client.get("/v1/conversations/1", headers={**AUTH, "Origin": "https://evil.test"})  # origin_not_allowed
    client.post("/v1/conversations", content=b"[1]", headers=JSON_AUTH)  # 400 do corpo, recusado antes da API
    client.get("/v1/conversations/1", headers=AUTH)  # atendido pela API: NÃO é relatado
    assert app.state.reporter.pending() == 6
    import asyncio

    assert asyncio.run(app.state.reporter.flush()) == 6
    sent = [r for r in api.requests if r.url.path == "/v1/gateway-engine/access-records"]
    assert len(sent) == 1 and "x-gateway-token" not in sent[0].headers
    records = json.loads(sent[0].content)["records"]
    assert [r["outcome"] for r in records] == [
        "token_invalid", "route_not_found", "payload_too_large", "unsupported_media_type", "origin_not_allowed", "invalid_request"]
    assert records[1]["route"] == "unmatched"
    wire = sent[0].content.decode() + caplog.text
    assert SECRET not in wire and TOKEN not in wire and "evil.test" not in wire


def test_every_422_the_gateway_decides_alone_is_reported_as_validation_failed_without_content():
    """FR-020: toda recusa gera registro. Os 422 de domínio (campo ausente, id e paginação fora da faixa) eram só respondidos."""
    import asyncio

    client, api, app = make()
    client.post("/v1/conversations", json={}, headers=AUTH)  # project_id ausente
    client.post("/v1/conversations", json={"project_id": 0}, headers=AUTH)  # project_id fora da faixa
    client.post("/v1/conversations/1/messages", json={}, headers=AUTH)  # content ausente
    client.get("/v1/conversations/0", headers=AUTH)  # conversation_id fora da faixa
    client.get("/v1/conversations/1/messages?limit=501", headers=AUTH)  # limit fora da faixa
    client.get("/v1/conversations/1/messages?offset=-1", headers=AUTH)  # offset fora da faixa
    client.get("/v1/conversations/1/messages?limit=abc", headers=AUTH)  # formato: 400, um único relato
    assert app.state.reporter.pending() == 7
    assert asyncio.run(app.state.reporter.flush()) == 7
    sent = [r for r in api.requests if r.url.path == "/v1/gateway-engine/access-records"]
    records = json.loads(sent[0].content)["records"]
    assert [(r["outcome"], r["status"], r["route"]) for r in records] == [
        ("validation_failed", 422, "/v1/conversations"), ("validation_failed", 422, "/v1/conversations"),
        ("validation_failed", 422, "/v1/conversations/{conversation_id}/messages"),
        ("validation_failed", 422, "/v1/conversations/{conversation_id}"),
        ("validation_failed", 422, "/v1/conversations/{conversation_id}/messages"),
        ("validation_failed", 422, "/v1/conversations/{conversation_id}/messages"),
        ("invalid_request", 400, "/v1/conversations/{conversation_id}/messages")]
    assert api.calls() == []  # nenhuma chamada às rotas de conversa: só o relato


def test_a_path_id_over_the_digit_ceiling_is_reported_as_unmatched_and_never_as_a_route_model():
    import asyncio

    client, api, app = make()
    huge = "9" * 65
    for path in (f"/v1/conversations/{huge}", f"/v1/conversations/{huge}/messages"):
        assert error(client.get(path, headers=AUTH)) == (404, "not_found")
    client.get(f"/v1/conversations/{'9' * 64}", headers=AUTH)  # no teto: ainda é a rota (422 do domínio)
    assert asyncio.run(app.state.reporter.flush()) == 3
    sent = [r for r in api.requests if r.url.path == "/v1/gateway-engine/access-records"]
    records = json.loads(sent[0].content)["records"]
    assert [(r["route"], r["outcome"]) for r in records] == [
        ("unmatched", "route_not_found"), ("unmatched", "route_not_found"),
        ("/v1/conversations/{conversation_id}", "validation_failed")]
    assert huge not in sent[0].content.decode()


def test_a_failing_report_never_changes_the_clients_answer():
    client, api, app = make()
    api.on("POST", "/v1/gateway-engine/access-records", httpx.Response(500, text=SECRET))
    assert error(client.get("/v1/conversations/1", headers={"Authorization": "Bearer lixo"})) == (401, "gateway_token_invalid")
    import asyncio

    assert asyncio.run(app.state.reporter.flush()) == 0 and app.state.reporter.pending() == 1


def test_an_unexpected_defect_of_the_gateway_is_a_generic_500_that_is_reported():
    client, api, app = make()

    def boom(request):
        raise RuntimeError(SECRET)

    api.on("GET", "/v1/gateway-engine/conversations/1", boom)
    response = client.get("/v1/conversations/1", headers=AUTH)
    assert error(response) == (500, "internal_error") and SECRET not in response.text
    assert [item.outcome for item in app.state.reporter._queue] == ["internal_error"]


def test_the_sse_stream_ends_in_one_fixed_error_frame_when_the_api_breaks_and_the_queue_stays_empty():
    client, api, app = make()
    api.on("POST", "/v1/gateway-engine/conversations/1/messages", httpx.Response(
        200, headers={"content-type": "text/event-stream"}, content=format_event("message_started", {"conversation_id": 1, "user_message_id": 9, "message_id": 10})))
    asked = client.post("/v1/conversations/1/messages", json={"content": "oi"}, headers=AUTH)
    events = frames(asked)
    assert [name for name, _ in events] == ["message_started", "error"] and events[-1][1]["error"]["code"] == "gateway_unavailable"


def test_the_external_package_keeps_the_isolation_after_the_routes_are_imported():
    import subprocess
    import sys

    code = (
        "import sys, artigo2md.gateway.app, artigo2md.gateway.routes;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
