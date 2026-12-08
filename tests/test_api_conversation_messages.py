"""`POST /v1/conversations/{id}/messages` (SSE) com `FakeStore` e `FakeProvider` (chat-engine, tarefa 6.3;
contracts/chat-http.md; FR-004 a FR-007, FR-033, SC-004).

Nenhuma rede: o provedor é um `FakeProvider` roteirizado, entregue às rotas no lugar de `build_llm_provider`; a
disponibilidade (chave e aceite) é a real, calculada pelo cofre e pelo `FakeStore`.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fake_llm import FakeProvider, Pause
from fake_store import FakeStore
from fastapi.testclient import TestClient
from llm_support import KEY

from artigo2md.api.app import create_app
from artigo2md.api.routes.conversations import _answer_frames
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.errors import MESSAGES
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.ollama import LocalProviderProbe
from artigo2md.llm.types import ProviderId, TextDelta, ToolCall

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SECRET_QUESTION = "texto sentinela da pergunta"


def make_settings() -> ApiSettings:
    return ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))


class Closing(FakeProvider):
    """`FakeProvider` que conta o fechamento (a rota é dona do provedor que abre)."""

    closed = 0

    async def aclose(self) -> None:
        self.closed += 1


class Probe:
    def __init__(self, result):
        self.result = result

    async def __call__(self):
        return self.result


def make_client(store, provider, probe=None):
    app = create_app(make_settings(), store=store, llm_probe=probe)
    client = TestClient(app, base_url="http://127.0.0.1")
    client.__enter__()
    app.state.services.build_llm_provider = lambda settings: provider  # nenhuma rede: o provedor é do teste
    return client


def ready(client):
    assert client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH).status_code == 200
    assert client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH).status_code == 200


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def provider():
    return Closing([[TextDelta("Olá, "), TextDelta("mundo.")]])


@pytest.fixture()
def client(store, provider):
    c = make_client(store, provider)
    ready(c)
    yield c
    c.__exit__(None, None, None)


def run(coro):
    return asyncio.run(coro)


def code(response):
    return response.json()["error"]["code"]


def new_conversation(client, **body):
    return client.post("/v1/conversations", json=body, headers=AUTH).json()["id"]


def ask(client, cid, content="Qual é o prazo?", **kw):
    return client.post(f"/v1/conversations/{cid}/messages", json={"content": content}, headers=AUTH, **kw)


def parse(text):
    """Quadros SSE -> lista de (evento, dados) e lista de comentários; recusa qualquer linha `id:`."""
    events, comments = [], []
    for block in text.split("\n\n"):
        if not block.strip():
            continue
        lines = block.split("\n")
        assert not any(line.startswith("id:") for line in lines)
        if lines[0].startswith(":"):
            comments.append(lines[0])
            continue
        assert lines[0].startswith("event: ") and lines[1].startswith("data: ") and len(lines) == 2
        events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events, comments


# -- fluxo (6.3.2, 6.3.3) -----------------------------------------------------------------------------------


def test_the_stream_has_the_contract_headers_and_event_order(client, store, provider):
    cid = new_conversation(client)
    response = ask(client, cid)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert response.headers["cache-control"] == "no-cache" and response.headers["x-accel-buffering"] == "no"
    events, _ = parse(response.text)
    names = [name for name, _ in events]
    assert names == ["message_started", "text_delta", "text_delta", "message_final"]
    started, deltas, final = events[0][1], [d for n, d in events if n == "text_delta"], events[-1][1]["message"]
    messages = run(store.list_messages(cid))
    assert [m.role for m in messages] == ["user", "assistant"]
    assert started == {"conversation_id": cid, "user_message_id": messages[0].id, "message_id": messages[1].id,
                       "provider": "anthropic", "model": started["model"]}
    assert all(d["message_id"] == messages[1].id for d in deltas)
    assert "".join(d["text"] for d in deltas) == final["content"] == messages[1].content == "Olá, mundo."
    assert (final["id"], final["status"], final["role"], final["error"]) == (messages[1].id, "completed", "assistant", None)
    assert final["cost"]["status"] == "unknown" and final["cost"]["amount_usd"] is None
    assert final["annotations"] is not None and set(final["annotations"]) == {
        "citations", "numbers", "rejected_citations", "unverified_numbers"}
    assert messages[0].content == "Qual é o prazo?" and messages[0].status == "completed"
    assert provider.closed == 1  # a rota fechou o provedor que abriu para esta pergunta


def test_exactly_one_message_final_and_it_is_last_even_after_an_error(store):
    from artigo2md.llm.errors import LLMError

    failing = Closing([[TextDelta("parte "), TextDelta("do texto")], LLMError("provider_error")])
    c = make_client(store, failing)
    ready(c)
    cid = new_conversation(c)
    events, _ = parse(ask(c, cid).text)
    names = [name for name, _ in events]
    assert names.count("message_final") == 1 and names[-1] == "message_final"
    c.__exit__(None, None, None)


def test_a_provider_error_ends_in_message_final_with_status_error_not_in_http_status(store):
    from artigo2md.llm.errors import LLMError

    c = make_client(store, Closing([LLMError("rate_limited")]))
    ready(c)
    cid = new_conversation(c)
    response = ask(c, cid)
    assert response.status_code == 200
    events, _ = parse(response.text)
    final = events[-1][1]["message"]
    assert events[-1][0] == "message_final" and final["status"] == "error"
    assert final["error"]["code"] == "rate_limited" and final["error"]["message"]
    c.__exit__(None, None, None)


def test_tool_rounds_are_announced_with_names_and_outcomes_only(store):
    c = make_client(store, Closing([[ToolCall("st", "get_collection_stats", {})], [TextDelta("Há dois documentos.")]]))
    ready(c)
    cid = new_conversation(c)
    response = ask(c, cid)
    events, _ = parse(response.text)
    rounds = [d for n, d in events if n == "tool_round"]
    assert len(rounds) == 1 and set(rounds[0]) == {"message_id", "round", "calls"}
    assert rounds[0]["round"] == 1 and [call["name"] for call in rounds[0]["calls"]] == ["get_collection_stats"]
    assert all(set(call) == {"name", "outcome"} for call in rounds[0]["calls"])
    assert events[-1][1]["message"]["content"] == "Há dois documentos."
    c.__exit__(None, None, None)


def test_the_cost_and_status_of_the_final_message_match_the_stored_message(store):
    local = Closing([[TextDelta("ok")]], provider_id=ProviderId.OLLAMA)
    probe = Probe(LocalProviderProbe(reachable=True, models=("llama-local",)))
    c = make_client(store, local, probe)
    c.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-5-5",
                                           "local_model": "llama-local"}, headers=AUTH)
    cid = new_conversation(c)
    events, _ = parse(ask(c, cid).text)
    started, final = events[0][1], events[-1][1]["message"]
    assert (started["provider"], started["model"]) == ("ollama", "llama-local")
    assert final["cost"]["status"] == "local_zero" and final["cost"]["amount_usd"] == "0"
    assert c.get(f"/v1/conversations/{cid}", headers=AUTH).json()["cost"]["local_zero_messages"] == 1
    c.__exit__(None, None, None)


# -- validação, na ordem do contrato (6.3.1, 6.3.5) ---------------------------------------------------------


def test_invalid_content_is_refused_before_anything_is_stored_or_sent_and_never_echoed(client, store, provider):
    cid = new_conversation(client)
    for content in ("", "   \n ", "x" * 4001, "ok\x00ok", "ok\x07ok", "ok\x7fok", "ok\u0085ok", "ok\ud800ok"):
        response = client.post(f"/v1/conversations/{cid}/messages", content=json.dumps({"content": content}),
                               headers={**AUTH, "Content-Type": "application/json"})
        assert response.status_code == 422 and code(response) == "validation_failed", repr(content[:10])
        assert "content" in response.json()["error"]["message"] and "xxxx" not in response.text
    secret = ask(client, cid, SECRET_QUESTION + "\x01")
    assert secret.status_code == 422 and SECRET_QUESTION not in secret.text
    assert run(store.list_messages(cid)) == [] and provider.requests == []


def test_tabs_newlines_and_the_4000_character_limit_are_accepted(client):
    cid = new_conversation(client)
    assert ask(client, cid, "linha 1\n\tlinha 2\r\nlinha 3").status_code == 200
    cid2 = new_conversation(client)
    assert ask(client, cid2, "  " + "y" * 4000 + "  ").status_code == 200


def test_bad_body_format_is_400(client):
    cid = new_conversation(client)
    for body in ({}, {"content": 5}, {"content": None}, {"content": "a", "extra": 1}, []):
        response = client.post(f"/v1/conversations/{cid}/messages", json=body, headers=AUTH)
        assert response.status_code == 400 and code(response) == "invalid_request", body
    assert client.post(f"/v1/conversations/{cid}/messages", content="not json",
                       headers={**AUTH, "Content-Type": "application/json"}).status_code == 400


def test_missing_conversation_is_404(client):
    assert ask(client, 999).status_code == 404


def test_a_second_question_during_the_generation_is_409_and_stores_nothing(client, store):
    cid = new_conversation(client)
    client.app.state.services.chat._active[cid] = object()
    try:
        response = ask(client, cid)
        assert response.status_code == 409 and code(response) == "conversation_busy"
        assert run(store.list_messages(cid)) == []
    finally:
        client.app.state.services.chat._active.pop(cid)


def test_a_conversation_of_an_archived_project_cannot_be_asked(client, store):
    pid = client.post("/v1/projects", json={"name": "A"}).json()["id"]
    cid = new_conversation(client, project_id=pid)
    client.post(f"/v1/projects/{pid}/archive")
    response = ask(client, cid)
    assert response.status_code == 409 and code(response) == "project_archived"
    assert run(store.list_messages(cid)) == []
    assert client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).status_code == 200  # leitura segue valendo


def test_the_test_index_mark_is_503_before_the_availability_is_even_checked(provider):
    test_store = FakeStore(index_scope="test")
    c = make_client(test_store, provider)  # sem chave nem aceite: a disponibilidade também falharia
    cid = new_conversation(c)
    response = ask(c, cid)
    assert response.status_code == 503 and code(response) == "index_test_scope"
    assert provider.requests == [] and run(test_store.list_messages(cid)) == []
    c.__exit__(None, None, None)


def test_unavailable_assistant_is_503_with_the_availability_message_and_nothing_goes_out(store, provider):
    c = make_client(store, provider)  # sem chave e sem aceite
    cid = new_conversation(c)
    response = ask(c, cid, SECRET_QUESTION)
    assert response.status_code == 503 and code(response) == "assistant_unavailable"
    assert "Assistente indisponível" in response.json()["error"]["message"] and SECRET_QUESTION not in response.text
    assert provider.requests == [] and run(store.list_messages(cid)) == []  # nem pergunta nem resposta gravadas
    c.__exit__(None, None, None)


def test_a_local_model_without_tools_is_503_and_nothing_is_sent(store):
    local = Closing([[TextDelta("nunca")]], provider_id=ProviderId.OLLAMA, tools="unsupported")
    probe = Probe(LocalProviderProbe(reachable=True, models=("llama-local",)))
    c = make_client(store, local, probe)
    c.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-5-5",
                                           "local_model": "llama-local"}, headers=AUTH)
    cid = new_conversation(c)
    response = ask(c, cid)
    assert response.status_code == 503 and code(response) == "assistant_unavailable"
    assert response.json()["error"]["message"] == MESSAGES["tools_not_supported"]
    assert local.requests == [] and run(store.list_messages(cid)) == [] and local.closed == 1
    c.__exit__(None, None, None)


# -- desconexão (6.3.4) -------------------------------------------------------------------------------------


def test_closing_the_response_cancels_the_generation_and_stores_interrupted_with_the_streamed_text(store):
    from test_chat_read_tools import World

    world = World()

    async def go():
        engine = world.services.chat
        conversation = await world.store.create_conversation(world.a.id, "teste", "full")
        provider = Closing([[TextDelta("parte 1 "), Pause(0.5), TextDelta("nunca chega")]])
        stream = await engine.ask(conversation, "Pergunta", provider=provider, model="modelo-teste",
                                  on_finish=provider.aclose)
        frames = _answer_frames(stream, world.store)
        received = [await frames.__anext__(), await frames.__anext__()]  # message_started e o primeiro text_delta
        await frames.aclose()  # o cliente saiu
        await engine.wait(conversation.id, 10)
        return received, await world.store.list_messages(conversation.id), provider

    from test_chat_read_tools import run as run_world

    received, messages, provider = run_world(go())
    assert received[0].startswith("event: message_started") and received[1].startswith("event: text_delta")
    answer = messages[1]
    assert (answer.status, answer.status_reason, answer.content) == ("interrupted", "cancelled", "parte 1 ")
    assert answer.cost_status == "unavailable" and provider.closed == 1


def test_a_silent_generation_gets_keep_alive_comments_and_still_ends_in_message_final():
    from test_chat_read_tools import World, run as run_world

    world = World()

    async def go():
        engine = world.services.chat
        conversation = await world.store.create_conversation(world.a.id, "teste", "full")
        provider = FakeProvider([[Pause(0.3), TextDelta("fim")]])
        stream = await engine.ask(conversation, "Pergunta", provider=provider, model="modelo-teste")
        return [frame async for frame in _answer_frames(stream, world.store, keepalive=0.05)]

    frames = run_world(go())
    assert frames[0].startswith("event: message_started") and frames[-1].startswith("event: message_final")
    assert sum(1 for f in frames if f == ": keep-alive\n\n") >= 2
    assert sum(1 for f in frames if f.startswith("event: message_final")) == 1
