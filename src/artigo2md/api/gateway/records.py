"""Registro de acesso do gateway sem conteúdo (research D8; data-model AccessRecord; FR-020, FR-021, SC-008).

Duas origens, sem duplicar: a API grava os pedidos que chegam às rotas internas com `X-Gateway-Token`
(`source = 'api'`); o gateway relata só os que ele mesmo encerrou (`source = 'gateway'`), em lote. NUNCA entram aqui
valor ou prefixo de token, cabeçalhos, corpo, texto de pergunta/resposta/trecho nem título de conversa: as únicas
entradas são rota-MODELO (ou `unmatched`), método de conjunto fixo, status, `outcome` da lista fechada e IP válido.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ...store.models import GATEWAY_ACCESS_METHODS, GATEWAY_ACCESS_OUTCOMES
from .tokens import GatewayInputError

UNMATCHED_ROUTE = "unmatched"
# Modelos de rota do contrato EXTERNO (gateway-external-http.md); `GET /health` não gera registro.
ROUTE_MODELS = frozenset({
    "/v1/conversations",
    "/v1/conversations/{conversation_id}",
    "/v1/conversations/{conversation_id}/messages",
    UNMATCHED_ROUTE,
})
# Rota interna da API -> modelo externo que vai ao registro (o cliente externo só conhece o contrato externo).
INTERNAL_TO_EXTERNAL_ROUTE = {
    "/v1/gateway-engine/conversations": "/v1/conversations",
    "/v1/gateway-engine/conversations/{conversation_id}": "/v1/conversations/{conversation_id}",
    "/v1/gateway-engine/conversations/{conversation_id}/messages": "/v1/conversations/{conversation_id}/messages",
}
# `outcome` que o GATEWAY encerra sozinho e pode relatar, com os status que cada um admite (data-model.md, tabela de
# `outcome`: `unavailable` cobre 503 e o 500 mapeado do contrato externo).
REPORTABLE_OUTCOMES: dict[str, frozenset[int]] = {
    "token_invalid": frozenset({401}),
    "route_not_found": frozenset({404}),
    "origin_not_allowed": frozenset({403}),
    "origin_blocked": frozenset({429}),
    "invalid_request": frozenset({400}),
    "validation_failed": frozenset({422}),
    "payload_too_large": frozenset({413}),
    "unsupported_media_type": frozenset({415}),
    "unavailable": frozenset({503, 500}),
    "internal_error": frozenset({500}),
}
_REPORT_FIELDS = frozenset({"occurred_at", "method", "route", "status", "outcome", "origin", "occurrences"})
_REQUIRED_FIELDS = ("occurred_at", "method", "route", "status", "outcome", "occurrences")
MAX_OCCURRENCES = 2**31 - 1


@dataclass(frozen=True)
class AccessPolicy:
    """Coalescência e teto dos registros sem token. `unattributed_cap` é `R` (**[POLÍTICA — operador, dec-024]**,
    10 000 por padrão em `api/settings.py`); `coalesce_window` é a janela do limite por origem (D7); `max_batch` é o
    tamanho máximo do lote relatado (`ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE`, **[PROPOSTA — a aceitar]**)."""

    unattributed_cap: int
    coalesce_window: timedelta
    max_batch: int

    def __post_init__(self) -> None:
        for label, value in (("unattributed_cap", self.unattributed_cap), ("max_batch", self.max_batch)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{label} precisa ser um inteiro maior ou igual a 1.")
        if not isinstance(self.coalesce_window, timedelta) or self.coalesce_window <= timedelta(0):
            raise ValueError("coalesce_window precisa ser positiva.")


@dataclass(frozen=True)
class ReportedRecord:
    """Registro relatado pelo gateway já validado (nenhum campo livre)."""

    occurred_at: datetime
    method: str
    route: str
    status: int
    outcome: str
    origin: str | None
    occurrences: int


def external_route_model(internal_route_template: str | None) -> str:
    """Modelo externo da rota interna chamada; qualquer coisa fora da tabela vira `unmatched` (nunca o caminho cru)."""
    if internal_route_template is None:
        return UNMATCHED_ROUTE
    return INTERNAL_TO_EXTERNAL_ROUTE.get(internal_route_template, UNMATCHED_ROUTE)


def normalize_method(method: object) -> str:
    """Método do conjunto fixo; qualquer outro vira `OTHER`, nunca texto livre do cliente."""
    if isinstance(method, str) and method in GATEWAY_ACCESS_METHODS:
        return method
    return "OTHER"


def _invalid(field: str) -> GatewayInputError:
    return GatewayInputError(field, "invalid_request", f"O campo {field} é inválido ou não é aceito.")


def _out_of_range(field: str) -> GatewayInputError:
    return GatewayInputError(field, "validation_failed", f"O campo {field} está fora do domínio aceito.")


def _parse_instant(value: str) -> datetime:
    text = value.strip()
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise _out_of_range("occurred_at") from None
    if parsed.tzinfo is None:
        raise _out_of_range("occurred_at")
    return parsed.astimezone(timezone.utc)


def validate_report(payload: object, policy: AccessPolicy) -> list[ReportedRecord]:
    """Valida o corpo de `POST /v1/gateway-engine/access-records` (regra única de corpo): corpo que não é objeto, campo
    desconhecido ou tipo errado → `invalid_request` (400); valor fora da lista/faixa, campo obrigatório ausente ou
    lote acima do máximo → `validation_failed` (422). Nunca ecoa o valor recebido."""
    if not isinstance(payload, Mapping) or set(payload) - {"records"}:
        raise _invalid("records")
    records = payload.get("records")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise _invalid("records")
    if any(not isinstance(item, Mapping) or set(item) - _REPORT_FIELDS for item in records):
        raise _invalid("records")
    if not records or len(records) > policy.max_batch:
        raise _out_of_range("records")
    validated: list[ReportedRecord] = []
    for item in records:
        for field in _REQUIRED_FIELDS:
            if field not in item:
                raise _out_of_range(field)
        if not isinstance(item["occurred_at"], str):
            raise _invalid("occurred_at")
        method, route, outcome = item["method"], item["route"], item["outcome"]
        if not isinstance(method, str) or not isinstance(route, str) or not isinstance(outcome, str):
            raise _invalid("method" if not isinstance(method, str) else "route" if not isinstance(route, str) else "outcome")
        status, occurrences, origin = item["status"], item["occurrences"], item.get("origin")
        if isinstance(status, bool) or not isinstance(status, int):
            raise _invalid("status")
        if isinstance(occurrences, bool) or not isinstance(occurrences, int):
            raise _invalid("occurrences")
        if origin is not None and not isinstance(origin, str):
            raise _invalid("origin")
        if method not in GATEWAY_ACCESS_METHODS:
            raise _out_of_range("method")
        if route not in ROUTE_MODELS:
            raise _out_of_range("route")
        if outcome not in REPORTABLE_OUTCOMES or outcome not in GATEWAY_ACCESS_OUTCOMES:
            raise _out_of_range("outcome")
        if status not in REPORTABLE_OUTCOMES[outcome]:
            raise _out_of_range("status")
        if not 1 <= occurrences <= MAX_OCCURRENCES:
            raise _out_of_range("occurrences")
        validated.append(
            ReportedRecord(_parse_instant(item["occurred_at"]), method, route, status, outcome, origin, occurrences)
        )
    return validated


class AccessRecorder:
    """Grava registros no store com a política de coalescência e teto. Falha de gravação nunca derruba o pedido:
    quem chama decide; este método propaga o erro do store para o chamador logar (sem conteúdo)."""

    def __init__(self, store: Any, policy: AccessPolicy) -> None:
        self._store = store
        self._policy = policy

    async def record_api(
        self, *, token_id: int | None, method: str, route: str | None, status: int, outcome: str,
        origin: str | None = None,
    ) -> None:
        """Pedido que chegou à API (`source = 'api'`). `route` é o modelo INTERNO da rota chamada (ou `None`)."""
        await self._store.record_gateway_access(
            method=normalize_method(method), route=external_route_model(route), status=status, outcome=outcome,
            source="api", token_id=token_id, origin=origin,
            coalesce_window=self._policy.coalesce_window if token_id is None else None,
            unattributed_cap=self._policy.unattributed_cap if token_id is None else None,
        )

    async def record_reported(self, records: Sequence[ReportedRecord]) -> int:
        """Lote relatado pelo gateway (`source = 'gateway'`), sempre sem token; devolve quantos foram gravados."""
        for item in records:
            await self._store.record_gateway_access(
                method=item.method, route=item.route, status=item.status, outcome=item.outcome, source="gateway",
                origin=item.origin, occurrences=item.occurrences, occurred_at=item.occurred_at,
                coalesce_window=self._policy.coalesce_window, unattributed_cap=self._policy.unattributed_cap,
            )
        return len(records)
