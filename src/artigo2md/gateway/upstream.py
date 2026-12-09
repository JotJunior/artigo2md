"""Cliente do gateway para a API (chat-gateway, tarefa 6.2; research D2, D9, D10; contrato externo "Códigos de erro vindos
da API"; contrato interno `gateway-engine-http.md`).

Garantias, todas por construção:

- **Destino fixo**: a URL da API vem só de `EdgeConfig.api_url`; os caminhos são modelos fixos preenchidos só com inteiros
  positivos. Nenhum campo do pedido do cliente (cabeçalho, corpo, consulta) altera destino, esquema, host ou caminho
  (sem SSRF); redirecionamentos não são seguidos e o ambiente (`HTTP_PROXY`...) é ignorado.
- **Cabeçalhos montados do zero**: `Host: 127.0.0.1` (a API recusa outro, `HostGuard`), a credencial interna, o token do
  cliente em `X-Gateway-Token`, o IP de origem já validado em `X-Gateway-Origin`, `Accept` e `Content-Type`. Nada vem do
  pedido do cliente por cópia: `Authorization` e `X-Gateway-*` dele nunca são repassados (o token entra como valor, não como
  cabeçalho copiado).
- **Nova tentativa**: só `GET`, no máximo 1, só se a conexão falhar ou esgotar o tempo de conexão ANTES de qualquer resposta;
  `POST` nunca é repetido (criar conversa e perguntar não são idempotentes).
- **Erros**: tudo que a API devolve fora da lista do contrato, e toda falha de transporte, vira o MESMO `503
  gateway_unavailable`, sem repassar código interno, texto nem corpo da API. O código interno vai só ao log, filtrado a
  `[a-z0-9_]{1,64}` (nunca conteúdo).

Importa só `httpx` e módulos do próprio pacote (nunca `artigo2md.api`, `store`, `llm`, FR-005).
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import re
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .config import EdgeConfig
from .errors import ERRORS, error_response

logger = logging.getLogger("artigo2md.gateway")

INTERNAL_HOST = "127.0.0.1"  # `Host` fixo da chamada à API (research D2)
ENGINE_PREFIX = "/v1/gateway-engine"

# Códigos da API que passam ao cliente externo, com o status do contrato (mesmo status e mesma mensagem). Qualquer outro
# código, ou o mesmo código com outro status, vira `gateway_unavailable`.
_PASSTHROUGH = frozenset({
    "invalid_request", "not_found", "conversation_busy", "project_archived", "validation_failed", "assistant_unavailable",
    "gateway_token_invalid", "gateway_project_not_allowed", "gateway_cost_cap_reached", "gateway_unpriced_limit_reached",
    "gateway_rate_limited", "gateway_generation_limit",
})
# Mensagem que acompanha a razão da API (contrato: o nome do campo; a razão de disponibilidade em português). Só estes dois.
_API_MESSAGE_CODES = frozenset({"validation_failed", "assistant_unavailable"})
_MAX_API_MESSAGE_CHARS = 300  # [PROPOSTA — limite defensivo da mensagem repassada; sem fonte externa]
_INTERNAL_CODE_RE = re.compile(r"^[a-z0-9_]{1,64}$")
_RETRY_AFTER_RE = re.compile(r"^[0-9]{1,6}$")
_TOKEN_RE = re.compile(r"^[\x21-\x7E]{1,200}$")  # só o que cabe com segurança num cabeçalho; o formato é checado em E4


class UpstreamError(Exception):
    """Falha da chamada à API já traduzida para o que o cliente externo vê (`code` está em `ERRORS`)."""

    def __init__(self, code: str, *, message: str | None = None, retry_after: int | None = None, internal: str | None = None):
        super().__init__(code)  # nunca texto da API
        self.code = code
        self.message = message
        self.retry_after = retry_after
        self.internal = internal  # código interno da API, só para log

    @property
    def status(self) -> int:
        return ERRORS[self.code][0]

    def response(self):
        headers = None if self.retry_after is None else {"Retry-After": str(self.retry_after)}
        return error_response(self.code, headers, self.message)


def _unavailable(internal: str | None = None) -> UpstreamError:
    return UpstreamError("gateway_unavailable", internal=internal)


def _safe_internal(value: Any) -> str | None:
    return value if isinstance(value, str) and _INTERNAL_CODE_RE.fullmatch(value) else None


def _clean_origin(origin: str | None) -> str | None:
    """IP de origem válido ou nada; valor que não é IP nunca vai à API (contrato interno: "ignorado, nunca registrado")."""
    if not origin:
        return None
    try:
        ip = ipaddress.ip_address(origin.strip())
    except ValueError:
        return None
    return None if getattr(ip, "scope_id", None) else str(ip)


def _positive(value: int, name: str) -> int:
    if type(value) is not int or value < 1:  # noqa: E721 - bool não vale
        raise ValueError(f"{name} precisa ser um inteiro positivo")
    return value


def _api_message(code: str, error: dict[str, Any]) -> str | None:
    if code not in _API_MESSAGE_CODES:
        return None
    message = error.get("message")
    if not isinstance(message, str):
        return None
    message = message.strip()
    if not message or len(message) > _MAX_API_MESSAGE_CHARS or not message.isprintable():
        return None
    return message


def map_error(status: int, body: bytes, headers: httpx.Headers) -> UpstreamError:
    """Resposta de erro da API => erro do cliente externo (tabela do contrato; o resto é `gateway_unavailable`)."""
    code: Any = None
    error: dict[str, Any] = {}
    try:
        payload = json.loads(body)
        if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
            error = payload["error"]
            code = error.get("code")
    except (ValueError, UnicodeDecodeError):
        pass
    if isinstance(code, str) and code in _PASSTHROUGH and ERRORS[code][0] == status:
        retry_after = None
        if code == "gateway_rate_limited":  # só ele leva `Retry-After`; o de gerações nunca (contrato)
            raw = headers.get("retry-after", "")
            if _RETRY_AFTER_RE.fullmatch(raw) and int(raw) >= 1:
                retry_after = int(raw)
        return UpstreamError(code, message=_api_message(code, error), retry_after=retry_after)
    internal = _safe_internal(code)
    logger.warning("gateway: resposta da API mapeada para gateway_unavailable (status=%d, code=%s)", status, internal or "?")
    return _unavailable(internal)


class UpstreamStream:
    """Fluxo SSE aberto da API (já com status 200 e `text/event-stream`). Quem consome (`sse.py`) lê o fluxo e
    SEMPRE chama `aclose()`: fechar cancela a geração na API. A leitura ociosa estoura em `STREAM_IDLE_TIMEOUT`
    (`httpx.ReadTimeout`), tratada por quem consome. Entrega BYTES, não linhas: o `httpx` quebra linha também em U+2028,
    U+0085 etc., que o SSE da API (só quebra de linha ASCII) carrega dentro do JSON de `data:`."""

    def __init__(self, response: httpx.Response) -> None:
        self._response = response

    def aiter_bytes(self) -> AsyncIterator[bytes]:
        return self._response.aiter_bytes()

    async def aclose(self) -> None:
        await self._response.aclose()


class UpstreamClient:
    def __init__(self, config: EdgeConfig, *, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._config = config
        self._base = config.api_url
        self._timeout = httpx.Timeout(
            connect=config.connect_timeout, read=config.read_timeout, write=config.read_timeout, pool=config.connect_timeout)
        # Fluxo: o tempo de leitura por pedaço é o OCIOSO (3 x keep-alive); até os cabeçalhos vale `read_timeout` (ver `open_stream`).
        self._stream_timeout = httpx.Timeout(
            connect=config.connect_timeout, read=config.stream_idle_timeout, write=config.read_timeout, pool=config.connect_timeout)
        self._client = httpx.AsyncClient(
            transport=transport, follow_redirects=False, trust_env=False, timeout=self._timeout, headers={})

    async def aclose(self) -> None:
        await self._client.aclose()

    # ── montagem do pedido ───────────────────────────────────────────────────
    def _headers(self, *, token: str | None, origin: str | None, accept: str, has_body: bool) -> dict[str, str]:
        headers = {"Host": INTERNAL_HOST, "Authorization": f"Bearer {self._config.engine_key}", "Accept": accept}
        if token is not None:
            if not _TOKEN_RE.fullmatch(token):
                raise ValueError("token não cabe num cabeçalho")  # o chamador checa o formato (E4) antes
            headers["X-Gateway-Token"] = token
        clean = _clean_origin(origin)
        if clean is not None:
            headers["X-Gateway-Origin"] = clean
        if has_body:
            headers["Content-Type"] = "application/json"
        return headers

    def _request(
        self, method: str, path: str, *, token: str | None, origin: str | None, accept: str, body: Any = None,
        timeout: httpx.Timeout | None = None,
    ) -> httpx.Request:
        content = None if body is None else json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = self._headers(token=token, origin=origin, accept=accept, has_body=content is not None)
        return self._client.build_request(
            method, self._base + path, headers=headers, content=content, timeout=self._timeout if timeout is None else timeout)

    async def _send(self, request: httpx.Request, *, retry: bool) -> httpx.Response:
        attempts = 2 if retry else 1
        for attempt in range(attempts):
            try:
                return await self._client.send(request)
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                if attempt + 1 < attempts:
                    continue  # só antes de qualquer resposta (a conexão nem abriu)
                logger.warning("gateway: API inalcançável (%s)", type(exc).__name__)
                raise _unavailable() from None
            except httpx.HTTPError as exc:  # tempo esgotado, conexão caída, resposta malformada
                logger.warning("gateway: falha na chamada à API (%s)", type(exc).__name__)
                raise _unavailable() from None
        raise _unavailable()  # inalcançável; satisfaz o tipo

    async def _json(self, method: str, path: str, *, token: str, origin: str | None, ok: int, body: Any = None) -> Any:
        request = self._request(method, path, token=token, origin=origin, accept="application/json", body=body)
        response = await self._send(request, retry=method == "GET")
        if response.status_code != ok:
            raise map_error(response.status_code, response.content, response.headers)
        try:
            data = response.json()
        except ValueError:
            logger.warning("gateway: resposta da API sem JSON válido")
            raise _unavailable() from None
        if not isinstance(data, dict):
            logger.warning("gateway: resposta da API não é um objeto JSON")
            raise _unavailable()
        return data

    # ── rotas internas (gateway-engine-http.md) ──────────────────────────────
    async def create_conversation(self, *, token: str, origin: str | None, project_id: int, title: str | None) -> dict[str, Any]:
        body: dict[str, Any] = {"project_id": _positive(project_id, "project_id")}
        if title is not None:
            body["title"] = title
        return await self._json("POST", f"{ENGINE_PREFIX}/conversations", token=token, origin=origin, ok=201, body=body)

    async def get_conversation(self, *, token: str, origin: str | None, conversation_id: int) -> dict[str, Any]:
        path = f"{ENGINE_PREFIX}/conversations/{_positive(conversation_id, 'conversation_id')}"
        return await self._json("GET", path, token=token, origin=origin, ok=200)

    async def list_messages(
        self, *, token: str, origin: str | None, conversation_id: int, limit: int, offset: int,
    ) -> dict[str, Any]:
        if type(offset) is not int or offset < 0:  # noqa: E721
            raise ValueError("offset precisa ser um inteiro >= 0")
        path = f"{ENGINE_PREFIX}/conversations/{_positive(conversation_id, 'conversation_id')}/messages"
        path += f"?limit={_positive(limit, 'limit')}&offset={offset}"
        return await self._json("GET", path, token=token, origin=origin, ok=200)

    async def open_stream(self, *, token: str, origin: str | None, conversation_id: int, content: str) -> UpstreamStream:
        """`POST .../messages` (SSE). Nunca repetido. Antes do primeiro quadro, falha da API é erro normal (`UpstreamError`);
        depois, a ruptura é de quem lê o fluxo (`sse.py`)."""
        path = f"{ENGINE_PREFIX}/conversations/{_positive(conversation_id, 'conversation_id')}/messages"
        request = self._request(
            "POST", path, token=token, origin=origin, accept="text/event-stream", body={"content": content},
            timeout=self._stream_timeout)
        # Até os cabeçalhos vale o tempo de leitura das rotas sem SSE (research D10); depois, o ocioso do fluxo.
        limit = self._config.connect_timeout + self._config.read_timeout
        try:
            response = await asyncio.wait_for(self._client.send(request, stream=True), timeout=limit)
        except asyncio.TimeoutError:
            logger.warning("gateway: a API não respondeu a tempo ao abrir o fluxo")
            raise _unavailable() from None
        except httpx.HTTPError as exc:
            logger.warning("gateway: falha ao abrir o fluxo da API (%s)", type(exc).__name__)
            raise _unavailable() from None
        if response.status_code != 200:
            try:
                body = await response.aread()
            except httpx.HTTPError:
                body = b""
            finally:
                await response.aclose()
            raise map_error(response.status_code, body, response.headers)
        if not response.headers.get("content-type", "").lower().startswith("text/event-stream"):
            await response.aclose()
            logger.warning("gateway: a API não respondeu com text/event-stream")
            raise _unavailable()
        return UpstreamStream(response)

    async def send_access_records(self, records: list[dict[str, Any]]) -> bool:
        """`POST .../access-records` (sem `X-Gateway-Token`; 204). Nunca repetido aqui e nunca levanta: quem relata (6.6)
        mantém o lote na fila quando devolve `False`."""
        try:
            request = self._request(
                "POST", f"{ENGINE_PREFIX}/access-records", token=None, origin=None, accept="application/json",
                body={"records": records})
            response = await self._send(request, retry=False)
        except (UpstreamError, ValueError, TypeError):
            return False
        return response.status_code == 204
