"""Suíte de contrato única da interface `LLMProvider` (tarefa 3.5.2/3.5.3; SC-003, SC-005).

Escrita só contra a interface: o mesmo código roda para o provedor Anthropic simulado e o Ollama simulado.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable

import pytest
from fake_llm import (
    FakeAnthropicServer,
    FakeOllamaServer,
    message_end,
    message_start,
    ollama_chunk,
    ollama_done,
    ollama_tool_chunk,
    text_block,
    tool_block,
)
from llm_support import FakeNotice, collect, make_deps, request, run, split

from artigo2md.llm.errors import LLMError
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.provider import build_provider
from artigo2md.llm.types import Final, TextDelta, ToolCall, ToolDefinition

TOOL = ToolDefinition("buscar", "Busca", {"type": "object", "properties": {"q": {"type": "string"}}})


class _Settings:
    def __init__(self, provider: str, model: str):
        self.provider, self.remote_model, self.local_model = provider, model, model


@dataclass
class Backend:
    name: str
    remote: bool
    model: str

    def text(self, pieces: list[str], *, pause: float = 0.0, stop: str = "end_turn") -> Any:
        if self.remote:
            return FakeAnthropicServer(
                events=FakeAnthropicServer.simple_events(pieces, pause=pause, stop_reason=stop),
                json_response=FakeAnthropicServer.single_message("".join(pieces), stop_reason=stop),
            )
        from fake_llm import Pause

        events: list[Any] = []
        for piece in pieces:
            events.append(ollama_chunk(piece))
            if pause:
                events.append(Pause(pause))
        events.append(ollama_done())
        return FakeOllamaServer(
            chat_events=events,
            single_response={"model": "m", "message": {"role": "assistant", "content": "".join(pieces)}, "done": True, "done_reason": "stop", "prompt_eval_count": 9, "eval_count": 4},
        )

    def tool(self, arguments: dict[str, Any]) -> Any:
        import json

        if self.remote:
            raw = json.dumps(arguments)
            parts = [raw[: len(raw) // 3], raw[len(raw) // 3 : 2 * len(raw) // 3], raw[2 * len(raw) // 3 :]]
            events = [message_start(), *text_block(0, ["vou buscar"]), *tool_block(1, "toolu_1", "buscar", parts), *message_end("tool_use")]
            return FakeAnthropicServer(
                events=events,
                json_response=FakeAnthropicServer.single_message(
                    "vou buscar", stop_reason="tool_use", tool_uses=[{"type": "tool_use", "id": "toolu_1", "name": "buscar", "input": arguments}]
                ),
            )
        return FakeOllamaServer(
            chat_events=[ollama_chunk("vou buscar"), ollama_tool_chunk("buscar", arguments), ollama_done()],
            single_response={
                "model": "m",
                "message": {"role": "assistant", "content": "vou buscar", "tool_calls": [{"function": {"name": "buscar", "arguments": arguments}}]},
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 9,
                "eval_count": 4,
            },
        )

    def provider(self, server: Any, **kw: Any):
        deps = make_deps(server, key=kw.pop("key", "sk-ant-TESTE-1234567890abcdef" if self.remote else None), **kw)
        return build_provider(_Settings("anthropic" if self.remote else "ollama", self.model), deps)


BACKENDS = [Backend("anthropic", True, "claude-haiku-5-5"), Backend("ollama", False, "fake-model:latest")]


@pytest.fixture(params=BACKENDS, ids=lambda b: b.name)
def backend(request) -> Backend:
    return request.param


def test_resposta_simples(backend):
    server = backend.text(["Olá, ", "mundo"])
    p = backend.provider(server)
    result = run(p.generate(request("oi", stream=False), model=backend.model))
    assert result.text == "Olá, mundo" and result.finish_reason == "end_turn" and result.error is None
    assert result.usage.completeness == "complete" and result.usage.input_tokens and result.usage.output_tokens
    assert result.cost.status == ("computed" if backend.remote and backend.model == "claude-haiku-5-5" else "local_zero")
    assert run(p.capabilities(backend.model)).streaming == "supported"


def test_streaming_equivale_ao_generate(backend):
    server = backend.text(["um ", "dois ", "tres"], pause=0.03)
    p = backend.provider(server)

    async def go():
        events = await collect(p.stream(request(), model=backend.model))
        gen = await p.generate(request(stream=True), model=backend.model)
        single = await p.generate(request(stream=False), model=backend.model)
        return events, gen, single

    events, gen, single = run(go())
    text, _, finals = split(events)
    assert text == gen.text == single.text == "um dois tres"
    assert len(finals) == 1 and events[-1] is finals[0] and finals[0].finish_reason == gen.finish_reason == single.finish_reason
    assert finals[0].usage.completeness == gen.usage.completeness == "complete"
    assert gen.usage == finals[0].usage


def test_primeiro_pedaco_chega_antes_do_ultimo_ser_emitido(backend):
    server = backend.text(["a", "b", "c", "d"], pause=0.05)

    async def go():
        seen = []
        async for event in backend.provider(server).stream(request(), model=backend.model):
            if isinstance(event, TextDelta):
                seen.append(server.emitted_chunks)
        return seen

    seen = run(go())
    assert len(seen) == 4 and seen[0] < server.emitted_chunks


def test_cancelamento(backend):
    server = backend.text(["a", "b", "c", "d"], pause=0.3)

    async def go():
        gen = backend.provider(server).stream(request(), model=backend.model)
        got: list[Any] = []
        async for event in gen:
            got.append(event)
            if isinstance(event, TextDelta):
                await gen.cancel()
                await gen.cancel()
        return got

    got = run(go())
    finals = [e for e in got if isinstance(e, Final)]
    assert len(finals) == 1 and got[-1] is finals[0] and finals[0].finish_reason == "cancelled"
    assert finals[0].usage.completeness in ("partial", "absent")
    assert finals[0].cost.status == ("unavailable" if backend.remote else "local_zero")
    assert server.closed_streams == 1 and len([e for e in got if isinstance(e, TextDelta)]) == 1


def test_uso_de_ferramentas(backend):
    server = backend.tool({"q": "dopamina em adultos"})
    p = backend.provider(server)

    async def go():
        events = await collect(p.stream(request(tools=(TOOL,)), model=backend.model))
        result = await p.generate(request(tools=(TOOL,), stream=False), model=backend.model)
        return events, result

    events, result = run(go())
    text, calls, finals = split(events)
    assert len(calls) == 1 and calls[0].name == "buscar" and calls[0].arguments == {"q": "dopamina em adultos"}
    assert finals[0].finish_reason == "tool_use" and events.index(calls[0]) < events.index(finals[0])
    assert text == "vou buscar" and result.finish_reason == "tool_use"
    assert [(c.name, c.arguments) for c in result.tool_calls] == [("buscar", {"q": "dopamina em adultos"})]


def test_ferramenta_sem_suporte_e_recusada_antes_do_chat():
    ollama = BACKENDS[1]
    server = FakeOllamaServer(show_capabilities=("completion",))
    (final,) = run(collect(ollama.provider(server).stream(request(tools=(TOOL,)), model=ollama.model)))
    assert final.error.code == "tools_not_supported" and all(r.path != "/api/chat" for r in server.requests)


def test_um_unico_final_por_geracao_em_todos_os_desfechos(backend):
    ok = backend.text(["a"])
    falhas: list[Any] = []
    if backend.remote:
        falhas = [FakeAnthropicServer(status=500), FakeAnthropicServer(status=401), FakeAnthropicServer(events=[message_start(), *text_block(0, ["a"])])]
    else:
        falhas = [FakeOllamaServer(chat_status=500), FakeOllamaServer(chat_events=[ollama_chunk("a")])]
    for server in [ok, *falhas]:
        events = run(collect(backend.provider(server).stream(request(), model=backend.model)))
        assert sum(isinstance(e, Final) for e in events) == 1 and isinstance(events[-1], Final)


def test_pedido_invalido_nao_abre_conexao(backend):
    server = backend.text(["a"])
    from artigo2md.llm._base import Limits

    p = backend.provider(server, limits=Limits(max_request_chars=5))
    (final,) = run(collect(p.stream(request("x" * 50), model=backend.model)))
    assert final.error.code == "request_too_large" and server.requests == []
    with pytest.raises(LLMError) as exc:
        run(p.generate(request("x" * 50), model=backend.model))
    assert exc.value.code == "request_too_large"


def test_geracoes_simultaneas_sao_independentes(backend):
    server = backend.text(["a", "b", "c"], pause=0.05)
    p = backend.provider(server)

    async def go():
        g1, g2, g3 = (p.stream(request(), model=backend.model) for _ in range(3))

        async def cancelled():
            out = []
            async for event in g2:
                out.append(event)
                if isinstance(event, TextDelta):
                    await g2.cancel()
            return out

        return await asyncio.gather(collect(g1), cancelled(), collect(g3))

    r1, r2, r3 = run(go())
    assert split(r1)[0] == split(r3)[0] == "abc"
    assert split(r1)[2][0].finish_reason == split(r3)[2][0].finish_reason == "end_turn"
    assert split(r2)[2][0].finish_reason == "cancelled"
    assert split(r1)[2][0].usage.completeness == "complete" and split(r1)[2][0].cost == split(r3)[2][0].cost


def test_custo_so_conta_na_geracao_que_terminou(backend):
    server = backend.text(["a", "b"], pause=0.1)
    p = backend.provider(server)

    async def go():
        done = collect(p.stream(request(), model=backend.model))
        g = p.stream(request(), model=backend.model)
        out = []
        async for event in g:
            out.append(event)
            if isinstance(event, TextDelta):
                await g.cancel()
        return await done, out

    done, cancelled = run(go())
    assert split(done)[2][0].cost.status in ("computed", "local_zero")
    assert split(cancelled)[2][0].cost.status in ("unavailable", "local_zero")


# ---- ordem dos portões (só o remoto os tem) -----------------------------------------------------------------
def test_aviso_vem_antes_da_chave_no_remoto():
    remote = BACKENDS[0]
    sem_nada = remote.provider(remote.text(["a"]), key=None, notice=FakeNotice(versions=()))
    (final,) = run(collect(sem_nada.stream(request(), model=remote.model)))
    assert final.error.code == "notice_not_accepted"
    so_sem_chave = remote.provider(remote.text(["a"]), key=None, notice=FakeNotice(versions=(NOTICE_VERSION,)))
    (final,) = run(collect(so_sem_chave.stream(request(), model=remote.model)))
    assert final.error.code == "key_missing"
    for kw, code in (({"notice": FakeNotice(versions=())}, "notice_not_accepted"), ({"key": None}, "key_missing")):
        server = remote.text(["a"])
        with pytest.raises(LLMError) as exc:
            run(remote.provider(server, **kw).generate(request(), model=remote.model))
        assert exc.value.code == code and server.requests == []


def test_modo_local_nao_exige_aviso_nem_chave():
    local = BACKENDS[1]
    server = local.text(["ok"])
    p = local.provider(server, notice=FakeNotice(versions=()), key=None)
    assert run(p.generate(request(), model=local.model)).text == "ok"
