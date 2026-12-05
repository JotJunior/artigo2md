"""Rotas `/v1/assistant` com `FakeStore` e servidores simulados (tarefa 4.5; contracts/assistant-http.md).

Sem Docker, sem rede e sem a API real da Anthropic: o provedor remoto é o `FakeAnthropicServer` (MockTransport) e a
sonda do Ollama é injetada. O roundtrip contra a stack real é opt-in (`ARTIGO2MD_STACK=1`, ver o fim do arquivo).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path

import pytest
from fake_llm import FakeAnthropicServer, FakeOllamaServer
from fake_store import FakeStore
from fastapi.testclient import TestClient
from llm_support import KEY, request as llm_request

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.ollama import LocalProviderProbe
from artigo2md.store import errors as se

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SETTINGS_FIELDS = {"provider", "remote_model", "local_model"}
CREDENTIAL_FIELDS = {"present", "suffix", "delivered_at"}
NOTICE_FIELDS = {"version", "leaves_machine", "stays_local", "accepted", "accepted_at"}
AVAILABILITY_FIELDS = {"provider", "state", "missing", "message", "remote", "local"}


def make_settings(token: str | None = TOKEN) -> ApiSettings:
    env = {"ARTIGO2MD_API_APP_TOKEN": token} if token is not None else {}
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


class Probe:
    def __init__(self, result=None, exc=None):
        self.result = result if result is not None else LocalProviderProbe(reachable=False)
        self.exc, self.calls = exc, 0

    async def __call__(self):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.result


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def probe():
    return Probe()


@pytest.fixture()
def client(store, probe):
    with TestClient(create_app(make_settings(), store=store, llm_probe=probe), base_url="http://127.0.0.1") as c:
        yield c


def code(response):
    return response.json()["error"]["code"]


def put_key(client, key=KEY, **kw):
    return client.put("/v1/assistant/credential", json={"api_key": key}, headers=AUTH, **kw)


# ── autorização, em todas as rotas ───────────────────────────────────────────────
ROUTES = [
    ("GET", "/v1/assistant/credential", None),
    ("PUT", "/v1/assistant/credential", {"api_key": KEY}),
    ("DELETE", "/v1/assistant/credential", None),
    ("GET", "/v1/assistant/notice", None),
    ("PUT", "/v1/assistant/notice-acceptance", {"version": NOTICE_VERSION}),
    ("GET", "/v1/assistant/settings", None),
    ("PUT", "/v1/assistant/settings", {"provider": "anthropic", "remote_model": "claude-haiku-5-5"}),
    ("GET", "/v1/assistant/availability", None),
    ("GET", "/v1/assistant/local-provider", None),
]
WRITES = [r for r in ROUTES if r[0] != "GET"]


def call(client, method, path, body, headers):
    return client.request(method, path, json=body, headers=headers) if body is not None else client.request(
        method, path, headers=headers)


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_route_refuses_missing_and_wrong_token_with_401(client, store, method, path, body):
    for headers in ({}, {"Authorization": "Bearer errado"}, {"Authorization": TOKEN}):
        response = call(client, method, path, body, headers)
        assert response.status_code == 401 and code(response) == "app_token_invalid", (path, headers)
        assert TOKEN not in response.text and KEY not in response.text
    assert asyncio.run(store.list_notice_acceptances()) == []  # nada foi gravado
    assert client.get("/v1/assistant/credential", headers=AUTH).json()["present"] is False  # nada foi entregue


@pytest.mark.parametrize("method,path,body", WRITES)
def test_writes_refuse_any_origin_even_with_the_right_token(client, method, path, body):
    for origin in ("tauri://localhost", "https://evil.example", "null"):
        response = call(client, method, path, body, {**AUTH, "Origin": origin})
        assert response.status_code == 403 and code(response) == "origin_not_allowed", (path, origin)
    assert client.get("/v1/assistant/credential", headers=AUTH).json()["present"] is False


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_external_host_is_refused_with_400(client, method, path, body):
    response = call(client, method, path, body, {**AUTH, "Host": "evil.example"})
    assert response.status_code == 400 and code(response) == "invalid_request"


@pytest.mark.parametrize("token", [None, ""])
def test_unconfigured_token_gives_503_on_every_assistant_route_and_the_rest_of_the_api_is_normal(store, token):
    app = create_app(make_settings(token), store=store)
    with TestClient(app, base_url="http://127.0.0.1") as c:
        for method, path, body in ROUTES:
            for headers in ({}, AUTH):
                response = call(c, method, path, body, headers)
                assert response.status_code == 503 and code(response) == "assistant_not_configured", path
        assert c.get("/health").status_code == 200
        assert c.get("/v1/projects").json() == {"projects": []}
        assert c.post("/v1/projects", json={"name": "Normal"}).status_code == 201


# ── credencial ───────────────────────────────────────────────────────────────────
def test_credential_put_returns_only_present_suffix_and_delivered_at(client):
    response = put_key(client, f"  {KEY}\n")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == CREDENTIAL_FIELDS and body["present"] is True and body["suffix"] == KEY[-4:]
    assert body["delivered_at"].endswith("+00:00")
    assert KEY not in response.text and KEY[:12] not in response.text
    again = client.get("/v1/assistant/credential", headers=AUTH)
    assert again.json() == body


def test_credential_get_without_key_is_not_present_and_delete_is_idempotent(client):
    empty = {"present": False, "suffix": None, "delivered_at": None}
    assert client.get("/v1/assistant/credential", headers=AUTH).json() == empty
    put_key(client)
    for _ in range(3):
        response = client.delete("/v1/assistant/credential", headers=AUTH)
        assert response.status_code == 200 and response.json() == empty
    assert client.get("/v1/assistant/credential", headers=AUTH).json() == empty


@pytest.mark.parametrize("bad", ["", "   ", "\n\t", "a" * 513, "ã" * 257, "chave\x00nula", "chave\x07controle", "a\nb"])
def test_invalid_keys_are_422_credential_invalid_without_echo_and_keep_the_previous_key(client, bad):
    put_key(client)
    response = put_key(client, bad)
    assert response.status_code == 422 and code(response) == "credential_invalid"
    assert bad.strip() == "" or bad not in response.text
    assert client.get("/v1/assistant/credential", headers=AUTH).json()["suffix"] == KEY[-4:]


def test_key_of_exactly_512_bytes_is_accepted(client):
    assert put_key(client, "k" * 512).status_code == 200


@pytest.mark.parametrize("body", [{}, {"api_key": 5}, {"api_key": None}, {"api_key": KEY, "extra": 1}, [KEY]])
def test_credential_body_is_strict(client, body):
    response = client.put("/v1/assistant/credential", json=body, headers=AUTH)
    assert response.status_code == 400 and code(response) == "invalid_request"
    assert KEY not in response.text


def test_credential_put_requires_json_content_type(client):
    response = client.put("/v1/assistant/credential", content=json.dumps({"api_key": KEY}), headers={**AUTH, "Content-Type": "text/plain"})
    assert response.status_code == 415


def test_replacing_the_key_changes_the_suffix(client):
    put_key(client, "primeira-chave-AAAA")
    assert put_key(client, "segunda-chave-BBBB").json()["suffix"] == "BBBB"


# ── aviso ────────────────────────────────────────────────────────────────────────
def test_notice_get_has_the_minimum_content_and_is_not_accepted_by_default(client):
    response = client.get("/v1/assistant/notice", headers=AUTH)
    body = response.json()
    assert response.status_code == 200 and set(body) == NOTICE_FIELDS
    assert body["version"] == NOTICE_VERSION and body["accepted"] is False and body["accepted_at"] is None
    assert body["leaves_machine"] and body["stays_local"]


def test_notice_acceptance_flow_wrong_version_409_then_accept_then_idempotent(client, store):
    for version in (NOTICE_VERSION + 1, 0, -1):
        response = client.put("/v1/assistant/notice-acceptance", json={"version": version}, headers=AUTH)
        assert response.status_code == 409 and code(response) == "invalid_transition"
    for bad in ("1", True, 1.5, None):
        assert client.put("/v1/assistant/notice-acceptance", json={"version": bad}, headers=AUTH).status_code == 400
    assert asyncio.run(store.list_notice_acceptances()) == []
    first = client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
    assert first.status_code == 200 and set(first.json()) == NOTICE_FIELDS
    assert first.json()["accepted"] is True and first.json()["accepted_at"]
    second = client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
    assert second.json() == first.json()
    assert client.get("/v1/assistant/notice", headers=AUTH).json() == first.json()
    assert len(asyncio.run(store.list_notice_acceptances())) == 1


def test_notice_acceptance_with_database_down_is_503_database_unavailable(client, store):
    store.inject_failure("accept_notice", se.DatabaseUnavailableError("fora"))
    response = client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
    assert response.status_code == 503 and code(response) == "database_unavailable"
    assert "stack/up.sh" in response.json()["error"]["message"]


def test_notice_read_error_returns_accepted_false_not_an_error(client, store):
    client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
    store.inject_failure("list_notice_acceptances", se.DatabaseUnavailableError("fora"))
    response = client.get("/v1/assistant/notice", headers=AUTH)
    assert response.status_code == 200
    assert response.json()["accepted"] is False and response.json()["accepted_at"] is None


def test_notice_acceptance_with_extra_field_is_400(client):
    assert client.put("/v1/assistant/notice-acceptance", json={"version": 1, "x": 1}, headers=AUTH).status_code == 400


# ── configurações ────────────────────────────────────────────────────────────────
def test_settings_default_without_a_saved_choice(client):
    response = client.get("/v1/assistant/settings", headers=AUTH)
    assert response.status_code == 200
    assert response.json() == {"provider": "anthropic", "remote_model": "claude-haiku-5-5", "local_model": None}


def test_settings_put_roundtrip_returns_the_stored_state_and_persists(client):
    body = {"provider": "ollama", "remote_model": "claude-haiku-4-5", "local_model": "llama3.1:8b"}
    response = client.put("/v1/assistant/settings", json=body, headers=AUTH)
    assert response.status_code == 200 and response.json() == body and set(response.json()) == SETTINGS_FIELDS
    assert client.get("/v1/assistant/settings", headers=AUTH).json() == body
    cleared = client.put("/v1/assistant/settings", json={"provider": "anthropic", "remote_model": "claude-haiku-4-5"}, headers=AUTH)
    assert cleared.json() == {"provider": "anthropic", "remote_model": "claude-haiku-4-5", "local_model": None}


def test_settings_accept_a_remote_model_outside_the_price_table(client):
    body = {"provider": "anthropic", "remote_model": "modelo-futuro.v2:beta", "local_model": None}
    assert client.put("/v1/assistant/settings", json=body, headers=AUTH).json() == body


@pytest.mark.parametrize("body", [
    {"provider": "openai", "remote_model": "m"},
    {"provider": "anthropic", "remote_model": ""},
    {"provider": "anthropic", "remote_model": "a" * 129},
    {"provider": "anthropic", "remote_model": "com espaço"},
    {"provider": "anthropic", "remote_model": "../etc/passwd"},
    {"provider": "anthropic", "remote_model": "m", "local_model": "bad/model"},
    {"provider": "anthropic", "remote_model": "m", "local_model": ""},
    {"provider": "anthropic"},
    {"remote_model": "m"},
    {"provider": "anthropic", "remote_model": "m", "extra": True},
])
def test_settings_validation_is_400_and_stores_nothing(client, body):
    before = client.get("/v1/assistant/settings", headers=AUTH).json()
    response = client.put("/v1/assistant/settings", json=body, headers=AUTH)
    assert response.status_code == 400 and code(response) == "invalid_request"
    assert client.get("/v1/assistant/settings", headers=AUTH).json() == before


def test_settings_model_pattern_equals_the_provider_layer_pattern():
    from artigo2md.api.routes.assistant import MODEL_ID_PATTERN
    from artigo2md.llm._base import MODEL_ID_RE

    assert MODEL_ID_PATTERN == MODEL_ID_RE.pattern


def test_settings_with_database_down_is_503(client, store):
    store.inject_failure("get_assistant_settings", se.DatabaseUnavailableError("fora"))
    assert client.get("/v1/assistant/settings", headers=AUTH).status_code == 503


# ── disponibilidade e provedor local ─────────────────────────────────────────────
def accept(client):
    client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)


def test_availability_walks_key_and_notice_for_the_remote_provider(client):
    def get():
        response = client.get("/v1/assistant/availability", headers=AUTH)
        assert response.status_code == 200 and set(response.json()) == AVAILABILITY_FIELDS
        return response.json()

    first = get()
    assert first["provider"] == "anthropic" and first["state"] == "unavailable"
    assert first["missing"] == ["credential_not_delivered", "notice_not_accepted"]
    assert first["remote"] == {"credential_present": False, "notice_accepted": False}
    put_key(client)
    assert get()["missing"] == ["notice_not_accepted"]
    accept(client)
    ready = get()
    assert ready["state"] == "ready" and ready["missing"] == [] and ready["message"]
    assert ready["remote"] == {"credential_present": True, "notice_accepted": True}
    client.delete("/v1/assistant/credential", headers=AUTH)
    removed = get()
    assert removed["provider"] == "anthropic" and removed["missing"] == ["credential_not_delivered"]  # sem trocar para o local


def test_availability_with_the_local_provider(client, probe):
    client.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-5-5", "local_model": "llama3.1"}, headers=AUTH)
    down = client.get("/v1/assistant/availability", headers=AUTH).json()
    assert (down["provider"], down["state"], down["missing"]) == ("ollama", "unavailable", ["local_provider_unreachable_from_runtime"])
    probe.result = LocalProviderProbe(reachable=True, version="0.9", models=("qwen3",))
    assert client.get("/v1/assistant/availability", headers=AUTH).json()["missing"] == ["local_provider_not_ready"]
    probe.result = LocalProviderProbe(reachable=True, version="0.9", models=("qwen3", "llama3.1"))
    ready = client.get("/v1/assistant/availability", headers=AUTH).json()
    assert ready["state"] == "ready" and ready["local"] == {"reachable": True, "model_present": True}


def test_availability_is_never_5xx_when_everything_fails(client, store, probe):
    client.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-5-5", "local_model": "x"}, headers=AUTH)
    probe.exc = RuntimeError("falha qualquer")
    assert client.get("/v1/assistant/availability", headers=AUTH).json()["missing"] == ["local_provider_unreachable_from_runtime"]
    store.inject_failure("get_assistant_settings", se.DatabaseUnavailableError("fora"))
    store.inject_failure("list_notice_acceptances", se.DatabaseUnavailableError("fora"))
    response = client.get("/v1/assistant/availability", headers=AUTH)
    assert response.status_code == 200 and response.json()["missing"] == ["settings_unreadable"]


def test_local_provider_probe_lists_models_without_guessing_tool_support(client, probe):
    probe.result = LocalProviderProbe(reachable=True, version="0.9.1", models=("llama3.1:8b", "qwen3"))
    response = client.get("/v1/assistant/local-provider", headers=AUTH)
    body = response.json()
    assert response.status_code == 200 and set(body) == {"reachable", "version", "models", "checked_at"}
    assert body["reachable"] is True and body["version"] == "0.9.1" and body["checked_at"]
    assert body["models"] == [
        {"name": "llama3.1:8b", "tools": "unknown", "streaming": "supported"},
        {"name": "qwen3", "tools": "unknown", "streaming": "supported"},
    ]


@pytest.mark.parametrize("probe_kwargs", [{}, {"exc": OSError("sem rota")}, {"exc": asyncio.TimeoutError()}])
def test_local_provider_unreachable_is_200_with_reachable_false(store, probe_kwargs):
    with TestClient(create_app(make_settings(), store=store, llm_probe=Probe(**probe_kwargs)), base_url="http://127.0.0.1") as c:
        response = c.get("/v1/assistant/local-provider", headers=AUTH)
    body = response.json()
    assert response.status_code == 200
    assert (body["reachable"], body["version"], body["models"]) == (False, None, []) and body["checked_at"]


def test_local_provider_probe_has_a_4_second_total_ceiling(store):
    async def slow():
        await asyncio.sleep(30)

    from artigo2md.api.routes import assistant as routes

    assert routes.PROBE_TIMEOUT_S == 4.0
    original = routes.PROBE_TIMEOUT_S
    routes.PROBE_TIMEOUT_S = 0.05
    try:
        with TestClient(create_app(make_settings(), store=store, llm_probe=slow), base_url="http://127.0.0.1") as c:
            body = c.get("/v1/assistant/local-provider", headers=AUTH).json()
    finally:
        routes.PROBE_TIMEOUT_S = original
    assert body["reachable"] is False


# ── cenário 4: nada sem token; reinício devolve credential_not_delivered ─────────
def test_scenario_4_restart_forgets_the_key(store):
    settings = make_settings()
    with TestClient(create_app(settings, store=store), base_url="http://127.0.0.1") as first:
        assert first.put("/v1/assistant/credential", json={"api_key": KEY}).status_code == 401  # sem token: nada entregue
        assert first.get("/v1/assistant/credential", headers=AUTH).json()["present"] is False
        response = put_key(first)
        assert response.status_code == 200 and response.json()["suffix"] == KEY[-4:]
        first.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        assert first.get("/v1/assistant/availability", headers=AUTH).json()["state"] == "ready"
    with TestClient(create_app(settings, store=store), base_url="http://127.0.0.1") as second:  # "reinício" da API
        assert second.get("/v1/assistant/credential", headers=AUTH).json()["present"] is False
        availability = second.get("/v1/assistant/availability", headers=AUTH).json()
        assert availability["missing"] == ["credential_not_delivered"]  # o aceite do aviso persiste no banco


# ── cenário 3 (SC-002): a chave nunca vaza ───────────────────────────────────────
def test_scenario_3_the_key_never_appears_anywhere(store, caplog):
    sentinel = KEY
    second_key = "sk-ant-api03-SEGUNDA-ZZZZZZZZZZZZZZZZZZZZZZZZ-9999"
    responses: list[str] = []
    body_401 = {"type": "error", "error": {"type": "authentication_error", "message": f"invalid x-api-key: {sentinel}"}}
    ok = FakeAnthropicServer()
    rejected = FakeAnthropicServer(status=401, error_body=body_401)
    with caplog.at_level(logging.DEBUG):
        app = create_app(make_settings(), store=store, llm_client=ok.client())
        with TestClient(app, base_url="http://127.0.0.1") as c:
            services = app.state.services

            def keep(response):
                responses.append(response.text + json.dumps(dict(response.headers)))
                return response

            keep(client_put := put_key(c, sentinel))
            assert client_put.status_code == 200
            keep(c.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH))
            keep(c.put("/v1/assistant/settings", json={"provider": "anthropic", "remote_model": "claude-haiku-5-5"}, headers=AUTH))
            settings = asyncio.run(store.get_assistant_settings())

            async def generate(server):
                services._llm_client = server.client()
                provider = services.build_llm_provider(settings)
                return await provider.generate(llm_request("pergunta"), model=settings.remote_model)

            result = asyncio.run(generate(ok))
            assert result is not None and ok.requests and ok.requests[0].host == "api.anthropic.com"
            from artigo2md.llm.errors import LLMError

            with pytest.raises(LLMError) as err:
                asyncio.run(generate(rejected))  # 401 do provedor com a chave no corpo
            assert err.value.code == "key_rejected"
            responses.append(str(err.value) + repr(err.value))
            keep(c.get("/v1/assistant/availability", headers=AUTH))
            keep(put_key(c, second_key))  # troca
            keep(c.get("/v1/assistant/credential", headers=AUTH))
            keep(c.delete("/v1/assistant/credential", headers=AUTH))  # remoção
            keep(c.get("/v1/assistant/credential", headers=AUTH))
            assert c.get("/v1/assistant/credential", headers=AUTH).json()["present"] is False
    surfaces = {
        "respostas HTTP": "\n".join(responses),
        "logs capturados": caplog.text + "\n".join(r.getMessage() for r in caplog.records),
        "estado do repositório": repr(vars(store._state)),
        "despejo do repositório": json.dumps(
            {name: repr(value) for name, value in vars(store._state).items()}, default=repr
        ),
        "token em respostas": "".join(responses),
    }
    for name, text in surfaces.items():
        for secret in (sentinel, second_key):
            assert secret not in text, f"chave encontrada em: {name}"
            assert secret[:20] not in text, f"trecho da chave encontrado em: {name}"
    assert TOKEN not in surfaces["respostas HTTP"] and TOKEN not in surfaces["logs capturados"]


# ── 4.4.6: o assistente não é carregado quando não é usado ───────────────────────
def test_importing_the_api_or_serving_other_routes_does_not_load_the_llm_layer():
    import subprocess
    import sys

    code_ = (
        "import sys\n"
        "from pathlib import Path\n"
        "from fastapi.testclient import TestClient\n"
        "from artigo2md.api.app import create_app\n"
        "from artigo2md.api.settings import ApiSettings\n"
        "from fake_store import FakeStore\n"
        "app = create_app(ApiSettings.from_env({}, Path('/x-nao-existe')), store=FakeStore())\n"
        "with TestClient(app, base_url='http://127.0.0.1') as c:\n"
        "    assert c.get('/v1/projects').status_code == 200\n"
        "    assert c.get('/v1/assistant/settings').status_code == 503\n"
        "bad = [m for m in sys.modules if m.startswith('artigo2md.llm')]\n"
        "print(','.join(bad)); sys.exit(1 if bad else 0)\n"
    )
    proc = subprocess.run([sys.executable, "-c", code_], capture_output=True, text=True, cwd=Path(__file__).parent)
    assert proc.returncode == 0, proc.stdout + proc.stderr


# ── 4.5.5: roundtrip real, opt-in (stack ISOLADA; tarefa 13.6, dec-091) ──────────────────────────────────────────
# O roundtrip NUNCA usa a stack do operador, a chave do operador nem um provedor real:
#  - sobe um projeto Compose `artigo2md-it-<hex>` (guarda de tests/stack_isolation.py) com a imagem de tag própria e
#    porta de API livre (nunca a 8778 do operador); o token do app é gerado aqui e vai só ao `.env` da cópia de teste;
#  - a "chave" é uma string FALSA gerada na hora (nenhuma rota do roundtrip chama o provedor remoto: só guarda, lê e apaga a
#    credencial em memória) e a porta do Ollama aponta para uma porta sem ninguém ouvindo (a sonda dá `reachable: false`);
#  - qualquer parte que exija provedor real (Anthropic ou Ollama) é conferência MANUAL do operador, não deste teste.
ROUNDTRIP_NEEDS_STACK = pytest.mark.skipif(os.environ.get("ARTIGO2MD_STACK") != "1", reason="defina ARTIGO2MD_STACK=1 (Docker)")


def roundtrip_base_url(ports: dict) -> str:
    """URL da API de teste; recusa a porta do operador antes de qualquer conexão."""
    from stack_isolation import assert_no_operator_ports

    assert_no_operator_ports([ports["ARTIGO2MD_API_PORT"]])
    return f"http://127.0.0.1:{ports['ARTIGO2MD_API_PORT']}/v1/assistant"


@pytest.fixture(scope="module")
def isolated_assistant_stack(tmp_path_factory):
    import secrets

    from test_stack_integration import _free_port, launch_stack

    token = secrets.token_hex(24)  # token do app só desta execução; nunca o do operador
    extra = {"ARTIGO2MD_API_APP_TOKEN": token, "ARTIGO2MD_OLLAMA_PORT": str(_free_port())}
    with launch_stack(tmp_path_factory, extra_env=extra) as st:
        # sobe pelo Compose do projeto isolado (nunca up.sh); a imagem da API é a de tag própria, já construída
        up = st.dc("up", "--detach", "--wait", "--wait-timeout", "180", "--no-build", "--pull", "never")
        assert up.returncode == 0, st.show(up)
        yield st, token


@ROUNDTRIP_NEEDS_STACK
def test_real_stack_roundtrip_matches_the_contract_and_the_container_log_has_no_key(isolated_assistant_stack):
    import urllib.error
    import urllib.request

    st, token = isolated_assistant_stack
    base = roundtrip_base_url(st.ports)
    key = "sk-ant-api03-ROUNDTRIP-" + "x" * 24  # FALSA: não existe em nenhum provedor

    def call_real(method, path, body=None):
        req = urllib.request.Request(base + path, method=method, headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read())

    status, delivered = call_real("PUT", "/credential", {"api_key": key})
    assert status == 200 and set(delivered) == CREDENTIAL_FIELDS and key not in json.dumps(delivered)
    status, notice = call_real("GET", "/notice")
    assert status == 200 and set(notice) == NOTICE_FIELDS
    status, settings = call_real("GET", "/settings")
    assert status == 200 and set(settings) == SETTINGS_FIELDS
    status, availability = call_real("GET", "/availability")
    assert status == 200 and set(availability) == AVAILABILITY_FIELDS
    status, local = call_real("GET", "/local-provider")
    assert status == 200 and set(local) == {"reachable", "version", "models", "checked_at"}
    assert local["reachable"] is False  # porta do Ollama de teste sem ninguém ouvindo: nenhum provedor real foi contatado
    status, removed = call_real("DELETE", "/credential")
    assert status == 200 and removed["present"] is False
    logs = st.dc("logs", "--no-color", "api", timeout=60)  # `-p` do projeto ISOLADO (nunca o `artigo2md` do operador)
    assert key not in logs.stdout + logs.stderr and token not in logs.stdout + logs.stderr


# ── porta do Ollama configurada na API (llm-providers 8.4.1, dec-047) ──────────────────────────────────────────
@pytest.mark.parametrize("port_env,expected", [(None, "host.docker.internal:11434"), ("12345", "host.docker.internal:12345")])
def test_the_container_probe_uses_the_configured_ollama_port_and_a_fixed_host(store, port_env, expected):
    env = {"ARTIGO2MD_API_APP_TOKEN": TOKEN}
    if port_env is not None:
        env["ARTIGO2MD_OLLAMA_PORT"] = port_env
    settings = ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))
    server = FakeOllamaServer()
    with TestClient(create_app(settings, store=store, llm_client=server.client()), base_url="http://127.0.0.1") as c:
        body = c.get("/v1/assistant/local-provider", headers=AUTH).json()
    assert body["reachable"] is True
    assert server.hosts == {expected}


def test_an_invalid_ollama_port_in_the_environment_falls_back_to_11434_in_the_probe(store):
    settings = ApiSettings.from_env(
        {"ARTIGO2MD_API_APP_TOKEN": TOKEN, "ARTIGO2MD_OLLAMA_PORT": "evil.example:80"}, Path("/nonexistent-cwd-for-tests")
    )
    server = FakeOllamaServer()
    with TestClient(create_app(settings, store=store, llm_client=server.client()), base_url="http://127.0.0.1") as c:
        assert c.get("/v1/assistant/local-provider", headers=AUTH).json()["reachable"] is True
    assert server.hosts == {"host.docker.internal:11434"}
