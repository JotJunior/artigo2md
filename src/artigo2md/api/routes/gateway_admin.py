"""Rotas `/v1/gateway` de gestão local dos tokens do gateway (`docs/specs/chat-gateway/contracts/gateway-local-http.md`;
chat-gateway, fase 5; FR-008, FR-009, FR-012 a FR-014, FR-021; SC-007).

Quem chama é o app do desktop, com o token do app (mesmo regime de `/v1/conversations` e `/v1/assistant`: `GET` segue
a regra geral do `OriginGuard`; `POST` e `DELETE` recusam qualquer `Origin`). Estas rotas só existem na API: o gateway
não conhece o token do app. O token do gateway apresentado aqui não confere e dá `401 app_token_invalid`.

O valor do token existe só na resposta da emissão. Nada aqui registra em log valor de token, rótulo, IP nem corpo: só
ids, estados e códigos. As mensagens de erro citam só o NOME do campo.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import Response

from ...store import errors as store_errors
from ...store.models import GatewayAccessRecord
from ..chat.cost import format_amount
from ..deps import Services, get_services
from ..errors import ApiError
from ..gateway.service import GatewayService, TokenView
from ..gateway.tokens import GatewayInputError
from ..security import require_assistant_read, require_assistant_write
from .conversations import DEFAULT_PAGE, MAX_ID, MAX_PAGE
from .gateway_engine import _service, cancel_generation

logger = logging.getLogger("artigo2md.api")

TokenId = Annotated[int, Path(gt=0, le=MAX_ID)]
router = APIRouter(prefix="/gateway", tags=["gateway"])
_read = [Depends(require_assistant_read)]
_write = [Depends(require_assistant_write)]

# Campos do corpo da emissão (todos obrigatórios, FR-009). Campo fora desta lista é 400.
_ISSUE_FIELDS = ("label", "project_ids", "expires_at", "cost_cap_usd")


# ── representações ──────────────────────────────────────────────────────────────
def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def token_to_json(view: TokenView, unpriced_limit: int) -> dict[str, Any]:
    """`GatewayToken` do contrato. Nunca traz o valor do token nem o hash."""
    token, usage = view.token, view.usage
    return {
        "id": token.id,
        "label": token.label,
        "project_ids": list(token.project_ids),
        "expires_at": _iso(token.expires_at),
        "cost_cap_usd": format_amount(token.cost_cap_usd),
        "state": view.state,
        "computed_usd": format_amount(usage.computed_usd),
        "unpriced_responses": usage.unpriced_responses,
        "unpriced_limit": unpriced_limit,
        "local_zero_responses": usage.local_zero_responses,
        "blocked_reason": view.blocked_reason,
        "created_at": _iso(token.created_at),
        "revoked_at": _iso(token.revoked_at),
        "last_used_at": _iso(token.last_used_at),
    }


def access_record_to_json(record: GatewayAccessRecord) -> dict[str, Any]:
    """Registro de acesso do contrato: sem token, cabeçalho nem conteúdo; `origin` só IP válido ou `null`."""
    return {
        "id": record.id,
        "occurred_at": _iso(record.occurred_at),
        "method": record.method,
        "route": record.route,
        "status": record.status,
        "outcome": record.outcome,
        "origin": record.origin,
        "occurrences": record.occurrences,
        "source": record.source,
    }


async def _view_json(gateway: GatewayService, token: Any) -> dict[str, Any]:
    [view] = await gateway.describe([token])
    return token_to_json(view, gateway.policy.usage.unpriced_limit)


def _check_page(limit: int, offset: int) -> None:
    """`limit` 1 a `MAX_PAGE` e `offset` >= 0; fora da faixa é recusa de DOMÍNIO (422 `validation_failed`, contrato),
    não o 400 de formato (que fica para o que não é inteiro)."""
    if not 1 <= limit <= MAX_PAGE:
        raise ApiError("validation_failed", f"O parâmetro limit precisa estar entre 1 e {MAX_PAGE}.")
    if offset < 0:
        raise ApiError("validation_failed", "O parâmetro offset precisa ser maior ou igual a 0.")


# ── emissão e listagem ──────────────────────────────────────────────────────────
def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        raise ApiError("invalid_request", "O campo expires_at não está no formato ISO-8601.") from None


async def _issue_fields(request: Request) -> dict[str, Any]:
    """Corpo da emissão: objeto JSON com exatamente os quatro campos. Formato errado (JSON inválido, não objeto, campo
    desconhecido, tipo errado) é 400; campo ausente é recusa de DOMÍNIO (422) citando o NOME dele."""
    raw = await request.body()
    try:
        payload = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ApiError("invalid_request", "O corpo da requisição não é um JSON válido.") from None
    if not isinstance(payload, dict):
        raise ApiError("invalid_request", "O corpo da requisição precisa ser um objeto JSON.")
    if set(payload) - set(_ISSUE_FIELDS):
        raise ApiError("invalid_request", "O corpo da requisição traz um campo que não é aceito.")
    for name in _ISSUE_FIELDS:
        if name not in payload:
            raise ApiError("validation_failed", f"O campo {name} é obrigatório.")
    if isinstance(payload["expires_at"], str):
        payload["expires_at"] = _parse_instant(payload["expires_at"])
    return payload


@router.post("/tokens", status_code=201, dependencies=_write)
async def issue_token(request: Request, services: Services = Depends(get_services)) -> dict[str, Any]:
    gateway = await _service(services)
    fields = await _issue_fields(request)
    try:
        issued = await gateway.issue_token(
            fields["label"], fields["project_ids"], fields["expires_at"], fields["cost_cap_usd"])
    except GatewayInputError as exc:
        raise ApiError(exc.kind, str(exc)) from None
    except (store_errors.ProjectNotFoundError, store_errors.ProjectArchivedError, store_errors.GatewayScopeError):
        # Contrato: projeto inexistente ou arquivado no escopo é recusa de domínio (422), não 404 nem 409.
        raise ApiError("validation_failed", "O campo project_ids cita projeto inexistente ou arquivado.") from None
    body = await _view_json(gateway, issued.token)
    logger.info("Token do gateway emitido (id %s).", issued.token.id)  # só o id: nunca o valor nem o rótulo
    return {**body, "token": issued.value}  # o ÚNICO momento em que o valor existe (FR-008)


@router.get("/tokens", dependencies=_read)
async def list_tokens(
    limit: Annotated[int, Query()] = DEFAULT_PAGE,
    offset: Annotated[int, Query()] = 0,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    _check_page(limit, offset)
    gateway = await _service(services)
    store = await services.get_store()
    page = await store.list_gateway_tokens(limit, offset)
    views = await gateway.describe(page)
    limit_n = gateway.policy.usage.unpriced_limit
    return {"tokens": [token_to_json(view, limit_n) for view in views]}


# ── revogação ───────────────────────────────────────────────────────────────────
# `revoke-all` tem dois segmentos depois de `tokens` e `{token_id}/revoke`, três: não há ambiguidade de rota.
@router.post("/tokens/revoke-all", dependencies=_write)
async def revoke_all_tokens(services: Services = Depends(get_services)) -> dict[str, Any]:
    gateway = await _service(services)
    revoked, cancelled = await gateway.revoke_all(lambda conversation_id: cancel_generation(services, conversation_id))
    return {"revoked_tokens": revoked, "cancelled_generations": cancelled}


@router.post("/tokens/{token_id}/revoke", dependencies=_write)
async def revoke_token(token_id: TokenId, services: Services = Depends(get_services)) -> dict[str, Any]:
    gateway = await _service(services)
    outcome = await gateway.revoke(token_id, lambda conversation_id: cancel_generation(services, conversation_id))
    return {"token": await _view_json(gateway, outcome.token), "cancelled_generations": outcome.cancelled_generations}


# ── registros de acesso ─────────────────────────────────────────────────────────
@router.get("/tokens/{token_id}/access-records", dependencies=_read)
async def list_access_records(
    token_id: TokenId,
    limit: Annotated[int, Query()] = DEFAULT_PAGE,
    offset: Annotated[int, Query()] = 0,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    _check_page(limit, offset)
    gateway = await _service(services)
    store = await services.get_store()
    token = await store.get_gateway_token(token_id)  # inexistente: 404 `not_found`
    records = await store.list_gateway_access_records(token_id, limit, offset)
    return {
        "token": await _view_json(gateway, token),
        "access_records": [access_record_to_json(item) for item in records],
    }


@router.delete("/tokens/{token_id}/access-records", status_code=204, dependencies=_write)
async def delete_access_records(token_id: TokenId, services: Services = Depends(get_services)) -> Response:
    await _service(services)
    store = await services.get_store()
    await store.delete_gateway_access_records(token_id)  # só os registros: o token fica; idempotente
    return Response(status_code=204)
