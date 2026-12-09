"""Teto de custo e limite de respostas sem custo calculado (research D6; FR-015, FR-016, FR-017, SC-005).

O custo acumulado e a contagem de respostas sem custo calculado NÃO são colunas: vêm dos valores derivados do store
(`GatewayUsage`), somados sobre as mensagens das conversas do token. Só respostas `computed` somam; `unknown` e
`unavailable` contam em `unpriced_responses` e nunca somam; `local_zero` é informativo. Toda desconexão do cliente grava
a resposta como `unavailable` (`api/chat/cycle.py`, "cancelada: o custo da chamada interrompida não é conhecido"), logo
conta como sem custo calculado, e o gasto real dela não entra no acumulado.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ...store.models import GatewayToken, GatewayUsage, gateway_blocked_reason


@dataclass(frozen=True)
class UsagePolicy:
    """`N`: respostas sem custo calculado aceitas por token. **[POLÍTICA — operador, dec-024]**; a variável e o padrão
    ficam em `api/settings.py` (nenhuma fonte externa para o número). Inteiro >= 1: N = 0 bloquearia tudo."""

    unpriced_limit: int

    def __post_init__(self) -> None:
        if isinstance(self.unpriced_limit, bool) or not isinstance(self.unpriced_limit, int) or self.unpriced_limit < 1:
            raise ValueError("unpriced_limit precisa ser um inteiro maior ou igual a 1.")


@dataclass(frozen=True)
class UsageDecision:
    allowed: bool
    outcome: str  # accepted | cost_cap_reached | unpriced_limit_reached


def check_before_generation(token: GatewayToken, usage: GatewayUsage, policy: UsagePolicy) -> UsageDecision:
    """Etapas E9 e E10 (nessa ordem: o teto antes do limite sem custo calculado). `computed_usd >= teto` recusa; um
    teto menor que uma resposta deixa a primeira pergunta passar (o acumulado ainda é 0) e recusa a seguinte."""
    if usage.computed_usd >= token.cost_cap_usd:
        return UsageDecision(False, "cost_cap_reached")
    if usage.unpriced_responses >= policy.unpriced_limit:
        return UsageDecision(False, "unpriced_limit_reached")
    return UsageDecision(True, "accepted")


def blocked_reason(token: GatewayToken, usage: GatewayUsage, policy: UsagePolicy, now: datetime | None = None) -> str | None:
    """Motivo de bloqueio exposto ao app (`blocked_reason`), com a mesma precedência da checagem; nunca altera o
    `state` do token e é `None` quando o token não está ativo."""
    return gateway_blocked_reason(token, usage, policy.unpriced_limit, now)


def max_overrun_responses(max_concurrent_generations: int) -> int:
    """Excesso máximo possível sobre o teto sob concorrência (SC-005), em RESPOSTAS: só as gerações já em andamento no
    instante da checagem (o lock por token serializa a decisão, então nenhuma outra começa depois dela), e só respostas
    concluídas somam. O excesso em dólares é esse número vezes o custo de uma resposta; o custo de uma resposta não tem
    limite próprio nesta feature, por isso o limite é expresso em respostas."""
    if isinstance(max_concurrent_generations, bool) or not isinstance(max_concurrent_generations, int) or max_concurrent_generations < 1:
        raise ValueError("max_concurrent_generations precisa ser um inteiro maior ou igual a 1.")
    return max_concurrent_generations
