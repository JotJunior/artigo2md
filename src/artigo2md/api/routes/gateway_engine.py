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

import logging
from collections.abc import Awaitable, Callable
from typing import Annotated, Any, TypeVar

from fastapi import APIRouter, Depends, Path, Query, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ...store import errors as store_errors
from ..chat.serialize import message_to_json
from ..deps import Services, get_services
from ..errors import ApiError, translate_store_error, validation_message
from ..gateway.service import GatewayRefusal, GatewayService, RequestInfo
from ..security import GatewayCall, require_gateway_engine, require_gateway_engine_write
from .conversations import DEFAULT_PAGE, MAX_ID, MAX_PAGE, _conversation_json, _open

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

ConversationId = Annotated[int, Path(gt=0, le=MAX_ID)]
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


async def parse_body(request: Request, model: type[_Model]) -> _Model:
    """Corpo JSON validado por `model` (`extra="forbid"`): 400 `invalid_request` citando só o NOME do campo."""
    raw = await request.body()
    try:
        return model.model_validate_json(raw if raw else b"null")
    except ValidationError as exc:
        raise ApiError("invalid_request", validation_message(list(exc.errors(include_input=False)))) from None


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
    conversation_id: ConversationId, request: Request, call: GatewayCall = Depends(require_gateway_engine),
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_CONVERSATION)
    token = await authenticate(gateway, call, info)

    async def read() -> dict[str, Any]:
        conversation = await gateway.get_conversation(token, conversation_id, info)  # E8: 404 igual a inexistente
        return await _conversation_json(services, await services.get_store(), conversation)

    return await accounted(gateway, info, token.id, 200, read)


@router.get("/conversations/{conversation_id}/messages")
async def list_messages(
    conversation_id: ConversationId,
    request: Request,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
    call: GatewayCall = Depends(require_gateway_engine),
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    gateway = await _service(services)
    info = _info(request, call, ROUTE_MESSAGES)
    token = await authenticate(gateway, call, info)

    async def read() -> dict[str, Any]:
        await gateway.get_conversation(token, conversation_id, info)  # 404 também com a página vazia
        messages = await (await services.get_store()).list_messages(conversation_id, limit, offset)
        return {"messages": [message_to_json(item, ()) for item in messages]}  # `proposals` sempre vazio (read_only)

    return await accounted(gateway, info, token.id, 200, read)
