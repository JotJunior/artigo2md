"""Os servidores falsos emitem as sequências esperadas e entregam o primeiro pedaço antes do último (tarefa 3.1.5)."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fake_llm import (
    Drop,
    FakeAnthropicServer,
    FakeOllamaServer,
    FakeProvider,
    Pause,
    message_end,
    message_start,
    ollama_chunk,
    ollama_done,
    text_block,
    tool_block,
)

from artigo2md.llm.errors import LLMError
from artigo2md.llm.types import Final, GenerationRequest, Message, TextDelta, TextPart, ToolCall

URL = "https://api.anthropic.com/v1/messages"
KEY = "sk-ant-fake-0123456789abcdef"


def run(coro):
    return asyncio.run(coro)


async def _sse_events(server: FakeAnthropicServer, **body):
    async with server.client() as client:
        async with client.stream("POST", URL, headers={"x-api-key": KEY}, json={"stream": True, **body}) as r:
            text = "".join([chunk.decode() async for chunk in r.aiter_bytes()])
    return [line[len("event: "):] for line in text.splitlines() if line.startswith("event: ")]


def test_anthropic_emite_a_sequencia_da_research_d2():
    server = FakeAnthropicServer(
        events=[message_start(), *text_block(0, ["a", "b"]), *tool_block(1, "toolu_1", "buscar", ['{"q":', '"x"}']), *message_end("tool_use")]
    )
    names = run(_sse_events(server))
    assert names == [
        "message_start",
        "content_block_start", "content_block_delta", "content_block_delta", "content_block_stop",
        "content_block_start", "content_block_delta", "content_block_delta", "content_block_stop",
        "message_delta", "message_stop",
    ]  # fmt: skip


def test_anthropic_registra_requisicoes_sem_a_chave_literal():
    server = FakeAnthropicServer()
    run(_sse_events(server, model="m"))
    req = server.requests[0]
    assert (req.scheme, req.host, req.path) == ("https", "api.anthropic.com", "/v1/messages")
    assert req.header("x-api-key") == "<redacted>"
    assert KEY not in json.dumps(req.headers) and req.body["model"] == "m"


def test_anthropic_primeiro_pedaco_chega_antes_do_ultimo_ser_emitido():
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["um", "dois", "tres"], pause=0.05))

    async def go():
        async with server.client() as client:
            async with client.stream("POST", URL, json={"stream": True}) as r:
                seen_at_first = None
                async for chunk in r.aiter_bytes():
                    if b"text_delta" in chunk and seen_at_first is None:
                        seen_at_first = server.emitted_chunks
                total = server.emitted_chunks
        return seen_at_first, total

    first, total = run(go())
    assert first is not None and first < total


def test_anthropic_erro_http_e_resposta_unica():
    erro = FakeAnthropicServer(status=429, error_body={"type": "error", "error": {"type": "rate_limit_error", "message": "x"}}, response_headers={"retry-after": "7"})

    async def go(server, body):
        async with server.client() as client:
            return await client.post(URL, json=body)

    r = run(go(erro, {"stream": True}))
    assert r.status_code == 429 and r.headers["retry-after"] == "7"
    r = run(go(FakeAnthropicServer(), {"stream": False}))
    assert r.json()["content"][0]["text"] == "Olá, mundo" and r.json()["stop_reason"] == "end_turn"


def test_anthropic_queda_no_meio_levanta_erro_de_leitura():
    server = FakeAnthropicServer(events=[message_start(), Drop()])
    with pytest.raises(httpx.ReadError):
        run(_sse_events(server))


def test_ollama_rotas_e_registro():
    server = FakeOllamaServer()

    async def go():
        async with server.client() as c:
            v = await c.get("http://host.docker.internal:11434/api/version")
            t = await c.get("http://host.docker.internal:11434/api/tags")
            s = await c.post("http://host.docker.internal:11434/api/show", json={"model": "fake-model"})
            return v.json(), t.json(), s.json()

    version, tags, show = run(go())
    assert version == {"version": "0.0.0-fake"} and tags["models"][0]["name"] == "fake-model"
    assert "tools" in show["capabilities"]
    assert server.hosts == {"host.docker.internal:11434"}


def test_ollama_streaming_json_por_linha_e_pausa():
    server = FakeOllamaServer(chat_events=[ollama_chunk("a"), Pause(0.05), ollama_chunk("b"), ollama_done()])

    async def go():
        lines = []
        async with server.client() as c:
            async with c.stream("POST", "http://host.docker.internal:11434/api/chat", json={"stream": True}) as r:
                first_total = None
                async for line in r.aiter_lines():
                    lines.append(json.loads(line))
                    if first_total is None:
                        first_total = server.emitted_chunks
        return lines, first_total

    lines, first_total = run(go())
    assert [l["done"] for l in lines] == [False, False, True]
    assert first_total < 3 and lines[-1]["done_reason"] == "stop" and lines[-1]["eval_count"] == 4


def test_ollama_nao_stream_e_erros_por_caminho():
    server = FakeOllamaServer(errors={"/api/version": httpx.ConnectError("recusada")})

    async def go():
        async with server.client() as c:
            r = await c.post("http://host.docker.internal:11434/api/chat", json={"stream": False})
            with pytest.raises(httpx.ConnectError):
                await c.get("http://host.docker.internal:11434/api/version")
            return r.json()

    assert run(go())["done"] is True


def test_fake_provider_roteirizado_e_cancelamento():
    async def go():
        provider = FakeProvider([[TextDelta("a"), ToolCall("c1", "f", {"x": 1})], [TextDelta("1"), Pause(0.2), TextDelta("2")]])
        request = GenerationRequest(messages=(Message("user", (TextPart("oi"),)),))
        first = await provider.generate(request, model="m")
        gen = provider.stream(request, model="m")
        got = []
        async for event in gen:
            got.append(event)
            if isinstance(event, TextDelta):
                await gen.cancel()
                await gen.cancel()  # idempotente
        return first, got

    first, got = run(go())
    assert first.text == "a" and first.finish_reason == "tool_use" and len(first.tool_calls) == 1
    assert isinstance(got[-1], Final) and got[-1].finish_reason == "cancelled"
    assert sum(isinstance(e, Final) for e in got) == 1


def test_fake_provider_erro_roteirizado():
    async def go():
        provider = FakeProvider([LLMError("rate_limited", retry_after_s=3)])
        request = GenerationRequest(messages=(Message("user", (TextPart("oi"),)),))
        with pytest.raises(LLMError) as exc:
            await provider.generate(request, model="m")
        return exc.value

    assert run(go()).code == "rate_limited"
