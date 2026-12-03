"""Infraestrutura compartilhada pelos adaptadores (FR-007..FR-010, FR-012; plan SEC-02, SEC-03, SEC-04, SEC-05).

Reúne os tetos, a validação do pedido, o leitor de linhas com teto, o leitor de SSE, o mecanismo de geração
(um único `Final`, cancelamento idempotente, relógio de leitura) e o registro de logs só com metadados.
Só os adaptadores (`anthropic.py`, `ollama.py`) e a fábrica (`provider.py`) importam este módulo; ele importa o
`httpx` e por isso nunca é carregado pelos caminhos do conversor.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

import httpx

from .credentials import mask_text
from .errors import LLMError
from .types import (
    Final,
    GenerationRequest,
    MessageCost,
    ProviderId,
    ResponseEvent,
    TokenUsage,
)

log = logging.getLogger("artigo2md.llm")
debug_log = logging.getLogger("artigo2md.llm.debug")

MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")  # SEC-08
MAX_LINE_BYTES = 1 * 1024 * 1024  # SEC-03: 1 MiB por linha
MAX_RESPONSE_BYTES = 16 * 1024 * 1024  # SEC-03: 16 MiB por resposta
MAX_ERROR_BODY_BYTES = 64 * 1024  # corpo de erro HTTP lido só até aqui (truncado)


@dataclass(frozen=True)
class Limits:
    """Tempos-limite e tetos (research D11; plan SEC-03/SEC-04). Valores padrão são escolhas de design."""

    connect_timeout_s: float = 10.0
    read_timeout_s: float = 60.0
    local_connect_timeout_s: float = 2.0
    probe_total_timeout_s: float = 4.0
    max_request_chars: int = 200_000
    max_tokens_cap: int = 16_384
    max_line_bytes: int = MAX_LINE_BYTES
    max_response_bytes: int = MAX_RESPONSE_BYTES
    debug: bool = False  # única fonte do diagnóstico: `AssistantConfig.debug` (ARTIGO2MD_LLM_DEBUG=1), via `llm_limits()`

    def timeout(self, *, local: bool = False) -> httpx.Timeout:
        connect = self.local_connect_timeout_s if local else self.connect_timeout_s
        return httpx.Timeout(connect=connect, read=self.read_timeout_s, write=connect, pool=connect)


def new_client(limits: Limits | None = None, *, transport: httpx.AsyncBaseTransport | None = None) -> httpx.AsyncClient:
    """Cliente padrão da camada: sem proxy/`.netrc` do ambiente, sem redirecionamento, TLS verificado (SEC-02)."""
    return httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        timeout=(limits or Limits()).timeout(),
        transport=transport,
    )


def validate_model_id(model: object) -> str:
    """O id do modelo vai no corpo JSON e nunca em URL (SEC-08)."""
    if not isinstance(model, str) or not MODEL_ID_RE.fullmatch(model):
        raise ValueError("id de modelo inválido: use 1 a 128 caracteres de [A-Za-z0-9._:-]")
    return model


def validate_request(request: object, limits: Limits) -> GenerationRequest:
    """Validação antes de qualquer conexão (regra comum 1; SEC-04)."""
    if not isinstance(request, GenerationRequest):
        raise LLMError("non_text_content")
    if request.max_tokens > limits.max_tokens_cap:
        raise LLMError("request_too_large", detail=f"max_tokens acima do teto de {limits.max_tokens_cap}")
    if request.total_text_chars() > limits.max_request_chars:
        raise LLMError("request_too_large", detail=f"texto acima do teto de {limits.max_request_chars} caracteres")
    return request


class LimitExceeded(Exception):
    """Linha ou resposta acima do teto (SEC-03)."""


class LineReader:
    """Lê linhas de uma resposta HTTP em fluxo, com teto por linha e por resposta."""

    def __init__(self, response: httpx.Response, max_line: int, max_total: int) -> None:
        self._chunks = response.aiter_bytes()
        self._buf = bytearray()
        self._total = 0
        self._eof = False
        self._max_line = max_line
        self._max_total = max_total

    async def _fill(self) -> bool:
        """Lê mais um pedaço; `False` no fim do fluxo."""
        try:
            chunk = await self._chunks.__anext__()
        except StopAsyncIteration:
            self._eof = True
            return False
        self._total += len(chunk)
        if self._total > self._max_total:
            raise LimitExceeded("resposta acima do teto")
        self._buf.extend(chunk)
        return True

    async def next_line(self) -> bytes | None:
        while True:
            idx = self._buf.find(b"\n")
            if idx >= 0:
                if idx > self._max_line:
                    raise LimitExceeded("linha acima do teto")
                line = bytes(self._buf[:idx])
                del self._buf[: idx + 1]
                return line.rstrip(b"\r")
            if len(self._buf) > self._max_line:
                raise LimitExceeded("linha acima do teto")
            if self._eof:
                if self._buf:
                    line = bytes(self._buf)
                    self._buf.clear()
                    return line.rstrip(b"\r")
                return None
            await self._fill()

    async def read_all(self, limit: int | None = None) -> bytes:
        """Corpo inteiro. Com `limit`, trunca em silêncio (corpo de erro); sem ele, respeita o teto da resposta."""
        while not self._eof:
            await self._fill()
            if limit is not None and len(self._buf) >= limit:
                break
        data = bytes(self._buf)
        self._buf.clear()
        return data if limit is None else data[:limit]


class SSEParser:
    """Agrupa linhas SSE em eventos `(nome, dados)`."""

    def __init__(self) -> None:
        self._event: str | None = None
        self._data: list[str] = []

    def feed(self, line: str) -> tuple[str | None, str] | None:
        if line == "":
            return self.flush()
        if line.startswith(":"):
            return None
        name, _, value = line.partition(":")
        if value.startswith(" "):
            value = value[1:]
        if name == "event":
            self._event = value
        elif name == "data":
            self._data.append(value)
        return None

    def flush(self) -> tuple[str | None, str] | None:
        if not self._data and self._event is None:
            return None
        event = (self._event, "\n".join(self._data))
        self._event = None
        self._data = []
        return event


class _Cancelled(Exception):
    pass


class _ReadTimeout(Exception):
    pass


def configure_debug_logging(enabled: bool) -> None:
    """Dá nível e destino (stderr, o log do container) ao logger de diagnóstico quando o modo está ligado.

    Sem isto os registros `.debug()` seriam descartados na configuração padrão do uvicorn. Desligado (padrão), nada
    é alterado além de retirar o destino que esta função instalou. Idempotente. O conteúdo já chega mascarado.
    """
    existing = [h for h in debug_log.handlers if getattr(h, "_artigo2md_llm_debug", False)]
    if enabled:
        if not existing:
            handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
            handler._artigo2md_llm_debug = True  # type: ignore[attr-defined]
            debug_log.addHandler(handler)
        debug_log.setLevel(logging.DEBUG)
        debug_log.propagate = False  # um único destino; não duplica em handlers de outros loggers
    else:
        for handler in existing:
            debug_log.removeHandler(handler)
        if existing:
            debug_log.setLevel(logging.NOTSET)
            debug_log.propagate = True


class BaseGeneration:
    """Uma geração: estado próprio, um único `Final`, cancelamento idempotente (regras comuns 3, 5, 7).

    Subclasses implementam `_produce()`, um gerador assíncrono que emite `TextDelta`/`ToolCall` e termina com
    exatamente um `Final`. O consumidor itera uma vez; novas iterações não devolvem nada.
    """

    def __init__(self, provider_id: ProviderId, model: str, limits: Limits, secret: str | None = None) -> None:
        self.provider_id = provider_id
        self.model = model
        self._limits = limits
        self._secret = secret  # snapshot da chave desta geração, só para mascarar
        self._cancel_event = asyncio.Event()
        self._response: httpx.Response | None = None
        self._close_lock_done = False
        self._finished = False
        self._started = False
        self._t0 = 0.0
        self._debug_text: list[str] = []

    # ---- API pública -------------------------------------------------------------------------------------
    def __aiter__(self) -> AsyncIterator[ResponseEvent]:
        if self._started:
            return _empty()
        self._started = True
        return self._events()

    async def cancel(self) -> None:
        """Idempotente. Fecha a resposta HTTP e libera a conexão; o último evento passa a ser `Final(cancelled)`."""
        if self._finished:
            return
        self._cancel_event.set()
        await self._close()

    # ---- mecanismo ---------------------------------------------------------------------------------------
    @property
    def _cancelled(self) -> bool:
        return self._cancel_event.is_set()

    async def _events(self) -> AsyncIterator[ResponseEvent]:
        self._t0 = time.monotonic()
        final: Final | None = None
        producer = self._produce()
        try:
            try:
                async for event in producer:
                    if self._cancelled and not isinstance(event, Final):
                        break
                    if isinstance(event, Final):
                        final = event
                        break
                    yield event
            finally:
                await producer.aclose()
            if final is None or (self._cancelled and final.finish_reason != "cancelled"):
                final = self._cancelled_final() if self._cancelled else self._error_final(LLMError("interrupted"))
            self._finished = True
            self._log_final(final)
            yield final
        finally:
            self._finished = True
            await self._close()

    async def _produce(self) -> AsyncIterator[ResponseEvent]:  # pragma: no cover - interface
        raise NotImplementedError
        yield  # noqa: B901

    def _usage_for_final(self) -> TokenUsage:  # pragma: no cover - interface
        raise NotImplementedError

    def _cost_for(self, usage: TokenUsage) -> MessageCost:  # pragma: no cover - interface
        raise NotImplementedError

    def _build_final(
        self,
        finish_reason: Any,
        *,
        provider_finish_reason: str | None = None,
        error: LLMError | None = None,
        usage: TokenUsage | None = None,
    ) -> Final:
        use = usage if usage is not None else self._usage_for_final()
        return Final(
            finish_reason=finish_reason,
            provider_finish_reason=provider_finish_reason,
            usage=use,
            cost=self._cost_for(use),
            error=error,
        )

    def _error_final(self, error: LLMError) -> Final:
        return self._build_final("error", error=error)

    def _cancelled_final(self) -> Final:
        return self._build_final("cancelled")

    def mask(self, text: str | None) -> str | None:
        if text is None:
            return None
        return mask_text(text, self._secret)

    async def _close(self) -> None:
        response, self._response = self._response, None
        if response is not None:
            try:
                await response.aclose()
            except Exception:  # noqa: BLE001 - fechar é best-effort; nada aqui pode mascarar o resultado
                pass

    async def _race(self, awaitable, timeout: float | None):
        """Espera `awaitable` contra o cancelamento e o relógio de leitura (zera a cada chamada)."""
        task = asyncio.ensure_future(awaitable)
        waiter = asyncio.ensure_future(self._cancel_event.wait())
        try:
            done, _ = await asyncio.wait({task, waiter}, timeout=timeout, return_when=asyncio.FIRST_COMPLETED)
        except asyncio.CancelledError:
            task.cancel()
            waiter.cancel()
            raise
        waiter.cancel()
        if task in done:
            return task.result()
        task.cancel()
        await asyncio.wait({task})
        if task.done() and not task.cancelled():
            task.exception()  # consome a exceção do leitor interrompido
        if self._cancelled:
            raise _Cancelled
        raise _ReadTimeout

    async def _send(self, client: httpx.AsyncClient, request: httpx.Request) -> httpx.Response:
        """Abre a conexão sem seguir redirecionamento (SEC-02); cancelável."""
        response = await self._race(client.send(request, stream=True, follow_redirects=False), timeout=None)
        self._response = response
        if self._cancelled:
            await self._close()
            raise _Cancelled
        return response

    def _log_final(self, final: Final) -> None:
        usage = final.usage
        log.info(
            "geração: provedor=%s modelo=%s duração_ms=%d término=%s uso=%s tokens_in=%s tokens_out=%s custo=%s erro=%s",
            self.provider_id.value,
            self.model,
            int((time.monotonic() - self._t0) * 1000),
            final.finish_reason,
            usage.completeness,
            usage.input_tokens,
            usage.output_tokens,
            final.cost.status + (f":{final.cost.amount_usd}" if final.cost.amount_usd is not None else ""),
            final.error.code if final.error else None,
        )
        if self._limits.debug and self._debug_text:
            debug_log.debug("conteúdo da resposta: %s", self.mask("".join(self._debug_text)))

    def _debug(self, label: str, text: str) -> None:
        """Conteúdo só vai ao logger de diagnóstico, ligado por `Limits.debug` (de `ARTIGO2MD_LLM_DEBUG=1`), sempre mascarado."""
        if self._limits.debug:
            debug_log.debug("%s: %s", label, self.mask(text))


async def _empty() -> AsyncIterator[ResponseEvent]:
    return
    yield  # pragma: no cover


async def collect_result(generation: BaseGeneration):
    """Consome o fluxo único e monta o `GenerationResult`; erro em `Final` vira `LLMError` (regra comum 4)."""
    from .types import GenerationResult

    events: list[ResponseEvent] = []
    generation._started = True
    agen = generation._events()
    try:
        async for event in agen:
            events.append(event)
    finally:
        await agen.aclose()
        await generation._close()
    result = GenerationResult.from_events(events)
    if result.error is not None:
        raise result.error
    return result
