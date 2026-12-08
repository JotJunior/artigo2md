"""Modo só leitura de ponta a ponta (chat-engine, tarefas 7.2.2 e 7.2.3; FR-026, SC-010, quickstart 10).

O provedor é o `FakeProvider` (nenhuma rede) e o acervo é o `World` de `test_chat_read_tools`. A `chat-gateway` exige o
núcleo sem o ciclo de ações: em conversa `read_only` o modelo nunca vê `propose_action`, nenhuma proposta nasce nem pode
ser confirmada, e busca, estatísticas, vizinho e citações funcionam como em conversa `full`.
"""
from __future__ import annotations

import json
from pathlib import Path

from fake_llm import FakeProvider
from fastapi.testclient import TestClient
from llm_support import KEY
from test_api_conversation_proposals import RecordingPublisher
from test_chat_read_tools import World, run

from artigo2md.api.app import create_app
from artigo2md.api.chat import tools
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import TextDelta, ToolCall

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def _client(world: World, provider: FakeProvider, broker: RecordingPublisher) -> TestClient:
    settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
    client = TestClient(create_app(settings, store=world.store, broker=broker, rpc_client=world.rpc),
                        base_url="http://127.0.0.1")
    client.__enter__()
    client.app.state.services.build_llm_provider = lambda _settings: provider
    client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
    client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
    return client


def _frames(text: str) -> list[tuple[str, dict]]:
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in text.split("\n\n") if b.startswith("event:")]


def _ask(client: TestClient, cid: int, content: str) -> list[tuple[str, dict]]:
    response = client.post(f"/v1/conversations/{cid}/messages", json={"content": content}, headers=AUTH)
    assert response.status_code == 200
    return _frames(response.text)


def _read_only(client: TestClient, project_id: int) -> int:
    created = client.post("/v1/conversations", json={"project_id": project_id, "mode": "read_only"}, headers=AUTH)
    assert created.status_code == 201 and created.json()["mode"] == "read_only"
    return created.json()["id"]


# -- 7.2.2: SC-010 -----------------------------------------------------------------------------------------------


def test_read_only_never_offers_propose_action_and_no_proposal_exists_even_when_the_model_tries():
    world = World()
    attempt = ToolCall("p1", "propose_action", {"kind": "reprocess", "document_id": world.contrato.id, "reason": "Pedido."})
    provider = FakeProvider([[attempt], [TextDelta("Não posso executar ações nesta conversa.")]])
    broker = RecordingPublisher()
    client = _client(world, provider, broker)
    try:
        cid = _read_only(client, world.a.id)
        frames = _ask(client, cid, "Reprocesse o contrato.")
        listed = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
    finally:
        client.__exit__(None, None, None)
    assert provider.requests, "o provedor simulado não recebeu pedido algum"
    for request, _model in provider.requests:  # todas as rodadas do ciclo
        names = [tool.name for tool in request.tools]
        assert names == list(tools.READ_TOOL_NAMES) and tools.PROPOSE_TOOL_NAME not in names
    names = [name for name, _ in frames]
    assert "proposal_created" not in names and names[-1] == "message_final"
    assert frames[-1][1]["message"]["proposals"] == [] and listed[1]["proposals"] == []
    assert run(world.store.list_proposals(cid)) == []  # zero propostas ao fim (SC-010)
    assert broker.messages == [] and run(world.store.list_open_jobs(world.a.id)) == []


def test_in_read_only_a_proposal_that_somehow_exists_cannot_be_confirmed():
    """Defesa em profundidade: a rota de confirmação recusa o modo `read_only` mesmo com uma proposta já gravada."""
    world = World()
    broker = RecordingPublisher()
    client = _client(world, FakeProvider([[TextDelta("ok")]]), broker)
    try:
        cid = _read_only(client, world.a.id)
        _ask(client, cid, "Pergunta")
        answer = run(world.store.list_messages(cid))[1]
        proposal = run(world.store.create_proposal(cid, answer.id, "reprocess", world.contrato.id, "contrato.pdf",
                                                   world.a.id, "Motivo.", "auto"))
        response = client.post(f"/v1/conversations/{cid}/proposals/{proposal.id}/confirm", headers=AUTH)
    finally:
        client.__exit__(None, None, None)
    assert response.status_code == 409 and response.json()["error"]["code"] == "invalid_transition"
    assert broker.messages == [] and run(world.store.list_open_jobs(world.a.id)) == []


# -- 7.2.3: o núcleo ponta a ponta sem o ciclo de ações ----------------------------------------------------------


def test_the_core_works_end_to_end_in_read_only_search_stats_neighbor_and_citations():
    world = World()
    provider = FakeProvider([
        [TextDelta("Vou consultar o acervo. "), ToolCall("s1", "search_passages", {"query": "CPF-2024", "limit": 1})],
        [ToolCall("t1", "get_collection_stats", {}), ToolCall("n1", "get_neighbor_passage", {"ref": 1, "direction": "next"})],
        [TextDelta("O contrato define o prazo [ref:1] e a cláusula seguinte trata do restante [ref:2].")],
    ])
    broker = RecordingPublisher()
    client = _client(world, provider, broker)
    try:
        cid = _read_only(client, world.a.id)
        frames = _ask(client, cid, "O que o contrato CPF-2024 diz sobre o prazo?")
        listed = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
        conversation = client.get(f"/v1/conversations/{cid}", headers=AUTH).json()
    finally:
        client.__exit__(None, None, None)
    names = [name for name, _ in frames]
    assert names[0] == "message_started" and names[-1] == "message_final" and "proposal_created" not in names
    rounds = [data["calls"] for name, data in frames if name == "tool_round"]
    assert [[call["name"] for call in calls] for calls in rounds] == [
        ["search_passages"], ["get_collection_stats", "get_neighbor_passage"]]
    assert all(call["outcome"] == "ok" for calls in rounds for call in calls)
    final = frames[-1][1]["message"]
    assert final["status"] == "completed" and final["proposals"] == [] and listed[1]["id"] == final["id"]
    citations = {c["ref"]: c for c in final["annotations"]["citations"]}
    assert set(citations) == {1, 2} and all(c["status"] == "verified" for c in citations.values())
    assert "CPF-2024" in citations[1]["passage"]["text"] and citations[1]["passage"]["document_name"] == "contrato.pdf"
    assert citations[2]["passage"]["document_id"] == world.contrato.id  # o vizinho é do mesmo documento
    assert final["annotations"]["rejected_citations"] == 0 and final["status_reason"] is None
    assert conversation["mode"] == "read_only" and conversation["generating"] is False
    for request, _model in provider.requests:
        assert tools.PROPOSE_TOOL_NAME not in [tool.name for tool in request.tools]
    assert run(world.store.list_proposals(cid)) == [] and broker.messages == []
