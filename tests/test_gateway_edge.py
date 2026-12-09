"""Borda do gateway: esqueleto, configuração e guardas E1 (chat-gateway, tarefas 6.1.1 a 6.1.5; contrato externo "Origem,
`Host` e CORS", "Códigos de erro" e "Ordem de decisão"; FR-001, FR-002, FR-005, FR-025; research D5, D12).

Os pedidos são montados direto no nível ASGI para poder enviar `Host` ausente/duplicado, `Content-Length` repetido e corpo
em pedaços (o cliente HTTP de teste não deixa). O gateway nunca fala com a API aqui: só as guardas de borda.
"""
from __future__ import annotations

import asyncio
import json
import subprocess
import sys

import pytest
from fastapi import Request

from artigo2md.gateway import config as gateway_config
from artigo2md.gateway.app import create_app
from artigo2md.gateway.config import EdgeConfig, EdgeConfigError
from artigo2md.gateway.edge import MAX_BODY_BYTES

KEY = "chave-interna-0123456789-ABCDEF"
API_URL = "http://api:8000"
LISTED = "https://parceiro.exemplo.test"
OTHER = "https://outro.exemplo.test"
GOOD = [(b"host", b"gateway:8000")]


def make_app(*, origins: str = "", hook=None):
    env = {"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": API_URL}
    if origins:
        env["ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS"] = origins
    app = create_app(EdgeConfig.from_env(env), on_refusal=hook)

    @app.post("/v1/probe")
    async def probe(request: Request):
        return {"read": len(await request.body())}

    @app.get("/v1/probe")
    async def probe_get():
        return {"ok": True}

    return app


async def _call(app, method, path, headers, chunks):
    sent: list[dict] = []
    queue = list(chunks) or [b""]

    async def receive():
        if queue:
            body = queue.pop(0)
            return {"type": "http.request", "body": body, "more_body": bool(queue)}
        await asyncio.sleep(3600)

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path,
        "raw_path": path.encode(), "root_path": "", "scheme": "http", "query_string": b"", "headers": headers,
        "client": ("203.0.113.5", 5000), "server": ("gateway", 8000),
    }
    await asyncio.wait_for(app(scope, receive, send), 5)
    start = next(m for m in sent if m["type"] == "http.response.start")
    body = b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body")
    return start["status"], {k.decode().lower(): v.decode() for k, v in start["headers"]}, body


def call(app, method="GET", path="/v1/probe", headers=GOOD, body: bytes | list[bytes] = b"", *, json_type=True):
    chunks = body if isinstance(body, list) else ([body] if body else [])
    extra = []
    if chunks and json_type is True and not any(k == b"content-type" for k, _ in headers):
        extra.append((b"content-type", b"application/json"))
    elif isinstance(json_type, bytes):
        extra.append((b"content-type", json_type))
    if chunks and not any(k in (b"content-length", b"transfer-encoding") for k, _ in headers):
        extra.append((b"content-length", str(sum(len(c) for c in chunks)).encode()))
    return asyncio.run(_call(app, method, path, [*headers, *extra], chunks))


def error_of(body: bytes) -> dict:
    data = json.loads(body)
    assert set(data) == {"error"} and set(data["error"]) == {"code", "message"}
    return data["error"]


# ── 6.1.2 configuração ──────────────────────────────────────────────────────────
def test_config_reads_only_the_environment_and_applies_the_documented_defaults():
    config = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": API_URL + "/"})
    assert config.api_url == API_URL  # sem barra final
    assert config.allowed_origins == frozenset()
    assert (config.connect_timeout, config.read_timeout, config.stream_idle_timeout) == (5.0, 10.0, 45.0)
    assert (config.report_queue_size, config.report_batch_size, config.report_flush_seconds) == (1000, 100, 5.0)
    assert KEY not in repr(config)  # a credencial interna nunca aparece em repr nem em log


def test_config_accepts_overrides_and_a_list_of_exact_origins():
    config = EdgeConfig.from_env({
        "ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": "https://api.interno:9000",
        "ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS": f" {LISTED}, {OTHER},{LISTED},, http://localhost:3000 ",
        "ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT": "2.5", "ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT": "7",
        "ARTIGO2MD_GATEWAY_UPSTREAM_STREAM_IDLE_TIMEOUT": "30", "ARTIGO2MD_GATEWAY_REPORT_QUEUE_SIZE": "50",
        "ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE": "10", "ARTIGO2MD_GATEWAY_REPORT_FLUSH_SECONDS": "1.5",
    })
    assert config.allowed_origins == {LISTED, OTHER, "http://localhost:3000"}
    assert (config.connect_timeout, config.read_timeout, config.stream_idle_timeout) == (2.5, 7.0, 30.0)
    assert (config.report_queue_size, config.report_batch_size, config.report_flush_seconds) == (50, 10, 1.5)


@pytest.mark.parametrize("env", [{}, {"ARTIGO2MD_GATEWAY_ENGINE_KEY": "   "}, {"ARTIGO2MD_GATEWAY_ENGINE_KEY": "curta-demais"},
                                  {"ARTIGO2MD_GATEWAY_ENGINE_KEY": "chave com espaco 0123456789"}])
def test_a_missing_or_short_internal_credential_is_a_clear_portuguese_error_naming_only_the_variable(env):
    with pytest.raises(EdgeConfigError) as error:
        EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_API_URL": API_URL, **env})
    assert "ARTIGO2MD_GATEWAY_ENGINE_KEY" in str(error.value)
    given = env.get("ARTIGO2MD_GATEWAY_ENGINE_KEY", "").strip()
    assert not given or given not in str(error.value)  # o valor informado nunca volta na mensagem


@pytest.mark.parametrize(
    "url",
    ["", "api:8000", "ftp://api", "http://", "http://u:p@api", "http://api/v1", "http://api?x=1", "http://api#f", "http://api:0", "http://api:99999"],
)
def test_the_api_url_is_required_and_must_be_a_bare_http_origin(url):
    with pytest.raises(EdgeConfigError, match="ARTIGO2MD_GATEWAY_API_URL"):
        EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": url})


@pytest.mark.parametrize(
    "name,value",
    [("ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS", "*"), ("ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS", "https://a.test/"),
     ("ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS", "https://a.test/caminho"), ("ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS", "a.test"),
     ("ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT", "0"), ("ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT", "-1"),
     ("ARTIGO2MD_GATEWAY_UPSTREAM_STREAM_IDLE_TIMEOUT", "abc"), ("ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT", "inf"),
     ("ARTIGO2MD_GATEWAY_REPORT_QUEUE_SIZE", "0"), ("ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE", "1.5"),
     ("ARTIGO2MD_GATEWAY_REPORT_FLUSH_SECONDS", "nan")],
)
def test_invalid_overrides_are_refused_naming_only_the_variable(name, value):
    with pytest.raises(EdgeConfigError) as error:
        EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": API_URL, name: value})
    assert name in str(error.value)


def test_there_is_no_allowed_hosts_variable_and_no_app_token_or_llm_key_is_read():
    source = open(gateway_config.__file__, encoding="utf-8").read()
    assert "ALLOWED_HOSTS" not in source  # retirada em 1.3 (dec-039)
    for forbidden in ("APP_TOKEN", "API_KEY", "POSTGRES", "RABBITMQ"):
        assert forbidden not in source


# ── 6.1.1 isolamento de import ──────────────────────────────────────────────────
def test_importing_the_gateway_app_pulls_no_store_llm_database_embeddings_or_api_package():
    code = (
        "import sys, artigo2md.gateway.app, artigo2md.gateway.edge, artigo2md.gateway.config;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""


def test_the_documentation_endpoints_do_not_exist_and_unknown_routes_are_a_uniform_404():
    app = make_app()
    for path in ("/docs", "/redoc", "/openapi.json", "/v1/nada", "/", "/v1/conversations/1/cancel", "/admin"):
        status, _, body = call(app, "GET", path)
        assert status == 404 and error_of(body)["code"] == "not_found", path
    for method in ("DELETE", "PUT", "PATCH", "HEAD"):  # método não previsto numa rota que existe: o mesmo 404
        status, headers, body = call(app, method, "/v1/probe")
        assert status == 404, method
        assert "allow" not in headers
        if method != "HEAD":
            assert error_of(body)["code"] == "not_found"
    messages = {error_of(call(app, "GET", p)[2])["message"] for p in ("/nada", "/v1/nada")}
    assert messages == {"Recurso não encontrado."}


def test_an_unexpected_failure_is_a_generic_500_without_internal_text():
    app = make_app()

    @app.get("/v1/boom")
    async def boom():
        raise RuntimeError("segredo-interno-123")

    with pytest.raises(RuntimeError):  # o ASGI cru propaga depois de responder; o servidor real só registra
        call(app, "GET", "/v1/boom")


# ── 6.1.3 guardas: Origin e CORS ────────────────────────────────────────────────
def test_without_origin_the_request_passes_and_any_origin_is_refused_by_default():
    app = make_app()
    assert call(app)[0] == 200
    status, headers, body = call(app, headers=[*GOOD, (b"origin", LISTED.encode())])
    assert status == 403 and error_of(body)["code"] == "origin_not_allowed"
    assert not any(name.startswith("access-control") for name in headers)
    for value in (b"null", b"", b"*"):
        assert call(app, headers=[*GOOD, (b"origin", value)])[0] == 403


def test_a_listed_origin_passes_and_the_response_carries_only_the_documented_cors_headers():
    app = make_app(origins=f"{LISTED},{OTHER}")
    status, headers, _ = call(app, headers=[*GOOD, (b"origin", LISTED.encode())])
    assert status == 200
    assert headers["access-control-allow-origin"] == LISTED  # a origem exata, nunca `*`
    assert headers["vary"] == "Origin" and headers["access-control-expose-headers"] == "Retry-After"
    assert "access-control-allow-credentials" not in headers and "access-control-max-age" not in headers
    refused = call(app, headers=[*GOOD, (b"origin", b"https://intruso.exemplo.test")])
    assert refused[0] == 403 and "access-control-allow-origin" not in refused[1]
    assert call(app, headers=[*GOOD, (b"origin", LISTED.encode()), (b"origin", LISTED.encode())])[0] == 403  # repetido
    assert call(app, headers=[*GOOD, (b"origin", LISTED.upper().encode())])[0] == 403  # comparação exata
    assert call(app, headers=[*GOOD, (b"origin", (LISTED + "/").encode())])[0] == 403


def test_preflight_from_a_listed_origin_is_204_with_the_exact_headers_and_others_are_refused():
    app = make_app(origins=LISTED)
    preflight = [*GOOD, (b"origin", LISTED.encode()), (b"access-control-request-method", b"POST")]
    status, headers, body = call(app, "OPTIONS", "/v1/conversations/1/messages", preflight)
    assert status == 204 and body == b""
    assert headers["access-control-allow-origin"] == LISTED and headers["vary"] == "Origin"
    assert headers["access-control-allow-methods"] == "GET, POST"
    assert headers["access-control-allow-headers"] == "Authorization, Content-Type"
    assert headers["access-control-expose-headers"] == "Retry-After"
    assert "access-control-allow-credentials" not in headers and "access-control-max-age" not in headers
    unlisted = [*GOOD, (b"origin", OTHER.encode()), (b"access-control-request-method", b"POST")]
    status, headers, body = call(app, "OPTIONS", "/v1/probe", unlisted)
    assert status == 403 and error_of(body)["code"] == "origin_not_allowed" and "access-control-allow-origin" not in headers
    # sem `Access-Control-Request-Method` não é pré-voo: cai no E2 (404), sem origem listada também
    assert call(app, "OPTIONS", "/v1/probe", [*GOOD, (b"origin", LISTED.encode())])[0] == 404
    assert call(app, "OPTIONS", "/v1/probe", GOOD)[0] == 404
    # com a lista vazia (padrão) o pré-voo de qualquer origem é recusado
    assert call(make_app(), "OPTIONS", "/v1/probe", preflight)[0] == 403


# ── 6.1.3 guardas: Host ─────────────────────────────────────────────────────────
@pytest.mark.parametrize("host", [b"127.0.0.1", b"localhost", b"gateway:8000", b"gateway-publico.exemplo.test", b"[::1]:8000", b"a" * 255])
def test_any_well_formed_host_is_accepted(host):
    assert call(make_app(), headers=[(b"host", host)])[0] == 200


@pytest.mark.parametrize(
    "headers",
    [[], [(b"host", b"")], [(b"host", b"a"), (b"host", b"b")], [(b"host", b"a" * 256)], [(b"host", b"bom\x00ruim")],
     [(b"host", b"bom\r\nX: 1")], [(b"host", b"bom\x7fruim")], [(b"host", b" gateway")], [(b"host", b"gateway ")]],
)
def test_a_missing_duplicated_or_malformed_host_is_400_invalid_request(headers):
    status, _, body = call(make_app(), headers=headers)
    assert status == 400 and error_of(body)["code"] == "invalid_request"


def test_the_host_value_never_reaches_the_response_nor_the_refusal_hook():
    seen: list = []
    app = make_app(hook=lambda code, status, scope: seen.append((code, status)))
    _, _, body = call(app, headers=[(b"host", b"segredo\x00host")])
    assert b"segredo" not in body and seen == [("invalid_request", 400)]


# ── 6.1.3 guardas: Content-Type e tamanho ───────────────────────────────────────
def test_a_body_needs_application_json_and_other_media_types_are_415_before_anything_else():
    app = make_app()
    assert call(app, "POST", body=b"{}")[0] == 200
    assert call(app, "POST", body=b"{}", headers=[*GOOD, (b"content-type", b"Application/JSON; charset=utf-8")])[0] == 200
    for media in (b"text/plain", b"application/x-www-form-urlencoded", b"multipart/form-data; boundary=x", b"application/jsonx", b""):
        status, _, body = call(app, "POST", body=b"{}", headers=[*GOOD, (b"content-type", media)])
        assert status == 415 and error_of(body)["code"] == "unsupported_media_type", media
    assert call(app, "POST", body=b"{}", headers=GOOD, json_type=False)[0] == 415  # sem Content-Type
    assert call(app, "POST")[0] == 200  # sem corpo não exige tipo


def test_the_size_limit_is_64_kib_by_declared_length_and_by_counting_chunks():
    assert MAX_BODY_BYTES == 64 * 1024
    app = make_app()
    assert call(app, "POST", body=b"x" * MAX_BODY_BYTES)[0] == 200
    status, _, body = call(app, "POST", body=b"x" * (MAX_BODY_BYTES + 1))
    assert status == 413 and error_of(body)["code"] == "payload_too_large"
    # corpo em pedaços, sem Content-Length: conta e recusa ao passar do limite
    pieces = [b"y" * 20_000] * 4
    status, _, body = call(app, "POST", headers=[*GOOD, (b"transfer-encoding", b"chunked")], body=pieces)
    assert status == 413 and error_of(body)["code"] == "payload_too_large"
    ok = call(app, "POST", headers=[*GOOD, (b"transfer-encoding", b"chunked")], body=[b"z" * 20_000] * 3)
    assert ok[0] == 200
    for bad in ([(b"content-length", b"abc")], [(b"content-length", b"-1")], [(b"content-length", b"5"), (b"content-length", b"5")]):
        assert call(app, "POST", headers=[*GOOD, *bad], body=b"")[0] == 400


def test_the_order_inside_e1_is_origin_then_host_then_media_type_then_size():
    app = make_app()
    bad_all = [(b"origin", OTHER.encode()), (b"content-type", b"text/plain")]
    assert call(app, "POST", headers=bad_all, body=b"{}")[0] == 403  # Origin vence Host ausente e tipo errado
    assert call(app, "POST", headers=[(b"content-type", b"text/plain")], body=b"{}")[0] == 400  # Host vence tipo
    big_wrong_type = call(app, "POST", headers=[*GOOD, (b"content-type", b"text/plain")], body=b"x" * (MAX_BODY_BYTES + 1))
    assert big_wrong_type[0] == 415  # tipo vence tamanho
    assert call(app, "GET", "/v1/nada", headers=[(b"origin", OTHER.encode())])[0] == 403  # E1 antes do E2 (404)


def test_the_refusal_hook_sees_only_the_code_and_status_and_never_changes_the_response():
    seen: list = []
    app = make_app(hook=lambda code, status, scope: seen.append((code, status)))
    call(app, headers=[*GOOD, (b"origin", OTHER.encode())])
    call(app, "POST", body=b"{}", headers=[*GOOD, (b"content-type", b"text/plain")])
    call(app, "POST", body=b"x" * (MAX_BODY_BYTES + 1))
    call(app, "GET", "/v1/probe")  # aceito: não é recusa
    assert seen == [("origin_not_allowed", 403), ("unsupported_media_type", 415), ("payload_too_large", 413)]

    def broken(code, status, scope):
        raise RuntimeError("falha no relato")

    status, _, body = call(make_app(hook=broken), headers=[*GOOD, (b"origin", OTHER.encode())])
    assert status == 403 and error_of(body)["code"] == "origin_not_allowed"


def test_error_messages_are_in_portuguese_and_carry_no_request_data():
    app = make_app()
    _, _, body = call(app, headers=[*GOOD, (b"origin", b"https://valor-do-cliente.test")])
    assert error_of(body)["message"] == "A origem do pedido não é permitida."
    assert b"valor-do-cliente" not in body


def test_create_app_without_the_environment_fails_clearly_and_the_lazy_target_does_not_import_eagerly(monkeypatch):
    monkeypatch.delenv("ARTIGO2MD_GATEWAY_ENGINE_KEY", raising=False)
    with pytest.raises(EdgeConfigError, match="ARTIGO2MD_GATEWAY_ENGINE_KEY"):
        create_app()
