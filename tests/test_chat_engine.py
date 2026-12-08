"""`ChatEngine`: tarefa por pergunta, cancelamento, concorrência e geração órfã (chat-engine, tarefa 5.6; FR-006, FR-007).

Provedor simulado `FakeProvider` (nenhuma rede) e `FakeStore`. Os testes seguram o provedor com `Pause` para decidir
o instante do cancelamento, da desconexão e da segunda pergunta.
"""
from __future__ import annotations

import asyncio

import pytest
from fake_llm import FakeProvider, Pause
from test_chat_read_tools import World, run

from artigo2md.api.chat import cycle
from artigo2md.api.chat.engine import ChatEngine
from artigo2md.llm.types import TextDelta
from artigo2md.store.errors import GenerationActiveError

MODEL = "modelo-teste"


@pytest.fixture()
def world():
    return World()


async def new_conversation(world, mode="full"):
    return await world.store.create_conversation(world.a.id, "teste", mode)


async def drain(stream):
    return [event async for event in stream.events()]


def texts(events):
    return "".join(e.text for e in events if isinstance(e, cycle.TextEvent))


def test_answer_is_streamed_stored_and_the_registry_is_cleared(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        stream = await engine.ask(conversation, "Qual o prazo?", provider=FakeProvider([[TextDelta("A "), TextDelta("resposta.")]]),
                                  model=MODEL)
        assert engine.is_active(conversation.id) and (stream.provider, stream.model) == ("anthropic", MODEL)
        events = await drain(stream)
        await engine.wait(conversation.id)
        assert not engine.is_active(conversation.id)
        messages = await world.store.list_messages(conversation.id)
        return events, messages, stream

    events, messages, stream = run(go())
    assert [m.role for m in messages] == ["user", "assistant"] and messages[0].content == "Qual o prazo?"
    assert messages[1].status == "completed" and messages[1].content == "A resposta." == texts(events)
    assert isinstance(events[-1], cycle.FinalEvent) and events[-1].message.id == stream.message_id == messages[1].id
    assert stream.user_message_id == messages[0].id and messages[1].provider == "anthropic"


def test_the_next_question_carries_the_previous_pair_as_history(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        provider = FakeProvider([[TextDelta("primeira resposta")], [TextDelta("segunda resposta")]])
        for question in ("primeira pergunta", "segunda pergunta"):
            stream = await engine.ask(conversation, question, provider=provider, model=MODEL)
            await drain(stream)
            await engine.wait(conversation.id)
        return provider

    provider = run(go())
    request = provider.requests[1][0]
    flat = [p.text for m in request.messages for p in m.content]
    assert flat == ["primeira pergunta", "primeira resposta", "segunda pergunta"]


# -- cancelamento (5.6.2) ----------------------------------------------------------------------------------


def test_cancel_stores_the_transmitted_text_as_interrupted_with_unavailable_cost(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        provider = FakeProvider([[TextDelta("um "), TextDelta("dois "), Pause(5), TextDelta("nunca")]])
        stream = await engine.ask(conversation, "p", provider=provider, model=MODEL)
        seen = []
        async for event in stream.events():
            seen.append(event)
            if isinstance(event, cycle.TextEvent) and event.text == "dois ":
                assert await engine.cancel(conversation.id) == stream.message_id
                assert await engine.cancel(conversation.id) == stream.message_id  # idempotente
        await engine.wait(conversation.id, 2)
        assert await engine.cancel(conversation.id) is None  # nada mais ativo
        return seen, (await world.store.list_messages(conversation.id))[-1]

    seen, message = run(go())
    assert (message.status, message.status_reason) == ("interrupted", "cancelled")
    assert message.content == "um dois " == texts(seen)
    assert (message.cost_status, message.cost_amount_usd) == ("unavailable", None)
    assert isinstance(seen[-1], cycle.FinalEvent) and seen[-1].message.status == "interrupted"


def test_client_disconnect_cancels_and_the_task_still_writes_even_with_a_full_queue(world):
    async def go():
        engine = ChatEngine(world.services, queue_size=1)
        conversation = await new_conversation(world)
        provider = FakeProvider([[TextDelta(f"p{i} ") for i in range(40)] + [Pause(5), TextDelta("nunca")]])
        stream = await engine.ask(conversation, "p", provider=provider, model=MODEL)
        iterator = stream.events()
        first = await iterator.__anext__()
        assert isinstance(first, cycle.TextEvent)
        await iterator.aclose()  # desconexão: o gerador da resposta HTTP é fechado
        await engine.wait(conversation.id, 3)  # sem travar na fila cheia
        return stream, (await world.store.list_messages(conversation.id))[-1]

    stream, message = run(go())
    assert stream.detached and (message.status, message.status_reason) == ("interrupted", "cancelled")
    assert message.content.startswith("p0 ") and "nunca" not in message.content


def test_cancelled_generation_releases_the_conversation_for_a_new_question(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        slow = FakeProvider([[TextDelta("a"), Pause(5)]])
        stream = await engine.ask(conversation, "p1", provider=slow, model=MODEL)
        stream.close()
        await engine.wait(conversation.id, 3)
        again = await engine.ask(conversation, "p2", provider=FakeProvider([[TextDelta("ok")]]), model=MODEL)
        await drain(again)
        await engine.wait(conversation.id)
        return [m.status for m in await world.store.list_messages(conversation.id)]

    assert run(go()) == ["completed", "interrupted", "completed", "completed"]


# -- concorrência (5.6.3) ----------------------------------------------------------------------------------


def test_second_question_in_the_same_conversation_is_refused_and_nothing_is_written(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        other = await new_conversation(world)
        stream = await engine.ask(conversation, "p1", provider=FakeProvider([[TextDelta("a"), Pause(0.3), TextDelta("b")]]),
                                  model=MODEL)
        with pytest.raises(GenerationActiveError):
            await engine.ask(conversation, "p2", provider=FakeProvider([[TextDelta("x")]]), model=MODEL)
        busy = engine.is_active(conversation.id)
        # outra conversa NÃO é bloqueada (a recusa é por conversa) e a recuperação não mata a resposta ativa
        parallel = await engine.ask(other, "q", provider=FakeProvider([[TextDelta("y")]]), model=MODEL)
        await drain(parallel)
        await drain(stream)
        await engine.wait(conversation.id)
        return busy, await world.store.list_messages(conversation.id), await world.store.list_messages(other.id)

    busy, messages, other_messages = run(go())
    assert busy and [(m.role, m.content, m.status) for m in messages] == [
        ("user", "p1", "completed"), ("assistant", "ab", "completed")]  # a 2ª pergunta não gravou nada
    assert [m.status for m in other_messages] == ["completed", "completed"]


# -- geração órfã (5.6.4) ----------------------------------------------------------------------------------


def test_orphan_generation_is_interrupted_with_api_restarted_before_a_new_question_is_accepted(world):
    async def go():
        conversation = await new_conversation(world)
        await world.store.add_user_message(conversation.id, "pergunta antiga")
        orphan = await world.store.start_assistant_message(conversation.id)  # a API caiu aqui
        engine = ChatEngine(world.services)  # processo novo: registro vazio
        stream = await engine.ask(conversation, "nova", provider=FakeProvider([[TextDelta("ok")]]), model=MODEL)
        await drain(stream)
        await engine.wait(conversation.id)
        return orphan, await world.store.list_messages(conversation.id)

    orphan, messages = run(go())
    old = next(m for m in messages if m.id == orphan.id)
    assert (old.status, old.status_reason, old.cost_status) == ("interrupted", "api_restarted", "unavailable")
    assert "api_restarted" in [n["code"] for n in old.notices]
    assert messages[-1].status == "completed" and messages[-1].content == "ok"


def test_first_operation_recovers_orphans_once_and_never_touches_an_active_generation(world):
    async def go():
        conversation = await new_conversation(world)
        await world.store.add_user_message(conversation.id, "p")
        orphan = await world.store.start_assistant_message(conversation.id)
        engine = ChatEngine(world.services)
        await engine.ensure_recovered()
        recovered = (await world.store.get_message(orphan.id)).status
        other = await new_conversation(world)
        stream = await engine.ask(other, "q", provider=FakeProvider([[TextDelta("a"), Pause(0.2), TextDelta("b")]]), model=MODEL)
        assert await engine.recover_stale() == 0  # a resposta ativa está no registro
        await drain(stream)
        await engine.wait(other.id)
        return recovered, (await world.store.list_messages(other.id))[-1]

    recovered, message = run(go())
    assert recovered == "interrupted" and (message.status, message.content) == ("completed", "ab")


def test_shutdown_interrupts_active_generations_and_records_them(world):
    async def go():
        engine = ChatEngine(world.services)
        conversation = await new_conversation(world)
        stream = await engine.ask(conversation, "p", provider=FakeProvider([[TextDelta("a"), Pause(5)]]), model=MODEL)
        iterator = stream.events()
        await iterator.__anext__()
        await engine.shutdown(3)
        return engine, (await world.store.list_messages(conversation.id))[-1]

    engine, message = run(go())
    assert (message.status, message.status_reason) == ("interrupted", "cancelled") and not engine.is_active(message.conversation_id)
