"""Regra da trava contra remoção em massa e tokens de confirmação (FR-027 a FR-032; research.md Decision 8).

Lógica pura, só biblioteca padrão. A trava protege contra ACIDENTE (clique errado, pasta vazia, pedido sem
intenção), não contra um cliente que repete o pedido com os cabeçalhos devolvidos no próprio 409: `/v1` não tem
autenticação por decisão existente (contracts/http-index.md §DELETE index, "Limite honesto da trava"; aceito pelo
operador, dec-036). Este módulo não tenta corrigir essa limitação.

## Regra (leitura literal de FR-027 e FR-032; aritmética exata, sem arredondar)

A remoção exige confirmação quando, havendo algo indexado e algo a remover (e não sendo `document_reprocess`):

1. remove o índice inteiro: todos os documentos indexados (ou a operação é de índice inteiro); ou
2. há ao menos `floor` documentos na base e `(removidos na janela + removidos agora) * 100 > percent * base`
   (ESTRITAMENTE mais que `percent` %: 4 de 20 = 20 % não aciona; 5 de 20 = 25 % aciona).

Abaixo do piso (`floor`, padrão 5) só a regra 1 aciona. Substituição dos trechos de UM documento por reprocessamento
(`document_reprocess`) nunca aciona e nunca entra na soma da janela (FR-032).

## Base da soma da janela (decisão do operador em 2026-12-05, block-012, opção B)

A soma da janela exige uma BASE para o percentual e para o piso. A base VIGENTE é `"window_start"`: documentos
indexados agora MAIS os removidos na janela de 24 h (o total que o projeto tinha antes das remoções da janela), de
modo que vários pedidos pequenos valem o mesmo que um pedido único do mesmo tamanho. O serviço (fases 8 e 10) DEVE
passar `window_base="window_start"`. `window_base` segue como argumento OBRIGATÓRIO, sem padrão, de
`evaluate_removal`, para nenhum chamador herdar uma base por omissão. A leitura alternativa `"current"` (base =
documentos indexados agora, a trava aperta mais depressa depois de cada remoção) continua implementada e testada,
mas NÃO é a vigente e o serviço não a usa.

## Valores [PROPOSTA] (research.md Decision 8, configuráveis)

`DEFAULT_LIMIT_PERCENT = 20` e `DEFAULT_FLOOR = 5` (confirmados pelo operador na spec, FR-027), janela de 24 h,
validade da confirmação de 10 min, token de 32 bytes. Decisões desta implementação, operacionais e [PROPOSTA]:
percentual inteiro de 0 a 100; remoção na janela só conta se `removed_at > agora - janela` (o instante exato do fim
da janela já está fora); o hash do token é o SHA-256 do TEXTO do token (o que o cliente devolve), em ASCII.

## Token

32 bytes de `secrets` (`token_urlsafe(32)`, 43 caracteres seguros para cabeçalho). Só o SHA-256 é guardado; a
comparação é em tempo constante (`hmac.compare_digest`); o valor do token NUNCA aparece em `repr`, `str`, mensagem
de erro nem em atributo acessível por `vars()`/`asdict` (`IssuedToken` usa `__slots__` e `reveal()` explícito).
"""
from __future__ import annotations

import hashlib
import hmac
import secrets
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta

DEFAULT_LIMIT_PERCENT = 20
DEFAULT_FLOOR = 5
DEFAULT_WINDOW = timedelta(hours=24)
DEFAULT_CONFIRMATION_TTL = timedelta(minutes=10)
TOKEN_BYTES = 32

OPERATIONS = ("delete_index", "rebuild_index", "delete_project", "delete_documents")
REPROCESS_OPERATION = "document_reprocess"
WHOLE_INDEX_OPERATIONS = ("delete_index", "rebuild_index", "delete_project")

WINDOW_BASE_CURRENT = "current"
WINDOW_BASE_START = "window_start"
WINDOW_BASES = (WINDOW_BASE_CURRENT, WINDOW_BASE_START)

# Motivos da decisão
REASON_NOTHING = "nothing_to_remove"
REASON_REPROCESS = "document_reprocess"
REASON_WHOLE_INDEX = "whole_index"
REASON_OVER_LIMIT = "over_limit"
REASON_BELOW_FLOOR = "below_floor"
REASON_WITHIN_LIMIT = "within_limit"

# Motivos da conferência da confirmação
CONFIRMATION_OK = "ok"
CONFIRMATION_INVALID = "invalid"  # token desconhecido ou malformado (não diferencia, para não ajudar adivinhação)
CONFIRMATION_USED = "used"
CONFIRMATION_EXPIRED = "expired"
CONFIRMATION_OPERATION = "operation_mismatch"
CONFIRMATION_COUNT = "count_mismatch"


class GuardError(ValueError):
    """Argumento fora do domínio (erro de programação de quem chama, não decisão da trava)."""


def _count(value: object, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise GuardError(f"O parâmetro {label} precisa ser um inteiro maior ou igual a zero.")
    return value


@dataclass(frozen=True)
class RemovalRecord:
    """Remoção efetivada (linha de `index_removals`): só o que a soma da janela usa."""

    operation: str
    documents: int
    removed_at: datetime


def documents_removed_in_window(
    removals: Iterable[RemovalRecord], now: datetime, window: timedelta = DEFAULT_WINDOW
) -> int:
    """Soma dos documentos removidos na janela, sem `document_reprocess` (FR-032).

    Conta a remoção com `removed_at > now - window`; instantes sem fuso e com fuso não se misturam (erro).
    """
    if not isinstance(window, timedelta) or window <= timedelta(0):
        raise GuardError("A janela precisa ser uma duração positiva.")
    start = now - window
    total = 0
    for record in removals:
        if record.operation == REPROCESS_OPERATION:
            continue
        if record.operation not in OPERATIONS:
            raise GuardError("Operação de remoção desconhecida.")
        if record.removed_at > start:
            total += _count(record.documents, "documents")
    return total


@dataclass(frozen=True)
class RemovalDecision:
    requires_confirmation: bool
    reason: str
    accumulated_documents: int  # removidos na janela + removidos agora (para a mensagem da recusa)
    base_documents: int  # base usada no percentual e no piso


def _percent(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100:
        raise GuardError("O limite percentual precisa ser um inteiro de 0 a 100.")
    return value


def evaluate_removal(
    *,
    operation: str,
    indexed_documents: int,
    removing_documents: int,
    window_removed_documents: int,
    window_base: str,
    limit_percent: int = DEFAULT_LIMIT_PERCENT,
    floor: int = DEFAULT_FLOOR,
) -> RemovalDecision:
    """Decide se a remoção exige confirmação explícita (regra no docstring do módulo).

    `indexed_documents`: documentos indexados agora, antes da remoção; `removing_documents`: quantos esta operação
    removeria; `window_removed_documents`: soma já efetivada na janela (`documents_removed_in_window`).
    `window_base` é obrigatório; o serviço usa `"window_start"` (ver "Base da soma da janela").
    """
    if operation != REPROCESS_OPERATION and operation not in OPERATIONS:
        raise GuardError("Operação de remoção desconhecida.")
    if window_base not in WINDOW_BASES:
        raise GuardError("A base da janela precisa ser 'current' ou 'window_start'.")
    indexed = _count(indexed_documents, "indexed_documents")
    removing = _count(removing_documents, "removing_documents")
    window_removed = _count(window_removed_documents, "window_removed_documents")
    percent = _percent(limit_percent)
    floor = _count(floor, "floor")
    if removing > indexed:
        raise GuardError("Não se remove mais documentos do que os indexados.")
    base = indexed + window_removed if window_base == WINDOW_BASE_START else indexed
    accumulated = window_removed + removing
    if operation == REPROCESS_OPERATION:
        return RemovalDecision(False, REASON_REPROCESS, accumulated, base)
    if indexed == 0 or removing == 0:
        return RemovalDecision(False, REASON_NOTHING, accumulated, base)
    if operation in WHOLE_INDEX_OPERATIONS or removing == indexed:
        return RemovalDecision(True, REASON_WHOLE_INDEX, accumulated, base)
    if base < floor:
        return RemovalDecision(False, REASON_BELOW_FLOOR, accumulated, base)
    if accumulated * 100 > percent * base:
        return RemovalDecision(True, REASON_OVER_LIMIT, accumulated, base)
    return RemovalDecision(False, REASON_WITHIN_LIMIT, accumulated, base)


# ── Token de confirmação ─────────────────────────────────────────────────────
def hash_token(token: str) -> bytes:
    """SHA-256 do texto do token (ASCII). Determinístico; é o único valor que vai ao banco."""
    if not isinstance(token, str):
        raise GuardError("O token precisa ser um texto.")
    try:
        data = token.encode("ascii")
    except UnicodeEncodeError:
        raise GuardError("O token precisa ser ASCII.") from None
    return hashlib.sha256(data).digest()


class IssuedToken:
    """Token recém-gerado: o texto só sai por `reveal()`; `repr`/`str` nunca o mostram."""

    __slots__ = ("_token", "sha256")

    def __init__(self, token: str) -> None:
        object.__setattr__(self, "_token", token)
        object.__setattr__(self, "sha256", hash_token(token))

    def __setattr__(self, name: str, value: object) -> None:
        raise AttributeError("IssuedToken é imutável.")

    def reveal(self) -> str:
        """O texto do token, para a única resposta de recusa que o entrega ao cliente."""
        return self._token

    def __repr__(self) -> str:
        return "IssuedToken(<oculto>)"

    __str__ = __repr__

    def __reduce__(self) -> tuple:  # nenhuma serialização carrega o texto
        raise TypeError("IssuedToken não pode ser serializado.")

    def __copy__(self) -> IssuedToken:
        return self

    def __deepcopy__(self, memo: dict) -> IssuedToken:
        return self


def issue_token() -> IssuedToken:
    """32 bytes de `secrets`, em base64 seguro para URL/cabeçalho, mais o SHA-256 para guardar."""
    return IssuedToken(secrets.token_urlsafe(TOKEN_BYTES))


def token_matches(presented: object, stored_sha256: bytes) -> bool:
    """O token apresentado confere com o hash guardado? Comparação em tempo constante; entrada ruim = `False`."""
    if not isinstance(presented, str) or not isinstance(stored_sha256, (bytes, bytearray)):
        return False
    if len(presented) > 256:  # ninguém emite token deste tamanho; não gasta hash com lixo
        return False
    try:
        digest = hash_token(presented)
    except GuardError:
        return False
    return hmac.compare_digest(digest, bytes(stored_sha256))


@dataclass(frozen=True)
class ConfirmationRecord:
    """Linha de `index_removal_confirmations` (só o hash, nunca o token)."""

    token_sha256: bytes
    operation: str
    documents_count: int
    chunks_count: int
    expires_at: datetime
    used: bool = False

    def __repr__(self) -> str:
        return (
            f"ConfirmationRecord(operation={self.operation!r}, documents_count={self.documents_count}, "
            f"chunks_count={self.chunks_count}, used={self.used})"
        )


def new_confirmation(
    token: IssuedToken,
    *,
    operation: str,
    documents_count: int,
    chunks_count: int,
    now: datetime,
    ttl: timedelta = DEFAULT_CONFIRMATION_TTL,
) -> ConfirmationRecord:
    if operation not in OPERATIONS:
        raise GuardError("Operação de remoção desconhecida.")
    if not isinstance(ttl, timedelta) or ttl <= timedelta(0):
        raise GuardError("A validade precisa ser uma duração positiva.")
    return ConfirmationRecord(
        token.sha256, operation, _count(documents_count, "documents_count"), _count(chunks_count, "chunks_count"),
        now + ttl,
    )


def check_confirmation(
    record: ConfirmationRecord,
    presented_token: object,
    *,
    operation: str,
    documents_count: int,
    chunks_count: int,
    now: datetime,
) -> str:
    """Confere token, uso único, validade, operação e contagem atual (FR-029). `CONFIRMATION_OK` ou o motivo.

    Só confere; quem consome (marca como usado) é a transação do banco (`UPDATE ... WHERE used_at IS NULL`).
    A ordem das checagens não revela se um token inexistente "quase" confere: sem token válido, sempre `invalid`.
    """
    if not token_matches(presented_token, record.token_sha256):
        return CONFIRMATION_INVALID
    if record.used:
        return CONFIRMATION_USED
    if record.expires_at <= now:
        return CONFIRMATION_EXPIRED
    if record.operation != operation:
        return CONFIRMATION_OPERATION
    if record.documents_count != documents_count or record.chunks_count != chunks_count:
        return CONFIRMATION_COUNT
    return CONFIRMATION_OK
