"""Higiene da API do gateway: log, tabelas do gateway e recusa cruzada (chat-gateway, tarefa 4.6; FR-008, FR-020, FR-021,
SC-008).

Um roundtrip completo (criar conversa, perguntar com uma ferramenta de busca e ler as mensagens) com marcadores únicos de
token, título, pergunta, resposta e trecho. Nada disso pode aparecer no log, na saída padrão nem nas tabelas do gateway
(`gateway_tokens` guarda só o hash; `gateway_access_records`, só rota-modelo, método, status, `outcome` e IP). A pergunta e a
resposta existem, por desenho, nas tabelas da própria conversa; elas não entram na conferência.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fake_llm import FakeProvider
from fastapi.testclient import TestClient
from llm_support import KEY
from test_api_conversation_proposals import RecordingPublisher
from test_chat_read_tools import World, run

from artigo2md.api.app import create_app
from artigo2md.api.gateway import tokens
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import TextDelta, ToolCall

APP_TOKEN = "tok-do-app-ABCDEF0123456789"
APP_AUTH = {"Authorization": f"Bearer {APP_TOKEN}"}
ENGINE_KEY = "chave-interna-0123456789-ABCDEF"
BASE = "/v1/gateway-engine"
TITLE_MARKER = "titulo-unico-9c1d"
QUESTION_MARKER = "pergunta-unica-4be2"
ANSWER_MARKER = "resposta-unica-71aa"
PASSAGE_TEXT = "O contrato CPF-2024 define o prazo."  # texto do trecho do `World`


def make_client(world: World, provider: FakeProvider) -> TestClient:
    env = {"ARTIGO2MD_API_APP_TOKEN": APP_TOKEN, "ARTIGO2MD_GATEWAY_ENGINE_KEY": ENGINE_KEY}
    settings = ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))
    client = TestClient(
        create_app(settings, store=world.store, broker=RecordingPublisher(), rpc_client=world.rpc),
        base_url="http://127.0.0.1")
    client.__enter__()
    client.app.state.services.build_llm_provider = lambda _settings: provider
    client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=APP_AUTH)
    client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=APP_AUTH)
    return client


def issue(world: World):
    value = tokens.generate_token()
    token = run(world.store.create_gateway_token(
        "Cliente", tokens.hash_token(value), "1", datetime.now(timezone.utc) + timedelta(days=1), [world.a.id]))
    return value, token


def gateway_tables(world: World) -> str:
    """Tudo que o gateway grava (tokens e registros de acesso) como texto, para procurar marcadores."""
    state = world.store._state
    parts = [repr(token) for token in run(world.store.list_gateway_tokens())]
    parts += [repr(record) for record in state.gateway_access.values()]
    return "\n".join(parts)


def test_a_full_roundtrip_leaves_no_token_question_answer_title_or_passage_in_logs_stdout_or_gateway_tables(caplog, capsys):
    world = World()
    search = ToolCall("t1", "search_passages", {"query": "CPF-2024"})
    provider = FakeProvider([[search], [TextDelta(ANSWER_MARKER)]])
    client = make_client(world, provider)
    try:
        value, token = issue(world)
        headers = {"Authorization": f"Bearer {ENGINE_KEY}", "X-Gateway-Token": value, "X-Gateway-Origin": "203.0.113.5"}
        capsys.readouterr()  # descarta a saída da montagem
        with caplog.at_level(logging.DEBUG):
            created = client.post(f"{BASE}/conversations", json={"project_id": world.a.id, "title": TITLE_MARKER}, headers=headers)
            cid = created.json()["id"]
            asked = client.post(f"{BASE}/conversations/{cid}/messages", json={"content": QUESTION_MARKER}, headers=headers)
            read = client.get(f"{BASE}/conversations/{cid}/messages", headers=headers)
            refused = client.get(f"{BASE}/conversations/999999", headers=headers)  # 404 também não loga nada do cliente
            wrong = client.get(f"{BASE}/conversations/{cid}", headers={**headers, "X-Gateway-Token": tokens.generate_token()})
        assert (created.status_code, asked.status_code, read.status_code, refused.status_code, wrong.status_code) == (
            201, 200, 200, 404, 401)
        assert ANSWER_MARKER in asked.text  # a resposta existe para quem perguntou (o trecho só sai se for citado)
        out = capsys.readouterr()
        everything = caplog.text + out.out + out.err
        for marker in (value, ENGINE_KEY, QUESTION_MARKER, ANSWER_MARKER, TITLE_MARKER, PASSAGE_TEXT, "CPF-2024"):
            assert marker not in everything, marker
        tables = gateway_tables(world)
        for marker in (value, value[:12], QUESTION_MARKER, ANSWER_MARKER, TITLE_MARKER, PASSAGE_TEXT, ENGINE_KEY):
            assert marker not in tables, marker
        assert "203.0.113.5" in tables  # o IP válido é o único dado do cliente que o registro guarda
        records = list(world.store._state.gateway_access.values())
        assert {r.outcome for r in records} == {"accepted", "not_found", "token_invalid"} and all(r.source == "api" for r in records)
    finally:
        client.__exit__(None, None, None)


def test_an_external_authorization_header_forwarded_by_mistake_is_refused_before_anything_happens():
    world = World()
    client = make_client(world, FakeProvider([]))
    try:
        value, token = issue(world)
        # o gateway montou o cabeçalho errado: `Authorization` é o token do cliente, não a credencial interna
        mistaken = {"Authorization": f"Bearer {value}", "X-Gateway-Token": value}
        for method, path, body in (
            ("POST", f"{BASE}/conversations", {"project_id": world.a.id}),
            ("GET", f"{BASE}/conversations/1", None),
            ("GET", f"{BASE}/conversations/1/messages", None),
            ("POST", f"{BASE}/conversations/1/messages", {"content": QUESTION_MARKER}),
            ("POST", f"{BASE}/access-records", {"records": []}),
        ):
            kwargs = {"json": body} if body is not None else {}
            response = client.request(method, path, headers=mistaken, **kwargs)
            assert response.status_code == 401 and response.json()["error"]["code"] == "gateway_engine_key_invalid", path
            assert value not in response.text
        # as demais rotas existentes não conhecem o token do gateway
        for path in ("/v1/conversations", "/v1/assistant/settings"):
            assert client.get(path, headers=mistaken).status_code == 401
        assert run(world.store.list_conversations(None, False, 100, 0)) == []
        assert world.store._state.gateway_access == {}  # nada rodou: nem registro
    finally:
        client.__exit__(None, None, None)


def test_the_internal_routes_only_answer_to_the_fixed_host_of_the_internal_call():
    world = World()
    client = make_client(world, FakeProvider([]))
    try:
        value, _ = issue(world)
        headers = {"Authorization": f"Bearer {ENGINE_KEY}", "X-Gateway-Token": value}
        for host in ("evil.example", "api:8000", "127.0.0.1.evil.example", ""):
            response = client.get(f"{BASE}/conversations/1", headers={**headers, "Host": host})
            assert response.status_code == 400 and response.json()["error"]["code"] == "invalid_request", host
        assert client.get(f"{BASE}/conversations/1", headers={**headers, "Host": "127.0.0.1"}).status_code == 404
    finally:
        client.__exit__(None, None, None)


def test_error_bodies_of_the_internal_routes_never_echo_what_the_client_sent():
    world = World()
    client = make_client(world, FakeProvider([]))
    try:
        value, _ = issue(world)
        headers = {"Authorization": f"Bearer {ENGINE_KEY}", "X-Gateway-Token": value}
        bad_bodies = [
            {"project_id": world.a.id, "extra": QUESTION_MARKER}, {"project_id": QUESTION_MARKER},
            {"project_id": world.a.id, "title": QUESTION_MARKER * 200},
        ]
        for body in bad_bodies:
            response = client.post(f"{BASE}/conversations", json=body, headers=headers)
            assert response.status_code in (400, 422) and QUESTION_MARKER not in response.text
        response = client.post(f"{BASE}/conversations/1/messages", json={"content": QUESTION_MARKER, "extra": QUESTION_MARKER}, headers=headers)
        assert response.status_code == 400 and QUESTION_MARKER not in response.text
        assert json.loads(response.text)["error"]["code"] == "invalid_request"
    finally:
        client.__exit__(None, None, None)
