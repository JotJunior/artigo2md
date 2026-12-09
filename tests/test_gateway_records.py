"""Registro de acesso: relato do gateway, coalescência, teto R e ausência de conteúdo (chat-gateway, tarefa 3.4)."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone

import pytest
from fake_store import FakeStore

from artigo2md.api.gateway import records, tokens

POLICY = records.AccessPolicy(unattributed_cap=3, coalesce_window=timedelta(seconds=60), max_batch=4)  # valores do teste
NOW = "2026-12-08T12:00:00Z"


def item(**overrides):
    values = {"occurred_at": NOW, "method": "GET", "route": "unmatched", "status": 404, "outcome": "route_not_found",
              "origin": "203.0.113.7", "occurrences": 1}
    values.update(overrides)
    return values


def validate(*items):
    return records.validate_report({"records": list(items)}, POLICY)


# --- 3.4.1 montagem do registro da API -----------------------------------------------------------------------


def test_methods_outside_the_fixed_set_become_other_and_routes_are_models_only():
    assert [records.normalize_method(m) for m in ("GET", "OPTIONS", "get", "TRACE", None, "POST /x")] == [
        "GET", "OPTIONS", "OTHER", "OTHER", "OTHER", "OTHER"]
    assert records.external_route_model("/v1/gateway-engine/conversations/{conversation_id}/messages") == (
        "/v1/conversations/{conversation_id}/messages")
    assert records.external_route_model("/v1/gateway-engine/conversations") == "/v1/conversations"
    for unknown in (None, "", "/v1/conversations/123/messages", "/health", "/v1/gateway/tokens"):
        assert records.external_route_model(unknown) == "unmatched"  # nunca o caminho cru


# --- 3.4.2 validação do lote relatado --------------------------------------------------------------------------


def test_a_valid_batch_is_accepted_for_every_reportable_outcome():
    cases = [("token_invalid", 401), ("route_not_found", 404), ("origin_not_allowed", 403), ("origin_blocked", 429),
             ("invalid_request", 400), ("validation_failed", 422), ("payload_too_large", 413), ("unsupported_media_type", 415),
             ("unavailable", 503), ("unavailable", 500), ("internal_error", 500)]
    for outcome, status in cases:
        (record,) = validate(item(outcome=outcome, status=status, origin=None, method="OPTIONS"))
        assert (record.outcome, record.status, record.origin) == (outcome, status, None)
    (parsed,) = validate(item(occurred_at="2026-12-08T09:00:00-03:00", occurrences=40))
    assert parsed.occurred_at == datetime(2026, 12, 8, 12, 0, tzinfo=timezone.utc) and parsed.occurrences == 40
    assert len(validate(*[item() for _ in range(4)])) == 4  # lote exatamente no máximo


@pytest.mark.parametrize(
    ("payload", "field", "kind"),
    [
        (None, "records", "invalid_request"), ([], "records", "invalid_request"), ("x", "records", "invalid_request"),
        ({}, "records", "invalid_request"), ({"records": "x"}, "records", "invalid_request"),
        ({"records": [item()], "extra": 1}, "records", "invalid_request"),
        ({"records": ["x"]}, "records", "invalid_request"), ({"records": [item(token="a2m_gw_x")]}, "records", "invalid_request"),
        ({"records": [item(headers={})]}, "records", "invalid_request"),
        ({"records": [item(body="pergunta")]}, "records", "invalid_request"),
        ({"records": [item(occurred_at=5)]}, "occurred_at", "invalid_request"),
        ({"records": [item(method=5)]}, "method", "invalid_request"), ({"records": [item(route=None)]}, "route", "invalid_request"),
        ({"records": [item(outcome=1)]}, "outcome", "invalid_request"), ({"records": [item(status="404")]}, "status", "invalid_request"),
        ({"records": [item(status=True)]}, "status", "invalid_request"),
        ({"records": [item(occurrences=1.5)]}, "occurrences", "invalid_request"),
        ({"records": [item(origin=5)]}, "origin", "invalid_request"),
        ({"records": []}, "records", "validation_failed"), ({"records": [item()] * 5}, "records", "validation_failed"),
        ({"records": [item(method="TRACE")]}, "method", "validation_failed"),
        ({"records": [item(method="get")]}, "method", "validation_failed"),
        ({"records": [item(route="/v1/conversations/42/messages")]}, "route", "validation_failed"),
        ({"records": [item(route="/health")]}, "route", "validation_failed"),
        ({"records": [item(outcome="accepted", status=200)]}, "outcome", "validation_failed"),  # só a API grava este
        ({"records": [item(outcome="rate_limited", status=429)]}, "outcome", "validation_failed"),
        ({"records": [item(outcome="inventado")]}, "outcome", "validation_failed"),
        ({"records": [item(outcome="route_not_found", status=401)]}, "status", "validation_failed"),
        ({"records": [item(occurrences=0)]}, "occurrences", "validation_failed"),
        ({"records": [item(occurrences=2**31)]}, "occurrences", "validation_failed"),
        ({"records": [item(occurred_at="ontem")]}, "occurred_at", "validation_failed"),
        ({"records": [item(occurred_at="2026-12-08T12:00:00")]}, "occurred_at", "validation_failed"),  # sem fuso
        *[({"records": [{k: v for k, v in item().items() if k != name}]}, name, "validation_failed")
          for name in ("occurred_at", "method", "route", "status", "outcome", "occurrences")],
    ],
)
def test_invalid_batches_follow_the_single_body_rule_and_never_echo_values(payload, field, kind):
    with pytest.raises(tokens.GatewayInputError) as caught:
        records.validate_report(payload, POLICY)
    assert caught.value.field == field and caught.value.kind == kind
    assert "a2m_gw_" not in str(caught.value) and "pergunta" not in str(caught.value)


def test_missing_or_null_origin_is_accepted_and_an_invalid_ip_is_dropped_by_the_store():
    (no_origin,) = validate({k: v for k, v in item().items() if k != "origin"})
    assert no_origin.origin is None

    async def main():
        store = FakeStore()
        recorder = records.AccessRecorder(store, POLICY)
        (bad,) = validate(item(origin="não é ip; DROP TABLE"))
        await recorder.record_reported([bad])
        project = await store.create_project("p")
        issued = await store.create_gateway_token("t", b"\x01" * 32, "1", datetime.now(timezone.utc) + timedelta(days=1), [project.id])
        await recorder.record_api(token_id=issued.id, method="GET", route=None, status=404, outcome="not_found",
                                  origin="também não é ip")
        return list(store._state.gateway_access.values())

    stored = asyncio.run(main())
    assert [r.origin for r in stored] == [None, None] and [r.route for r in stored] == ["unmatched", "unmatched"]


# --- 3.4.3 coalescência e teto R -------------------------------------------------------------------------------


def test_reported_records_coalesce_by_outcome_and_origin_and_the_cap_drops_the_oldest():
    async def main():
        store = FakeStore()
        recorder = records.AccessRecorder(store, POLICY)
        batch = validate(
            item(occurrences=2), item(occurrences=3),  # mesma origem e outcome: uma linha, 5 ocorrências
            item(origin="198.51.100.1"), item(origin="198.51.100.2", outcome="token_invalid", status=401))
        written = await recorder.record_reported(batch)
        rows_before = sorted(store._state.gateway_access.values(), key=lambda r: r.id)
        await recorder.record_reported(validate(item(origin="198.51.100.3")))  # estoura R = 3: a mais antiga sai
        rows_after = sorted(store._state.gateway_access.values(), key=lambda r: r.id)
        return written, rows_before, rows_after

    written, before, after = asyncio.run(main())
    assert written == 4 and [(r.origin, r.occurrences) for r in before] == [
        ("203.0.113.7", 5), ("198.51.100.1", 1), ("198.51.100.2", 1)]
    assert len(after) == 3 and "203.0.113.7" not in [r.origin for r in after]
    assert all(r.source == "gateway" and r.token_id is None for r in after)


def test_api_records_of_a_recognized_token_are_never_coalesced_nor_dropped_by_the_cap():
    async def main():
        store = FakeStore()
        recorder = records.AccessRecorder(store, POLICY)
        project = await store.create_project("p")
        issued = await store.create_gateway_token("t", b"\x02" * 32, "1", datetime.now(timezone.utc) + timedelta(days=1), [project.id])
        for _ in range(10):
            await recorder.record_api(token_id=issued.id, method="POST",
                                      route="/v1/gateway-engine/conversations/{conversation_id}/messages", status=200,
                                      outcome="accepted", origin="203.0.113.9")
        return await store.list_gateway_access_records(issued.id)

    listed = asyncio.run(main())
    assert len(listed) == 10 and {r.source for r in listed} == {"api"}
    assert {r.route for r in listed} == {"/v1/conversations/{conversation_id}/messages"}


# --- 3.4.4 nenhum conteúdo, token ou cabeçalho (SC-008) ---------------------------------------------------------


def test_nothing_sensitive_reaches_the_records_logs_or_stdout(caplog, capsys):
    secret = tokens.generate_token()
    marker = "MARCADOR-PERGUNTA-UNICO-8841"

    async def main():
        store = FakeStore()
        recorder = records.AccessRecorder(store, POLICY)
        await recorder.record_api(token_id=None, method="POST", route=f"/v1/conversations/{marker}", status=401,
                                  outcome="token_invalid", origin=secret)
        return store

    with caplog.at_level(logging.DEBUG):
        store = asyncio.run(main())
    dump = repr(list(store._state.gateway_access.values()))
    out = capsys.readouterr()
    for text in (dump, caplog.text, out.out, out.err):
        assert secret not in text and marker not in text and secret[:12] not in text
    assert set(records.__dict__.get("ROUTE_MODELS")) == {
        "/v1/conversations", "/v1/conversations/{conversation_id}", "/v1/conversations/{conversation_id}/messages",
        "unmatched"}


def test_policy_validates_its_numbers():
    for bad in ({"unattributed_cap": 0}, {"unattributed_cap": True}, {"max_batch": 0}, {"max_batch": 1.5},
                {"coalesce_window": timedelta(0)}, {"coalesce_window": 60}):
        values = {"unattributed_cap": 1, "coalesce_window": timedelta(seconds=1), "max_batch": 1} | bad
        with pytest.raises(ValueError):
            records.AccessPolicy(**values)
