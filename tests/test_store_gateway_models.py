"""Modelos do gateway externo do chat (feature chat-gateway, tarefa 2.2): invariantes, estado derivado, bloqueio.

Sem banco. As constantes enumeradas são conferidas contra o SQL em tests/test_store_gateway_migration.py.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from artigo2md.store import errors, models

# Data fixa e distante no futuro: o fake do repositório e `gateway_token_state` comparam a validade com o relógio real
# ("a validade precisa estar no futuro"), então uma data próxima de hoje vence sozinha e quebra o teste com o tempo.
NOW = datetime(2036, 12, 8, 12, 0, tzinfo=timezone.utc)


def token(**overrides) -> models.GatewayToken:
    values = {
        "id": 1, "label": "Cliente A", "cost_cap_usd": Decimal("5"), "expires_at": NOW + timedelta(days=1),
        "created_at": NOW, "project_ids": (1, 2),
    }
    values.update(overrides)
    return models.GatewayToken(**values)


def test_valid_token_has_no_value_and_no_hash_field():
    record = token()
    assert record.project_ids == (1, 2) and record.revoked_at is None and record.last_used_at is None
    fields = set(record.__dataclass_fields__)
    assert not {name for name in fields if "hash" in name or name in ("token", "value", "secret")}


@pytest.mark.parametrize(
    "overrides",
    [
        {"label": ""}, {"label": "   "}, {"label": "x" * 201}, {"label": None},
        {"cost_cap_usd": Decimal("0")}, {"cost_cap_usd": Decimal("-1")}, {"cost_cap_usd": Decimal("NaN")},
        {"cost_cap_usd": Decimal("Infinity")}, {"cost_cap_usd": 5},
        {"expires_at": NOW}, {"expires_at": NOW - timedelta(seconds=1)},
    ],
)
def test_token_invariants_are_enforced(overrides):
    with pytest.raises(errors.StoreValidationError):
        token(**overrides)


def test_label_accepts_the_boundaries():
    assert token(label="a").label == "a"
    assert token(label="y" * 200).label == "y" * 200


def test_state_is_derived_and_revocation_beats_expiry():
    active = token()
    assert active.state(NOW) == "active"
    assert active.state(NOW + timedelta(days=1)) == "expired"  # `expires_at <= agora`
    assert active.state(NOW + timedelta(days=1, seconds=-1)) == "active"
    revoked = token(revoked_at=NOW + timedelta(hours=1))
    assert revoked.state(NOW) == "revoked"
    expired_then_revoked = token(revoked_at=NOW + timedelta(hours=2))
    assert expired_then_revoked.state(NOW + timedelta(days=2)) == "revoked"  # revogação vence expiração
    assert models.gateway_token_state(None, NOW + timedelta(days=1)) == "active"  # `now` omitido usa o relógio


def test_usage_defaults_to_zero_without_computed_cost():
    usage = models.GatewayUsage()
    assert usage.computed_usd == Decimal(0) and str(usage.computed_usd) == "0"
    assert (usage.unpriced_responses, usage.local_zero_responses, usage.active_generations) == (0, 0, 0)


@pytest.mark.parametrize(
    "overrides",
    [
        {"computed_usd": Decimal("-0.1")}, {"computed_usd": Decimal("NaN")}, {"computed_usd": 1},
        {"unpriced_responses": -1}, {"local_zero_responses": True}, {"active_generations": 1.5},
    ],
)
def test_usage_invariants_are_enforced(overrides):
    with pytest.raises(errors.StoreValidationError):
        models.GatewayUsage(**overrides)


def test_blocked_reason_precedence_and_inactive_tokens():
    capped = token(cost_cap_usd=Decimal("1"))
    # teto antes do limite de respostas sem custo calculado
    both = models.GatewayUsage(computed_usd=Decimal("1"), unpriced_responses=9)
    assert models.gateway_blocked_reason(capped, both, 3, NOW) == "cost_cap_reached"
    assert models.gateway_blocked_reason(capped, models.GatewayUsage(unpriced_responses=3), 3, NOW) == "unpriced_limit_reached"
    assert models.gateway_blocked_reason(capped, models.GatewayUsage(unpriced_responses=2), 3, NOW) is None
    # local_zero nunca bloqueia nem conta como sem custo calculado
    assert models.gateway_blocked_reason(capped, models.GatewayUsage(local_zero_responses=50), 3, NOW) is None
    # token que não está ativo nunca tem motivo de bloqueio
    revoked = token(cost_cap_usd=Decimal("1"), revoked_at=NOW)
    assert models.gateway_blocked_reason(revoked, both, 3, NOW) is None
    assert models.gateway_blocked_reason(capped, both, 3, NOW + timedelta(days=2)) is None
    assert set(models.GATEWAY_BLOCKED_REASONS) == {"cost_cap_reached", "unpriced_limit_reached"}


def record(**overrides) -> models.GatewayAccessRecord:
    values = {
        "id": 1, "occurred_at": NOW, "token_id": None, "method": "GET", "route": "unmatched", "status": 404,
        "outcome": "route_not_found", "origin": "203.0.113.7", "occurrences": 1, "source": "gateway",
    }
    values.update(overrides)
    return models.GatewayAccessRecord(**values)


def test_access_record_accepts_every_closed_value():
    for outcome in models.GATEWAY_ACCESS_OUTCOMES:
        assert record(outcome=outcome).outcome == outcome
    for method in models.GATEWAY_ACCESS_METHODS:
        assert record(method=method).method == method
    for source in models.GATEWAY_ACCESS_SOURCES:
        assert record(source=source).source == source
    assert len(models.GATEWAY_ACCESS_OUTCOMES) == 22 and len(set(models.GATEWAY_ACCESS_OUTCOMES)) == 22


@pytest.mark.parametrize(
    "overrides",
    [
        {"method": "TRACE"}, {"method": "get"}, {"outcome": "ok"}, {"source": "app"}, {"occurrences": 0},
        {"occurrences": True}, {"status": "404"}, {"status": True}, {"route": ""}, {"route": "   "},
    ],
)
def test_access_record_invariants_are_enforced(overrides):
    with pytest.raises(errors.StoreValidationError):
        record(**overrides)


def test_access_record_has_no_content_or_credential_fields():
    names = set(models.GatewayAccessRecord.__dataclass_fields__)
    assert names == {"id", "occurred_at", "token_id", "method", "route", "status", "outcome", "origin",
                     "occurrences", "source"}


def test_conversation_gateway_token_defaults_to_none_and_keeps_the_existing_rules():
    conversation = models.Conversation(1, 2, "t", "read_only", NOW, NOW, "p", gateway_token_id=7)
    assert conversation.gateway_token_id == 7
    assert models.Conversation(1, 2, "t", "full", NOW, NOW).gateway_token_id is None
    with pytest.raises(errors.StoreValidationError):
        models.Conversation(1, None, "t", "full", NOW, NOW, "p")


def test_new_store_errors_belong_to_the_documented_hierarchy():
    assert issubclass(errors.GatewayScopeError, errors.StoreRuleError)
    assert issubclass(errors.GatewayTokenNotFoundError, errors.StoreNotFoundError)
