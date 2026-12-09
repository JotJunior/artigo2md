"""Cliente da API do gateway (chat-gateway, tarefas 6.2.1 a 6.2.4; research D2, D9, D10; contrato externo "Códigos de erro
vindos da API"; contrato interno "Autorização").

A API é um servidor falso (`httpx.MockTransport`): nenhuma rede real. O que se confere é o que o cliente ENVIA (cabeçalhos
exatos, destino fixo), o que ele REPETE (só `GET` e só antes de qualquer resposta) e o que ele DEVOLVE (só os códigos do
contrato; o resto é `gateway_unavailable`, sem texto interno).
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys

import httpx
import pytest

from artigo2md.gateway.config import EdgeConfig
from artigo2md.gateway.upstream import UpstreamClient, UpstreamError, map_error

KEY = "chave-interna-0123456789-ABCDEF"
API_URL = "http://api:8000"
TOKEN = "a2m_gw_" + "A" * 43
INTERNAL_SECRET = "segredo-interno-do-motor-XYZ"
CONFIG = EdgeConfig.from_env({
    "ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": API_URL,
    "ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT": "1.5", "ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT": "2.5",
    "ARTIGO2MD_GATEWAY_UPSTREAM_STREAM_IDLE_TIMEOUT": "30",
})
# Cabeçalhos que o `httpx` acrescenta sozinho (nada vem do cliente externo).
HTTPX_DEFAULTS = {"accept-encoding", "connection", "user-agent", "content-length"}
SENT_BY_US = {"host", "authorization", "accept", "x-gateway-token", "x-gateway-origin", "content-type"}


class FakeApi:
    """Servidor falso: grava os pedidos e responde pelo `handler`."""

    def __init__(self, handler) -> None:
        self.requests: list[httpx.Request] = []
        self._handler = handler

    def __call__(self, request: httpx.Request):
        self.requests.append(request)
        return self._handler(request)


def make(handler, config: EdgeConfig = CONFIG) -> tuple[UpstreamClient, FakeApi]:
    fake = FakeApi(handler)
    return UpstreamClient(config, transport=httpx.MockTransport(fake)), fake


def ok(status: int = 200, body: dict | None = None, headers: dict | None = None):
    return lambda _: httpx.Response(status, json=body if body is not None else {"ok": True}, headers=headers)


def failing(status: int, code: str, message: str = INTERNAL_SECRET, headers: dict | None = None):
    return lambda _: httpx.Response(status, json={"error": {"code": code, "message": message}}, headers=headers)


def run(coro):
    return asyncio.run(coro)


async def get_conversation(client: UpstreamClient, **kwargs):
    return await client.get_conversation(token=TOKEN, origin=None, conversation_id=7, **kwargs)


def error_of(coro) -> UpstreamError:
    with pytest.raises(UpstreamError) as caught:
        run(coro)
    return caught.value


# ── 6.2.1 cabeçalhos e destino ──────────────────────────────────────────────────
def test_every_internal_route_sends_exact_headers_and_a_fixed_url():
    client, fake = make(lambda r: httpx.Response(201 if r.method == "POST" else 200, json={"ok": True}))

    async def go():
        await client.create_conversation(token=TOKEN, origin="203.0.113.9", project_id=3, title="Título ç")
        await client.get_conversation(token=TOKEN, origin="203.0.113.9", conversation_id=7)
        await client.list_messages(token=TOKEN, origin="203.0.113.9", conversation_id=7, limit=50, offset=5)

    run(go())
    assert [(r.method, str(r.url)) for r in fake.requests] == [
        ("POST", "http://api:8000/v1/gateway-engine/conversations"),
        ("GET", "http://api:8000/v1/gateway-engine/conversations/7"),
        ("GET", "http://api:8000/v1/gateway-engine/conversations/7/messages?limit=50&offset=5"),
    ]
    for request in fake.requests:
        names = {name.lower() for name in request.headers.keys()}
        assert names <= SENT_BY_US | HTTPX_DEFAULTS
        assert request.headers["host"] == "127.0.0.1"  # nunca `api:8000` nem o `Host` do cliente
        assert request.headers["authorization"] == f"Bearer {KEY}"
        assert request.headers["x-gateway-token"] == TOKEN
        assert request.headers["x-gateway-origin"] == "203.0.113.9"
        assert request.headers["accept"] == "application/json"
    assert fake.requests[0].headers["content-type"] == "application/json"
    assert json.loads(fake.requests[0].content) == {"project_id": 3, "title": "Título ç"}
    assert "content-type" not in fake.requests[1].headers


def test_the_stream_request_asks_for_sse_and_sends_the_question_as_json():
    client, fake = make(lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b""))
    stream = run(client.open_stream(token=TOKEN, origin=None, conversation_id=7, content="Qual o prazo?"))
    run(stream.aclose())
    request = fake.requests[0]
    assert (request.method, str(request.url)) == ("POST", "http://api:8000/v1/gateway-engine/conversations/7/messages")
    assert request.headers["accept"] == "text/event-stream"
    assert request.headers["host"] == "127.0.0.1" and request.headers["authorization"] == f"Bearer {KEY}"
    assert "x-gateway-origin" not in request.headers  # sem origem válida, o cabeçalho nem existe
    assert json.loads(request.content) == {"content": "Qual o prazo?"}


def test_access_records_go_without_the_gateway_token_and_with_the_internal_key_only():
    client, fake = make(lambda r: httpx.Response(204))
    assert run(client.send_access_records([{"outcome": "route_not_found"}])) is True
    request = fake.requests[0]
    assert str(request.url) == "http://api:8000/v1/gateway-engine/access-records"
    assert "x-gateway-token" not in request.headers and request.headers["authorization"] == f"Bearer {KEY}"
    assert json.loads(request.content) == {"records": [{"outcome": "route_not_found"}]}


@pytest.mark.parametrize("origin", ["", None, "nao-e-ip", "999.1.1.1", "1.2.3.4, 5.6.7.8", "1.2.3.4\r\nHost: evil", "fe80::1%eth0", "a" * 500])
def test_an_origin_that_is_not_an_ip_is_never_sent(origin):
    client, fake = make(ok())
    run(get_conversation(client)) if origin is None else run(client.get_conversation(token=TOKEN, origin=origin, conversation_id=7))
    assert "x-gateway-origin" not in fake.requests[0].headers


def test_a_valid_ipv6_origin_is_sent_normalized():
    client, fake = make(ok())
    run(client.get_conversation(token=TOKEN, origin="2001:DB8::1", conversation_id=7))
    assert fake.requests[0].headers["x-gateway-origin"] == "2001:db8::1"


@pytest.mark.parametrize("token", ["", "a b", "a2m_gw_x\r\nX-Evil: 1", "a2m_gw_ç", "x" * 201])
def test_a_token_that_cannot_be_a_header_value_is_refused_before_any_request(token):
    client, fake = make(ok())
    with pytest.raises(ValueError):
        run(client.get_conversation(token=token, origin=None, conversation_id=7))
    assert fake.requests == []


@pytest.mark.parametrize("bad", ["7", "7/../../x", 0, -1, True, 1.5, None])
def test_ids_are_positive_integers_only_so_no_request_field_can_change_the_destination(bad):
    client, fake = make(ok())
    with pytest.raises(ValueError):
        run(client.get_conversation(token=TOKEN, origin=None, conversation_id=bad))
    with pytest.raises(ValueError):
        run(client.create_conversation(token=TOKEN, origin=None, project_id=bad, title=None))
    assert fake.requests == []


def test_no_client_value_changes_scheme_host_or_path_of_the_call():
    hostile = "http://evil.test/../../v1/x?y=1#z"
    client, fake = make(lambda r: httpx.Response(201 if r.method == "POST" else 200, json={"ok": True}))
    run(client.create_conversation(token=TOKEN, origin="198.51.100.1", project_id=1, title=hostile))
    run(client.list_messages(token=TOKEN, origin=None, conversation_id=2, limit=10, offset=0))
    assert {(r.url.scheme, r.url.host, r.url.port) for r in fake.requests} == {("http", "api", 8000)}
    assert fake.requests[0].url.path == "/v1/gateway-engine/conversations" and fake.requests[0].url.query == b""
    assert json.loads(fake.requests[0].content)["title"] == hostile  # só como dado do corpo


def test_the_client_never_follows_a_redirect_nor_reads_proxy_environment(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://proxy-do-ambiente:3128")
    client, fake = make(lambda r: httpx.Response(307, headers={"location": "http://evil.test/"}))
    error = error_of(get_conversation(client))
    assert error.code == "gateway_unavailable"
    assert len(fake.requests) == 1
    assert client._client._trust_env is False and client._client.follow_redirects is False


def test_the_engine_key_never_appears_in_repr_or_in_an_error():
    client, _ = make(failing(401, "gateway_engine_key_invalid"))
    error = error_of(get_conversation(client))
    assert KEY not in repr(error) and KEY not in str(error) and KEY not in repr(CONFIG)


# ── 6.2.2 tempos limite e nova tentativa ────────────────────────────────────────
def test_the_timeouts_of_the_config_are_applied_per_request():
    client, fake = make(lambda r: httpx.Response(200, json={}))
    run(get_conversation(client))
    assert fake.requests[0].extensions["timeout"] == {"connect": 1.5, "read": 2.5, "write": 2.5, "pool": 1.5}


def test_the_stream_uses_the_idle_timeout_for_chunks_and_the_read_timeout_until_the_headers():
    client, fake = make(lambda r: httpx.Response(200, headers={"content-type": "text/event-stream"}, content=b""))
    run(client.open_stream(token=TOKEN, origin=None, conversation_id=7, content="x"))
    assert fake.requests[0].extensions["timeout"]["read"] == 30  # 3 x keep-alive (configurado)

    config = EdgeConfig.from_env({
        "ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": API_URL,
        "ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT": "0.05", "ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT": "0.05"})

    async def never_answers(request: httpx.Request):
        await asyncio.sleep(5)
        return httpx.Response(200)

    slow = UpstreamClient(config, transport=httpx.MockTransport(never_answers))
    error = error_of(slow.open_stream(token=TOKEN, origin=None, conversation_id=7, content="x"))
    assert (error.code, error.status) == ("gateway_unavailable", 503)


def test_a_get_is_retried_once_when_the_connection_fails_before_any_response():
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            raise httpx.ConnectError("sem rota")
        return httpx.Response(200, json={"id": 7})

    client, _ = make(handler)
    assert run(get_conversation(client)) == {"id": 7}
    assert len(calls) == 2


def test_a_get_gives_up_after_one_retry_and_a_connect_timeout_counts_as_a_connection_failure():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ConnectTimeout("lento")

    client, _ = make(handler)
    assert error_of(get_conversation(client)).code == "gateway_unavailable"
    assert len(calls) == 2


def test_a_get_is_not_retried_after_the_request_went_out():
    calls = []

    def handler(request):
        calls.append(request)
        raise httpx.ReadTimeout("sem resposta")

    client, _ = make(handler)
    assert error_of(get_conversation(client)).code == "gateway_unavailable"
    assert len(calls) == 1


@pytest.mark.parametrize("failure", [httpx.ConnectError("x"), httpx.ConnectTimeout("x"), httpx.ReadTimeout("x"), httpx.RemoteProtocolError("x")])
def test_a_post_is_never_retried(failure):
    calls = []

    def handler(request):
        calls.append(request)
        raise failure

    client, _ = make(handler)
    assert error_of(client.create_conversation(token=TOKEN, origin=None, project_id=1, title=None)).code == "gateway_unavailable"
    assert error_of(client.open_stream(token=TOKEN, origin=None, conversation_id=1, content="x")).code == "gateway_unavailable"
    assert run(client.send_access_records([])) is False
    assert len(calls) == 3  # uma tentativa por chamada


# ── 6.2.3 mapeamento de erros ───────────────────────────────────────────────────
PASSING = [
    (401, "gateway_token_invalid"), (403, "gateway_project_not_allowed"), (403, "gateway_cost_cap_reached"),
    (403, "gateway_unpriced_limit_reached"), (429, "gateway_rate_limited"), (429, "gateway_generation_limit"),
    (400, "invalid_request"), (404, "not_found"), (409, "conversation_busy"), (409, "project_archived"),
    (422, "validation_failed"), (503, "assistant_unavailable"),
]


@pytest.mark.parametrize(("status", "code"), PASSING)
def test_codes_of_the_contract_pass_with_the_same_status(status, code):
    client, _ = make(failing(status, code, headers={"Retry-After": "7"} if code == "gateway_rate_limited" else None))
    error = error_of(get_conversation(client))
    assert (error.code, error.status) == (code, status)
    body = json.loads(error.response().body)
    assert INTERNAL_SECRET not in json.dumps(body) or code in {"validation_failed", "assistant_unavailable"}
    assert set(body) == {"error"} and set(body["error"]) == {"code", "message"}


def test_only_the_rate_limit_carries_retry_after_and_only_a_sane_value():
    client, _ = make(failing(429, "gateway_rate_limited", headers={"Retry-After": "12"}))
    error = error_of(get_conversation(client))
    assert error.retry_after == 12 and error.response().headers["retry-after"] == "12"

    for bad in ("0", "-3", "abc", "1.5", "99999999", ""):
        client, _ = make(failing(429, "gateway_rate_limited", headers={"Retry-After": bad}))
        assert error_of(get_conversation(client)).retry_after is None, bad

    client, _ = make(failing(429, "gateway_generation_limit", headers={"Retry-After": "9"}))
    error = error_of(get_conversation(client))
    assert error.retry_after is None and "retry-after" not in error.response().headers


@pytest.mark.parametrize(("status", "code"), [
    (401, "gateway_engine_key_invalid"), (503, "gateway_not_configured"), (503, "database_unavailable"),
    (500, "internal_error"), (502, "bad_gateway"), (500, "codigo_que_nao_existe"), (418, "teapot"),
    (401, "app_token_invalid"), (500, "gateway_token_invalid"), (404, "gateway_token_invalid"),
    (403, "origin_not_allowed"), (413, "payload_too_large"), (415, "unsupported_media_type"),
])
def test_everything_else_becomes_one_gateway_unavailable_without_internal_text(status, code):
    client, _ = make(failing(status, code, message=INTERNAL_SECRET))
    error = error_of(get_conversation(client))
    body = error.response().body.decode()
    assert (error.code, error.status) == ("gateway_unavailable", 503)
    assert INTERNAL_SECRET not in body and code not in body
    assert json.loads(body) == {"error": {"code": "gateway_unavailable", "message": "O serviço de conversa não está disponível agora."}}


@pytest.mark.parametrize("body", [b"", b"<html>erro</html>", b"[1,2]", b'{"error": "texto"}', b'{"error": {"code": 5}}', b"\xff\xfe"])
def test_an_error_body_out_of_shape_is_unavailable(body):
    client, _ = make(lambda r: httpx.Response(500, content=body))
    assert error_of(get_conversation(client)).code == "gateway_unavailable"
    client, _ = make(lambda r: httpx.Response(404, content=body))  # nem o status 404 basta: sem `not_found` no corpo
    assert error_of(get_conversation(client)).code == "gateway_unavailable"


def test_the_internal_code_goes_only_to_the_log_and_only_in_a_safe_shape(caplog):
    caplog.set_level("WARNING", logger="artigo2md.gateway")
    client, _ = make(failing(401, "gateway_engine_key_invalid"))
    error_of(get_conversation(client))
    assert "gateway_engine_key_invalid" in caplog.text and INTERNAL_SECRET not in caplog.text and KEY not in caplog.text and TOKEN not in caplog.text
    caplog.clear()
    error = map_error(500, json.dumps({"error": {"code": "x\nINJETADO " + INTERNAL_SECRET}}).encode(), httpx.Headers())
    assert error.internal is None and "INJETADO" not in caplog.text and INTERNAL_SECRET not in caplog.text


def test_messages_from_the_api_pass_only_for_the_two_codes_that_carry_a_reason():
    client, _ = make(failing(422, "validation_failed", message="O campo content é obrigatório."))
    assert json.loads(error_of(get_conversation(client)).response().body)["error"]["message"] == "O campo content é obrigatório."
    client, _ = make(failing(503, "assistant_unavailable", message="Defina a chave do provedor nas configurações."))
    assert json.loads(error_of(get_conversation(client)).response().body)["error"]["message"] == "Defina a chave do provedor nas configurações."
    # texto do motor em código de mensagem fixa nunca passa
    for status, code in ((409, "project_archived"), (409, "conversation_busy"), (404, "not_found"), (400, "invalid_request"), (401, "gateway_token_invalid")):
        client, _ = make(failing(status, code, message=INTERNAL_SECRET))
        assert INTERNAL_SECRET not in error_of(get_conversation(client)).response().body.decode()


@pytest.mark.parametrize("message", ["", "   ", "x" * 301, "linha\nquebrada", "\x00nulo", 7, None])
def test_a_variable_message_that_is_not_a_short_printable_text_falls_back_to_the_fixed_one(message):
    client, _ = make(lambda r: httpx.Response(422, json={"error": {"code": "validation_failed", "message": message}}))
    error = error_of(get_conversation(client))
    assert error.code == "validation_failed"
    assert json.loads(error.response().body)["error"]["message"] == "Algum valor está fora do domínio aceito."


def test_a_success_with_the_wrong_status_or_body_is_unavailable():
    for handler in (ok(200), ):  # create espera 201
        client, _ = make(handler)
        assert error_of(client.create_conversation(token=TOKEN, origin=None, project_id=1, title=None)).code == "gateway_unavailable"
    for response in (httpx.Response(200, content=b"nao e json"), httpx.Response(200, json=[1])):
        client, _ = make(lambda r, response=response: response)
        assert error_of(get_conversation(client)).code == "gateway_unavailable"


def test_a_dead_api_is_gateway_unavailable_for_every_route(caplog):
    caplog.set_level("WARNING", logger="artigo2md.gateway")

    def handler(request):
        raise httpx.ConnectError(f"recusada por {INTERNAL_SECRET}")

    client, _ = make(handler)
    assert error_of(get_conversation(client)).code == "gateway_unavailable"
    assert error_of(client.list_messages(token=TOKEN, origin=None, conversation_id=1, limit=1, offset=0)).code == "gateway_unavailable"
    assert error_of(client.create_conversation(token=TOKEN, origin=None, project_id=1, title=None)).code == "gateway_unavailable"
    assert error_of(client.open_stream(token=TOKEN, origin=None, conversation_id=1, content="x")).code == "gateway_unavailable"
    assert INTERNAL_SECRET not in caplog.text  # só o tipo da exceção vai ao log


# ── fluxo SSE ───────────────────────────────────────────────────────────────────
def test_the_stream_hands_over_lines_and_close_releases_the_connection():
    payload = b"event: message_started\ndata: {\"a\": 1}\n\n: keep-alive\n\n"
    client, _ = make(lambda r: httpx.Response(200, headers={"content-type": "text/event-stream; charset=utf-8"}, content=payload))

    async def go():
        stream = await client.open_stream(token=TOKEN, origin=None, conversation_id=7, content="x")
        try:
            return [line async for line in stream.aiter_lines()]
        finally:
            await stream.aclose()

    assert run(go()) == ["event: message_started", 'data: {"a": 1}', "", ": keep-alive", ""]


@pytest.mark.parametrize(("status", "code"), PASSING[:6])
def test_a_refusal_before_the_first_frame_is_a_normal_error(status, code):
    client, _ = make(failing(status, code))
    error = error_of(client.open_stream(token=TOKEN, origin=None, conversation_id=7, content="x"))
    assert (error.code, error.status) == (code, status)


def test_a_stream_that_is_not_event_stream_is_unavailable():
    client, _ = make(lambda r: httpx.Response(200, json={"ok": True}))
    assert error_of(client.open_stream(token=TOKEN, origin=None, conversation_id=7, content="x")).code == "gateway_unavailable"


# ── relato de acessos ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("status", [200, 400, 401, 422, 500, 503])
def test_access_records_only_succeed_with_204_and_never_raise(status):
    client, _ = make(lambda r: httpx.Response(status))
    assert run(client.send_access_records([{"outcome": "invalid_request"}])) is False


def test_access_records_with_an_unserializable_batch_return_false_without_raising():
    client, fake = make(lambda r: httpx.Response(204))
    assert run(client.send_access_records([{"outcome": object()}])) is False
    assert fake.requests == []


# ── isolamento ──────────────────────────────────────────────────────────────────
def test_importing_the_upstream_client_pulls_no_api_store_llm_or_database_package():
    code = (
        "import sys, artigo2md.gateway.upstream;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
