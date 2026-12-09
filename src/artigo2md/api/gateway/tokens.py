"""Geração, formato e decisão de estado do token externo (research D3 e D4; FR-007, FR-008, FR-009).

Formato [PROPOSTA — a validar na implementação]: `a2m_gw_` + 32 bytes aleatórios em base64url sem preenchimento
(43 caracteres, `ceil(32 * 8 / 6)`). O banco guarda só o SHA-256 (32 bytes). O valor nunca entra em mensagem de erro,
`repr` ou registro: as mensagens citam só o NOME do campo.
"""
from __future__ import annotations

import base64
import hashlib
import re
import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from ...store.models import MAX_GATEWAY_LABEL_CHARS, GatewayToken

TOKEN_PREFIX = "a2m_gw_"
TOKEN_BODY_CHARS = 43
TOKEN_BYTES = 32  # precedente do projeto: token do app (`stack/up.sh`, `od -N32`)
_TOKEN_FORMAT = re.compile(r"a2m_gw_[A-Za-z0-9_-]{43}")
# Decimal de entrada do teto (tarefa 1.7, dec-042): dígitos, ponto opcional e 1 a 6 casas; sem sinal, expoente ou espaço.
_COST_CAP_FORMAT = re.compile(r"[0-9]+(?:\.[0-9]{1,6})?")
_AUTHORIZATION_FORMAT = re.compile(r"(?i:bearer) (\S+)")


def generate_token() -> str:
    """Valor novo do token: existe só na resposta da emissão (FR-008)."""
    body = base64.urlsafe_b64encode(secrets.token_bytes(TOKEN_BYTES)).decode("ascii").rstrip("=")
    return TOKEN_PREFIX + body


def hash_token(value: str) -> bytes:
    """SHA-256 (32 bytes) do valor; é o que `gateway_tokens.token_hash` guarda."""
    return hashlib.sha256(value.encode("ascii")).digest()


def is_valid_token_format(value: object) -> bool:
    """Recusa por formato ANTES de qualquer consulta ao banco (`fullmatch`: sem tolerância a `\\n` final)."""
    return isinstance(value, str) and value.isascii() and _TOKEN_FORMAT.fullmatch(value) is not None


def token_from_authorization(headers: Sequence[str]) -> str | None:
    """Valor do token a partir dos cabeçalhos `Authorization` recebidos: exatamente UM, esquema `Bearer`, formato
    válido. Qualquer outra coisa (nenhum, repetido, esquema errado, token malformado) devolve `None`."""
    if len(headers) != 1:
        return None
    match = _AUTHORIZATION_FORMAT.fullmatch(headers[0])
    if match is None or not is_valid_token_format(match.group(1)):
        return None
    return match.group(1)


# --- Decisão de estado por pedido -------------------------------------------------------------------------------


@dataclass(frozen=True)
class TokenDecision:
    """Resultado da decisão por pedido. O cliente recebe SEMPRE o mesmo 401 quando `accepted` é falso; o `outcome`
    (causa real) só vai ao registro de acesso local."""

    accepted: bool
    outcome: str  # accepted | token_invalid | token_expired | token_revoked
    token: GatewayToken | None = None


def decide_token(token: GatewayToken | None, now: datetime) -> TokenDecision:
    """Estado a cada chamada, sem cache: desconhecido, revogado, expirado ou ativo (a revogação vence a expiração)."""
    if token is None:
        return TokenDecision(False, "token_invalid")
    state = token.state(now)
    if state == "revoked":
        return TokenDecision(False, "token_revoked", token)
    if state == "expired":
        return TokenDecision(False, "token_expired", token)
    return TokenDecision(True, "accepted", token)


# --- Validação da emissão ---------------------------------------------------------------------------------------


class GatewayInputError(ValueError):
    """Entrada de gestão recusada. `kind` segue a regra única de corpo: `invalid_request` (400: tipo errado) ou
    `validation_failed` (422: valor fora da faixa). A mensagem cita só o NOME do campo, nunca o valor enviado."""

    def __init__(self, field: str, kind: str, message: str) -> None:
        super().__init__(message)
        self.field = field
        self.kind = kind


def _wrong_type(field: str) -> GatewayInputError:
    return GatewayInputError(field, "invalid_request", f"O campo {field} tem um tipo inválido.")


def _out_of_range(field: str, detail: str) -> GatewayInputError:
    return GatewayInputError(field, "validation_failed", f"O campo {field} {detail}.")


@dataclass(frozen=True)
class IssuePolicy:
    """Limites superiores por emissão: **[POLÍTICA — operador, dec-035]**, vindos de `ARTIGO2MD_GATEWAY_MAX_*`."""

    max_validity_days: int
    max_cost_cap_usd: Decimal

    def __post_init__(self) -> None:
        if isinstance(self.max_validity_days, bool) or not isinstance(self.max_validity_days, int) or self.max_validity_days < 1:
            raise ValueError("max_validity_days precisa ser um inteiro maior ou igual a 1.")
        if not isinstance(self.max_cost_cap_usd, Decimal) or not self.max_cost_cap_usd.is_finite() or self.max_cost_cap_usd <= 0:
            raise ValueError("max_cost_cap_usd precisa ser um decimal maior que zero.")


@dataclass(frozen=True)
class IssueRequest:
    label: str
    project_ids: tuple[int, ...]
    expires_at: datetime
    cost_cap_usd: Decimal


def validate_issue(
    label: object, project_ids: object, expires_at: object, cost_cap_usd: object, now: datetime, policy: IssuePolicy
) -> IssueRequest:
    """Valida a emissão (FR-009): rótulo de 1 a 200 caracteres, escopo com ≥ 1 projeto sem repetição, validade futura
    com fuso e dentro do máximo, teto positivo no formato de texto decimal e dentro do máximo."""
    if not isinstance(label, str):
        raise _wrong_type("label")
    clean = label.strip()
    if not 1 <= len(clean) <= MAX_GATEWAY_LABEL_CHARS or "\x00" in clean:
        raise _out_of_range("label", f"precisa ter de 1 a {MAX_GATEWAY_LABEL_CHARS} caracteres")
    if isinstance(project_ids, (str, bytes)) or not isinstance(project_ids, Sequence):
        raise _wrong_type("project_ids")
    if any(isinstance(item, bool) or not isinstance(item, int) for item in project_ids):
        raise _wrong_type("project_ids")
    if not project_ids:
        raise _out_of_range("project_ids", "precisa citar ao menos um projeto")
    if any(item < 1 for item in project_ids) or len(set(project_ids)) != len(project_ids):
        raise _out_of_range("project_ids", "precisa citar projetos válidos e sem repetição")
    if not isinstance(expires_at, datetime):
        raise _wrong_type("expires_at")
    if expires_at.tzinfo is None:
        raise _out_of_range("expires_at", "precisa trazer o fuso horário")
    if expires_at <= now:
        raise _out_of_range("expires_at", "precisa estar no futuro")
    if expires_at > now + timedelta(days=policy.max_validity_days):
        raise _out_of_range("expires_at", "excede a validade máxima permitida")
    if not isinstance(cost_cap_usd, str):
        raise _wrong_type("cost_cap_usd")
    if _COST_CAP_FORMAT.fullmatch(cost_cap_usd) is None or not cost_cap_usd.isascii():
        raise _out_of_range("cost_cap_usd", "precisa ser um decimal em texto, como 5 ou 5.25")
    cap = Decimal(cost_cap_usd)
    if cap <= 0:
        raise _out_of_range("cost_cap_usd", "precisa ser maior que zero")
    if cap > policy.max_cost_cap_usd:
        raise _out_of_range("cost_cap_usd", "excede o teto máximo permitido")
    return IssueRequest(clean, tuple(project_ids), expires_at.astimezone(timezone.utc), cap)
