"""Adaptador do Ollama e sonda do container contra o servidor simulado (tarefa 3.3.7; quickstart 6 e 9)."""

from __future__ import annotations

import asyncio
import dataclasses
import time

import httpx
import pytest
from fake_llm import (
    Drop,
    FakeOllamaServer,
    Pause,
    Raw,
    ndjson,
    ollama_chunk,
    ollama_done,
    ollama_tool_chunk,
)
from llm_support import collect, make_deps, request, run, split

from artigo2md.llm._base import Limits
from artigo2md.llm.errors import LLMError
from artigo2md.llm.ollama import CHAT_URL, OllamaProvider
from artigo2md.llm.types import (
    GenerationRequest,
    Message,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolDefinition,
    ToolResultPart,
)

MODEL = "fake-model:latest"
TOOL = ToolDefinition("buscar", "Busca trechos", {"type": "object", "properties": {"q": {"type": "string"}}})


def provider(server, **kw):
    return OllamaProvider(make_deps(server, key=None, **kw))


async def stream_all(server, req=None, **kw):
    return await collect(provider(server, **kw).stream(req or request(), model=MODEL))


def test_pedido_e_destino_unico():
    server = FakeOllamaServer()
    result = run(provider(server).generate(request("Oi", system="Seja breve.", max_tokens=300, stream=False), model=MODEL))
    assert result.text == "Olá, mundo" and result.finish_reason == "end_turn"
    (req,) = server.requests
    assert CHAT_URL == "http://host.docker.internal:11434/api/chat"
    assert (req.scheme, req.host, req.port, req.path) == ("http", "host.docker.internal", 11434, "/api/chat")
    assert server.hosts == {"host.docker.internal:11434"}
    assert req.body == {
        "model": MODEL,
        "messages": [{"role": "system", "content": "Seja breve."}, {"role": "user", "content": "Oi"}],
        "stream": False,
        "options": {"num_predict": 300},
    }


def test_streaming_texto_uso_e_custo_local_zero():
    server = FakeOllamaServer(chat_events=[ollama_chunk("um "), Pause(0.05), ollama_chunk("dois"), ollama_done(prompt_eval_count=11, eval_count=5)])

    async def go():
        gen = provider(server).stream(request(), model=MODEL)
        marks, events = [], []
        async for e in gen:
            events.append(e)
            if isinstance(e, TextDelta):
                marks.append(server.emitted_chunks)
        return events, marks

    events, marks = run(go())
    text, _, finals = split(events)
    assert text == "um dois" and marks[0] < 3 and len(finals) == 1 and events[-1] is finals[0]
    final = finals[0]
    assert final.finish_reason == "end_turn" and final.provider_finish_reason == "stop"
    assert final.usage.completeness == "complete" and (final.usage.input_tokens, final.usage.output_tokens) == (11, 5)
    assert final.cost.status == "local_zero" and final.cost.amount_usd == "0"
    assert server.requests[0].body["stream"] is True


def test_equivalencia_entre_generate_e_stream():
    server = FakeOllamaServer(chat_events=FakeOllamaServer.simple_events(["Olá", ", ", "mundo"]))
    streamed = run(provider(server).generate(request(stream=True), model=MODEL))
    single = run(provider(server).generate(request(stream=False), model=MODEL))
    assert streamed.text == single.text == "Olá, mundo"
    assert streamed.usage == single.usage and streamed.cost == single.cost


def test_done_reason_sem_correspondencia_vira_other():
    server = FakeOllamaServer(chat_events=[ollama_chunk("x"), ollama_done(done_reason="load")])
    (*_, final) = run(stream_all(server))
    assert final.finish_reason == "other" and final.provider_finish_reason == "load"
    sem = FakeOllamaServer(chat_events=[ollama_chunk("x"), ollama_done(done_reason=None, prompt_eval_count=None, eval_count=None)])
    (*_, f2) = run(stream_all(sem))
    assert f2.finish_reason == "other" and f2.usage.completeness == "absent" and f2.cost.status == "local_zero"


def test_ferramentas_suportadas_viram_toolcall_local():
    server = FakeOllamaServer(chat_events=[ollama_chunk("vou buscar"), ollama_tool_chunk("buscar", {"q": "x"}), ollama_tool_chunk("buscar", {"q": "y"}), ollama_done()])
    out = run(stream_all(server, request(tools=(TOOL,))))
    text, calls, finals = split(out)
    assert text == "vou buscar"
    assert calls == [ToolCall("local-1", "buscar", {"q": "x"}), ToolCall("local-2", "buscar", {"q": "y"})]
    assert finals[0].finish_reason == "tool_use"
    chat = [r for r in server.requests if r.path == "/api/chat"][0]
    assert chat.body["tools"] == [{"type": "function", "function": {"name": "buscar", "description": "Busca trechos", "parameters": TOOL.input_schema}}]


def test_historico_com_ferramenta_vai_no_formato_do_ollama():
    server = FakeOllamaServer()
    req = GenerationRequest(
        messages=(
            Message("user", (TextPart("quero x"),)),
            Message("assistant", (TextPart("buscando"), ToolCallPart("local-1", "buscar", {"q": "x"}))),
            Message("user", (ToolResultPart("local-1", "achei"),)),
        )
    )
    run(stream_all(server, req))
    assert server.requests[0].body["messages"] == [
        {"role": "user", "content": "quero x"},
        {"role": "assistant", "content": "buscando", "tool_calls": [{"function": {"name": "buscar", "arguments": {"q": "x"}}}]},
        {"role": "tool", "content": "achei"},
    ]


@pytest.mark.parametrize("caps", [("completion",), None])
def test_tools_not_supported_antes_de_conectar_no_chat(caps):
    server = FakeOllamaServer(show_capabilities=caps)
    (final,) = run(stream_all(server, request(tools=(TOOL,))))
    assert final.error.code == "tools_not_supported"
    assert [r.path for r in server.requests] == ["/api/show"]
    with pytest.raises(LLMError) as exc:
        run(provider(server).generate(request(tools=(TOOL,)), model=MODEL))
    assert exc.value.code == "tools_not_supported"
    assert not any(r.path == "/api/chat" for r in server.requests)


def test_show_com_falha_de_formato_ou_http_e_unknown():
    assert run(provider(FakeOllamaServer(show_status=500)).capabilities(MODEL)).tools == "unknown"
    assert run(provider(FakeOllamaServer(show_capabilities=None)).capabilities(MODEL)).tools == "unknown"
    assert run(provider(FakeOllamaServer(show_capabilities=("completion",))).capabilities(MODEL)).tools == "unsupported"
    caps = run(provider(FakeOllamaServer()).capabilities(MODEL))
    assert caps.tools == "supported" and caps.streaming == "supported"
    down = FakeOllamaServer(errors={"/api/show": httpx.ConnectError("recusada")})
    assert run(provider(down).capabilities(MODEL)).tools == "unknown"


def test_ferramentas_com_ollama_fora_do_ar_vira_local_unavailable():
    down = FakeOllamaServer(errors={"/api/show": httpx.ConnectError("recusada")})
    (final,) = run(stream_all(down, request(tools=(TOOL,))))
    assert final.error.code == "local_unavailable"


def test_sem_ferramentas_nao_consulta_o_show_e_resultado_definitivo_fica_em_cache():
    server = FakeOllamaServer()
    run(stream_all(server))
    assert [r.path for r in server.requests] == ["/api/chat"]
    p = provider(server)
    run(p.capabilities(MODEL))
    run(p.capabilities(MODEL))
    assert [r.path for r in server.requests].count("/api/show") == 1


def test_argumentos_que_nao_sao_objeto_viram_invalid_tool_call():
    for bad in ("texto solto", [1, 2], None):
        server = FakeOllamaServer(chat_events=[ollama_tool_chunk("buscar", bad), ollama_done()])
        (*_, final) = run(stream_all(server, request(tools=(TOOL,))))
        assert final.error.code == "invalid_tool_call"


def test_queda_no_meio_e_local_unavailable_com_texto_ja_entregue():
    server = FakeOllamaServer(chat_events=[ollama_chunk("parcial"), Drop()])
    out = run(stream_all(server))
    text, _, finals = split(out)
    assert text == "parcial" and finals[0].error.code == "local_unavailable"
    assert "Ollama" in finals[0].error.message and finals[0].cost.status == "local_zero"
    corta = FakeOllamaServer(chat_events=[ollama_chunk("sem done")])
    assert run(stream_all(corta))[-1].error.code == "local_unavailable"


def test_conexao_recusada_e_erro_http_e_erro_no_fluxo():
    refused = FakeOllamaServer(errors={"/api/chat": httpx.ConnectError("recusada")})
    assert run(stream_all(refused))[0].error.code == "local_unavailable"
    nome = FakeOllamaServer(errors={"/api/chat": httpx.ConnectError("name resolution failed")})
    assert run(stream_all(nome))[0].error.code == "local_unavailable"
    nf = FakeOllamaServer(chat_status=404, chat_error_body={"error": "model 'x' not found"})
    (final,) = run(stream_all(nf))
    assert final.error.code == "local_unavailable" and "not found" in final.error.detail and len(nf.requests) == 1
    emfluxo = FakeOllamaServer(chat_events=[ndjson({"error": "falha no modelo"})])
    assert run(stream_all(emfluxo))[-1].error.code == "local_unavailable"
    lento = FakeOllamaServer(errors={"/api/chat": httpx.ReadTimeout("lento")})
    assert run(stream_all(lento))[0].error.code == "timeout"


def test_tetos_e_resposta_invalida():
    limits = Limits(max_line_bytes=500, max_response_bytes=2000)
    gigante = FakeOllamaServer(chat_events=[Raw(b'{"message":{"content":"' + b"x" * 600 + b'"}}\n')])
    assert run(stream_all(gigante, limits=limits))[-1].error.code == "local_unavailable"
    muitas = FakeOllamaServer(chat_events=[ollama_chunk("y" * 100)] * 40 + [ollama_done()])
    assert run(stream_all(muitas, limits=limits))[-1].error.code == "local_unavailable"
    lixo = FakeOllamaServer(chat_events=[Raw(b"isto nao e json\n")])
    assert run(stream_all(lixo))[-1].error.code == "local_unavailable"


def test_cancelamento_e_geracoes_simultaneas():
    server = FakeOllamaServer(chat_events=[ollama_chunk("um"), Pause(30), ollama_chunk("dois"), ollama_done()])

    async def go():
        gen = provider(server).stream(request(), model=MODEL)
        got = []
        async for e in gen:
            got.append(e)
            if isinstance(e, TextDelta):
                task = asyncio.ensure_future(gen.cancel())
                await task
                await gen.cancel()
        return got

    got = run(go())
    assert got[-1].finish_reason == "cancelled" and got[-1].cost.status == "local_zero" and server.closed_streams == 1
    ok = FakeOllamaServer(chat_events=[ollama_chunk("a"), Pause(0.05), ollama_chunk("b"), ollama_done()])
    p = provider(ok)

    async def two():
        return await asyncio.gather(collect(p.stream(request(), model=MODEL)), collect(p.stream(request(), model=MODEL)))

    a, b = run(two())
    assert split(a)[0] == split(b)[0] == "ab"


def test_pedido_grande_e_modelo_invalido_sem_conexao():
    server = FakeOllamaServer()
    (final,) = run(stream_all(server, request("x" * 50), limits=Limits(max_request_chars=10)))
    assert final.error.code == "request_too_large" and server.requests == []
    with pytest.raises(ValueError):
        provider(server).stream(request(), model="a b")
    assert server.requests == []


# ---- sonda do container ------------------------------------------------------------------------------------
def test_sonda_pronta_e_sem_modelos():
    ok = run(provider(FakeOllamaServer(version={"version": "0.9.1"}, tags={"models": [{"name": "a:1"}, {"name": "b:2"}]})).probe())
    assert ok.reachable and ok.version == "0.9.1" and ok.models == ("a:1", "b:2")
    vazio = run(provider(FakeOllamaServer(tags={"models": []})).probe())
    assert vazio.reachable and vazio.models == ()


@pytest.mark.parametrize(
    "server",
    [
        FakeOllamaServer(errors={"/api/version": httpx.ConnectError("recusada")}),  # porta fechada
        FakeOllamaServer(errors={"/api/version": httpx.ConnectError("name resolution failed")}),  # nome não resolve
        FakeOllamaServer(version={"hello": "outro serviço"}),  # outro serviço na porta
        FakeOllamaServer(version=["nao", "objeto"]),
        FakeOllamaServer(tags={"models": "nao-lista"}),
        FakeOllamaServer(tags={"models": [{"sem_nome": 1}]}),
    ],
)
def test_sonda_nao_alcancavel(server):
    probe = run(provider(server).probe())
    assert probe.reachable is False and probe.models == () and probe.version is None


def test_sonda_respeita_o_tempo_maximo_de_4s():
    server = FakeOllamaServer(probe_delay=5)
    t0 = time.monotonic()
    probe = run(provider(server, limits=Limits(probe_total_timeout_s=0.2)).probe())
    assert probe.reachable is False and time.monotonic() - t0 < 1.5
    assert Limits().probe_total_timeout_s == 4.0
    assert run(provider(FakeOllamaServer(errors={"/api/version": httpx.ReadTimeout("t")})).probe()).reachable is False
    assert all(r.host == "host.docker.internal" for r in server.requests)


# ── porta configurável do Ollama (llm-providers 8.4.1, dec-047): só a porta muda, o host é fixo ──────────────────
from artigo2md.llm.ollama import DEFAULT_OLLAMA_PORT, OllamaEndpoints, is_valid_port  # noqa: E402


def test_the_default_port_is_11434_and_the_default_endpoints_match_the_module_constants():
    assert DEFAULT_OLLAMA_PORT == 11434
    assert OllamaEndpoints().chat == CHAT_URL and OllamaEndpoints().base == "http://host.docker.internal:11434"


def test_a_custom_port_changes_only_the_port_in_every_request_and_the_probe():
    server = FakeOllamaServer()
    p = provider(server, ollama_port=12345)
    run(p.generate(request("Oi", stream=False), model=MODEL))
    probe = run(p.probe())
    assert probe.reachable is True
    run(p.capabilities(MODEL))
    assert server.hosts == {"host.docker.internal:12345"}
    assert {r.path for r in server.requests} >= {"/api/chat", "/api/version", "/api/tags"}
    assert all((r.scheme, r.host, r.port) == ("http", "host.docker.internal", 12345) for r in server.requests)


@pytest.mark.parametrize("bad", [0, 65536, -1, "11434", None, 1.5, True])
def test_an_invalid_port_is_refused_before_any_connection(bad):
    server = FakeOllamaServer()
    with pytest.raises(ValueError):
        provider(server, ollama_port=bad)
    assert server.requests == []
    assert not is_valid_port(bad)


def test_the_endpoints_never_accept_a_host_only_a_port():
    assert [f.name for f in dataclasses.fields(OllamaEndpoints)] == ["port"]
    with pytest.raises(TypeError):
        OllamaEndpoints(host="evil.example")  # type: ignore[call-arg]
