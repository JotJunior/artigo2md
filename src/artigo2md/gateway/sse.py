"""Reescrita do SSE da API para o cliente externo (chat-gateway, tarefa 6.4; research D9; contrato externo `POST
.../messages`; FR-003, FR-006; dec-040).

O gateway LÊ o fluxo da API quadro a quadro (`event:`/`data:`) e EMITE só quadros que ele mesmo serializa a partir da
projeção (`projection.project_event`): nunca repassa bytes da API, então um quadro injetado, um campo novo da chat-engine ou
uma quebra de linha dentro de `data` não chegam ao cliente. O keep-alive é do gateway (`: keep-alive`, constante) e sai
quando a API manda o dela, sem bufferizar. O fluxo termina em `message_final`; se ele se romper antes (conexão caída, API
que fecha sem `message_final`, silêncio acima do tempo ocioso, quadro fora do formato) o cliente recebe UM quadro `error`
com mensagem fixa e a conexão se encerra. Fechar o gerador (cliente que saiu) ou terminar fecha a conexão com a API, o que
cancela a geração (a mensagem fica `interrupted`; não há rota de cancelamento, P6).

Nenhum texto interno (da API, de exceção ou do quadro) entra no que o cliente recebe nem no log (só o TIPO da exceção).
"""
from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import anyio
from starlette.responses import StreamingResponse
from starlette.types import Receive, Scope, Send

from .errors import ERRORS
from .projection import Discarded, project_event
from .upstream import UpstreamStream

logger = logging.getLogger("artigo2md.gateway")

KEEPALIVE_FRAME = ": keep-alive\n\n"
SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}  # fixados aqui, nunca copiados da API (dec-040)
FINAL_EVENT = "message_final"
_KNOWN_EVENTS = frozenset({"message_started", "text_delta", "tool_round", FINAL_EVENT})
_UNAVAILABLE = "gateway_unavailable"


def format_frame(name: str, data: dict[str, Any]) -> str:
    """Quadro SSE do gateway: `data:` é UMA linha de JSON só com ASCII (`ensure_ascii`), então nenhum caractere do modelo ou
    do documento (quebra de linha, U+2028, `\\r`) consegue abrir quadro ou campo novo no cliente."""
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=True, separators=(',', ':'))}\n\n"


def error_frame() -> str:
    return format_frame("error", {"error": {"code": _UNAVAILABLE, "message": ERRORS[_UNAVAILABLE][1]}})


async def _api_frames(stream: UpstreamStream) -> AsyncIterator[tuple[str | None, str]]:
    """Quadros da API: `(None, "")` para keep-alive/comentário solto, ou `(nome do evento, texto de data)`. Quebra de
    linha só em `\\n` (com `\\r` final descartado): é o que a API emite; o `data:` dela é JSON de uma linha."""
    buffer = bytearray()
    event: str | None = None
    data: list[str] = []
    comment = False
    async for chunk in stream.aiter_bytes():
        buffer += chunk
        while True:
            end = buffer.find(b"\n")
            if end < 0:
                break
            raw = bytes(buffer[:end])
            del buffer[: end + 1]
            line = raw[:-1].decode("utf-8") if raw.endswith(b"\r") else raw.decode("utf-8")  # inválido => ValueError
            if line == "":
                if event is not None or data:
                    yield event or "", "\n".join(data)
                elif comment:
                    yield None, ""
                event, data, comment = None, [], False
            elif line.startswith(":"):
                comment = True
            else:
                field, _, value = line.partition(":")
                value = value[1:] if value.startswith(" ") else value
                if field == "event":
                    event = value
                elif field == "data":
                    data.append(value)
                # `id:`, `retry:` e qualquer outro campo são ignorados


async def rewrite_stream(stream: UpstreamStream, discarded: Discarded | None = None) -> AsyncIterator[str]:
    """Quadros do cliente externo, na ordem da API, terminando em `message_final` ou num único quadro `error`."""
    dropped = discarded if discarded is not None else Discarded()
    try:
        try:
            async for name, text in _api_frames(stream):
                if name is None:
                    yield KEEPALIVE_FRAME
                    continue
                if name in _KNOWN_EVENTS:
                    payload = json.loads(text)
                    if not isinstance(payload, dict):
                        raise ValueError("data não é objeto")
                else:
                    payload = {}
                projected = project_event(name, payload, dropped)  # None => evento fora da lista (contado sem conteúdo)
                if projected is None:
                    continue
                yield format_frame(*projected)
                if projected[0] == FINAL_EVENT:
                    return
        except Exception as exc:  # noqa: BLE001 - ruptura: só o TIPO vai ao log, nunca texto da API nem do quadro
            logger.warning("gateway: fluxo da API rompido antes de message_final (%s)", type(exc).__name__)
        else:
            logger.warning("gateway: a API encerrou o fluxo sem message_final")
        yield error_frame()
    finally:
        if dropped.count:
            logger.info("gateway: %d evento(s) da API fora da lista descartado(s)", dropped.count)
        with anyio.CancelScope(shield=True):  # cliente que saiu cancela o gerador: a API ainda precisa ser avisada
            await stream.aclose()


class SseResponse(StreamingResponse):
    """Resposta SSE com os cabeçalhos do gateway. Ao fim (ou quando o servidor cancela porque o cliente saiu) fecha o
    gerador, que fecha a conexão com a API: o Starlette não fecha o iterador sozinho se o cancelamento o pega parado no
    `yield`."""

    def __init__(self, stream: UpstreamStream, discarded: Discarded | None = None) -> None:
        super().__init__(rewrite_stream(stream, discarded), media_type="text/event-stream", headers=SSE_HEADERS)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            closer = getattr(self.body_iterator, "aclose", None)
            if closer is not None:
                with anyio.CancelScope(shield=True):
                    await closer()
