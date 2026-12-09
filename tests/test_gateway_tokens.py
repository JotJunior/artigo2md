"""Geração, formato, cabeçalho e validação de emissão do token externo (chat-gateway, tarefa 3.1)."""
from __future__ import annotations

import base64
import hashlib
import re
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from artigo2md.api.gateway import tokens
from artigo2md.store.models import GatewayToken

NOW = datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc)
POLICY = tokens.IssuePolicy(max_validity_days=30, max_cost_cap_usd=Decimal("20"))  # valores do teste, não da política
VALID = tokens.TOKEN_PREFIX + "A" * 43


def issue(**overrides):
    values = {
        "label": "Cliente", "project_ids": [1, 2], "expires_at": NOW + timedelta(days=1), "cost_cap_usd": "5.25",
    }
    values.update(overrides)
    return tokens.validate_issue(values["label"], values["project_ids"], values["expires_at"], values["cost_cap_usd"],
                                 NOW, POLICY)


# --- 3.1.1 geração e hash ----------------------------------------------------------------------------------


def test_generated_token_has_the_documented_format_and_32_bytes_of_entropy():
    value = tokens.generate_token()
    assert re.fullmatch(r"a2m_gw_[A-Za-z0-9_-]{43}", value) and tokens.is_valid_token_format(value)
    body = value.removeprefix(tokens.TOKEN_PREFIX)
    raw = base64.urlsafe_b64decode(body + "=")
    assert len(raw) == 32 == tokens.TOKEN_BYTES and len(body) == tokens.TOKEN_BODY_CHARS
    assert len({tokens.generate_token() for _ in range(200)}) == 200  # sem repetição


def test_hash_is_the_stable_sha256_of_the_value_with_32_bytes():
    digest = tokens.hash_token(VALID)
    assert digest == hashlib.sha256(VALID.encode()).digest() == tokens.hash_token(VALID) and len(digest) == 32
    assert tokens.hash_token(VALID + "x") != digest and VALID.encode() not in digest


# --- 3.1.2 formato e cabeçalho -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "value",
    [
        None, 123, "", "a2m_gw_", "a2m_gw_" + "A" * 42, "a2m_gw_" + "A" * 44, "a2m_gw" + "A" * 44, "A2M_GW_" + "A" * 43,
        "a2m_gw_" + "A" * 42 + "=", "a2m_gw_" + "A" * 42 + "+", "a2m_gw_" + "A" * 42 + "/", "a2m_gw_" + "A" * 42 + " ",
        VALID + "\n", "\n" + VALID, "a2m_gw_" + "Á" * 43, "a2m_gw_" + "A" * 42 + "\x00",
    ],
)
def test_malformed_tokens_are_refused_before_any_lookup(value):
    assert tokens.is_valid_token_format(value) is False


def test_authorization_needs_exactly_one_bearer_header_with_a_valid_token():
    assert tokens.token_from_authorization([f"Bearer {VALID}"]) == VALID
    assert tokens.token_from_authorization([f"bearer {VALID}"]) == VALID  # esquema sem diferença de caixa
    for headers in (
        [], [f"Bearer {VALID}", f"Bearer {VALID}"], [f"Basic {VALID}"], [VALID], [f"Bearer  {VALID}"],
        [f"Bearer {VALID} extra"], ["Bearer a2m_gw_curto"], ["Bearer"], [f"Bearer {VALID}\n"], [""],
        ["Bearer " + "a2m_gw_" + "Á" * 43],
    ):
        assert tokens.token_from_authorization(headers) is None, headers


def test_the_app_token_shape_is_not_a_gateway_token():
    assert tokens.token_from_authorization(["Bearer " + "0123456789abcdef" * 4]) is None  # 64 hex do `stack/up.sh`


# --- 3.1.3 validação da emissão ----------------------------------------------------------------------------


def test_valid_issue_is_normalized():
    request = issue(label="  Cliente A  ", project_ids=[2, 1], cost_cap_usd="0.000001")
    assert request.label == "Cliente A" and request.project_ids == (2, 1)
    assert request.cost_cap_usd == Decimal("0.000001") and request.expires_at.utcoffset() == timedelta(0)
    assert issue(expires_at=NOW + timedelta(days=30)).cost_cap_usd == Decimal("5.25")  # a validade máxima passa
    assert issue(cost_cap_usd="20").cost_cap_usd == Decimal("20") and issue(cost_cap_usd="5").cost_cap_usd == 5
    assert issue(label="x" * 200).label == "x" * 200
    other_zone = NOW.astimezone(timezone(timedelta(hours=-3))) + timedelta(days=2)
    assert issue(expires_at=other_zone).expires_at == other_zone  # mesmo instante, em UTC


@pytest.mark.parametrize(
    ("overrides", "field", "kind"),
    [
        ({"label": 5}, "label", "invalid_request"), ({"label": None}, "label", "invalid_request"),
        ({"label": "   "}, "label", "validation_failed"), ({"label": "x" * 201}, "label", "validation_failed"),
        ({"label": "a\x00b"}, "label", "validation_failed"),
        ({"project_ids": "1"}, "project_ids", "invalid_request"), ({"project_ids": [True]}, "project_ids", "invalid_request"),
        ({"project_ids": ["1"]}, "project_ids", "invalid_request"), ({"project_ids": None}, "project_ids", "invalid_request"),
        ({"project_ids": []}, "project_ids", "validation_failed"), ({"project_ids": [1, 1]}, "project_ids", "validation_failed"),
        ({"project_ids": [0]}, "project_ids", "validation_failed"), ({"project_ids": [-3]}, "project_ids", "validation_failed"),
        ({"expires_at": "2027-01-01T00:00:00Z"}, "expires_at", "invalid_request"),
        ({"expires_at": datetime(2027, 1, 1)}, "expires_at", "validation_failed"),  # sem fuso
        ({"expires_at": NOW}, "expires_at", "validation_failed"), ({"expires_at": NOW - timedelta(seconds=1)}, "expires_at", "validation_failed"),
        ({"expires_at": NOW + timedelta(days=30, seconds=1)}, "expires_at", "validation_failed"),
        ({"cost_cap_usd": 5}, "cost_cap_usd", "invalid_request"), ({"cost_cap_usd": 5.5}, "cost_cap_usd", "invalid_request"),
        ({"cost_cap_usd": Decimal("5")}, "cost_cap_usd", "invalid_request"), ({"cost_cap_usd": None}, "cost_cap_usd", "invalid_request"),
        *[({"cost_cap_usd": text}, "cost_cap_usd", "validation_failed") for text in (
            "", " 5", "5 ", "-5", "+5", "1e2", "1E2", ".5", "5.", "5,5", "1 000", "NaN", "Infinity", "0", "0.00", "0.0000000",
            "5.1234567", "٥", "5\n", "20.000001", "21")],
    ],
)
def test_invalid_issue_is_refused_with_the_documented_kind_and_only_the_field_name(overrides, field, kind):
    with pytest.raises(tokens.GatewayInputError) as caught:
        issue(**overrides)
    assert caught.value.field == field and caught.value.kind == kind
    message = str(caught.value)
    assert field in message and "\x00" not in message and "Infinity" not in message and "1e2" not in message


def test_issue_policy_validates_its_own_limits():
    for bad in ({"max_validity_days": 0, "max_cost_cap_usd": Decimal(1)}, {"max_validity_days": True, "max_cost_cap_usd": Decimal(1)},
                {"max_validity_days": 1, "max_cost_cap_usd": Decimal(0)}, {"max_validity_days": 1, "max_cost_cap_usd": 1}):
        with pytest.raises(ValueError):
            tokens.IssuePolicy(**bad)


# --- 3.1.4 decisão de estado -------------------------------------------------------------------------------


def stored(**overrides) -> GatewayToken:
    values = {"id": 7, "label": "t", "cost_cap_usd": Decimal(1), "expires_at": NOW + timedelta(days=1),
              "created_at": NOW - timedelta(days=1), "project_ids": (1,)}
    values.update(overrides)
    return GatewayToken(**values)


def test_decision_covers_unknown_expired_revoked_and_active_without_cache():
    assert tokens.decide_token(None, NOW) == tokens.TokenDecision(False, "token_invalid", None)
    active = tokens.decide_token(stored(), NOW)
    assert active.accepted and active.outcome == "accepted" and active.token.id == 7
    expired = tokens.decide_token(stored(), NOW + timedelta(days=1))
    assert (expired.accepted, expired.outcome) == (False, "token_expired")
    revoked = tokens.decide_token(stored(revoked_at=NOW), NOW)
    assert (revoked.accepted, revoked.outcome) == (False, "token_revoked")
    both = tokens.decide_token(stored(revoked_at=NOW), NOW + timedelta(days=5))
    assert both.outcome == "token_revoked"  # a revogação vence a expiração
    # sem cache: a MESMA decisão reavaliada com outro relógio muda
    token = stored()
    assert tokens.decide_token(token, NOW).accepted and not tokens.decide_token(token, NOW + timedelta(days=2)).accepted


# --- 3.1.5 ausência do valor em representações ---------------------------------------------------------------


def test_the_token_value_never_appears_in_errors_or_reprs():
    secret = tokens.generate_token()
    with pytest.raises(tokens.GatewayInputError) as caught:
        issue(label=secret * 20)
    assert secret not in str(caught.value) and secret not in repr(caught.value)
    decision = tokens.decide_token(stored(), NOW)
    assert secret not in repr(decision) and "token_hash" not in repr(decision)
    from artigo2md.api.gateway.service import IssuedToken

    issued = IssuedToken(stored(), secret)
    assert secret not in repr(issued) and secret not in str(issued) and issued.value == secret
