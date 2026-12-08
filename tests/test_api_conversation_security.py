"""Autorização e higiene de log das rotas `/v1/conversations` (chat-engine, tarefa 6.5; contracts/chat-http.md,
"Autorização"; FR-027, FR-028, SC-009).

Mesma matriz de `tests/test_api_assistant.py`: sem token, token errado, `Origin` em escrita e API sem token configurado.
Nenhuma recusa grava, executa ou envia algo ao provedor; o token e o conteúdo da conversa nunca chegam ao log.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

import pytest
from fake_llm import FakeProvider
from fake_store import FakeStore
from fastapi.testclient import TestClient
from llm_support import KEY
from test_chat_read_tools import World

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import TextDelta, ToolCall

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def make_settings(token: str | None = TOKEN) -> ApiSettings:
    env = {"ARTIGO2MD_API_APP_TOKEN": token} if token is not None else {}
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def client(store):
    with TestClient(create_app(make_settings(), store=store), base_url="http://127.0.0.1") as c:
        yield c


ROUTES = [
    ("GET", "/v1/conversations", None),
    ("GET", "/v1/conversations/1", None),
    ("GET", "/v1/conversations/1/messages", None),
    ("POST", "/v1/conversations", {"title": "x"}),
    ("DELETE", "/v1/conversations/1", None),
    ("POST", "/v1/conversations/1/messages", {"content": "pergunta"}),
    ("POST", "/v1/conversations/1/cancel", None),
    ("POST", "/v1/conversations/1/proposals/1/confirm", None),
    ("POST", "/v1/conversations/1/proposals/1/decline", None),
]
WRITES = [r for r in ROUTES if r[0] != "GET"]


def call(client, method, path, body, headers):
    if body is None:
        return client.request(method, path, headers=headers)
    return client.request(method, path, json=body, headers=headers)


def code(response):
    return response.json()["error"]["code"]


def test_the_matrix_has_one_entry_per_registered_conversation_route(client):
    from test_api_contract_coverage import registered_routes

    registered = {(m, p) for m, p in registered_routes(client.app) if p.startswith("/v1/conversations")}
    assert len(registered) == len(ROUTES) == 9


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_every_route_refuses_missing_and_wrong_token_with_401(client, store, method, path, body):
    for headers in ({}, {"Authorization": "Bearer errado"}, {"Authorization": TOKEN}, {"Authorization": "Basic abc"}):
        response = call(client, method, path, body, headers)
        assert response.status_code == 401 and code(response) == "app_token_invalid", (path, headers)
        assert TOKEN not in response.text
    assert asyncio.run(store.list_conversations()) == []  # nada foi gravado


@pytest.mark.parametrize("method,path,body", WRITES)
def test_writes_refuse_any_origin_even_with_the_right_token(client, store, method, path, body):
    for origin in ("tauri://localhost", "https://evil.example", "null"):
        response = call(client, method, path, body, {**AUTH, "Origin": origin})
        assert response.status_code == 403 and code(response) == "origin_not_allowed", (path, origin)
    assert asyncio.run(store.list_conversations()) == []


def test_reads_follow_the_general_origin_rule_not_the_write_ban(client):
    response = client.get("/v1/conversations", headers={**AUTH, "Origin": "https://evil.example"})
    assert response.status_code == 403 and code(response) == "origin_not_allowed"  # OriginGuard geral
    assert client.get("/v1/conversations", headers={**AUTH, "Origin": "tauri://localhost"}).status_code == 200


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_an_api_without_a_configured_token_answers_503_assistant_not_configured(store, method, path, body):
    with TestClient(create_app(make_settings(None), store=store), base_url="http://127.0.0.1") as c:
        for headers in ({}, AUTH):
            response = call(c, method, path, body, headers)
            assert response.status_code == 503 and code(response) == "assistant_not_configured", path
        assert c.get("/health").status_code == 200  # o resto da API segue normal


def test_database_down_is_503_database_unavailable_in_portuguese(store):
    from artigo2md.store.errors import DatabaseUnavailableError

    store.inject_failure("list_conversations", DatabaseUnavailableError("banco fora"))
    with TestClient(create_app(make_settings(), store=store), base_url="http://127.0.0.1") as c:
        response = c.get("/v1/conversations", headers=AUTH)
    assert response.status_code == 503 and code(response) == "database_unavailable"
    assert "banco fora" not in response.text


def test_error_bodies_have_the_standard_shape_in_portuguese(client):
    for response in (client.get("/v1/conversations/999", headers=AUTH), client.get("/v1/conversations/0", headers=AUTH),
                     client.post("/v1/conversations", json={"mode": "x"}, headers=AUTH)):
        body = response.json()
        assert set(body) == {"error"} and set(body["error"]) == {"code", "message"} and body["error"]["message"]


# -- higiene de log (6.5.3, 6.5.5) --------------------------------------------------------------------------

QUESTION = "marcador-pergunta-cinza"
ANSWER = "marcador-resposta-azul"
PASSAGE = "define o prazo"  # texto do trecho semeado em `World`
TOOL_ARGUMENT = "CPF-2024"


def test_neither_the_token_nor_the_conversation_content_reaches_the_log(caplog):
    world = World()
    provider = FakeProvider([[ToolCall("s1", "search_passages", {"query": TOOL_ARGUMENT})],
                             [TextDelta(ANSWER)]])
    caplog.set_level(logging.DEBUG)
    with TestClient(create_app(make_settings(), store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1") as c:
        c.app.state.services.build_llm_provider = lambda _settings: provider
        c.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
        c.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        cid = c.post("/v1/conversations", json={"project_id": world.a.id}, headers=AUTH).json()["id"]
        response = c.post(f"/v1/conversations/{cid}/messages", json={"content": QUESTION}, headers=AUTH)
        c.get(f"/v1/conversations/{cid}/messages", headers=AUTH)
        c.post("/v1/conversations/1/proposals/99/confirm", headers={"Authorization": "Bearer errado"})  # recusa logada
        c.post(f"/v1/conversations/{cid}/cancel", headers=AUTH)
        c.delete(f"/v1/conversations/{cid}", headers={**AUTH, "Origin": "https://evil.example"})
    # Controle do próprio teste: a busca rodou (trecho gravado) e a resposta chegou ao cliente; o log não está vazio
    # por acaso e o trecho não passou pelo fluxo.
    passage = asyncio.run(world.store.get_passage_by_ref(cid, 1))
    assert passage is not None and PASSAGE in passage.text
    assert ANSWER in response.text and "event: tool_round" in response.text
    assert PASSAGE not in response.text and TOOL_ARGUMENT not in response.text
    log = caplog.text
    assert log, "o teste precisa ter capturado algum log"
    for marker in (QUESTION, ANSWER, PASSAGE, TOOL_ARGUMENT, TOKEN, KEY):
        assert marker not in log, marker


# -- FR-028: o que sai para o provedor (6.5.6) --------------------------------------------------------------


def _request_texts(request) -> list[str]:
    texts = [request.system or ""]
    for message in request.messages:
        for part in message.content:
            texts.append(getattr(part, "text", None) or getattr(part, "content", None) or "")
    for tool in request.tools:
        texts.append(repr(tool))
    return texts


def test_the_provider_request_carries_only_the_question_the_history_and_the_retrieved_passages():
    world = World()
    provider = FakeProvider([[ToolCall("s1", "search_passages", {"query": "CPF-2024", "limit": 1})],
                             [TextDelta("Resposta.")]])
    with TestClient(create_app(make_settings(), store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1") as c:
        c.app.state.services.build_llm_provider = lambda _settings: provider
        c.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
        c.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        cid = c.post("/v1/conversations", json={"project_id": world.a.id}, headers=AUTH).json()["id"]
        assert c.post(f"/v1/conversations/{cid}/messages", json={"content": QUESTION}, headers=AUTH).status_code == 200
    assert len(provider.requests) == 2  # a pergunta e a rodada depois da ferramenta
    for request, _model in provider.requests:
        flat = "\n".join(_request_texts(request))
        assert QUESTION in flat
        for forbidden in ("/pdfs/", "/saida/", ".md\"", "Cláusula final do contrato.", "Anexo com a tabela de preços.",
                          KEY, TOKEN):
            assert forbidden not in flat, forbidden  # nem caminho de arquivo, nem trecho não recuperado, nem segredo
    second = "\n".join(_request_texts(provider.requests[1][0]))
    assert "define o prazo" in second  # o trecho recuperado (e só ele) segue para o provedor
