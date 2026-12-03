"""Adaptador da API de Mensagens da Anthropic sobre `httpx`, sem o SDK (research D1, D2; contrato "Mapeamento Anthropic").

Formatos de evento (`message_start` com `message.usage`, `content_block_start`/`_delta`/`_stop`, `message_delta`
com `delta.stop_reason` e `usage` cumulativo, `message_stop`, `ping`, `error`) seguem a documentação de streaming
(S5, research D2). Eventos de tipo desconhecido são ignorados: a documentação admite tipos novos. Os campos de
`usage` e o valor `model_context_window_exceeded` vêm da research D2/D4. A conferência dos formatos contra a API
real é o teste opt-in `ARTIGO2MD_ANTHROPIC=1` (quickstart, cenário 13).

Sem nova tentativa e sem troca de provedor (FR-009): um pedido gera no máximo uma conexão.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, Any, AsyncIterator

import httpx

from ._base import (
    MAX_ERROR_BODY_BYTES,
    BaseGeneration,
    LimitExceeded,
    LineReader,
    SSEParser,
    _Cancelled,
    _ReadTimeout,
    collect_result,
    validate_model_id,
    validate_request,
)
from .errors import LLMError
from .notice import is_notice_accepted
from .pricing import compute_cost
from .types import (
    Final,
    GenerationRequest,
    GenerationResult,
    MessageCost,
    ModelCapabilities,
    ProviderId,
    ResponseEvent,
    TextDelta,
    TextPart,
    TokenUsage,
    ToolCall,
    ToolCallPart,
    ToolResultPart,
)

if TYPE_CHECKING:  # pragma: no cover
    from .provider import LLMDeps

API_URL = "https://api.anthropic.com/v1/messages"  # research D2 (S4, S5)
API_HOST = "api.anthropic.com"
API_VERSION = "2026-10-21"  # research D2 (S3)

# `stop_reason` (S7) -> `finish_reason`. Valor fora desta tabela vira "other" com o original preservado.
_FINISH = {
    "end_turn": "end_turn",
    "max_tokens": "max_tokens",
    "stop_sequence": "stop_sequence",
    "tool_use": "tool_use",
    "pause_turn": "pause_turn",
    "refusal": "refusal",
    "model_context_window_exceeded": "context_exceeded",
}

# `type` do erro da API (S6) -> código tipificado. Todo o resto vira `provider_error`.
_ERROR_TYPES = {
    "authentication_error": "key_rejected",
    "billing_error": "insufficient_credit",
    "permission_error": "permission_denied",
    "rate_limit_error": "rate_limited",
    "timeout_error": "timeout",
    "overloaded_error": "provider_overloaded",
}

# Status HTTP (S6: 402 `billing_error`, 403 `permission_error`, 529 `overloaded_error`) -> código tipificado,
# decidido pelo status mesmo quando o corpo do erro vem ilegível (CHK034, decisão do operador em 2026-12-03).
_STATUS_CODES = {
    402: "insufficient_credit",
    403: "permission_denied",
    529: "provider_overloaded",
}

_USAGE_INT_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
_USAGE_STR_FIELDS = ("service_tier", "speed", "inference_geo")


def _int_or_none(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _merge_usage(acc: dict[str, Any], raw: object) -> None:
    """Acumula `usage` (cumulativo): o valor mais novo não nulo vence."""
    if not isinstance(raw, dict):
        return
    for name in _USAGE_INT_FIELDS:
        value = _int_or_none(raw.get(name))
        if value is not None:
            acc[name] = value
    for name in _USAGE_STR_FIELDS:
        value = raw.get(name)
        if isinstance(value, str):
            acc[name] = value
    creation = raw.get("cache_creation")
    if isinstance(creation, dict):
        v5 = _int_or_none(creation.get("ephemeral_5m_input_tokens"))
        v1 = _int_or_none(creation.get("ephemeral_1h_input_tokens"))
        if v5 is not None:
            acc["cache_creation_5m_tokens"] = v5
        if v1 is not None:
            acc["cache_creation_1h_tokens"] = v1


def _usage(acc: dict[str, Any], completeness: str) -> TokenUsage:
    if not acc:
        return TokenUsage(completeness="absent")
    return TokenUsage(
        completeness=completeness,  # type: ignore[arg-type]
        input_tokens=acc.get("input_tokens"),
        output_tokens=acc.get("output_tokens"),
        cache_read_input_tokens=acc.get("cache_read_input_tokens"),
        cache_creation_input_tokens=acc.get("cache_creation_input_tokens"),
        cache_creation_5m_tokens=acc.get("cache_creation_5m_tokens"),
        cache_creation_1h_tokens=acc.get("cache_creation_1h_tokens"),
        service_tier=acc.get("service_tier"),
        speed=acc.get("speed"),
        inference_geo=acc.get("inference_geo"),
    )


def build_body(request: GenerationRequest, model: str, *, stream: bool) -> dict[str, Any]:
    """Corpo do pedido: só `model`, `max_tokens`, `stream`, `system`, `messages` e `tools`.

    Nunca `temperature`, `top_p`, `top_k`, cabeçalho beta, `service_tier`, `speed` nem `inference_geo`
    (research D2: removidos ou fora do uso desta camada).
    """
    messages: list[dict[str, Any]] = []
    for message in request.messages:
        content: list[dict[str, Any]] = []
        for part in message.content:
            if isinstance(part, TextPart):
                content.append({"type": "text", "text": part.text})
            elif isinstance(part, ToolCallPart):
                content.append({"type": "tool_use", "id": part.call_id, "name": part.name, "input": part.arguments})
            elif isinstance(part, ToolResultPart):
                block: dict[str, Any] = {"type": "tool_result", "tool_use_id": part.call_id, "content": part.content}
                if part.is_error:
                    block["is_error"] = True
                content.append(block)
            else:  # inalcançável: o tipo `Message` já recusa
                raise LLMError("non_text_content")
        messages.append({"role": message.role, "content": content})
    body: dict[str, Any] = {
        "model": model,
        "max_tokens": request.max_tokens,
        "stream": stream,
        "messages": messages,
    }
    if request.system:
        body["system"] = request.system
    if request.tools:
        body["tools"] = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in request.tools
        ]
    return body


def _parse_retry_after(value: str | None) -> int | None:
    if value is None:
        return None
    value = value.strip()
    return int(value) if value.isdigit() else None


class AnthropicProvider:
    provider_id = ProviderId.ANTHROPIC

    def __init__(self, deps: "LLMDeps") -> None:
        if deps.client is None:
            raise ValueError("AnthropicProvider exige um cliente httpx (use build_provider)")
        self._deps = deps

    async def capabilities(self, model: str) -> ModelCapabilities:
        validate_model_id(model)
        return ModelCapabilities(model=model, tools="supported")

    def stream(self, request: GenerationRequest, *, model: str) -> "_AnthropicGeneration":
        validate_model_id(model)
        return _AnthropicGeneration(self._deps, request, model, streaming=True)

    async def generate(self, request: GenerationRequest, *, model: str) -> GenerationResult:
        """Honra `request.stream`: `True` consome o SSE, `False` usa a resposta única. Erro vira `LLMError`."""
        validate_model_id(model)
        generation = _AnthropicGeneration(self._deps, request, model, streaming=bool(request.stream))
        return await collect_result(generation)

    async def aclose(self) -> None:
        if getattr(self._deps, "owns_client", False) and self._deps.client is not None:
            await self._deps.client.aclose()


class _AnthropicGeneration(BaseGeneration):
    def __init__(self, deps: "LLMDeps", request: GenerationRequest, model: str, *, streaming: bool) -> None:
        # Snapshot da chave no início: troca ou remoção posterior só afeta as gerações seguintes (research D6).
        self._key = deps.vault.snapshot()
        super().__init__(ProviderId.ANTHROPIC, model, deps.limits, secret=self._key)
        self._deps = deps
        self._request = request
        self._streaming = streaming
        self._usage_acc: dict[str, Any] = {}
        self._saw_final_usage = False
        self._saw_delta = False

    # ---- BaseGeneration ----------------------------------------------------------------------------------
    def _usage_for_final(self) -> TokenUsage:
        return _usage(self._usage_acc, "partial")

    def _cost_for(self, usage: TokenUsage) -> MessageCost:
        return compute_cost(self._deps.prices, ProviderId.ANTHROPIC, self.model, usage)

    def _failure(self, error: LLMError) -> Final:
        return self._error_final(error)

    # ---- portões -----------------------------------------------------------------------------------------
    async def _gates(self) -> LLMError | None:
        """Ordem fixa antes de abrir conexão: pedido, aviso, chave (regras comuns 1 e 2)."""
        try:
            validate_request(self._request, self._deps.limits)
        except LLMError as exc:
            return exc
        if not await is_notice_accepted(self._deps.notice_reader):
            return LLMError("notice_not_accepted")
        if self._key is None:
            return LLMError("key_missing")
        return None

    # ---- fluxo -------------------------------------------------------------------------------------------
    async def _produce(self) -> AsyncIterator[ResponseEvent]:
        if self._cancelled:
            yield self._cancelled_final()
            return
        error = await self._gates()
        if error is not None:
            yield self._failure(error)
            return
        if self._cancelled:
            yield self._cancelled_final()
            return

        body = build_body(self._request, self.model, stream=self._streaming)
        self._debug("pedido", json.dumps(body, ensure_ascii=False))
        limits = self._deps.limits
        assert self._key is not None
        http_request = self._deps.client.build_request(
            "POST",
            API_URL,
            headers={
                "x-api-key": self._key,
                "anthropic-version": API_VERSION,
                "content-type": "application/json",
            },
            content=json.dumps(body).encode("utf-8"),
            timeout=limits.timeout(),
        )
        try:
            response = await self._send(self._deps.client, http_request)
        except _Cancelled:
            yield self._cancelled_final()
            return
        except httpx.TimeoutException:
            yield self._failure(LLMError("timeout"))
            return
        except httpx.TransportError:
            yield self._failure(LLMError("no_connection"))
            return

        if response.status_code != 200:
            yield self._failure(await self._http_error(response))
            return

        reader = LineReader(response, limits.max_line_bytes, limits.max_response_bytes)
        if self._streaming:
            async for event in self._consume_stream(reader):
                yield event
        else:
            async for event in self._consume_single(reader):
                yield event

    async def _http_error(self, response: httpx.Response) -> LLMError:
        """Mapeia HTTP antes do fluxo (contrato). A mensagem do provedor sempre sai mascarada (FR-012)."""
        status = response.status_code
        detail_type: str | None = None
        message: str | None = None
        try:
            reader = LineReader(response, self._limits.max_line_bytes, self._limits.max_response_bytes)
            raw = await self._race(reader.read_all(MAX_ERROR_BODY_BYTES), self._limits.read_timeout_s)
            parsed = json.loads(raw.decode("utf-8", "replace"))
            err = parsed.get("error") if isinstance(parsed, dict) else None
            if isinstance(err, dict):
                detail_type = err.get("type") if isinstance(err.get("type"), str) else None
                message = err.get("message") if isinstance(err.get("message"), str) else None
        except (_Cancelled, _ReadTimeout, LimitExceeded, httpx.HTTPError, ValueError):
            pass  # corpo ilegível não muda o mapeamento por status
        masked = self.mask(message)
        if status == 401:
            return LLMError("key_rejected", detail=masked)
        if status == 429:
            return LLMError(
                "rate_limited", detail=masked, retry_after_s=_parse_retry_after(response.headers.get("retry-after"))
            )
        if status in _STATUS_CODES:
            return LLMError(_STATUS_CODES[status], detail=masked)
        if 300 <= status < 400:
            return LLMError("provider_error", detail=f"HTTP {status}: redirecionamento recusado")
        code = _ERROR_TYPES.get(detail_type or "", "provider_error")
        if code == "provider_error":
            prefix = f"HTTP {status}" + (f" {detail_type}" if detail_type else "")
            return LLMError("provider_error", detail=f"{prefix}: {masked}" if masked else prefix)
        return LLMError(code, detail=masked)

    def _stream_error(self, data: dict[str, Any]) -> LLMError:
        err = data.get("error")
        err = err if isinstance(err, dict) else {}
        etype = err.get("type") if isinstance(err.get("type"), str) else None
        message = self.mask(err.get("message") if isinstance(err.get("message"), str) else None)
        code = _ERROR_TYPES.get(etype or "", "provider_error")
        if code == "provider_error":
            prefix = etype or "erro"
            return LLMError("provider_error", detail=f"{prefix}: {message}" if message else prefix)
        return LLMError(code, detail=message)

    async def _next_line(self, reader: LineReader) -> bytes | None:
        return await self._race(reader.next_line(), self._limits.read_timeout_s)

    async def _consume_stream(self, reader: LineReader) -> AsyncIterator[ResponseEvent]:
        parser = SSEParser()
        blocks: dict[int, dict[str, Any]] = {}
        stop_reason: str | None = None
        while True:
            try:
                raw = await self._next_line(reader)
            except _Cancelled:
                yield self._cancelled_final()
                return
            except _ReadTimeout:
                yield self._failure(LLMError("timeout"))
                return
            except LimitExceeded:
                yield self._failure(LLMError("provider_error", detail="resposta acima do teto"))
                return
            except httpx.TimeoutException:
                yield self._failure(LLMError("timeout"))
                return
            except httpx.TransportError:
                yield self._failure(LLMError("interrupted"))
                return
            if raw is None:
                event = parser.flush()
                events = [event] if event else []
            else:
                one = parser.feed(raw.decode("utf-8", "replace"))
                events = [one] if one else []
            for name, payload in events:
                try:
                    data = json.loads(payload)
                except ValueError:
                    yield self._failure(LLMError("provider_error", detail="evento inválido recebido do provedor"))
                    return
                if not isinstance(data, dict):
                    yield self._failure(LLMError("provider_error", detail="evento inválido recebido do provedor"))
                    return
                etype = data.get("type") if isinstance(data.get("type"), str) else name
                if etype == "message_start":
                    message = data.get("message")
                    _merge_usage(self._usage_acc, message.get("usage") if isinstance(message, dict) else None)
                elif etype == "content_block_start":
                    block = data.get("content_block")
                    index = data.get("index")
                    if isinstance(block, dict) and isinstance(index, int):
                        if block.get("type") == "tool_use":
                            blocks[index] = {
                                "id": block.get("id"),
                                "name": block.get("name"),
                                "initial": block.get("input"),
                                "buf": [],
                            }
                        elif block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"]:
                            self._debug_text.append(block["text"])
                            yield TextDelta(block["text"])
                elif etype == "content_block_delta":
                    delta = data.get("delta")
                    index = data.get("index")
                    if isinstance(delta, dict):
                        dtype = delta.get("type")
                        if dtype == "text_delta" and isinstance(delta.get("text"), str):
                            if delta["text"]:
                                self._debug_text.append(delta["text"])
                                yield TextDelta(delta["text"])
                        elif dtype == "input_json_delta" and index in blocks:
                            part = delta.get("partial_json")
                            if isinstance(part, str):
                                blocks[index]["buf"].append(part)
                elif etype == "content_block_stop":
                    index = data.get("index")
                    block = blocks.pop(index, None) if isinstance(index, int) else None
                    if block is not None:
                        call_or_error = self._finish_tool_call(block)
                        if isinstance(call_or_error, LLMError):
                            yield self._failure(call_or_error)
                            return
                        yield call_or_error
                elif etype == "message_delta":
                    delta = data.get("delta")
                    if isinstance(delta, dict) and isinstance(delta.get("stop_reason"), str):
                        stop_reason = delta["stop_reason"]
                    _merge_usage(self._usage_acc, data.get("usage"))
                    self._saw_delta = True
                elif etype == "message_stop":
                    if blocks:  # bloco de ferramenta aberto sem `content_block_stop`
                        yield self._failure(LLMError("invalid_tool_call"))
                        return
                    yield self._complete_final(stop_reason)
                    return
                elif etype == "error":
                    yield self._failure(self._stream_error(data))
                    return
                # `ping` e tipos desconhecidos: ignorados (o relógio de leitura zera a cada linha lida)
            if raw is None:
                break
        yield self._failure(LLMError("interrupted"))  # fim do fluxo sem `message_stop`

    def _finish_tool_call(self, block: dict[str, Any]) -> ToolCall | LLMError:
        text = "".join(block["buf"])
        call_id, name = block.get("id"), block.get("name")
        if not isinstance(call_id, str) or not isinstance(name, str):
            return LLMError("invalid_tool_call")
        if text.strip():
            try:
                arguments = json.loads(text)
            except ValueError:
                self._debug("argumentos inválidos de ferramenta", text)
                return LLMError("invalid_tool_call", raw_for_diagnostics=text)
        else:
            arguments = block.get("initial")  # ferramenta sem argumentos: o `input` inicial é `{}`
        if not isinstance(arguments, dict):
            self._debug("argumentos inválidos de ferramenta", text)
            return LLMError("invalid_tool_call", raw_for_diagnostics=text)
        return ToolCall(call_id=call_id, name=name, arguments=arguments)

    def _complete_final(self, stop_reason: str | None) -> Final:
        """`complete` só com o uso final (`message_delta` visto) seguido de `message_stop` (data-model)."""
        completeness = "complete" if self._saw_delta else "partial"
        usage = _usage(self._usage_acc, completeness)
        if stop_reason is None:
            return self._build_final("other", usage=usage)
        finish = _FINISH.get(stop_reason, "other")
        return self._build_final(finish, provider_finish_reason=stop_reason, usage=usage)

    async def _consume_single(self, reader: LineReader) -> AsyncIterator[ResponseEvent]:
        """Resposta sem streaming: um objeto JSON, convertido no mesmo formato de eventos (SC-003)."""
        try:
            raw = await self._race(reader.read_all(), self._limits.read_timeout_s)
        except _Cancelled:
            yield self._cancelled_final()
            return
        except (_ReadTimeout, httpx.TimeoutException):
            yield self._failure(LLMError("timeout"))
            return
        except LimitExceeded:
            yield self._failure(LLMError("provider_error", detail="resposta acima do teto"))
            return
        except httpx.TransportError:
            yield self._failure(LLMError("interrupted"))
            return
        try:
            data = json.loads(raw.decode("utf-8", "replace"))
        except ValueError:
            data = None
        if not isinstance(data, dict) or not isinstance(data.get("content"), list):
            yield self._failure(LLMError("provider_error", detail="resposta inválida recebida do provedor"))
            return
        _merge_usage(self._usage_acc, data.get("usage"))
        self._saw_delta = True
        for block in data["content"]:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str) and block["text"]:
                self._debug_text.append(block["text"])
                yield TextDelta(block["text"])
            elif block.get("type") == "tool_use":
                arguments = block.get("input")
                call_id, name = block.get("id"), block.get("name")
                if not isinstance(arguments, dict) or not isinstance(call_id, str) or not isinstance(name, str):
                    yield self._failure(LLMError("invalid_tool_call"))
                    return
                yield ToolCall(call_id=call_id, name=name, arguments=arguments)
        stop = data.get("stop_reason") if isinstance(data.get("stop_reason"), str) else None
        yield self._complete_final(stop)
