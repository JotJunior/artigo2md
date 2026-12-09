"""Função compartilhada `start_answer` de `conversations.py` (chat-gateway, tarefas 4.2.2 e 4.2.4; FR-006, SC-004).

A rota do app e a rota interna do gateway começam a resposta pelo MESMO caminho. Chamada com uma conversa `read_only`
criada por um token do gateway, a função nunca oferece `propose_action` ao modelo nem cria proposta (mesmo que o modelo
tente), e o campo aditivo `gateway_token_id` da conversa aparece na leitura do app (chat-http.md, emenda aditiva).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from fake_llm import FakeProvider
from test_api_chat_read_only import AUTH, _client
from test_chat_read_tools import World, run

from artigo2md.api.chat import tools
from artigo2md.api.routes.conversations import start_answer
from artigo2md.llm.types import TextDelta, ToolCall

HASH = b"\x01" * 32


def _token(world: World) -> int:
    expires = datetime.now(timezone.utc) + timedelta(days=1)
    return run(world.store.create_gateway_token("Cliente", HASH, "1", expires, [world.a.id])).id


async def _drain(response) -> str:
    return "".join([chunk async for chunk in response.body_iterator])


def test_start_answer_on_a_gateway_read_only_conversation_never_offers_nor_creates_proposals():
    world = World()
    attempt = ToolCall("p1", "propose_action", {"kind": "reprocess", "document_id": world.contrato.id, "reason": "Pedido."})
    provider = FakeProvider([[attempt], [TextDelta("Não posso executar ações nesta conversa.")]])
    client = _client(world, provider, broker=_Broker())
    try:
        token_id = _token(world)
        conversation = run(world.store.create_gateway_conversation(token_id, world.a.id, "Externa"))
        assert conversation.mode == "read_only" and conversation.gateway_token_id == token_id
        services = client.app.state.services
        finished: list[str] = []

        async def on_finish() -> None:
            finished.append("fim")

        async def main() -> str:
            response = await start_answer(
                services, world.store, conversation, "Reprocesse o contrato.", on_finish=on_finish)
            body = await _drain(response)
            await services.chat.wait(conversation.id, 5.0)
            return body

        body = asyncio.run(main())
        assert "message_final" in body and "proposal_created" not in body
        assert finished == ["fim"]  # o gancho de término do gateway roda uma vez, depois de gravado o estado final
        assert provider.requests
        for request, _model in provider.requests:
            names = [tool.name for tool in request.tools]
            assert names == list(tools.READ_TOOL_NAMES) and tools.PROPOSE_TOOL_NAME not in names
        assert run(world.store.list_proposals(conversation.id)) == []
    finally:
        client.__exit__(None, None, None)


def test_the_app_sees_the_gateway_token_id_of_external_conversations_and_null_for_its_own():
    world = World()
    client = _client(world, FakeProvider([]), broker=_Broker())
    try:
        token_id = _token(world)
        external = run(world.store.create_gateway_conversation(token_id, world.a.id, "Externa"))
        own = client.post("/v1/conversations", json={"project_id": world.a.id}, headers=AUTH).json()
        assert own["gateway_token_id"] is None
        seen = client.get(f"/v1/conversations/{external.id}", headers=AUTH).json()
        assert seen["gateway_token_id"] == token_id and seen["mode"] == "read_only"
        listed = {item["id"]: item["gateway_token_id"] for item in client.get("/v1/conversations", headers=AUTH).json()["conversations"]}
        assert listed == {external.id: token_id, own["id"]: None}
    finally:
        client.__exit__(None, None, None)


class _Broker:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def publish(self, message: dict) -> None:
        self.messages.append(message)
