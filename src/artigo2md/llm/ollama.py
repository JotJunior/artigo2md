"""Adaptador do Ollama local e sonda do container (research D7, D8; contrato "Mapeamento Ollama").

O único host é `host.docker.internal` (FR-022): não há endereço configurável. A porta é a padrão (`11434`) ou a
informada pelo usuário no app (inteiro de 1 a 65535, `ARTIGO2MD_OLLAMA_PORT`; research D7 e D9, dec-047). A camada
nunca inicia o Ollama nem sugere expô-lo fora do loopback (FR-029).

Fontes dos campos usados (research D8; reconferidos em 2026-12-02 na especificação de `POST /api/chat` em
https://docs.ollama.com/api/chat): `messages[].role` em `system`/`user`/`assistant`/`tool`; `tool_calls[].function`
com `name` e `arguments` (objeto) e sem identificador; `stream` (padrão `true`, NDJSON); `options.num_predict`
("Maximum number of tokens to generate"); resposta com `message`, `done`, `done_reason`, `prompt_eval_count` e
`eval_count`. O corpo de `POST /api/show` (`model`) e o formato de `/api/version` e `/api/tags` não puderam ser
relidos nessa data (a página de referência respondeu 503): o adaptador os trata de forma estrita e a leitura
falha para o estado seguro (`unknown` / `reachable=false`); o teste opt-in `ARTIGO2MD_OLLAMA=1` os confere.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, AsyncIterator

import httpx

from ._base import (
    BaseGeneration,
    LimitExceeded,
    LineReader,
    _Cancelled,
    _ReadTimeout,
    collect_result,
    validate_model_id,
    validate_request,
)
from .errors import LLMError
from .pricing import compute_cost
from .types import (
    DEFAULT_OLLAMA_PORT,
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

OLLAMA_HOST = "host.docker.internal"
OLLAMA_PORT = DEFAULT_OLLAMA_PORT
BASE_URL = f"http://{OLLAMA_HOST}:{OLLAMA_PORT}"
CHAT_URL = f"{BASE_URL}/api/chat"  # destinos da porta padrão; o adaptador usa `OllamaEndpoints` da porta configurada
SHOW_URL = f"{BASE_URL}/api/show"
VERSION_URL = f"{BASE_URL}/api/version"
TAGS_URL = f"{BASE_URL}/api/tags"


def is_valid_port(value: object) -> bool:
    """Porta TCP válida: inteiro de 1 a 65535 (`bool` não conta)."""
    return isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= 65535


@dataclass(frozen=True)
class OllamaEndpoints:
    """Destinos do Ollama para uma porta: host fixo `host.docker.internal`, nunca um endereço informado."""

    port: int = OLLAMA_PORT

    def __post_init__(self) -> None:
        if not is_valid_port(self.port):
            raise ValueError("porta do Ollama inválida: use um inteiro de 1 a 65535")

    @property
    def base(self) -> str:
        return f"http://{OLLAMA_HOST}:{self.port}"

    @property
    def chat(self) -> str:
        return f"{self.base}/api/chat"

    @property
    def show(self) -> str:
        return f"{self.base}/api/show"

    @property
    def version(self) -> str:
        return f"{self.base}/api/version"

    @property
    def tags(self) -> str:
        return f"{self.base}/api/tags"

_PROBE_BODY_BYTES = 1 * 1024 * 1024
_MAX_PROBE_MODELS = 500
_DETAIL_CHARS = 200


@dataclass(frozen=True)
class LocalProviderProbe:
    """Resultado da sonda do container (data-model, `LocalProviderProbe`)."""

    reachable: bool
    version: str | None = None
    models: tuple[str, ...] = ()
    checked_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


def build_chat_body(request: GenerationRequest, model: str, *, stream: bool) -> dict[str, Any]:
    tool_names: dict[str, str] = {}
    messages: list[dict[str, Any]] = []
    if request.system:
        messages.append({"role": "system", "content": request.system})
    for message in request.messages:
        texts: list[str] = []
        calls: list[dict[str, Any]] = []
        results: list[str] = []
        for part in message.content:
            if isinstance(part, TextPart):
                texts.append(part.text)
            elif isinstance(part, ToolCallPart):
                tool_names[part.call_id] = part.name
                calls.append({"function": {"name": part.name, "arguments": part.arguments}})
            elif isinstance(part, ToolResultPart):
                results.append(part.content)
            else:  # inalcançável
                raise LLMError("non_text_content")
        if message.role == "assistant":
            entry: dict[str, Any] = {"role": "assistant", "content": "\n".join(texts)}
            if calls:
                entry["tool_calls"] = calls
            messages.append(entry)
        else:
            for content in results:
                messages.append({"role": "tool", "content": content})
            if texts:
                messages.append({"role": "user", "content": "\n".join(texts)})
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "stream": stream,
        "options": {"num_predict": request.max_tokens},
    }
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {"name": t.name, "description": t.description, "parameters": t.input_schema},
            }
            for t in request.tools
        ]
    return body


def _count(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def _is_connection_problem(exc: BaseException) -> bool:
    return isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout))


class OllamaProvider:
    provider_id = ProviderId.OLLAMA

    def __init__(self, deps: "LLMDeps") -> None:
        if deps.client is None:
            raise ValueError("OllamaProvider exige um cliente httpx (use build_provider)")
        self._deps = deps
        self._endpoints = OllamaEndpoints(deps.ollama_port)  # porta inválida: ValueError antes de qualquer conexão
        self._capability_cache: dict[str, str] = {}

    # ---- capacidades -------------------------------------------------------------------------------------
    async def _tools_status(self, model: str) -> tuple[str, bool]:
        """`(supported|unsupported|unknown, falha_de_conexao)` lido de `/api/show` (research D8)."""
        cached = self._capability_cache.get(model)
        if cached is not None:
            return cached, False
        limits = self._deps.limits
        try:
            request = self._deps.client.build_request(
                "POST", self._endpoints.show, json={"model": model}, timeout=limits.timeout(local=True)
            )
            response = await self._deps.client.send(request, stream=True, follow_redirects=False)
            try:
                if response.status_code != 200:
                    return "unknown", False
                reader = LineReader(response, limits.max_line_bytes, _PROBE_BODY_BYTES)
                data = json.loads((await reader.read_all()).decode("utf-8", "replace"))
            finally:
                await response.aclose()
        except httpx.HTTPError as exc:
            return "unknown", _is_connection_problem(exc)
        except (LimitExceeded, ValueError):
            return "unknown", False
        caps = data.get("capabilities") if isinstance(data, dict) else None
        if not isinstance(caps, list):  # campo ausente != lista sem "tools"
            return "unknown", False
        status = "supported" if "tools" in caps else "unsupported"
        self._capability_cache[model] = status
        return status, False

    async def capabilities(self, model: str) -> ModelCapabilities:
        validate_model_id(model)
        status, _ = await self._tools_status(model)
        return ModelCapabilities(model=model, tools=status)  # type: ignore[arg-type]

    # ---- geração -----------------------------------------------------------------------------------------
    def stream(self, request: GenerationRequest, *, model: str) -> "_OllamaGeneration":
        validate_model_id(model)
        return _OllamaGeneration(self, request, model, streaming=True)

    async def generate(self, request: GenerationRequest, *, model: str) -> GenerationResult:
        validate_model_id(model)
        return await collect_result(_OllamaGeneration(self, request, model, streaming=bool(request.stream)))

    # ---- sonda do container (research D7) ----------------------------------------------------------------
    async def probe(self) -> LocalProviderProbe:
        """`GET /api/version` e `GET /api/tags` em até 4 s no total. Qualquer falha é `reachable=False`."""
        try:
            return await asyncio.wait_for(self._probe(), timeout=self._deps.limits.probe_total_timeout_s)
        except Exception:  # noqa: BLE001 - nome que não resolve, recusa, tempo, formato inesperado
            return LocalProviderProbe(reachable=False)

    async def _get_json(self, url: str) -> Any:
        limits = self._deps.limits
        request = self._deps.client.build_request("GET", url, timeout=limits.timeout(local=True))
        response = await self._deps.client.send(request, stream=True, follow_redirects=False)
        try:
            if response.status_code != 200:
                raise ValueError("status inesperado")
            reader = LineReader(response, limits.max_line_bytes, _PROBE_BODY_BYTES)
            return json.loads((await reader.read_all()).decode("utf-8", "replace"))
        finally:
            await response.aclose()

    async def _probe(self) -> LocalProviderProbe:
        version = await self._get_json(self._endpoints.version)
        if not isinstance(version, dict) or not isinstance(version.get("version"), str) or not version["version"]:
            return LocalProviderProbe(reachable=False)  # outro serviço na porta (SEC-03)
        tags = await self._get_json(self._endpoints.tags)
        raw_models = tags.get("models") if isinstance(tags, dict) else None
        if not isinstance(raw_models, list):
            return LocalProviderProbe(reachable=False)
        names: list[str] = []
        for item in raw_models[:_MAX_PROBE_MODELS]:
            name = item.get("name") if isinstance(item, dict) else None
            if not isinstance(name, str) or not name:
                return LocalProviderProbe(reachable=False)
            names.append(name)
        return LocalProviderProbe(reachable=True, version=version["version"], models=tuple(names))

    async def aclose(self) -> None:
        if getattr(self._deps, "owns_client", False) and self._deps.client is not None:
            await self._deps.client.aclose()


class _OllamaGeneration(BaseGeneration):
    def __init__(self, provider: OllamaProvider, request: GenerationRequest, model: str, *, streaming: bool) -> None:
        super().__init__(ProviderId.OLLAMA, model, provider._deps.limits)
        self._provider = provider
        self._deps = provider._deps
        self._request = request
        self._streaming = streaming
        self._calls = 0

    def _usage_for_final(self) -> TokenUsage:
        return TokenUsage(completeness="absent")  # o Ollama só informa o uso no `done`

    def _cost_for(self, usage: TokenUsage) -> MessageCost:
        return compute_cost(self._deps.prices, ProviderId.OLLAMA, self.model, usage)

    def _unavailable(self, detail: str | None = None) -> Final:
        return self._error_final(LLMError("local_unavailable", detail=detail))

    async def _produce(self) -> AsyncIterator[ResponseEvent]:
        if self._cancelled:
            yield self._cancelled_final()
            return
        limits = self._deps.limits
        try:
            validate_request(self._request, limits)
        except LLMError as exc:
            yield self._error_final(exc)
            return
        if self._request.tools:
            try:
                status, conn_failed = await self._race(
                    self._provider._tools_status(self.model), limits.probe_total_timeout_s
                )
            except _Cancelled:
                yield self._cancelled_final()
                return
            except _ReadTimeout:
                status, conn_failed = "unknown", False
            if conn_failed:
                yield self._unavailable()
                return
            if status != "supported":
                yield self._error_final(LLMError("tools_not_supported"))
                return

        body = build_chat_body(self._request, self.model, stream=self._streaming)
        self._debug("pedido", json.dumps(body, ensure_ascii=False))
        http_request = self._deps.client.build_request(
            "POST", self._provider._endpoints.chat, json=body, timeout=limits.timeout(local=True)
        )
        try:
            response = await self._send(self._deps.client, http_request)
        except _Cancelled:
            yield self._cancelled_final()
            return
        except httpx.TimeoutException as exc:
            yield self._unavailable() if _is_connection_problem(exc) else self._error_final(LLMError("timeout"))
            return
        except httpx.TransportError:
            yield self._unavailable()
            return

        reader = LineReader(response, limits.max_line_bytes, limits.max_response_bytes)
        if response.status_code != 200:
            yield self._unavailable(await self._error_detail(reader, response.status_code))
            return
        async for event in self._consume(reader):
            yield event

    async def _error_detail(self, reader: LineReader, status: int) -> str:
        detail = f"HTTP {status}"
        try:
            raw = await self._race(reader.read_all(64 * 1024), self._limits.read_timeout_s)
            parsed = json.loads(raw.decode("utf-8", "replace"))
            if isinstance(parsed, dict) and isinstance(parsed.get("error"), str):
                detail += ": " + parsed["error"][:_DETAIL_CHARS]
        except (_Cancelled, _ReadTimeout, LimitExceeded, httpx.HTTPError, ValueError):
            pass
        return detail

    async def _consume(self, reader: LineReader) -> AsyncIterator[ResponseEvent]:
        while True:
            try:
                raw = await self._race(reader.next_line(), self._limits.read_timeout_s)
            except _Cancelled:
                yield self._cancelled_final()
                return
            except (_ReadTimeout, httpx.TimeoutException):
                yield self._error_final(LLMError("timeout"))
                return
            except LimitExceeded:
                yield self._unavailable("resposta acima do teto")
                return
            except httpx.TransportError:
                yield self._unavailable("conexão interrompida")
                return
            if raw is None:
                break
            if not raw.strip():
                continue
            try:
                obj = json.loads(raw.decode("utf-8", "replace"))
            except ValueError:
                obj = None
            if not isinstance(obj, dict):
                yield self._unavailable("resposta inválida")
                return
            if "error" in obj:
                err = obj["error"]
                yield self._unavailable(err[:_DETAIL_CHARS] if isinstance(err, str) else None)
                return
            message = obj.get("message")
            if isinstance(message, dict):
                content = message.get("content")
                if isinstance(content, str) and content:
                    self._debug_text.append(content)
                    yield TextDelta(content)
                tool_calls = message.get("tool_calls")
                if isinstance(tool_calls, list):
                    for item in tool_calls:
                        call = self._tool_call(item)
                        if isinstance(call, LLMError):
                            yield self._error_final(call)
                            return
                        yield call
            if obj.get("done") is True:
                yield self._done_final(obj)
                return
        yield self._unavailable("conexão encerrada antes do fim da resposta")

    def _tool_call(self, item: object) -> ToolCall | LLMError:
        function = item.get("function") if isinstance(item, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        arguments = function.get("arguments") if isinstance(function, dict) else None
        if not isinstance(name, str) or not name or not isinstance(arguments, dict):
            if isinstance(arguments, str):
                self._debug("argumentos inválidos de ferramenta", arguments)
            return LLMError(
                "invalid_tool_call", raw_for_diagnostics=arguments if isinstance(arguments, str) else None
            )
        self._calls += 1
        return ToolCall(call_id=f"local-{self._calls}", name=name, arguments=arguments)

    def _done_final(self, obj: dict[str, Any]) -> Final:
        tokens_in = _count(obj.get("prompt_eval_count"))
        tokens_out = _count(obj.get("eval_count"))
        if tokens_in is not None and tokens_out is not None:
            completeness = "complete"
        elif tokens_in is not None or tokens_out is not None:
            completeness = "partial"
        else:
            completeness = "absent"
        usage = TokenUsage(completeness=completeness, input_tokens=tokens_in, output_tokens=tokens_out)  # type: ignore[arg-type]
        reason = obj.get("done_reason") if isinstance(obj.get("done_reason"), str) else None
        if reason == "stop":
            return self._build_final("tool_use" if self._calls else "end_turn", provider_finish_reason=reason, usage=usage)
        return self._build_final("other", provider_finish_reason=reason, usage=usage)
