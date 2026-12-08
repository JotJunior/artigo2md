"""Custo por resposta e total da conversa (FR-020, SC-007; research, Decision 12).

Lógica pura (só biblioteca padrão). Cada chamada ao provedor de uma resposta tem o próprio `MessageCost` (status,
`amount_usd`); aqui só se deriva o custo da RESPOSTA e o total da CONVERSA com os mesmos quatro estados da
`llm-providers`: `computed`, `unknown`, `unavailable` e `local_zero`. Nada é inventado: sem valor calculado, o
estado diz por quê e `amount_usd` fica `None`; `unknown`, `unavailable` e `local_zero` nunca são somados como zero
ao total (SC-007).
"""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

COST_STATUSES = ("computed", "unknown", "unavailable", "local_zero")


@dataclass(frozen=True)
class MessageCostSummary:
    """Custo derivado de uma resposta: `amount_usd` (texto decimal) só em `computed` e `local_zero`."""

    status: str
    amount_usd: str | None


@dataclass(frozen=True)
class ConversationCost:
    """Total da conversa: `computed_usd` soma só as respostas `computed` (`"0"` sem nenhuma); os demais estados são
    contados à parte."""

    computed_usd: str
    computed_messages: int
    local_zero_messages: int
    unknown_messages: int
    unavailable_messages: int


def format_amount(amount: Decimal) -> str:
    """Decimal em texto sem notação científica (`Decimal("0E-7")` vira `"0"`)."""
    if amount == 0:
        return "0"
    return format(amount, "f")


def _amount(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value)) if not isinstance(value, Decimal) else value
    except (InvalidOperation, ValueError):
        return None
    return amount if amount.is_finite() and amount >= 0 else None


def aggregate_message_cost(calls: Iterable[Any]) -> MessageCostSummary:
    """Custo da resposta a partir do custo de cada chamada ao provedor (objetos com `status` e `amount_usd`).

    Precedência (Decision 12): todas `local_zero` → `local_zero` (`"0"`); todas `computed` → `computed` com a soma;
    alguma `unavailable` → `unavailable`; senão alguma `unknown` → `unknown`. Sem nenhuma chamada, `unavailable`.
    Combinação que a decisão não cobre (mistura de `computed` com `local_zero`, impossível com um provedor só,
    FR-032) e `computed` sem valor válido viram `unknown`: nunca se escolhe um total sem base.
    """
    items = list(calls)
    if not items:
        return MessageCostSummary("unavailable", None)
    statuses = [item.status for item in items]
    if any(status not in COST_STATUSES for status in statuses):
        return MessageCostSummary("unknown", None)
    if all(status == "local_zero" for status in statuses):
        return MessageCostSummary("local_zero", "0")
    if all(status == "computed" for status in statuses):
        amounts = [_amount(item.amount_usd) for item in items]
        if any(amount is None for amount in amounts):
            return MessageCostSummary("unknown", None)
        return MessageCostSummary("computed", format_amount(sum(amounts, Decimal(0))))
    if "unavailable" in statuses:
        return MessageCostSummary("unavailable", None)
    return MessageCostSummary("unknown", None)


def conversation_totals(messages: Iterable[tuple[str | None, Any]]) -> ConversationCost:
    """Total da conversa a partir de `(cost_status, cost_amount_usd)` das respostas. Só `computed` soma; resposta sem
    custo ainda (`None`, em geração) não entra em nenhuma contagem."""
    total = Decimal(0)
    counts = {status: 0 for status in COST_STATUSES}
    for status, amount in messages:
        if status not in counts:
            continue
        counts[status] += 1
        if status == "computed":
            value = _amount(amount)
            if value is not None:
                total += value
    return ConversationCost(
        computed_usd=format_amount(total), computed_messages=counts["computed"],
        local_zero_messages=counts["local_zero"], unknown_messages=counts["unknown"],
        unavailable_messages=counts["unavailable"],
    )


def totals_from_store(totals: Any) -> ConversationCost:
    """Converte o `ChatCostTotals` do store (que já soma só as `computed`) na forma serializável."""
    return ConversationCost(
        computed_usd=format_amount(totals.computed_usd), computed_messages=totals.computed_messages,
        local_zero_messages=totals.local_zero_messages, unknown_messages=totals.unknown_messages,
        unavailable_messages=totals.unavailable_messages,
    )


def calls_as_dicts(calls: Sequence[Any]) -> list[dict[str, Any]]:
    """`MessageCost` de cada chamada como dicionário JSON (`cost_calls` da mensagem), com os mesmos nomes da
    `llm-providers`: `status`, `amount_usd`, `breakdown`, `price_source_url`, `price_recorded_on`, `price_tier`."""
    return [
        {
            "status": call.status,
            "amount_usd": call.amount_usd,
            "breakdown": [
                {
                    "category": line.category, "tokens": line.tokens, "usd_per_mtok": line.usd_per_mtok,
                    "amount_usd": line.amount_usd,
                }
                for line in call.breakdown
            ],
            "price_source_url": call.price_source_url,
            "price_recorded_on": call.price_recorded_on,
            "price_tier": call.price_tier,
        }
        for call in calls
    ]
