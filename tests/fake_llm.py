"""Servidores e provedor simulados da camada de LLM (tarefa 3.1; SC-005, SC-008).

`FakeAnthropicServer` e `FakeOllamaServer` são `httpx.MockTransport`: nenhuma conexão real é aberta. Os formatos
seguem a research D2 (SSE da Anthropic) e D8 (Ollama), sem campo fora dela. Cada servidor registra as requisições
recebidas (esquema, host, porta, caminho, cabeçalhos com a chave mascarada, corpo) para os testes de destino e de
cabeçalho; a chave literal nunca fica no registro.
"""

from __future__ import annotations

import asyncio
import json
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Callable

import httpx

from artigo2md.llm.errors import LLMError
from artigo2md.llm.types import (
    Final,
    GenerationRequest,
    GenerationResult,
    MessageCost,
    ModelCapabilities,
    ProviderId,
    ResponseEvent,
    TextDelta,
    TokenUsage,
    ToolCall,
)

SENSITIVE_HEADERS = {"x-api-key", "authorization"}


# ---------------------------------------------------------------------------------------------------------------
# marcadores de roteiro
# ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Pause:
    """Pausa (segundos) entre dois pedaços emitidos."""

    seconds: float


@dataclass(frozen=True)
class Drop:
    """Queda da conexão no meio do fluxo."""

    error: type[Exception] = httpx.ReadError


@dataclass(frozen=True)
class Wait:
    """Segura o fluxo até o teste liberar o `asyncio.Event`."""

    event: asyncio.Event


@dataclass(frozen=True)
class Raw:
    """Bytes emitidos tal como estão (linhas gigantes, lixo, JSON quebrado)."""

    data: bytes


@dataclass
class RecordedRequest:
    method: str
    scheme: str
    host: str
    port: int | None
    path: str
    query: str
    headers: dict[str, str]
    body: Any
    raw_body: bytes = b""
    key_suffix: str | None = None  # só os 4 últimos caracteres de `x-api-key`, nunca a chave

    def header(self, name: str) -> str | None:
        return self.headers.get(name.lower())


def _record(request: httpx.Request) -> RecordedRequest:
    raw = request.content if request.method != "GET" else b""
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = None
    headers = {
        k.lower(): ("<redacted>" if k.lower() in SENSITIVE_HEADERS else v) for k, v in request.headers.items()
    }
    return RecordedRequest(
        method=request.method,
        scheme=request.url.scheme,
        host=request.url.host,
        port=request.url.port,
        path=request.url.path,
        query=request.url.query.decode() if request.url.query else "",
        headers=headers,
        body=body,
        raw_body=raw,
        key_suffix=(request.headers.get("x-api-key") or "")[-4:] or None,
    )


class _ScriptedStream(httpx.AsyncByteStream):
    """Emite o roteiro item a item, com pausas; conta o que foi realmente emitido."""

    def __init__(self, items: list[Any], owner: "_FakeServer") -> None:
        self._items = items
        self._owner = owner

    async def __aiter__(self) -> AsyncIterator[bytes]:
        for item in self._items:
            if isinstance(item, Pause):
                await asyncio.sleep(item.seconds)
            elif isinstance(item, Wait):
                await item.event.wait()
            elif isinstance(item, Drop):
                raise item.error("conexão derrubada pelo servidor simulado")
            else:
                chunk = item.data if isinstance(item, Raw) else item
                self._owner.emitted_chunks += 1
                self._owner.emitted_at.append(time.monotonic())
                yield chunk

    async def aclose(self) -> None:
        self._owner.closed_streams += 1


class _FakeServer:
    host: str = ""

    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self.emitted_chunks = 0
        self.emitted_at: list[float] = []
        self.closed_streams = 0
        self.transport = httpx.MockTransport(self._dispatch)

    def client(self, **kwargs: Any) -> httpx.AsyncClient:
        """Cliente com a mesma política da fábrica (sem proxy do ambiente, sem redirecionamento)."""
        options: dict[str, Any] = {"trust_env": False, "follow_redirects": False}
        options.update(kwargs)
        return httpx.AsyncClient(transport=self.transport, **options)

    async def _dispatch(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(_record(request))
        return await self.handle(request)

    async def handle(self, request: httpx.Request) -> httpx.Response:  # pragma: no cover - interface
        raise NotImplementedError

    @property
    def hosts(self) -> set[str]:
        return {f"{r.host}:{r.port}" if r.port else r.host for r in self.requests}


# ---------------------------------------------------------------------------------------------------------------
# Anthropic
# ---------------------------------------------------------------------------------------------------------------
def sse(event: str, data: dict[str, Any]) -> bytes:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n".encode()


def message_start(usage: dict[str, Any] | None = None) -> bytes:
    return sse(
        "message_start",
        {
            "type": "message_start",
            "message": {
                "id": "msg_fake",
                "type": "message",
                "role": "assistant",
                "content": [],
                "usage": usage if usage is not None else {"input_tokens": 12, "output_tokens": 1},
            },
        },
    )


def text_block(index: int, pieces: list[str]) -> list[bytes]:
    out = [sse("content_block_start", {"type": "content_block_start", "index": index, "content_block": {"type": "text", "text": ""}})]
    for piece in pieces:
        out.append(
            sse(
                "content_block_delta",
                {"type": "content_block_delta", "index": index, "delta": {"type": "text_delta", "text": piece}},
            )
        )
    out.append(sse("content_block_stop", {"type": "content_block_stop", "index": index}))
    return out


def tool_block(index: int, call_id: str, name: str, json_parts: list[str]) -> list[bytes]:
    out = [
        sse(
            "content_block_start",
            {
                "type": "content_block_start",
                "index": index,
                "content_block": {"type": "tool_use", "id": call_id, "name": name, "input": {}},
            },
        )
    ]
    for part in json_parts:
        out.append(
            sse(
                "content_block_delta",
                {"type": "content_block_delta", "index": index, "delta": {"type": "input_json_delta", "partial_json": part}},
            )
        )
    out.append(sse("content_block_stop", {"type": "content_block_stop", "index": index}))
    return out


def message_end(stop_reason: str = "end_turn", usage: dict[str, Any] | None = None) -> list[bytes]:
    return [
        sse(
            "message_delta",
            {
                "type": "message_delta",
                "delta": {"stop_reason": stop_reason, "stop_sequence": None},
                "usage": usage if usage is not None else {"output_tokens": 7},
            },
        ),
        sse("message_stop", {"type": "message_stop"}),
    ]


PING = sse("ping", {"type": "ping"})


class FakeAnthropicServer(_FakeServer):
    """Simula `POST https://api.anthropic.com/v1/messages` (SSE e resposta única)."""

    host = "api.anthropic.com"

    def __init__(
        self,
        *,
        events: list[Any] | None = None,
        json_response: dict[str, Any] | None = None,
        status: int = 200,
        error_body: Any = None,
        response_headers: dict[str, str] | None = None,
        connect_error: Exception | None = None,
    ) -> None:
        super().__init__()
        self.events = events if events is not None else self.simple_events(["Olá", ", ", "mundo"])
        self.json_response = json_response
        self.status = status
        self.error_body = error_body
        self.response_headers = response_headers or {}
        self.connect_error = connect_error

    # ---- construtores de cenário ---------------------------------------------------------------------------
    @staticmethod
    def simple_events(
        pieces: list[str],
        *,
        stop_reason: str = "end_turn",
        start_usage: dict[str, Any] | None = None,
        end_usage: dict[str, Any] | None = None,
        pause: float = 0.0,
    ) -> list[Any]:
        events: list[Any] = [message_start(start_usage), PING]
        events.append(text_block(0, [])[0])
        for piece in pieces:
            events.append(
                sse(
                    "content_block_delta",
                    {"type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": piece}},
                )
            )
            if pause:
                events.append(Pause(pause))
        events.append(sse("content_block_stop", {"type": "content_block_stop", "index": 0}))
        events.extend(message_end(stop_reason, end_usage))
        return events

    @staticmethod
    def single_message(
        text: str,
        *,
        stop_reason: str = "end_turn",
        usage: dict[str, Any] | None = None,
        tool_uses: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        content: list[dict[str, Any]] = [{"type": "text", "text": text}] if text else []
        content.extend(tool_uses or [])
        return {
            "id": "msg_fake",
            "type": "message",
            "role": "assistant",
            "content": content,
            "stop_reason": stop_reason,
            "usage": usage if usage is not None else {"input_tokens": 12, "output_tokens": 7},
        }

    # ---- tratamento ------------------------------------------------------------------------------------------
    async def handle(self, request: httpx.Request) -> httpx.Response:
        if self.connect_error is not None:
            raise self.connect_error
        body = _record(request).body or {}
        if self.status != 200:
            payload = self.error_body
            if payload is None:
                payload = {"type": "error", "error": {"type": "api_error", "message": "erro simulado"}}
            data = payload if isinstance(payload, (bytes, bytearray)) else json.dumps(payload).encode()
            return httpx.Response(self.status, headers=self.response_headers, content=bytes(data))
        if body.get("stream") is False:
            payload = self.json_response or self.single_message("Olá, mundo")
            return httpx.Response(200, json=payload, headers=self.response_headers)
        headers = {"content-type": "text/event-stream", **self.response_headers}
        return httpx.Response(200, headers=headers, stream=_ScriptedStream(list(self.events), self))


# ---------------------------------------------------------------------------------------------------------------
# Ollama
# ---------------------------------------------------------------------------------------------------------------
def ndjson(obj: dict[str, Any]) -> bytes:
    return (json.dumps(obj) + "\n").encode()


def ollama_chunk(content: str, *, model: str = "fake-model") -> bytes:
    return ndjson({"model": model, "created_at": "2026-12-02T00:00:00Z", "message": {"role": "assistant", "content": content}, "done": False})


def ollama_tool_chunk(name: str, arguments: Any, *, model: str = "fake-model") -> bytes:
    return ndjson(
        {
            "model": model,
            "created_at": "2026-12-02T00:00:00Z",
            "message": {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": name, "arguments": arguments}}]},
            "done": False,
        }
    )


def ollama_done(
    *, done_reason: str | None = "stop", prompt_eval_count: int | None = 9, eval_count: int | None = 4, model: str = "fake-model"
) -> bytes:
    obj: dict[str, Any] = {
        "model": model,
        "created_at": "2026-12-02T00:00:00Z",
        "message": {"role": "assistant", "content": ""},
        "done": True,
    }
    if done_reason is not None:
        obj["done_reason"] = done_reason
    if prompt_eval_count is not None:
        obj["prompt_eval_count"] = prompt_eval_count
    if eval_count is not None:
        obj["eval_count"] = eval_count
    return ndjson(obj)


class FakeOllamaServer(_FakeServer):
    """Simula `host.docker.internal:11434`: `/api/version`, `/api/tags`, `/api/show` e `/api/chat`."""

    host = "host.docker.internal"

    def __init__(
        self,
        *,
        chat_events: list[Any] | None = None,
        chat_status: int = 200,
        chat_error_body: Any = None,
        single_response: dict[str, Any] | None = None,
        version: Any = None,
        tags: Any = None,
        show_capabilities: Any = ("completion", "tools"),
        show_status: int = 200,
        errors: dict[str, Exception] | None = None,
        probe_delay: float = 0.0,
    ) -> None:
        super().__init__()
        self.chat_events = chat_events if chat_events is not None else self.simple_events(["Olá", ", ", "mundo"])
        self.chat_status = chat_status
        self.chat_error_body = chat_error_body
        self.single_response = single_response
        self.version = version if version is not None else {"version": "0.0.0-fake"}
        self.tags = tags if tags is not None else {"models": [{"name": "fake-model"}]}
        self.show_capabilities = show_capabilities  # lista, None (campo ausente)
        self.show_status = show_status
        self.errors = errors or {}  # caminho -> exceção levantada ao receber o pedido
        self.probe_delay = probe_delay

    @staticmethod
    def simple_events(pieces: list[str], **done: Any) -> list[Any]:
        return [*(ollama_chunk(p) for p in pieces), ollama_done(**done)]

    async def handle(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path in self.errors:
            raise self.errors[path]
        body = _record(request).body or {}
        if path == "/api/version":
            if self.probe_delay:
                await asyncio.sleep(self.probe_delay)
            return httpx.Response(200, json=self.version)
        if path == "/api/tags":
            return httpx.Response(200, json=self.tags)
        if path == "/api/show":
            if self.show_status != 200:
                return httpx.Response(self.show_status, json={"error": "falha simulada"})
            payload: dict[str, Any] = {"details": {}}
            if self.show_capabilities is not None:
                payload["capabilities"] = list(self.show_capabilities)
            return httpx.Response(200, json=payload)
        if path == "/api/chat":
            if self.chat_status != 200:
                payload2 = self.chat_error_body if self.chat_error_body is not None else {"error": "erro simulado"}
                return httpx.Response(self.chat_status, json=payload2)
            if body.get("stream") is False:
                final = self.single_response or {
                    "model": "fake-model",
                    "message": {"role": "assistant", "content": "Olá, mundo"},
                    "done": True,
                    "done_reason": "stop",
                    "prompt_eval_count": 9,
                    "eval_count": 4,
                }
                return httpx.Response(200, json=final)
            return httpx.Response(200, headers={"content-type": "application/x-ndjson"}, stream=_ScriptedStream(list(self.chat_events), self))
        return httpx.Response(404, json={"error": "rota desconhecida"})


# ---------------------------------------------------------------------------------------------------------------
# Provedor simulado da interface única
# ---------------------------------------------------------------------------------------------------------------
class _FakeGeneration:
    def __init__(self, provider: "FakeProvider", events: list[Any], error: LLMError | None) -> None:
        self._provider = provider
        self._events = events
        self._error = error
        self._cancel = asyncio.Event()
        self._consumed = False
        self._done = False

    def __aiter__(self) -> AsyncIterator[ResponseEvent]:
        return self._run()

    async def cancel(self) -> None:
        if not self._done:
            self._cancel.set()

    async def _run(self) -> AsyncIterator[ResponseEvent]:
        if self._consumed:
            return
        self._consumed = True
        sent_text = False
        if self._error is None or self._error.code == "interrupted":
            for item in self._events:
                if self._cancel.is_set():
                    break
                if isinstance(item, Pause):
                    await asyncio.sleep(item.seconds)
                    continue
                if isinstance(item, Final):  # `Final` explícito do roteiro (ex.: `max_tokens`): emitido por último
                    continue
                if isinstance(item, TextDelta):
                    sent_text = True
                yield item
                await asyncio.sleep(0)
        self._done = True
        if self._cancel.is_set():
            yield Final("cancelled", usage=TokenUsage(completeness="partial" if sent_text else "absent"), cost=MessageCost("unavailable"))
        elif self._error is not None:
            yield Final("error", usage=TokenUsage(), cost=MessageCost("unavailable"), error=self._error)
        elif any(isinstance(e, Final) for e in self._events):
            yield next(e for e in self._events if isinstance(e, Final))
        else:
            has_tool = any(isinstance(e, ToolCall) for e in self._events)
            yield Final(
                "tool_use" if has_tool else "end_turn",
                usage=TokenUsage(completeness="complete", input_tokens=10, output_tokens=5),
                cost=MessageCost("local_zero", amount_usd="0")
                if self._provider.provider_id is ProviderId.OLLAMA
                else MessageCost("unknown"),
            )


class FakeProvider:
    """`LLMProvider` roteirizado para a `chat-engine` testar sem rede.

    `scripts` é uma fila: cada geração consome o próximo roteiro (lista de `TextDelta`/`ToolCall`/`Pause`, e opcionalmente
    um `Final` explícito que substitui o automático).
    Um item `LLMError` no lugar da lista faz a geração terminar em `Final(error=...)`.
    """

    def __init__(self, scripts: list[Any] | None = None, *, provider_id: ProviderId = ProviderId.ANTHROPIC, tools: str = "supported") -> None:
        self.provider_id = provider_id
        self.scripts = list(scripts or [])
        self.tools = tools
        self.requests: list[tuple[GenerationRequest, str]] = []

    async def capabilities(self, model: str) -> ModelCapabilities:
        return ModelCapabilities(model=model, tools=self.tools)  # type: ignore[arg-type]

    def stream(self, request: GenerationRequest, *, model: str) -> _FakeGeneration:
        self.requests.append((request, model))
        script = self.scripts.pop(0) if self.scripts else [TextDelta("ok")]
        if isinstance(script, LLMError):
            return _FakeGeneration(self, [], script)
        error = None
        if request.tools and self.tools != "supported":
            error = LLMError("tools_not_supported")
        return _FakeGeneration(self, list(script), error)

    async def generate(self, request: GenerationRequest, *, model: str) -> GenerationResult:
        events: list[ResponseEvent] = []
        async for event in self.stream(request, model=model):
            events.append(event)
        result = GenerationResult.from_events(events)
        if result.error is not None:
            raise result.error
        return result


Handler = Callable[[httpx.Request], httpx.Response]
