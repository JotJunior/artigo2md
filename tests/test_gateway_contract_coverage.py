"""Cobertura do contrato externo do gateway e superfície negativa (chat-gateway, tarefas 8.1.3 e 8.1.1; FR-002, FR-026, SC-003, SC-010).

Compara as rotas REGISTRADAS no app do gateway com os títulos `##` de `gateway-external-http.md` no formato `` `MÉTODO /caminho` ``
(toda rota registrada precisa estar no contrato, e vice-versa) e prova que nenhuma rota de escrita, conversão, gestão, download,
proposta ou cancelamento existe, nem no gateway nem nas rotas internas da API. Sem Docker, sem banco, sem rede.
"""
from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from artigo2md.gateway.app import create_app
from artigo2md.gateway.config import EdgeConfig
from artigo2md.gateway.routes import router

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS = ROOT / "docs" / "specs" / "chat-gateway" / "contracts"
EXTERNAL = CONTRACTS / "gateway-external-http.md"
ENGINE = CONTRACTS / "gateway-engine-http.md"
CONFIG = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": "chave-interna-0123456789-ABCDEF", "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
HEADING = re.compile(r"^##\s+`(GET|POST|PUT|PATCH|DELETE)\s+(/\S+)`\s*$")
FORBIDDEN_WORDS = ("proposal", "cancel", "export", "download", "convert", "reprocess", "document", "job", "project", "token", "search", "index", "assistant")


def documented(source: Path = EXTERNAL) -> dict[tuple[str, str], bool]:
    """`(método, rota)` -> `True` quando a seção leva a marca `> **Implementada**`."""
    lines = source.read_text(encoding="utf-8").splitlines()
    found: dict[tuple[str, str], bool] = {}
    for index, line in enumerate(lines):
        match = HEADING.match(line)
        if match:
            following = next((item for item in lines[index + 1:] if item.strip()), "")
            found[(match.group(1), match.group(2))] = following.startswith("> **Implementada**")
    return found


def registered() -> set[tuple[str, str]]:
    return {(method, re.sub(r":\w+}", "}", route.path)) for route in router.routes for method in route.methods}


def test_registered_routes_are_exactly_the_headings_of_the_external_contract():
    assert registered() == set(documented())  # FR-026, SC-010: 100% rotas x contrato, nos dois sentidos
    assert len(registered()) == 5


def test_every_documented_route_is_marked_implemented():
    assert all(documented().values()), [route for route, mark in documented().items() if not mark]


def test_the_contract_no_longer_calls_itself_a_proposal():
    text = EXTERNAL.read_text(encoding="utf-8")
    assert "[PROPOSTA — a validar na implementação]" not in text
    assert "política de versão e de quebra" in text.lower() and "convivência mínima de 90 dias" in text and "ADITIVAS" in text  # 1.9.6, CHK066


def test_the_real_app_only_answers_the_documented_routes_and_everything_else_is_404():
    app = create_app(CONFIG, transport=httpx.MockTransport(lambda request: httpx.Response(500)))
    client = TestClient(app, raise_server_exceptions=False)
    auth = {"Authorization": "Bearer a2m_gw_" + "A" * 43}
    for method, path in [
        ("GET", "/v1/conversations"), ("DELETE", "/v1/conversations/1"), ("PATCH", "/v1/conversations/1"), ("PUT", "/v1/conversations/1/messages"),
        ("POST", "/v1/conversations/1/cancel"), ("POST", "/v1/conversations/1/proposals"), ("POST", "/v1/conversations/1/proposals/1/confirm"),
        ("POST", "/v1/projects"), ("POST", "/v1/documents"), ("POST", "/v1/convert"), ("POST", "/v1/jobs"), ("GET", "/v1/export"),
        ("GET", "/v1/documents/1/download"), ("GET", "/v1/gateway/tokens"), ("POST", "/v1/gateway/tokens"), ("GET", "/v1/gateway-engine/conversations/1"),
        ("GET", "/v1/search"), ("POST", "/v1/index"), ("GET", "/v1/assistant/settings"), ("GET", "/docs"), ("GET", "/openapi.json"),
    ]:
        response = client.request(method, path, headers=auth)
        assert response.status_code == 404 and response.json()["error"]["code"] == "not_found", (method, path)


def test_no_registered_gateway_route_has_a_write_conversion_management_or_download_shape():
    for method, path in registered():
        assert method in {"GET", "POST"}, (method, path)
        assert not any(word in path for word in FORBIDDEN_WORDS), path
        assert path == "/health" or path.startswith("/v1/conversations"), path
    assert {m for m, p in registered() if p == "/v1/conversations"} == {"POST"}  # não existe listar conversas


def test_the_internal_routes_have_no_write_conversion_or_proposal_route_either():
    """O gateway só alcança o que a API expõe em `/v1/gateway-engine`: o conjunto é o dos títulos do contrato interno e nada mais."""
    from artigo2md.api.routes.gateway_engine import router as engine_router

    paths = {(method, "/v1" + route.path) for route in engine_router.routes for method in route.methods}
    assert paths == set(documented(ENGINE)) and len(paths) == 5
    for method, path in paths:
        assert method in {"GET", "POST"} and "/proposals" not in path and "cancel" not in path, (method, path)
        assert path.startswith("/v1/gateway-engine/")


@pytest.mark.parametrize("name", ["gateway-external-http.md", "gateway-engine-http.md", "gateway-local-http.md"])
def test_every_contract_exists_and_has_no_pending_proposal_mark_on_a_route_section(name):
    text = (CONTRACTS / name).read_text(encoding="utf-8")
    sections = re.split(r"^## ", text, flags=re.MULTILINE)[1:]
    for section in sections:
        title = section.splitlines()[0]
        if HEADING.match("## " + title):
            assert "> **Proposta**" not in section, title
