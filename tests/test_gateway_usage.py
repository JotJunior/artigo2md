"""Teto de custo e limite de respostas sem custo calculado (chat-gateway, tarefa 3.2).

A matriz dos `cost_status` roda contra o `FakeStore` (as mesmas consultas derivadas que a paridade confere no banco).
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fake_store import FakeStore

from artigo2md.api.gateway import usage
from artigo2md.store.models import GatewayToken, GatewayUsage

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
POLICY = usage.UsagePolicy(unpriced_limit=3)  # N do teste; o padrão de política fica em `api/settings.py`


def token(cap="1", **overrides) -> GatewayToken:
    values = {"id": 1, "label": "t", "cost_cap_usd": Decimal(cap), "expires_at": NOW + timedelta(days=1),
              "created_at": NOW - timedelta(days=1), "project_ids": (1,)}
    values.update(overrides)
    return GatewayToken(**values)


def decide(cap="1", **fields):
    return usage.check_before_generation(token(cap), GatewayUsage(**fields), POLICY)


def test_policy_needs_a_positive_limit():
    for bad in (0, -1, True, 1.5, "3"):
        with pytest.raises(ValueError):
            usage.UsagePolicy(bad)
    assert usage.UsagePolicy(1).unpriced_limit == 1


def test_cost_cap_boundary_is_inclusive_and_checked_before_the_unpriced_limit():
    assert decide(computed_usd=Decimal("0.999999")).allowed
    assert decide(computed_usd=Decimal("1")).outcome == "cost_cap_reached"  # `>=`: o teto exato recusa
    assert decide(computed_usd=Decimal("1.5"), unpriced_responses=9).outcome == "cost_cap_reached"  # teto vem antes
    assert decide(cap="0.000001", computed_usd=Decimal("0.000001")).outcome == "cost_cap_reached"


def test_unpriced_boundary_is_n_exact_and_has_its_own_code():
    assert decide(unpriced_responses=2).allowed
    refused = decide(unpriced_responses=3)
    assert (refused.allowed, refused.outcome) == (False, "unpriced_limit_reached")
    assert decide(unpriced_responses=3, local_zero_responses=0).outcome != "cost_cap_reached"
    assert decide(local_zero_responses=500, active_generations=4).allowed  # `local_zero` nunca bloqueia


def test_cap_smaller_than_one_answer_lets_the_first_question_through_and_refuses_the_next():
    capped = token(cap="0.000001")
    assert usage.check_before_generation(capped, GatewayUsage(), POLICY).allowed  # acumulado 0 < teto
    after_first = GatewayUsage(computed_usd=Decimal("0.0042"))  # uma resposta custou mais que o teto
    assert usage.check_before_generation(capped, after_first, POLICY).outcome == "cost_cap_reached"


def test_blocked_reason_uses_the_same_precedence_and_is_null_when_not_active():
    capped = token()
    both = GatewayUsage(computed_usd=Decimal("2"), unpriced_responses=5)
    assert usage.blocked_reason(capped, both, POLICY, NOW) == "cost_cap_reached"
    assert usage.blocked_reason(capped, GatewayUsage(unpriced_responses=3), POLICY, NOW) == "unpriced_limit_reached"
    assert usage.blocked_reason(capped, GatewayUsage(), POLICY, NOW) is None
    assert usage.blocked_reason(token(revoked_at=NOW), both, POLICY, NOW) is None
    assert usage.blocked_reason(capped, both, POLICY, NOW + timedelta(days=2)) is None  # expirado: só `state`


def test_concurrency_overrun_is_bounded_by_the_generation_limit():
    assert usage.max_overrun_responses(1) == 1 and usage.max_overrun_responses(3) == 3
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            usage.max_overrun_responses(bad)


# --- matriz dos 5 cost_status contra o store ------------------------------------------------------------------


async def _scenario():
    store = FakeStore()
    project = await store.create_project("Uso")
    issued = await store.create_gateway_token("t", b"\x05" * 32, "1", datetime.now(timezone.utc) + timedelta(days=1), [project.id])
    conversation = await store.create_gateway_conversation(issued.id, project.id)

    async def answer(status, amount=None, finish="completed"):
        message = await store.start_assistant_message(conversation.id)
        await store.finish_assistant_message(
            message.id, status=finish, content="" if finish != "completed" else "r", cost_status=status,
            cost_amount_usd=amount)

    results = {"empty": await store.get_gateway_usage(issued.id)}
    await answer("computed", "0.4")
    await answer("unknown")
    await answer("unavailable", finish="interrupted")  # desconexão do cliente: sempre `unavailable`
    await answer("local_zero", "0")
    await answer(None, finish="error")  # erro antes do provedor: sem `cost_status`
    results["matrix"] = await store.get_gateway_usage(issued.id)
    results["decision"] = usage.check_before_generation(issued, results["matrix"], usage.UsagePolicy(3))
    await answer("unavailable", finish="interrupted")
    results["third"] = usage.check_before_generation(
        issued, await store.get_gateway_usage(issued.id), usage.UsagePolicy(3))
    await store.delete_conversation(conversation.id)  # apagar pelo app devolve orçamento (FR-017)
    results["after_delete"] = await store.get_gateway_usage(issued.id)
    return results


def test_matrix_of_the_five_cost_statuses_and_the_effect_of_deleting_the_conversation():
    results = asyncio.run(_scenario())
    assert results["empty"] == GatewayUsage()
    matrix = results["matrix"]
    assert (matrix.computed_usd, matrix.unpriced_responses, matrix.local_zero_responses) == (Decimal("0.4"), 2, 1)
    assert results["decision"].allowed  # 2 sem custo calculado < N = 3
    assert results["third"].outcome == "unpriced_limit_reached"  # a desconexão conta como sem custo calculado
    assert results["after_delete"] == GatewayUsage()
