"""Adaptador da Anthropic contra o servidor simulado (tarefa 3.2.8; quickstart 1, 2, 3, 5, 6)."""

from __future__ import annotations

import asyncio
import json
import logging

import httpx
import pytest
from fake_llm import (
    PING,
    Drop,
    FakeAnthropicServer,
    Pause,
    Raw,
    message_end,
    message_start,
    sse,
    text_block,
    tool_block,
)
from llm_support import KEY, FakeNotice, collect, make_deps, request, run, split

from artigo2md.llm._base import Limits
from artigo2md.llm.anthropic import API_URL, API_VERSION, AnthropicProvider
from artigo2md.llm.errors import LLMError
from artigo2md.llm.notice import NOTICE_VERSION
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

MODEL = "claude-haiku-5-5"
TOOL = ToolDefinition("buscar", "Busca trechos", {"type": "object", "properties": {"q": {"type": "string"}}})


def provider(server, **kw):
    return AnthropicProvider(make_deps(server, **kw))


async def final_of(server, req=None, **kw):
    gen = provider(server, **kw).stream(req or request(), model=MODEL)
    return await collect(gen)


# ---- cenário 1: pedido simples -----------------------------------------------------------------------------
def test_pedido_simples_cabecalhos_corpo_e_custo():
    server = FakeAnthropicServer(json_response=FakeAnthropicServer.single_message("Olá, mundo"))
    result = run(provider(server).generate(request("Qual é a pergunta?", system="Seja breve.", stream=False), model=MODEL))
    assert result.text == "Olá, mundo" and result.finish_reason == "end_turn"
    assert result.usage.completeness == "complete" and (result.usage.input_tokens, result.usage.output_tokens) == (12, 7)
    assert result.cost.status == "computed" and result.cost.amount_usd == "0.0000047"
    (req,) = server.requests
    assert (req.method, req.scheme, req.host, req.path) == ("POST", "https", "api.anthropic.com", "/v1/messages")
    assert API_URL == "https://api.anthropic.com/v1/messages"
    assert req.header("anthropic-version") == API_VERSION == "2026-10-21"
    assert req.header("content-type") == "application/json" and req.key_suffix == KEY[-4:]
    body = req.body
    assert set(body) == {"model", "max_tokens", "stream", "system", "messages"}
    assert body["stream"] is False and body["max_tokens"] == 4096 and body["system"] == "Seja breve."
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "Qual é a pergunta?"}]}]
    for banned in ("temperature", "top_p", "top_k", "service_tier", "speed", "inference_geo"):
        assert banned not in body and banned not in req.headers
    assert not any(h.startswith("anthropic-beta") for h in req.headers)


def test_streaming_pedido_leva_stream_true_e_ferramentas():
    server = FakeAnthropicServer()
    run(final_of(server, request(tools=(TOOL,))))
    body = server.requests[0].body
    assert body["stream"] is True
    assert body["tools"] == [{"name": "buscar", "description": "Busca trechos", "input_schema": TOOL.input_schema}]


def test_historico_com_ferramenta_vai_no_formato_da_api():
    server = FakeAnthropicServer()
    req = GenerationRequest(
        messages=(
            Message("user", (TextPart("quero x"),)),
            Message("assistant", (ToolCallPart("toolu_1", "buscar", {"q": "x"}),)),
            Message("user", (ToolResultPart("toolu_1", "achei", is_error=False), ToolResultPart("toolu_2", "falhou", is_error=True))),
        )
    )
    run(final_of(server, req))
    msgs = server.requests[0].body["messages"]
    assert msgs[1]["content"] == [{"type": "tool_use", "id": "toolu_1", "name": "buscar", "input": {"q": "x"}}]
    assert msgs[2]["content"][0] == {"type": "tool_result", "tool_use_id": "toolu_1", "content": "achei"}
    assert msgs[2]["content"][1]["is_error"] is True


# ---- cenário 2: recusas sem conexão -----------------------------------------------------------------------
@pytest.mark.parametrize(
    "kw, code",
    [
        ({"notice": FakeNotice(versions=())}, "notice_not_accepted"),
        ({"key": None}, "key_missing"),
        ({"notice": FakeNotice(versions=(NOTICE_VERSION - 1,))}, "notice_not_accepted"),
        ({"notice": FakeNotice(exc=RuntimeError("banco fora"))}, "notice_not_accepted"),
        ({"key": None, "notice": FakeNotice(versions=())}, "notice_not_accepted"),  # aviso antes da chave
    ],
)
def test_recusas_sem_abrir_conexao(kw, code):
    server = FakeAnthropicServer()
    events = run(final_of(server, **kw))
    assert len(events) == 1 and events[0].finish_reason == "error" and events[0].error.code == code
    assert server.requests == []
    with pytest.raises(LLMError) as exc:
        run(provider(server, **kw).generate(request(), model=MODEL))
    assert exc.value.code == code and server.requests == []


def test_pedido_grande_demais_recusado_antes_da_conexao():
    server = FakeAnthropicServer()
    limits = Limits(max_request_chars=100, max_tokens_cap=1000)
    big = run(final_of(server, request("x" * 101), limits=limits))
    assert big[0].error.code == "request_too_large"
    tokens = run(final_of(server, request(max_tokens=1001), limits=limits))
    assert tokens[0].error.code == "request_too_large"
    assert server.requests == []
    ok = run(final_of(server, request("x" * 100, max_tokens=1000), limits=limits))
    assert ok[-1].finish_reason == "end_turn" and len(server.requests) == 1


def test_validacao_do_pedido_vem_antes_do_aviso():
    notice = FakeNotice(versions=())
    server = FakeAnthropicServer()
    events = run(final_of(server, request("x" * 500), notice=notice, limits=Limits(max_request_chars=10)))
    assert events[0].error.code == "request_too_large" and notice.calls == 0


def test_conteudo_nao_textual_e_modelo_invalido():
    with pytest.raises(LLMError) as exc:
        TextPart(b"bytes")  # type: ignore[arg-type]
    assert exc.value.code == "non_text_content"
    server = FakeAnthropicServer()
    with pytest.raises(ValueError):
        provider(server).stream(request(), model="../etc/passwd")
    with pytest.raises(ValueError):
        provider(server).stream(request(), model="a" * 129)
    assert server.requests == []


# ---- cenário 3: 401 e a chave nunca exposta ---------------------------------------------------------------
def test_401_com_a_chave_no_corpo_vira_key_rejected_mascarada(caplog):
    body = {"type": "error", "error": {"type": "authentication_error", "message": f"invalid x-api-key: {KEY}"}}
    server = FakeAnthropicServer(status=401, error_body=body)
    with caplog.at_level(logging.DEBUG, logger="artigo2md.llm"):
        events = run(final_of(server))
        with pytest.raises(LLMError) as exc:
            run(provider(server).generate(request(), model=MODEL))
    err = events[0].error
    assert err.code == "key_rejected" and exc.value.code == "key_rejected"
    for text in (str(err), repr(err), err.detail or "", str(exc.value), caplog.text):
        assert KEY not in text and KEY[8:30] not in text
    assert "***" in (err.detail or "")
    assert len(server.requests) == 2  # um pedido por chamada: nada de repetição


def test_429_com_e_sem_retry_after_e_sem_nova_tentativa():
    server = FakeAnthropicServer(status=429, error_body={"type": "error", "error": {"type": "rate_limit_error", "message": "limite"}}, response_headers={"retry-after": "12"})
    events = run(final_of(server))
    assert events[0].error.code == "rate_limited" and events[0].error.retry_after_s == 12
    assert len(server.requests) == 1
    sem = FakeAnthropicServer(status=429, error_body={"type": "error", "error": {"type": "rate_limit_error", "message": "limite"}})
    assert run(final_of(sem))[0].error.retry_after_s is None


@pytest.mark.parametrize(
    ("status", "code"), [(402, "insufficient_credit"), (403, "permission_denied"), (529, "provider_overloaded")]
)
def test_saldo_permissao_e_sobrecarga_tem_codigo_proprio_mascarado(status, code):
    """CHK034: 402, 403 e 529 viram códigos próprios pelo status, mesmo com `type` genérico ou corpo ilegível."""
    server = FakeAnthropicServer(status=status, error_body={"type": "error", "error": {"type": "api_error", "message": f"eco da chave {KEY}"}})
    (final,) = run(final_of(server))
    assert final.error.code == code and KEY not in str(final.error) and len(server.requests) == 1
    assert run(final_of(FakeAnthropicServer(status=status, error_body=b"lixo")))[0].error.code == code


@pytest.mark.parametrize("status", [400, 404, 413, 500, 504])
def test_demais_http_vira_provider_error_mascarado(status):
    server = FakeAnthropicServer(status=status, error_body={"type": "error", "error": {"type": "api_error", "message": f"eco da chave {KEY}"}})
    (final,) = run(final_of(server))
    assert final.error.code == "provider_error" and str(status) in final.error.detail
    assert KEY not in str(final.error) and len(server.requests) == 1


def test_corpo_de_erro_ilegivel_nao_quebra_o_mapeamento():
    server = FakeAnthropicServer(status=502, error_body=b"<html>bad gateway</html>")
    assert run(final_of(server))[0].error.code == "provider_error"
    assert run(final_of(FakeAnthropicServer(status=401, error_body=b"lixo")))[0].error.code == "key_rejected"


def test_redirecionamento_nao_e_seguido():
    server = FakeAnthropicServer(status=302, response_headers={"location": "https://evil.example/v1/messages"}, error_body=b"")
    (final,) = run(final_of(server))
    assert final.error.code == "provider_error" and server.hosts == {"api.anthropic.com"}


def test_erro_de_rede_e_tempo():
    refused = FakeAnthropicServer(connect_error=httpx.ConnectError("sem rota"))
    assert run(final_of(refused))[0].error.code == "no_connection"
    slow = FakeAnthropicServer(connect_error=httpx.ConnectTimeout("lento"))
    assert run(final_of(slow))[0].error.code == "timeout"
    read = FakeAnthropicServer(connect_error=httpx.ReadTimeout("lento"))
    assert run(final_of(read))[0].error.code == "timeout"


# ---- cenário 5: streaming, cancelamento e queda ------------------------------------------------------------
def test_streaming_entrega_o_primeiro_pedaco_antes_do_ultimo_ser_emitido_e_equivale_ao_generate():
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["um ", "dois ", "tres"], pause=0.05))

    async def go():
        p = provider(server)
        gen = p.stream(request(), model=MODEL)
        marks = []
        events = []
        async for event in gen:
            events.append(event)
            if isinstance(event, TextDelta):
                marks.append(server.emitted_chunks)
        streamed = await p.generate(request(stream=True), model=MODEL)
        single = await AnthropicProvider(make_deps(FakeAnthropicServer(json_response=FakeAnthropicServer.single_message("um dois tres")))).generate(
            request(stream=False), model=MODEL
        )
        return events, marks, streamed, single

    events, marks, streamed, single = run(go())
    text, _, finals = split(events)
    assert text == "um dois tres" == streamed.text == single.text
    assert marks[0] < marks[-1] and len(finals) == 1 and events[-1] is finals[0]
    assert streamed.usage == events[-1].usage and streamed.cost == events[-1].cost
    assert (streamed.usage.input_tokens, streamed.usage.output_tokens) == (single.usage.input_tokens, single.usage.output_tokens)


def test_uso_cumulativo_e_completo_so_com_message_delta_final():
    events = [message_start({"input_tokens": 100, "output_tokens": 1}), *text_block(0, ["a"]), *message_end("end_turn", {"output_tokens": 50})]
    (*_, final) = run(final_of(FakeAnthropicServer(events=events)))
    assert final.usage.completeness == "complete" and final.usage.input_tokens == 100 and final.usage.output_tokens == 50
    sem_delta = [message_start(), *text_block(0, ["a"]), sse("message_stop", {"type": "message_stop"})]
    (*_, parcial) = run(final_of(FakeAnthropicServer(events=sem_delta)))
    assert parcial.usage.completeness == "partial" and parcial.cost.status == "unavailable"


def test_cancelamento_no_meio():
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["um", "dois", "tres"], pause=0.2))

    async def go():
        gen = provider(server).stream(request(), model=MODEL)
        got = []
        async for event in gen:
            got.append(event)
            if isinstance(event, TextDelta):
                await gen.cancel()
                await gen.cancel()  # idempotente
        await gen.cancel()  # depois do fim também
        return got

    got = run(go())
    final = got[-1]
    assert final.finish_reason == "cancelled" and final.error is None
    assert final.usage.completeness == "partial" and final.cost.status == "unavailable"
    assert sum(1 for e in got if not isinstance(e, TextDelta)) == 1
    assert server.closed_streams == 1 and len(got) == 2


def test_cancelamento_de_outra_tarefa_destrava_a_leitura():
    release = asyncio.Event  # sem uso: o servidor fica parado em Pause longa

    server = FakeAnthropicServer(events=[message_start(), *text_block(0, ["a"]), Pause(30)])

    async def go():
        gen = provider(server).stream(request(), model=MODEL)
        it = gen.__aiter__()
        first = await it.__anext__()
        task = asyncio.ensure_future(it.__anext__())
        await asyncio.sleep(0.05)
        await gen.cancel()
        last = await asyncio.wait_for(task, 2)
        return first, last

    first, last = run(go())
    assert isinstance(first, TextDelta) and last.finish_reason == "cancelled"


def test_cancelar_antes_de_iterar_nao_abre_conexao():
    server = FakeAnthropicServer()

    async def go():
        gen = provider(server).stream(request(), model=MODEL)
        await gen.cancel()
        return await collect(gen)

    events = run(go())
    assert len(events) == 1 and events[0].finish_reason == "cancelled" and events[0].usage.completeness == "absent"
    assert server.requests == []


def test_queda_sem_message_stop_e_interrupted_com_o_texto_ja_entregue():
    server = FakeAnthropicServer(events=[message_start(), *text_block(0, ["parcial"])[:2], Drop()])
    events = run(final_of(server))
    text, _, finals = split(events)
    assert text == "parcial" and finals[0].finish_reason == "error" and finals[0].error.code == "interrupted"
    assert finals[0].usage.completeness == "partial" and finals[0].cost.status == "unavailable"
    fim = [message_start(), *text_block(0, ["abc"])]  # fluxo acaba sem message_stop
    (*_, final) = run(final_of(FakeAnthropicServer(events=fim)))
    assert final.error.code == "interrupted"


def test_event_error_no_fluxo_mapeado_pelo_type():
    def err(kind, msg="x"):
        return [message_start(), *text_block(0, ["a"])[:2], sse("error", {"type": "error", "error": {"type": kind, "message": msg}})]

    assert run(final_of(FakeAnthropicServer(events=err("overloaded_error"))))[-1].error.code == "provider_overloaded"
    assert run(final_of(FakeAnthropicServer(events=err("billing_error"))))[-1].error.code == "insufficient_credit"
    assert run(final_of(FakeAnthropicServer(events=err("permission_error"))))[-1].error.code == "permission_denied"
    assert run(final_of(FakeAnthropicServer(events=err("api_error"))))[-1].error.code == "provider_error"
    assert run(final_of(FakeAnthropicServer(events=err("rate_limit_error"))))[-1].error.code == "rate_limited"
    assert run(final_of(FakeAnthropicServer(events=err("authentication_error"))))[-1].error.code == "key_rejected"
    (*_, final) = run(final_of(FakeAnthropicServer(events=err("api_error", f"vazou {KEY}"))))
    assert KEY not in str(final.error)


def test_ping_zera_o_relogio_de_leitura_e_silencio_estoura():
    limits = Limits(read_timeout_s=0.15)
    vivos = [message_start(), PING, Pause(0.1), PING, Pause(0.1), PING, Pause(0.1), *text_block(0, ["ok"]), *message_end()]
    (*_, final) = run(final_of(FakeAnthropicServer(events=vivos), limits=limits))
    assert final.finish_reason == "end_turn"  # 0,3 s no total, mas nunca 0,15 s sem nada
    mudos = [message_start(), PING, Pause(0.5), *text_block(0, ["tarde"]), *message_end()]
    (*_, estouro) = run(final_of(FakeAnthropicServer(events=mudos), limits=limits))
    assert estouro.error.code == "timeout" and estouro.usage.completeness == "partial"


def test_tetos_de_linha_e_de_resposta():
    limits = Limits(max_line_bytes=1000, max_response_bytes=5000)
    gigante = [message_start(), Raw(b"data: " + b"x" * 5000 + b"\n\n")]
    (*_, a) = run(final_of(FakeAnthropicServer(events=gigante), limits=limits))
    assert a.error.code == "provider_error"
    muitas = [message_start()] + [PING] * 1000
    (*_, b) = run(final_of(FakeAnthropicServer(events=muitas), limits=limits))
    assert b.error.code == "provider_error"
    lixo = [message_start(), Raw(b"event: content_block_delta\ndata: {nao e json\n\n")]
    (*_, c) = run(final_of(FakeAnthropicServer(events=lixo)))
    assert c.error.code == "provider_error"


@pytest.mark.parametrize(
    "stop, finish, provider_reason",
    [
        ("end_turn", "end_turn", "end_turn"),
        ("max_tokens", "max_tokens", "max_tokens"),
        ("stop_sequence", "stop_sequence", "stop_sequence"),
        ("pause_turn", "pause_turn", "pause_turn"),
        ("refusal", "refusal", "refusal"),
        ("model_context_window_exceeded", "context_exceeded", "model_context_window_exceeded"),
        ("algo_novo", "other", "algo_novo"),
    ],
)
def test_stop_reason_vira_finish_reason(stop, finish, provider_reason):
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["texto parcial"], stop_reason=stop))
    events = run(final_of(server))
    text, _, finals = split(events)
    assert text == "texto parcial" and finals[0].finish_reason == finish
    assert finals[0].provider_finish_reason == provider_reason and finals[0].error is None


def test_geracoes_simultaneas_com_estado_independente_e_snapshot_da_chave():
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["a", "b"], pause=0.05))
    deps = make_deps(server)
    p = AnthropicProvider(deps)

    async def go():
        g1 = p.stream(request("um"), model=MODEL)
        deps.vault.deliver("sk-ant-OUTRA-chave-9999")  # troca depois do início de g1
        g2 = p.stream(request("dois"), model=MODEL)
        r1, r2 = await asyncio.gather(collect(g1), collect(g2))
        return r1, r2

    r1, r2 = run(go())
    assert split(r1)[0] == "ab" == split(r2)[0] and len(split(r1)[2]) == len(split(r2)[2]) == 1
    assert sorted(r.key_suffix for r in server.requests) == sorted([KEY[-4:], "9999"])
    deps.vault.clear()
    assert run(final_of(server, key=None))[0].error.code == "key_missing"


def test_cancelar_uma_geracao_nao_afeta_a_outra():
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events(["a", "b", "c"], pause=0.05))
    p = provider(server)

    async def go():
        g1, g2 = p.stream(request(), model=MODEL), p.stream(request(), model=MODEL)

        async def cancel_first():
            async for event in g1:
                if isinstance(event, TextDelta):
                    await g1.cancel()
            return

        await asyncio.gather(cancel_first(), collect(g2))
        return await collect(g2)

    run(go())  # não deve levantar; o segundo fluxo termina normalmente


# ---- cenário 6: ferramentas --------------------------------------------------------------------------------
def test_ferramenta_em_tres_partes_vira_um_unico_toolcall():
    events = [message_start(), *text_block(0, ["vou buscar"]), *tool_block(1, "toolu_9", "buscar", ['{"q": "dopam', 'ina em', ' adultos"}']), *message_end("tool_use")]
    out = run(final_of(FakeAnthropicServer(events=events), request(tools=(TOOL,))))
    text, calls, finals = split(out)
    assert text == "vou buscar" and calls == [ToolCall("toolu_9", "buscar", {"q": "dopamina em adultos"})]
    assert finals[0].finish_reason == "tool_use" and out[-1] is finals[0] and out.index(calls[0]) < len(out) - 1


def test_chamada_de_ferramenta_sem_argumentos():
    events = [message_start(), *tool_block(0, "toolu_1", "buscar", []), *message_end("tool_use")]
    _, calls, _ = split(run(final_of(FakeAnthropicServer(events=events))))
    assert calls[0].arguments == {}


def test_json_quebrado_e_nao_objeto_viram_invalid_tool_call():
    for parts in (['{"q": "abc'], ["[1, 2]"], ['"texto"']):
        events = [message_start(), *tool_block(0, "toolu_1", "buscar", parts), *message_end("tool_use")]
        out = run(final_of(FakeAnthropicServer(events=events)))
        _, calls, finals = split(out)
        assert calls == [] and finals[0].error.code == "invalid_tool_call"
        assert finals[0].error.raw_for_diagnostics == "".join(parts)
        assert "".join(parts) not in str(finals[0].error) + repr(finals[0].error)


def test_tool_use_aberto_no_message_stop_e_invalido():
    events = [message_start(), *tool_block(0, "toolu_1", "buscar", ['{"q":'])[:2], *message_end("tool_use")]
    assert run(final_of(FakeAnthropicServer(events=events)))[-1].error.code == "invalid_tool_call"


def test_resposta_unica_com_ferramenta():
    message = FakeAnthropicServer.single_message("", stop_reason="tool_use", tool_uses=[{"type": "tool_use", "id": "toolu_2", "name": "buscar", "input": {"q": "x"}}])
    result = run(provider(FakeAnthropicServer(json_response=message)).generate(request(tools=(TOOL,), stream=False), model=MODEL))
    assert result.tool_calls == (ToolCall("toolu_2", "buscar", {"q": "x"}),) and result.finish_reason == "tool_use"


def test_modo_diagnostico_so_registra_conteudo_quando_ligado(caplog):
    server = FakeAnthropicServer(events=FakeAnthropicServer.simple_events([f"resposta com {KEY}"]))
    with caplog.at_level(logging.DEBUG, logger="artigo2md.llm"):
        run(final_of(server, request("PERGUNTA-SECRETA")))
        padrao = caplog.text
        assert "PERGUNTA-SECRETA" not in padrao and "resposta com" not in padrao and "provedor=anthropic" in padrao
        caplog.clear()
        run(final_of(server, request("PERGUNTA-SECRETA"), limits=Limits(debug=True)))
    assert "PERGUNTA-SECRETA" in caplog.text and KEY not in caplog.text and KEY[8:30] not in caplog.text
