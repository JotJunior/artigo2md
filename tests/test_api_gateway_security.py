"""Autorização das rotas internas do gateway (chat-gateway, tarefas 4.1.3 e 4.1.4; gateway-engine-http.md "Autorização";
FR-004, FR-005).

Credencial interna ausente, curta, igual ao token do app, errada e certa; o token do app nunca vale como credencial
interna e o token do gateway nunca vale como token do app (`/v1/conversations` e `/v1/assistant`). Nenhum valor de
credencial nem de token chega à resposta nem ao log.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from artigo2md.api.app import create_app
from artigo2md.api.errors import install_error_handlers
from artigo2md.api.gateway.tokens import generate_token
from artigo2md.api.security import (
    GatewayCall,
    install_security,
    require_gateway_engine,
    require_gateway_engine_write,
)
from artigo2md.api.settings import ApiSettings
from fake_store import FakeStore

APP_TOKEN = "tok-do-app-ABCDEF0123456789"
ENGINE_KEY = "chave-interna-0123456789-ABCDEF"
GATEWAY_TOKEN = generate_token()


def make_settings(*, app_token: str | None = APP_TOKEN, engine_key: str | None = ENGINE_KEY) -> ApiSettings:
    env: dict[str, str] = {}
    if app_token is not None:
        env["ARTIGO2MD_API_APP_TOKEN"] = app_token
    if engine_key is not None:
        env["ARTIGO2MD_GATEWAY_ENGINE_KEY"] = engine_key
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


def make_probe_app(settings: ApiSettings):
    """App mínimo só com as duas dependências: prova a autorização sem depender das rotas de negócio."""
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    install_error_handlers(app)
    install_security(app, ())
    calls: list[GatewayCall] = []

    @app.get("/v1/gateway-engine/probe")
    def read(call: GatewayCall = Depends(require_gateway_engine)):
        calls.append(call)
        return {"token_seen": call.token is not None, "origin": call.origin}

    @app.post("/v1/gateway-engine/probe")
    def write(call: GatewayCall = Depends(require_gateway_engine_write)):
        calls.append(call)
        return {"ok": True}

    return TestClient(app, base_url="http://127.0.0.1"), calls


def code(response) -> str:
    return response.json()["error"]["code"]


def bearer(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {value}"}


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(
    "headers",
    [
        {},
        bearer("errada-0123456789-ABCDEF"),
        bearer(ENGINE_KEY + "x"),
        bearer(ENGINE_KEY[:-1]),
        bearer(APP_TOKEN),  # o token do app nunca vale como credencial interna (FR-004)
        bearer(GATEWAY_TOKEN),  # o token externo também não
        {"Authorization": ENGINE_KEY},  # sem o esquema
        {"Authorization": "Basic " + ENGINE_KEY},
        {"Authorization": "Bearer"},
    ],
)
def test_missing_or_wrong_internal_credential_is_401_without_effect(method, headers):
    client, calls = make_probe_app(make_settings())
    response = getattr(client, method)("/v1/gateway-engine/probe", headers={**headers, "X-Gateway-Token": GATEWAY_TOKEN})
    assert response.status_code == 401 and code(response) == "gateway_engine_key_invalid"
    assert response.json()["error"]["message"] == "O pedido não veio do gateway."
    for secret in (ENGINE_KEY, APP_TOKEN, GATEWAY_TOKEN):
        assert secret not in response.text
    assert calls == []


def test_two_authorization_headers_are_refused():
    client, calls = make_probe_app(make_settings())
    response = client.get(
        "/v1/gateway-engine/probe",
        headers=[("Authorization", f"Bearer {ENGINE_KEY}"), ("Authorization", f"Bearer {ENGINE_KEY}")],
    )
    assert response.status_code == 401 and code(response) == "gateway_engine_key_invalid"
    assert calls == []


def test_correct_credential_is_accepted_and_the_scheme_is_case_insensitive():
    client, calls = make_probe_app(make_settings())
    assert client.get("/v1/gateway-engine/probe", headers=bearer(ENGINE_KEY)).status_code == 200
    assert client.post("/v1/gateway-engine/probe", headers={"Authorization": f"bearer {ENGINE_KEY}"}).status_code == 200
    assert len(calls) == 2


def test_the_client_token_and_origin_are_read_but_never_validated_here():
    client, calls = make_probe_app(make_settings())
    headers = {**bearer(ENGINE_KEY), "X-Gateway-Token": GATEWAY_TOKEN, "X-Gateway-Origin": " 203.0.113.9 "}
    assert client.get("/v1/gateway-engine/probe", headers=headers).json() == {"token_seen": True, "origin": "203.0.113.9"}
    assert calls[0].token == GATEWAY_TOKEN
    assert GATEWAY_TOKEN not in repr(calls[0])  # o valor nunca vai a repr, log nem traceback


@pytest.mark.parametrize(
    "origin_header", [None, "", "nao-e-ip", "999.1.1.1", "203.0.113.9, 198.51.100.7", "203.0.113.9/24", "evil.example"]
)
def test_an_origin_that_is_not_a_valid_ip_is_ignored(origin_header):
    client, calls = make_probe_app(make_settings())
    headers = bearer(ENGINE_KEY)
    if origin_header is not None:
        headers["X-Gateway-Origin"] = origin_header
    client.get("/v1/gateway-engine/probe", headers=headers)
    assert calls[0].origin is None


def test_repeated_gateway_origin_and_token_headers_are_ignored_not_trusted():
    client, calls = make_probe_app(make_settings())
    client.get(
        "/v1/gateway-engine/probe",
        headers=[
            ("Authorization", f"Bearer {ENGINE_KEY}"),
            ("X-Gateway-Origin", "203.0.113.9"), ("X-Gateway-Origin", "198.51.100.7"),
            ("X-Gateway-Token", GATEWAY_TOKEN), ("X-Gateway-Token", GATEWAY_TOKEN),
        ],
    )
    assert calls[0].origin is None and calls[0].token is None


def test_ipv6_origin_is_kept_in_canonical_form():
    client, calls = make_probe_app(make_settings())
    client.get("/v1/gateway-engine/probe", headers={**bearer(ENGINE_KEY), "X-Gateway-Origin": "2001:DB8:0:0:0:0:0:1"})
    assert calls[0].origin == "2001:db8::1"


@pytest.mark.parametrize("origin", ["https://evil.example", "null", ""])
def test_post_refuses_any_origin_even_with_the_right_credential(origin):
    client, calls = make_probe_app(make_settings())
    # `Origin` vazio não chega como cabeçalho ausente: o cliente de teste o envia como valor vazio.
    response = client.post("/v1/gateway-engine/probe", headers={**bearer(ENGINE_KEY), "Origin": origin})
    assert response.status_code == 403 and code(response) == "origin_not_allowed"
    assert calls == []


@pytest.mark.parametrize(
    "settings",
    [
        make_settings(engine_key=None),
        make_settings(engine_key="x" * 15),  # curta
        make_settings(engine_key=APP_TOKEN),  # igual ao token do app
    ],
    ids=["ausente", "curta", "igual-ao-app"],
)
@pytest.mark.parametrize("method", ["get", "post"])
def test_misconfigured_gateway_is_503_and_the_rest_of_the_api_is_normal(settings, method):
    client, calls = make_probe_app(settings)
    for headers in ({}, bearer(ENGINE_KEY), bearer(APP_TOKEN), bearer("x" * 15)):
        response = getattr(client, method)("/v1/gateway-engine/probe", headers=headers)
        assert response.status_code == 503 and code(response) == "gateway_not_configured"
    assert calls == []


def test_a_gateway_config_equal_to_the_app_token_is_refused_even_if_built_by_hand():
    """Defesa em profundidade: mesmo uma configuração montada sem passar por `from_env` não aceita o token do app."""
    from artigo2md.api.settings import AssistantConfig, GatewayConfig

    class Hand:
        assistant = AssistantConfig(app_token=APP_TOKEN)
        gateway = GatewayConfig(engine_key=APP_TOKEN)

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = Hand()
    install_error_handlers(app)

    @app.get("/v1/gateway-engine/probe", dependencies=[Depends(require_gateway_engine)])
    def read():
        return {"ok": True}

    response = TestClient(app, base_url="http://127.0.0.1").get("/v1/gateway-engine/probe", headers=bearer(APP_TOKEN))
    assert response.status_code == 503 and code(response) == "gateway_not_configured"


def test_refusals_never_log_the_credential_nor_the_client_token(caplog):
    client, _ = make_probe_app(make_settings())
    with caplog.at_level(logging.DEBUG, logger="artigo2md.api"):
        client.get("/v1/gateway-engine/probe", headers={**bearer(APP_TOKEN), "X-Gateway-Token": GATEWAY_TOKEN})
        client.post("/v1/gateway-engine/probe", headers={**bearer(ENGINE_KEY), "Origin": "https://evil.example"})
    text = caplog.text
    assert "gateway" in text.lower()  # a recusa é registrada, só o fato
    for secret in (ENGINE_KEY, APP_TOKEN, GATEWAY_TOKEN, "evil.example"):
        assert secret not in text


# ── a separação vale nos dois sentidos, nas rotas reais da API ───────────────────────────────────────────────────
APP_ROUTES = [
    ("GET", "/v1/conversations", None),
    ("GET", "/v1/conversations/1", None),
    ("GET", "/v1/conversations/1/messages", None),
    ("POST", "/v1/conversations", {"title": "x"}),
    ("POST", "/v1/conversations/1/messages", {"content": "pergunta"}),
    ("GET", "/v1/assistant/settings", None),
]


@pytest.fixture()
def real_client():
    with TestClient(create_app(make_settings(), store=FakeStore()), base_url="http://127.0.0.1") as client:
        yield client


@pytest.mark.parametrize("credential", [GATEWAY_TOKEN, ENGINE_KEY], ids=["token-do-gateway", "credencial-interna"])
@pytest.mark.parametrize(("method", "path", "body"), APP_ROUTES)
def test_gateway_secrets_are_refused_as_the_app_token_on_app_routes(real_client, credential, method, path, body):
    kwargs = {"json": body} if body is not None else {}
    response = real_client.request(method, path, headers=bearer(credential), **kwargs)
    assert response.status_code == 401 and code(response) == "app_token_invalid"
    assert credential not in response.text

