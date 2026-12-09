"""Rotas externas do gateway (chat-gateway, tarefa 6.7; contrato `gateway-external-http.md`; FR-002, FR-003, FR-007, FR-010,
FR-011). EXATAMENTE cinco: `GET /health` e as quatro de conversa. Nenhuma outra existe (escrita, conversão, reprocessamento,
gestão, download, proposta, cancelamento, listar conversas): tudo o mais é `404 not_found` (E2).

Ordem de decisão (contrato, "Ordem de decisão"; E1 é do `EdgeGuard`, E2 é do roteador):
- E3: limite de recusas da origem (`origin_limiter`); recusado => `429 gateway_rate_limited` com `Retry-After`, SEM chamar a API.
- E4: forma do token (exatamente um `Authorization: Bearer a2m_gw_...`); falha => o MESMO `401 gateway_token_invalid`.
- E5 e E6 (token conhecido, vivo, e limite do token) e E8 a E12 são da API: o gateway só repassa o resultado já mapeado.
- E7, a parte ESTRUTURAL do corpo (JSON objeto, campo desconhecido, tipo errado => 400; campo obrigatório ausente ou id/faixa
  fora do domínio => 422, citando só o NOME do campo). Os limites de domínio de `title` e `content` (tamanho, controle) ficam
  com a API, que é a única dona dessas regras. O gateway o faz ANTES de chamar a API porque só monta o corpo interno a partir
  de campos já tipados (nunca repassa o corpo do cliente): para um corpo malformado, quem apresenta token bem formado mas
  desconhecido recebe 400 em vez de 401/429. Nada vaza: a resposta não depende de o token existir (decisão desta tarefa).

Nada do cliente altera o destino da chamada à API (`upstream.py`) e nada sai sem passar pela projeção (`projection.py`). O IP
de origem é `CF-Connecting-IP` quando válido, senão o par (informativo e forjável: ver `origin_limiter.py`).
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any, Awaitable, Callable

from fastapi import APIRouter, Request
from starlette.convertors import Convertor, register_url_convertor
from starlette.responses import JSONResponse, Response

from .. import __version__
from .origin_limiter import client_origin
from .projection import Discarded, ProjectionError, project_conversation, project_messages
from .sse import SseResponse
from .upstream import UpstreamError

logger = logging.getLogger("artigo2md.gateway")

MAX_ID = 2**63 - 1  # bigint do banco, o mesmo limite das rotas internas da API
MAX_ID_DIGITS = 64  # acima disso a rota nem casa (404); o limite de digitos do int do Python (4300) nunca e alcancado


class _BoundedIdConvertor(Convertor):
    """`{x:boundedid}`: so digitos, no maximo `MAX_ID_DIGITS`. O conversor `int` do Starlette casa `[0-9]+` sem limite e o
    `int()` de mais de 4300 digitos levanta ValueError (500 e traceback num pedido anonimo; revisao de seguranca 9.2, F2)."""

    regex = f"[0-9]{{1,{MAX_ID_DIGITS}}}"

    def convert(self, value: str) -> int:
        return int(value)

    def to_string(self, value: int) -> str:
        return str(int(value))


register_url_convertor("boundedid", _BoundedIdConvertor())
DEFAULT_PAGE = 100  # `conversations.py:39-41` da chat-engine (research D10)
MAX_PAGE = 500
SERVICE_NAME = "artigo2md-gateway"
_AUTHORIZATION = re.compile(r"(?i:bearer) (\S+)")
_TOKEN_FORMAT = re.compile(r"a2m_gw_[A-Za-z0-9_-]{43}")
_QUERY_INT = re.compile(r"-?[0-9]{1,19}")

router = APIRouter()


# ── E4: forma do token ───────────────────────────────────────────────────────────
def token_from_scope(scope: Any) -> str | None:
    """Exatamente UM `Authorization`, esquema `Bearer`, token no formato. Qualquer outra coisa devolve `None`."""
    values = [value for key, value in scope.get("headers", ()) if key == b"authorization"]
    if len(values) != 1:
        return None
    try:
        text = values[0].decode("ascii")
    except UnicodeDecodeError:
        return None
    match = _AUTHORIZATION.fullmatch(text)
    if match is None or _TOKEN_FORMAT.fullmatch(match.group(1)) is None:
        return None
    return match.group(1)


def _invalid_field(field: str) -> UpstreamError:
    return UpstreamError("invalid_request", message=f"O campo {field} é inválido ou não é aceito.")


def _report(request: Request, status: int, outcome: str, origin: str | None) -> None:
    request.app.state.reporter.report(
        method=request.method, path=request.url.path, status=status, outcome=outcome, origin=origin)


def _out_of_range(request: Request, origin: str | None, field: str) -> UpstreamError:
    """422 decidido pelo próprio gateway (FR-020: toda recusa gera registro): relata e devolve o erro a levantar."""
    _report(request, 422, "validation_failed", origin)
    return UpstreamError("validation_failed", message=f"O campo {field} está fora do domínio aceito.")


def _missing(request: Request, origin: str | None, field: str) -> UpstreamError:
    _report(request, 422, "validation_failed", origin)
    return UpstreamError("validation_failed", message=f"O campo {field} é obrigatório.")


async def _authenticate(request: Request) -> tuple[str, str | None]:
    """E3 e E4. Devolve `(token, origem)`; recusa levanta `UpstreamError` (resposta já no formato do contrato)."""
    state = request.app.state
    origin = client_origin(request.scope)
    token = token_from_scope(request.scope)
    decision = state.limiter.check(origin, token)  # E3 (token já validado na janela nunca é barrado)
    if not decision.allowed:
        _report(request, 429, "origin_blocked", origin)
        raise UpstreamError("gateway_rate_limited", retry_after=decision.retry_after)
    if token is None:  # E4
        state.limiter.record_refusal(origin)
        _report(request, 401, "token_invalid", origin)
        raise UpstreamError("gateway_token_invalid")
    return token, origin


async def _call(request: Request, token: str, origin: str | None, action: Awaitable[Any]) -> Any:
    """Executa a chamada à API e alimenta o limite e o relator conforme o resultado, sem alterar a resposta."""
    state = request.app.state
    try:
        result = await action
    except UpstreamError as exc:
        if exc.code == "gateway_token_invalid":  # a API já registrou; aqui só conta para o limite da origem
            state.limiter.record_refusal(origin, token)
        elif exc.code == "gateway_unavailable":
            _report(request, 503, "unavailable", origin)
        else:  # passou de E5: o token é válido
            state.limiter.mark_validated(token)
        raise
    state.limiter.mark_validated(token)
    return result


def _project(request: Request, origin: str | None, build: Callable[[], Any]) -> Any:
    """Projeção por lista de permissão; resposta da API fora do formato é `gateway_unavailable` (sem o texto do erro)."""
    try:
        return build()
    except ProjectionError as exc:
        logger.warning("gateway: resposta da API fora do formato (%s)", exc)  # cita só o NOME do campo
        _report(request, 503, "unavailable", origin)
        raise UpstreamError("gateway_unavailable") from None


async def _json_object(request: Request, origin: str | None, allowed: frozenset[str]) -> dict[str, Any]:
    """Corpo JSON objeto com só campos conhecidos. Corpo vazio, não-JSON, não-objeto ou com campo desconhecido => 400."""
    try:
        body = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError, RecursionError):
        body = None
    if not isinstance(body, dict) or set(body) - allowed:
        _report(request, 400, "invalid_request", origin)
        raise UpstreamError("invalid_request", message="O corpo da requisição precisa ser um objeto JSON com campos conhecidos.")
    return body


def _structural(request: Request, origin: str | None, failure: UpstreamError) -> UpstreamError:
    if failure.code == "invalid_request":
        _report(request, 400, "invalid_request", origin)
    return failure


def _page_value(request: Request, origin: str | None, name: str, default: int, low: int, high: int) -> int:
    values = request.query_params.getlist(name)
    if not values:
        return default
    if len(values) != 1 or _QUERY_INT.fullmatch(values[0]) is None:
        raise _structural(request, origin, _invalid_field(name))
    number = int(values[0])
    if not low <= number <= high:
        raise _out_of_range(request, origin, name)
    return number


def _conversation_id(request: Request, origin: str | None, value: int) -> int:
    if not 1 <= value <= MAX_ID:
        raise _out_of_range(request, origin, "conversation_id")
    return value


# ── GET /health ──────────────────────────────────────────────────────────────────
@router.get("/health")
async def health() -> Response:
    """Sem credencial, sem tocar API nem banco, sem registro e fora do limite de origem (decisão 1.2, dec-038)."""
    return JSONResponse({"status": "ok", "service": SERVICE_NAME, "version": __version__})


# ── POST /v1/conversations ───────────────────────────────────────────────────────
@router.post("/v1/conversations")
async def create_conversation(request: Request) -> Response:
    token, origin = await _authenticate(request)
    body = await _json_object(request, origin, frozenset({"project_id", "title"}))  # `mode` e o resto: 400
    project_id, title = body.get("project_id"), body.get("title")
    if project_id is None:
        raise _missing(request, origin, "project_id")
    if isinstance(project_id, bool) or not isinstance(project_id, int):
        raise _structural(request, origin, _invalid_field("project_id"))
    if title is not None and not isinstance(title, str):
        raise _structural(request, origin, _invalid_field("title"))
    if not 1 <= project_id <= MAX_ID:
        raise _out_of_range(request, origin, "project_id")
    data = await _call(request, token, origin, request.app.state.upstream.create_conversation(
        token=token, origin=origin, project_id=project_id, title=title))
    return JSONResponse(_project(request, origin, lambda: project_conversation(data)), status_code=201)


# ── GET /v1/conversations/{conversation_id} ──────────────────────────────────────
@router.get("/v1/conversations/{conversation_id:boundedid}")
async def get_conversation(request: Request, conversation_id: int) -> Response:
    token, origin = await _authenticate(request)
    identifier = _conversation_id(request, origin, conversation_id)
    data = await _call(request, token, origin, request.app.state.upstream.get_conversation(
        token=token, origin=origin, conversation_id=identifier))
    return JSONResponse(_project(request, origin, lambda: project_conversation(data)))


# ── GET /v1/conversations/{conversation_id}/messages ─────────────────────────────
@router.get("/v1/conversations/{conversation_id:boundedid}/messages")
async def list_messages(request: Request, conversation_id: int) -> Response:
    token, origin = await _authenticate(request)
    identifier = _conversation_id(request, origin, conversation_id)
    limit = _page_value(request, origin, "limit", DEFAULT_PAGE, 1, MAX_PAGE)
    offset = _page_value(request, origin, "offset", 0, 0, MAX_ID)
    data = await _call(request, token, origin, request.app.state.upstream.list_messages(
        token=token, origin=origin, conversation_id=identifier, limit=limit, offset=offset))
    return JSONResponse(_project(request, origin, lambda: project_messages(data)))


# ── POST /v1/conversations/{conversation_id}/messages (SSE) ──────────────────────
@router.post("/v1/conversations/{conversation_id:boundedid}/messages")
async def ask(request: Request, conversation_id: int) -> Response:
    token, origin = await _authenticate(request)
    identifier = _conversation_id(request, origin, conversation_id)
    body = await _json_object(request, origin, frozenset({"content"}))
    content = body.get("content")
    if content is None:
        raise _missing(request, origin, "content")
    if not isinstance(content, str):
        raise _structural(request, origin, _invalid_field("content"))
    stream = await _call(request, token, origin, request.app.state.upstream.open_stream(
        token=token, origin=origin, conversation_id=identifier, content=content))
    return SseResponse(stream, Discarded())
