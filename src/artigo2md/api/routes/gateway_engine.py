"""Rotas internas `/v1/gateway-engine` (gateway -> API; `docs/specs/chat-gateway/contracts/gateway-engine-http.md`;
chat-gateway, fase 4; FR-004 a FR-006, FR-010, FR-011, FR-016; SC-002).

Quem chama é só o serviço `gateway` pela rede do compose, com a credencial interna (`require_gateway_engine`). A API é
quem decide: autentica o token do cliente externo a cada pedido (formato, estado, limite de requisições), confere o
escopo e a propriedade da conversa e grava o registro de acesso (`source = 'api'`). A ordem de decisão é a do contrato
externo (tarefa 1.1): token -> limite de requisições -> corpo -> escopo/propriedade -> estado do projeto. Por isso o
corpo é lido DENTRO do handler (e não pelo FastAPI): um corpo inválido nunca é avaliado antes do token.

As conversas são sempre `read_only` (fixado no código; não há campo `mode` na entrada). Nada aqui registra em log token,
cabeçalho, pergunta, resposta, trecho nem título: só ids, estados e códigos. As respostas usam as representações da
chat-engine SEM filtro; quem filtra para o cliente externo é o gateway (projeção por lista de permissão).
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...store import errors as store_errors
from ..chat.serialize import message_to_json
from ..deps import Services, get_services
from ..errors import ApiError, translate_store_error, validation_message
from ..gateway import records as gateway_records
from ..gateway.service import GatewayRefusal, GatewayService, RequestInfo
from ..gateway.tokens import GatewayInputError
from ..security import GatewayCall, require_gateway_engine, require_gateway_engine_write
from .conversations import (
    DEFAULT_PAGE, MAX_ID, MAX_PAGE, MessageBody, _conversation_json, _open, parse_content, start_answer,
)

logger = logging.getLogger("artigo2md.api")

ROUTE_CONVERSATIONS = "/v1/gateway-engine/conversations"
ROUTE_CONVERSATION = "/v1/gateway-engine/conversations/{conversation_id}"
ROUTE_MESSAGES = "/v1/gateway-engine/conversations/{conversation_id}/messages"

# Código da API -> `outcome` da lista fechada do registro (data-model.md). Estados que não são recusa do plano de
# controle (corpo, domínio, projeto arquivado, ocupada, assistente) e os de infraestrutura (`unavailable`).
_OUTCOME_OF_CODE = {
    "invalid_request": "invalid_request",
    "validation_failed": "validation_failed",
    "project_archived": "project_archived",
    "conversation_busy": "conversation_busy",
    "assistant_unavailable": "assistant_unavailable",
    "not_found": "not_found",
    "database_unavailable": "unavailable",
    "index_test_scope": "unavailable",
    "broker_unavailable": "unavailable",
}

_PATH_OR_QUERY_INT = re.compile(r"[0-9]{1,19}")
router = APIRouter(prefix="/gateway-engine", tags=["gateway-engine"])
_Model = TypeVar("_Model", bound=BaseModel)


class GatewayConversationBody(BaseModel):
    """`{"project_id", "title"}`. Campo desconhecido (inclusive `mode`) é 400; `title` vazio ou longo é recusa de DOMÍNIO
    (422), decidida pelo `store`."""

    model_config = ConfigDict(extra="forbid")
    project_id: int = Field(gt=0, le=MAX_ID, strict=True)
    title: str | None = None


def refusal_to_error(refusal: GatewayRefusal) -> ApiError:
    """`GatewayRefusal` (já registrada pelo serviço) como erro HTTP; `Retry-After` só em `gateway_rate_limited`."""
    headers = None if refusal.retry_after is None else {"Retry-After": str(refusal.retry_after)}
    return ApiError(refusal.code, refusal.message, headers=headers)


_RANGE_ERRORS = frozenset({"greater_than", "greater_than_equal", "less_than", "less_than_equal"})


def _body_failure(errors: list[Any]) -> ApiError:
    """Regra única de corpo (`gateway-external-http.md`, "Corpo malformado vs. valor inválido"): 400 `invalid_request` para
    o formato (não-JSON, não-objeto, campo desconhecido, tipo errado); 422 `validation_failed` para campo conhecido
    obrigatório ausente (ou nulo) ou fora da faixa. Na ordem dos campos, o primeiro erro que não é de faixa decide (como
    no gateway: ausência e tipo vêm antes da faixa); sem nenhum, é faixa (422). Nada do valor recebido entra na mensagem."""
    if not errors or any(error["type"] == "extra_forbidden" or not error["loc"] for error in errors):
        return ApiError("invalid_request", validation_message([{**e, "input": None} for e in errors]))
    for error in errors:
        if error["type"] in _RANGE_ERRORS:
            continue
        absent = error["type"] == "missing" or error.get("input") is None
        decisive = {**error, "type": "missing"} if absent else error
        return ApiError("validation_failed" if absent else "invalid_request", validation_message([{**decisive, "input": None}]))
    return ApiError("validation_failed", validation_message([{**errors[0], "input": None}]))


async def parse_body(request: Request, model: type[_Model]) -> _Model:
    """Corpo JSON validado por `model` (`extra="forbid"`): 400 `invalid_request` (formato) ou 422 `validation_failed`
    (ausência/faixa), citando só o NOME do campo."""
    raw = await request.body()
    try:
        return model.model_validate_json(raw if raw else b"null")
    except ValidationError as exc:
        raise _body_failure(list(exc.errors())) from None


def _path_or_query_int(name: str, raw: str | None, low: int, high: int) -> int:
    """Inteiro de caminho ou de paginação validado DEPOIS da autenticação do token (para a recusa gerar registro de
    acesso). Fora do formato ou da faixa mantém o status de sempre, 400 `invalid_request` (dec-058)."""
    if raw is None or _PATH_OR_QUERY_INT.fullmatch(raw) is None or not low <= int(raw) <= high:
        raise ApiError("invalid_request", f"O campo {name} está fora da faixa permitida ou não é um inteiro.")
    return int(raw)


def _info(request: Request, call: GatewayCall, route: str) -> RequestInfo:
    return RequestInfo(method=request.method, route=route, origin=call.origin)


async def _service(services: Services) -> GatewayService:
    gateway = await services.get_gateway()
    await _open(services)  # recupera respostas órfãs na primeira operação depois da partida
    return gateway


async def authenticate(gateway: GatewayService, call: GatewayCall, info: RequestInfo) -> Any:
    """E4 a E6: token do cliente (formato, estado, limite de requisições); recusa vira erro HTTP já registrada."""
    try:
        return await gateway.authenticate(call.token, info)
    except GatewayRefusal as refusal:
        raise refusal_to_error(refusal) from None


async def accounted(
    gateway: GatewayService, info: RequestInfo, token_id: int | None, status: int, action: Callable[[], Awaitable[Any]]
) -> Any:
    """Executa `action` e grava o registro de acesso do pedido: `accepted` com `status` em caso de sucesso, ou o
    `outcome` do erro. Recusa do plano de controle já foi registrada pelo serviço (não grava de novo)."""
    try:
        result = await action()
    except GatewayRefusal as refusal:
        raise refusal_to_error(refusal) from None
    except Exception as exc:
        api_error = exc if isinstance(exc, ApiError) else translate_store_error(exc)
        if api_error is not None:
            outcome, code_status = _OUTCOME_OF_CODE.get(api_error.code, "internal_error"), api_error.status
        else:
            outcome, code_status = "internal_error", 500
        await gateway.record(info, outcome=outcome, status=code_status, token_id=token_id)
        raise
    await gateway.record(info, outcome="accepted", status=status, token_id=token_id)
    return result


# ── conversas ───────────────────────────────────────────────────────────────────
@router.post("/conversations", status_code=201)
async def create_conversation(
    request: Request, call: GatewayCall = Depends(require_gateway_engine_write),
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_CONVERSATIONS)
    token = await authenticate(gateway, call, info)  # E4 a E6

    async def create() -> dict[str, Any]:
        body = await parse_body(request, GatewayConversationBody)  # E7
        await gateway.check_scope(token, body.project_id, info)  # E8: o mesmo 403 exista o projeto ou não
        store = await services.get_store()
        try:
            conversation = await store.create_gateway_conversation(token.id, body.project_id, body.title)
        except (store_errors.ProjectNotFoundError, store_errors.GatewayScopeError):
            # Projeto sumiu depois da checagem de escopo: o contrato externo não tem 404 aqui.
            raise await gateway.refuse(info, "project_not_allowed", token.id) from None
        return await _conversation_json(services, store, conversation)

    return await accounted(gateway, info, token.id, 201, create)


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str, request: Request, call: GatewayCall = Depends(require_gateway_engine),
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_CONVERSATION)
    token = await authenticate(gateway, call, info)

    async def read() -> dict[str, Any]:
        identifier = _path_or_query_int("conversation_id", conversation_id, 1, MAX_ID)
        conversation = await gateway.get_conversation(token, identifier, info)  # E8: 404 igual a inexistente
        return await _conversation_json(services, await services.get_store(), conversation)

    return await accounted(gateway, info, token.id, 200, read)


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: str,
    request: Request,
    call: GatewayCall = Depends(require_gateway_engine),
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_MESSAGES)
    token = await authenticate(gateway, call, info)

    async def read() -> dict[str, Any]:
        identifier = _path_or_query_int("conversation_id", conversation_id, 1, MAX_ID)
        query = request.query_params
        limit = DEFAULT_PAGE if "limit" not in query else _path_or_query_int("limit", query["limit"], 1, MAX_PAGE)
        offset = 0 if "offset" not in query else _path_or_query_int("offset", query["offset"], 0, MAX_ID)
        await gateway.get_conversation(token, identifier, info)  # 404 também com a página vazia
        messages = await (await services.get_store()).list_messages(identifier, limit, offset)
        return {"messages": [message_to_json(item, ()) for item in messages]}  # `proposals` sempre vazio (read_only)

    return await accounted(gateway, info, token.id, 200, read)


# ── pergunta com SSE, teto e revogação ──────────────────────────────────────────
class _ExpiryTimer:
    """Cancela a geração quando o token expira no meio dela (FR-013). Desarmado no fim da geração."""

    def __init__(self) -> None:
        self._task: asyncio.Task | None = None
        self._done = False

    def arm(self, delay: float, action: Callable[[], Awaitable[Any]]) -> None:
        if not self._done:
            self._task = asyncio.ensure_future(self._fire(delay, action))

    async def _fire(self, delay: float, action: Callable[[], Awaitable[Any]]) -> None:
        await asyncio.sleep(delay)
        try:
            await action()
        except Exception as exc:  # noqa: BLE001 - a geração já terminou ou o motor foi desligado
            logger.warning("Não foi possível encerrar a geração no vencimento do token (%s).", type(exc).__name__)

    def disarm(self) -> None:
        self._done = True
        task, self._task = self._task, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()


async def cancel_generation(services: Services, conversation_id: int) -> bool:
    """Pede o cancelamento da geração ativa da conversa; `True` se havia uma (formato esperado por `GatewayService.revoke`)."""
    return await services.chat.cancel(conversation_id) is not None


async def ask_as_gateway(
    services: Services, gateway: GatewayService, token: Any, conversation: Any, content: str, info: RequestInfo
) -> StreamingResponse:
    """E9 a E12 de `POST .../messages`: sob o lock do token confere estado atual, teto, respostas sem custo calculado e
    gerações simultâneas ANTES de qualquer chamada ao provedor; a geração é registrada dentro do lock (o pedido seguinte do
    mesmo token já a enxerga) e tirada do registro no fim dela, qualquer que seja o motivo. Desconexão do cliente cancela
    a geração (`_answer_frames`); revogação a cancela por `GatewayService.revoke`; expiração, pelo temporizador abaixo."""
    store = await services.get_store()
    timer = _ExpiryTimer()

    async def finished() -> None:
        timer.disarm()
        gateway.generation_finished(token.id, conversation.id)

    async with gateway.generation_slot(token, info):
        # Conversa que já tem geração deste token: `start_answer` responde `conversation_busy` (E12) e o registro da
        # geração que roda NÃO pode ser tirado por esta tentativa.
        fresh = not gateway.generation_running(token.id, conversation.id)
        if fresh:
            gateway.generation_started(token.id, conversation.id)
        try:
            response = await start_answer(services, store, conversation, content, on_finish=finished)
        except BaseException:
            if fresh:
                gateway.generation_finished(token.id, conversation.id)  # a geração nem começou: nada a esperar
            raise
    timer.arm(gateway.seconds_until_expiry(token), lambda: cancel_generation(services, conversation.id))
    return response


@router.post("/conversations/{conversation_id}/messages")
async def post_message(
    conversation_id: str, request: Request, call: GatewayCall = Depends(require_gateway_engine_write),
    services: Services = Depends(get_services),
) -> StreamingResponse:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_MESSAGES)
    token = await authenticate(gateway, call, info)  # E4 a E6

    async def ask() -> StreamingResponse:
        identifier = _path_or_query_int("conversation_id", conversation_id, 1, MAX_ID)
        body = await parse_body(request, MessageBody)  # E7
        content = parse_content(body.content)
        conversation = await gateway.get_conversation(token, identifier, info)  # E8: 404 igual a inexistente
        return await ask_as_gateway(services, gateway, token, conversation, content, info)  # E9 a E12

    return await accounted(gateway, info, token.id, 200, ask)


# ── relato de registros de acesso ───────────────────────────────────────────────
@router.post("/access-records", status_code=204)
async def report_access_records(
    request: Request, _call: GatewayCall = Depends(require_gateway_engine_write),
    services: Services = Depends(get_services),
) -> Response:
    """Relato, pelo gateway, do que ELE encerrou sem chamar a API (contrato, `access-records`). Não leva
    `X-Gateway-Token` (o valor, quando existe, nunca chega a este relato) e não gera registro próprio. Corpo fora do
    formato → 400 `invalid_request`; valor fora das listas e faixas ou lote acima do máximo → 422 `validation_failed`
    (regra única de corpo, tarefa 1.1). Grava com `source = 'gateway'`, coalescendo os registros sem token e aplicando o
    teto `R`; a mensagem de erro cita só o NOME do campo."""
    gateway = await _service(services)
    try:
        payload = json.loads(await request.body())
    except (ValueError, UnicodeDecodeError):
        raise ApiError("invalid_request", "O corpo da requisição não é um JSON válido.") from None
    try:
        batch = gateway_records.validate_report(payload, gateway.policy.access)
    except GatewayInputError as exc:
        raise ApiError(exc.kind, str(exc)) from None
    await gateway.recorder.record_reported(batch)
    return Response(status_code=204)
