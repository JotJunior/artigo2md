"""Reescrita do SSE do gateway (chat-gateway, tarefas 6.4.1 a 6.4.4; research D9; contrato externo `POST .../messages`).

A API é um servidor falso (`httpx.MockTransport`) que serve BYTES pelo mesmo `format_event` da API real. O que se confere é o
que o cliente externo RECEBE: só quadros serializados pelo gateway a partir da projeção, terminando em `message_final` ou num
único `error`, e que desconexão do cliente fecha a conexão com a API.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from artigo2md.api.live import KEEPALIVE_FRAME as API_KEEPALIVE
from artigo2md.api.live import format_event
from artigo2md.gateway import sse
from artigo2md.gateway.config import EdgeConfig
from artigo2md.gateway.projection import Discarded
from artigo2md.gateway.upstream import UpstreamClient

KEY = "chave-interna-0123456789-ABCDEF"
TOKEN = "a2m_gw_" + "A" * 43
SECRET = "texto-interno-secreto-XYZ"
CONFIG = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": KEY, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
ERROR_FRAME = (
    'event: error\ndata: {"error":{"code":"gateway_unavailable","message":"O servi\\u00e7o de conversa n\\u00e3o est\\u00e1 '
    'dispon\\u00edvel agora."}}\n\n'
)


def message(**override) -> dict:
    base = {
        "id": 10, "conversation_id": 1, "role": "assistant", "content": "O prazo é de 12 meses.", "status": "completed",
        "status_reason": None, "error": None, "provider": "anthropic", "model": "haiku", "cost": {"status": "computed"},
        "annotations": None, "notices": [], "proposals": [{"id": 1}], "created_at": "2026-12-08T10:00:00+00:00",
        "finished_at": "2026-12-08T10:00:03+00:00",
    }
    return {**base, **override}


def api_flow(*, final: dict | None = None) -> list[str]:
    return [
        format_event("message_started", {
            "conversation_id": 1, "user_message_id": 9, "message_id": 10, "provider": "anthropic", "model": "haiku"}),
        format_event("tool_round", {"message_id": 10, "round": 1, "calls": [{"name": "search_passages", "arguments": {"q": "x"}}]}),
        format_event("text_delta", {"message_id": 10, "text": "O prazo "}),
        format_event("text_delta", {"message_id": 10, "text": "é de 12 meses."}),
        format_event("message_final", {"message": final or message()}),
    ]


class Source(httpx.AsyncByteStream):
    """Corpo da resposta da API: entrega os pedaços, depois termina, trava (`hang`) ou falha (`error`)."""

    def __init__(self, chunks, *, hang: bool = False, error: Exception | None = None) -> None:
        self.chunks = [c.encode() if isinstance(c, str) else c for c in chunks]
        self.hang, self.error = hang, error
        self.closed = False
        self.sent = asyncio.Event()

    async def __aiter__(self):
        for chunk in self.chunks:
            yield chunk
        self.sent.set()
        if self.error is not None:
            raise self.error
        if self.hang:
            await asyncio.sleep(3600)

    async def aclose(self) -> None:
        self.closed = True


def open_stream(source: Source, *, api_headers: dict | None = None):
    headers = {"content-type": "text/event-stream", **(api_headers or {})}
    client = UpstreamClient(CONFIG, transport=httpx.MockTransport(lambda r: httpx.Response(200, headers=headers, stream=source)))
    return client.open_stream(token=TOKEN, origin=None, conversation_id=1, content="Qual o prazo?")


async def collect(source: Source, discarded: Discarded | None = None) -> list[str]:
    stream = await open_stream(source)
    return [frame async for frame in sse.rewrite_stream(stream, discarded)]


def run(coro):
    return asyncio.run(coro)


def parse(frame: str) -> tuple[str, dict]:
    lines = frame.split("\n")
    assert lines[0].startswith("event: ") and lines[1].startswith("data: ") and lines[2:] == ["", ""], frame
    return lines[0][7:], json.loads(lines[1][6:])


# ── 6.4.1 só quadros serializados pelo gateway, a partir da projeção ────────────
def test_a_full_answer_is_rewritten_frame_by_frame_and_ends_at_message_final():
    source = Source(api_flow())
    frames = run(collect(source))
    assert [parse(f)[0] for f in frames] == ["message_started", "tool_round", "text_delta", "text_delta", "message_final"]
    started, tool_round, delta, _, final = (parse(f)[1] for f in frames)
    assert started == {"conversation_id": 1, "user_message_id": 9, "message_id": 10}  # sem provider nem model
    assert tool_round == {"message_id": 10, "round": 1}  # sem nome de ferramenta
    assert delta == {"message_id": 10, "text": "O prazo "}
    assert final["message"]["content"] == "O prazo é de 12 meses." and final["message"]["status"] == "completed"
    assert not ({"provider", "model", "cost", "proposals"} & set(final["message"]))
    assert source.closed  # terminou: a conexão com a API foi fechada
    assert not any(("anthropic" in f or "search_passages" in f or "haiku" in f) for f in frames)


def test_bytes_from_the_api_are_never_forwarded_even_when_the_split_is_one_byte_at_a_time():
    raw = "".join(api_flow()).encode()
    frames = run(collect(Source([raw[i:i + 1] for i in range(len(raw))])))
    assert [parse(f)[0] for f in frames] == ["message_started", "tool_round", "text_delta", "text_delta", "message_final"]
    assert frames[0].encode() not in raw and frames[1].encode() not in raw  # reescritos: sem os campos da API


def test_an_interrupted_final_after_revocation_passes_as_the_last_frame():
    final = message(status="interrupted", status_reason="token revogado")
    frames = run(collect(Source(api_flow(final=final))))
    assert parse(frames[-1])[1]["message"]["status"] == "interrupted"


def test_a_line_break_in_text_cannot_open_a_new_frame_or_field_for_the_client():
    hostile = 'a\nevent: message_final\ndata: {"message": {}}\n\nb\r\nc d\u0085e'
    flow = [
        format_event("text_delta", {"message_id": 10, "text": hostile}),  # a API real escreve com ensure_ascii=False
        format_event("message_final", {"message": message()}),
    ]
    frames = run(collect(Source(flow)))
    assert len(frames) == 2  # um text_delta e o final: nada além
    for frame in frames:
        assert frame.count("\n") == 3 and frame.isascii()  # event, data, linha em branco; sem quebra extra, sem U+2028 cru
    assert parse(frames[0]) == ("text_delta", {"message_id": 10, "text": hostile})  # o texto volta íntegro, como dado


def test_a_frame_injected_inside_the_api_text_does_not_reach_the_client_as_a_frame():
    injected = 'x\n\nevent: proposal_created\ndata: {"proposal": {"id": 1}}\n\n'
    frames = run(collect(Source([format_event("text_delta", {"message_id": 10, "text": injected})] + api_flow()[-1:])))
    assert [parse(f)[0] for f in frames] == ["text_delta", "message_final"]


def test_unknown_events_and_proposal_created_are_dropped_and_counted_without_content():
    flow = [
        format_event("proposal_created", {"proposal": {"id": 1, "kind": "convert", "note": SECRET}}),
        "event: evento_novo\ndata: not-json-" + SECRET + "\n\n",  # nem é lido: o evento nem está na lista
        "id: 5\nretry: 10\nevent: text_delta\ndata: " + json.dumps({"message_id": 10, "text": "ok"}) + "\n\n",
    ] + api_flow()[-1:]
    discarded = Discarded()
    frames = run(collect(Source(flow), discarded))
    assert [parse(f)[0] for f in frames] == ["text_delta", "message_final"]
    assert discarded.count == 2 and discarded.names == {"proposal_created": 1, "evento_novo": 1}
    assert SECRET not in "".join(frames) and SECRET not in json.dumps(discarded.names)


def test_everything_after_message_final_is_ignored():
    flow = api_flow() + [format_event("text_delta", {"message_id": 10, "text": "tarde demais"})]
    frames = run(collect(Source(flow)))
    assert parse(frames[-1])[0] == "message_final" and "tarde demais" not in "".join(frames)


# ── keep-alive sem bufferizar ───────────────────────────────────────────────────
def test_the_keepalive_is_emitted_by_the_gateway_as_soon_as_the_api_sends_it_without_waiting_for_more():
    async def go():
        source = Source([api_flow()[0], API_KEEPALIVE, ": " + SECRET + "\n\n"], hang=True)  # depois disso a API fica muda
        stream = await open_stream(source)
        frames = sse.rewrite_stream(stream)
        got = [await asyncio.wait_for(anext(frames), 2) for _ in range(3)]  # sem esperar o fim do fluxo
        await frames.aclose()
        return got, source

    got, source = run(go())
    assert parse(got[0])[0] == "message_started"
    assert got[1] == sse.KEEPALIVE_FRAME == ": keep-alive\n\n"
    assert got[2] == sse.KEEPALIVE_FRAME and SECRET not in "".join(got)  # texto de comentário nunca é repassado
    assert source.closed


# ── 6.4.2 ruptura antes de message_final ────────────────────────────────────────
def error_only(frames: list[str], *, before: int) -> None:
    assert len(frames) == before + 1 and frames[-1] == ERROR_FRAME
    assert all(parse(f)[0] != "error" for f in frames[:-1])


@pytest.mark.parametrize("error", [
    httpx.RemoteProtocolError(SECRET), httpx.ReadError(SECRET), httpx.ReadTimeout(SECRET), RuntimeError(SECRET),
])
def test_a_broken_connection_or_idle_timeout_ends_with_one_fixed_error_frame(error, caplog):
    caplog.set_level("INFO", logger="artigo2md.gateway")
    source = Source(api_flow()[:3], error=error)
    frames = run(collect(source))
    error_only(frames, before=3)
    assert SECRET not in "".join(frames) and SECRET not in caplog.text and type(error).__name__ in caplog.text
    assert source.closed


def test_an_api_that_closes_without_message_final_ends_with_the_error_frame():
    frames = run(collect(Source(api_flow()[:2])))
    error_only(frames, before=2)
    assert run(collect(Source([]))) == [ERROR_FRAME]


@pytest.mark.parametrize("bad", [
    "event: text_delta\ndata: {nao-json " + SECRET + "\n\n",  # JSON inválido
    'event: text_delta\ndata: [1, 2]\n\n',  # não é objeto
    'event: text_delta\n\n',  # sem data
    'event: text_delta\ndata: {"message_id": 1}\n\n',  # campo obrigatório ausente (projeção)
    'event: text_delta\ndata: {"message_id": "1", "text": "x"}\n\n',  # tipo errado (projeção)
    'event: message_final\ndata: {"message": {"id": 1}}\n\n',
    b'event: text_delta\ndata: {"message_id": 1, "text": "\xff\xfe"}\n\n',  # UTF-8 inválido
])
def test_a_frame_out_of_format_is_a_rupture_not_a_pass_through(bad, caplog):
    caplog.set_level("INFO", logger="artigo2md.gateway")
    frames = run(collect(Source([api_flow()[0], bad, api_flow()[-1]])))
    error_only(frames, before=1)  # o que veio antes sai; o quadro ruim e o resto não
    assert SECRET not in "".join(frames) + caplog.text


def test_the_error_frame_is_valid_sse_with_the_contract_body_and_nothing_else():
    assert parse(sse.error_frame()) == ("error", {"error": {"code": "gateway_unavailable", "message": "O serviço de conversa não está disponível agora."}})
    assert sse.error_frame() == ERROR_FRAME


# ── 6.4.3 desconexão do cliente e fechamento ────────────────────────────────────
def test_closing_the_generator_because_the_client_left_closes_the_connection_with_the_api():
    async def go():
        source = Source(api_flow()[:2], hang=True)
        stream = await open_stream(source)
        frames = sse.rewrite_stream(stream)
        await anext(frames)
        assert not source.closed
        await frames.aclose()  # o servidor ASGI fecha o gerador quando o cliente desconecta
        return source

    assert run(go()).closed


def test_cancelling_the_task_while_waiting_on_the_api_closes_the_connection_too():
    async def go():
        source = Source(api_flow()[:1], hang=True)
        stream = await open_stream(source)

        async def consume():
            async for _ in sse.rewrite_stream(stream):
                pass

        task = asyncio.ensure_future(consume())
        await asyncio.wait_for(source.sent.wait(), 2)
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return source

    assert run(go()).closed


async def call_asgi(response, *, disconnect_after: float | None):
    sent: list[dict] = []

    async def receive():
        if disconnect_after is None:
            await asyncio.sleep(3600)
        await asyncio.sleep(disconnect_after)
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    await response({"type": "http", "method": "POST", "path": "/", "headers": []}, receive, send)
    return sent


def test_the_sse_response_has_the_gateway_headers_not_the_ones_from_the_api():
    async def go():
        source = Source(api_flow())
        stream = await open_stream(source, api_headers={"cache-control": "public, max-age=99", "x-api-interno": "1", "set-cookie": "a=b"})
        return await call_asgi(sse.SseResponse(stream), disconnect_after=None), source

    sent, source = run(go())
    start = sent[0]
    headers = {k.decode(): v.decode() for k, v in start["headers"]}
    assert start["status"] == 200 and headers["content-type"].startswith("text/event-stream")
    assert headers["cache-control"] == "no-cache" and headers["x-accel-buffering"] == "no"
    assert "x-api-interno" not in headers and "set-cookie" not in headers
    body = b"".join(m.get("body", b"") for m in sent[1:]).decode()
    assert body.count("event: ") == 5 and body.rstrip("\n").endswith("}}")
    assert source.closed


def test_a_client_that_disconnects_mid_answer_cancels_the_generation_through_the_sse_response():
    async def go():
        source = Source(api_flow()[:2], hang=True)
        stream = await open_stream(source)
        sent = await asyncio.wait_for(call_asgi(sse.SseResponse(stream), disconnect_after=0.2), 5)
        return sent, source.closed

    sent, closed = run(go())
    assert closed  # a conexão com a API foi fechada: a API cancela a geração (mensagem `interrupted`)
    assert b"message_started" in b"".join(m.get("body", b"") for m in sent[1:])


def test_a_client_that_disconnects_while_the_generator_is_parked_at_a_yield_still_closes_the_api_connection():
    async def go():
        source = Source(api_flow())  # a API já entregou tudo; o gerador fica parado no `yield` enquanto o cliente é lento

        async def slow_send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                await asyncio.sleep(0.3)

        stream = await open_stream(source)
        response = sse.SseResponse(stream)

        async def receive():
            await asyncio.sleep(0.1)
            return {"type": "http.disconnect"}

        await asyncio.wait_for(response({"type": "http", "method": "POST", "path": "/", "headers": []}, receive, slow_send), 5)
        return source.closed  # lido AGORA: o `asyncio.run` fecharia geradores soltos só ao terminar

    assert run(go())


# ── isolamento ──────────────────────────────────────────────────────────────────
def test_importing_sse_pulls_no_api_store_llm_or_database_package():
    import subprocess
    import sys

    code = (
        "import sys, artigo2md.gateway.sse;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
