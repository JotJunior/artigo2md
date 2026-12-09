"""Guardas de borda do gateway (etapa E1 do contrato externo; research D5, D12; FR-001, FR-005, FR-025).

Middleware ASGI puro, o mais externo da aplicação. Ordem dentro de E1, a do contrato: `Origin` (403), `Host` (400),
pré-voo CORS, `Content-Type` (415) e tamanho do corpo (413). Nada aqui lê o corpo além de contar bytes, nem usa o valor de
`Host` para montar URL ou registro (research D5: qualquer `Host` bem formado é aceito). `Origin` é recusado por padrão;
só origens exatas listadas em `ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS` passam, sem cookies (`allow_credentials=False`).

`on_refusal(code, status, scope)` é um gancho OPCIONAL, chamado quando a própria borda recusa o pedido (alimenta o relator
de registros de acesso, tarefa 6.6); falha nele nunca altera a resposta.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, MutableMapping
from typing import Any

from starlette.responses import Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .errors import ERRORS, error_response

logger = logging.getLogger("artigo2md.gateway")

MAX_BODY_BYTES = 64 * 1024  # 64 KiB (research D10: 4000 caracteres x 12 bytes por ponto de código escapado)
MAX_HOST_BYTES = 255
CORS_ALLOW_METHODS = "GET, POST"
CORS_ALLOW_HEADERS = "Authorization, Content-Type"
CORS_EXPOSE_HEADERS = "Retry-After"
_BODY_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_JSON_MEDIA_TYPE = "application/json"

RefusalHook = Callable[[str, int, Scope], None]


def _values(scope: Scope, name: bytes) -> list[bytes]:
    return [value for key, value in scope.get("headers", ()) if key == name]


def valid_host(values: list[bytes]) -> bool:
    """Exatamente um `Host`, de 1 a 255 bytes, sem caractere de controle e sem espaço nas pontas."""
    if len(values) != 1:
        return False
    host = values[0]
    if not 1 <= len(host) <= MAX_HOST_BYTES or host != host.strip():
        return False
    return all(byte >= 0x20 and byte != 0x7F for byte in host)


class EdgeGuard:
    def __init__(
        self, app: ASGIApp, *, allowed_origins: Iterable[str] = (), max_body_bytes: int = MAX_BODY_BYTES,
        on_refusal: RefusalHook | None = None,
    ) -> None:
        self.app = app
        self.allowed_origins = frozenset(allowed_origins)
        self.max_body_bytes = max_body_bytes
        self.on_refusal = on_refusal

    async def _refuse(self, code: str, scope: Scope, receive: Receive, send: Send, headers: dict[str, str] | None = None) -> None:
        if self.on_refusal is not None:
            try:
                self.on_refusal(code, ERRORS[code][0], scope)
            except Exception:  # noqa: BLE001 - o relato nunca muda a resposta
                logger.warning("gateway: falha no gancho de recusa da borda")
        await error_response(code, headers)(scope, receive, send)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # E1 - `Origin`: recusado por padrão; só origem exata da lista.
        origins = _values(scope, b"origin")
        origin: str | None = None
        if origins:
            origin = origins[0].decode("latin-1") if len(origins) == 1 else None
            if origin is None or origin not in self.allowed_origins:
                await self._refuse("origin_not_allowed", scope, receive, send)
                return
        # E1 - `Host`: só a sintaxe; o valor nunca é usado nem registrado.
        if not valid_host(_values(scope, b"host")):
            await self._refuse("invalid_request", scope, receive, send, self._cors(origin))
            return
        # Pré-voo CORS de origem listada: 204 sem corpo, sem `Allow-Credentials` e sem `Max-Age` (contrato).
        if origin is not None and scope["method"] == "OPTIONS" and _values(scope, b"access-control-request-method"):
            headers = {
                **self._cors(origin), "Access-Control-Allow-Methods": CORS_ALLOW_METHODS,
                "Access-Control-Allow-Headers": CORS_ALLOW_HEADERS,
            }
            await Response(status_code=204, headers=headers)(scope, receive, send)
            return

        send = self._with_cors(send, origin)
        # E1 - `Content-Type` (415) e tamanho (413), antes de qualquer leitura do corpo.
        declared = _values(scope, b"content-length")
        chunked = bool(_values(scope, b"transfer-encoding"))
        length: int | None = None
        if declared:
            text = declared[0].decode("latin-1").strip()
            if len(declared) > 1 or not (text.isascii() and text.isdigit()):
                await self._refuse("invalid_request", scope, receive, send)
                return
            length = int(text)
        has_body = chunked or (length is not None and length > 0)
        if has_body and scope["method"] in _BODY_METHODS:
            content_type = (_values(scope, b"content-type") or [b""])[0].decode("latin-1")
            if content_type.split(";", 1)[0].strip().lower() != _JSON_MEDIA_TYPE:
                await self._refuse("unsupported_media_type", scope, receive, send)
                return
        if length is not None and length > self.max_body_bytes:
            await self._refuse("payload_too_large", scope, receive, send)  # sem ler uma linha do corpo
            return
        if not has_body:
            await self.app(scope, receive, send)
            return
        await self._run_counting(scope, receive, send)

    @staticmethod
    def _cors(origin: str | None) -> dict[str, str]:
        if origin is None:
            return {}
        return {"Access-Control-Allow-Origin": origin, "Vary": "Origin", "Access-Control-Expose-Headers": CORS_EXPOSE_HEADERS}

    def _with_cors(self, send: Send, origin: str | None) -> Send:
        extra = self._cors(origin)
        if not extra:
            return send

        async def wrapped(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = [(k, v) for k, v in message.get("headers", ()) if k.lower() not in {b"vary"}]
                headers += [(key.lower().encode("latin-1"), value.encode("latin-1")) for key, value in extra.items()]
                message = {**message, "headers": headers}
            await send(message)

        return wrapped

    async def _run_counting(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Conta os bytes à medida que chegam (corpo em pedaços, sem `Content-Length`). Estourou o limite: responde 413,
        entrega `http.disconnect` ao app (que para de ler) e descarta o que ele ainda tentar enviar."""
        state: MutableMapping[str, Any] = {"received": 0, "rejected": False, "started": False}

        async def counting_receive() -> Message:
            if state["rejected"]:
                return {"type": "http.disconnect"}
            message = await receive()
            if message["type"] == "http.request":
                state["received"] += len(message.get("body", b""))
                if state["received"] > self.max_body_bytes and not state["started"]:
                    state["rejected"] = True
                    await self._refuse("payload_too_large", scope, receive, send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            if state["rejected"]:
                return
            if message["type"] == "http.response.start":
                state["started"] = True
            await send(message)

        try:
            await self.app(scope, counting_receive, guarded_send)
        except Exception:
            if not state["rejected"]:
                raise
