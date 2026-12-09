"""`POST /v1/gateway-engine/access-records` (chat-gateway, tarefa 4.5; gateway-engine-http.md; FR-020, FR-021, SC-008).

O gateway relata só o que ele encerrou sozinho. Lote válido grava com `source = 'gateway'`, sem token e sem conteúdo;
corpo fora do formato é 400, valor fora das listas e lote acima do máximo é 422 (regra única de corpo), e nada disso
chega a log ou a registro com texto do cliente.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from fake_store import FakeStore

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings

APP_TOKEN = "tok-do-app-ABCDEF0123456789"
ENGINE_KEY = "chave-interna-0123456789-ABCDEF"
URL = "/v1/gateway-engine/access-records"
AUTH = {"Authorization": f"Bearer {ENGINE_KEY}"}
NOW = "2026-12-08T12:00:00Z"
MARKER = "marcador-unico-do-cliente-7f3a"


def item(**overrides):
    values = {"occurred_at": NOW, "method": "GET", "route": "unmatched", "status": 404, "outcome": "route_not_found",
              "origin": "203.0.113.7", "occurrences": 1}
    values.update(overrides)
    return values


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def client(store):
    settings = ApiSettings.from_env(
        {"ARTIGO2MD_API_APP_TOKEN": APP_TOKEN, "ARTIGO2MD_GATEWAY_ENGINE_KEY": ENGINE_KEY,
         "ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE": "3", "ARTIGO2MD_GATEWAY_ACCESS_RECORDS_CAP": "2"},
        Path("/nonexistent-cwd-for-tests"))
    with TestClient(create_app(settings, store=store), base_url="http://127.0.0.1") as test_client:
        yield test_client


def stored(store):
    return sorted(store._state.gateway_access.values(), key=lambda r: r.id)


def code(response) -> str:
    return response.json()["error"]["code"]


def test_a_valid_batch_is_stored_as_gateway_records_without_token_and_without_content(client, store):
    batch = [item(), item(method="POST", route="/v1/conversations", status=413, outcome="payload_too_large", origin=None)]
    response = client.post(URL, json={"records": batch}, headers=AUTH)
    assert response.status_code == 204 and response.content == b""
    first, second = stored(store)
    assert (first.source, first.token_id, first.outcome, first.status, first.origin) == (
        "gateway", None, "route_not_found", 404, "203.0.113.7")
    assert (second.method, second.route, second.outcome, second.origin) == (
        "POST", "/v1/conversations", "payload_too_large", None)
    assert set(vars(first)) == {"id", "occurred_at", "token_id", "method", "route", "status", "outcome", "origin",
                                "occurrences", "source"}  # nenhum campo de conteúdo


def test_the_batch_endpoint_does_not_record_itself_and_ignores_a_token_header(client, store):
    client.post(URL, json={"records": [item()]}, headers={**AUTH, "X-Gateway-Token": "a2m_gw_" + "x" * 43})
    assert [r.source for r in stored(store)] == ["gateway"] and stored(store)[0].token_id is None


def test_unattributed_records_are_coalesced_and_capped(client, store):
    client.post(URL, json={"records": [item(occurrences=4), item(occurrences=2)]}, headers=AUTH)
    [only] = stored(store)
    assert only.occurrences == 6  # mesma (outcome, origin, janela): uma linha agregada
    for number in range(4):
        client.post(URL, json={"records": [item(origin=f"198.51.100.{number}")]}, headers=AUTH)
    assert len(stored(store)) == 2  # teto R (2 neste teste): as mais antigas saem


@pytest.mark.parametrize(
    "body",
    [
        {"records": [item()], "extra": 1},  # campo extra no topo
        {"records": [{**item(), "token": "a2m_gw_x"}]},  # campo extra no registro
        {"records": [{**item(), "headers": {"authorization": "x"}}]},
        {"records": "texto"},
        {"records": [item(status="404")]},
        {"records": [item(occurrences=True)]},
        {"records": [item(origin=5)]},
        {"records": [item(occurred_at=5)]},
        {"records": ["x"]},
        [],
        "texto",
        None,
    ],
)
def test_wrong_shape_or_type_is_400_invalid_request(client, store, body):
    response = client.post(URL, json=body, headers=AUTH)
    assert response.status_code == 400 and code(response) == "invalid_request"
    assert stored(store) == []


@pytest.mark.parametrize("content", [b"", b"{", b"\xff\xfe"])
def test_body_that_is_not_json_is_400(client, content):
    response = client.post(URL, content=content, headers={**AUTH, "Content-Type": "application/json"})
    assert response.status_code == 400 and code(response) == "invalid_request"


@pytest.mark.parametrize(
    "bad",
    [
        item(outcome="accepted"), item(outcome="rate_limited"), item(outcome=MARKER), item(method="TRACE"),
        item(route="/v1/conversations/123/messages"), item(route=MARKER), item(status=200),
        item(status=404, outcome="payload_too_large"), item(occurrences=0), item(occurrences=2**31),
        item(occurred_at="ontem"), item(occurred_at="2026-12-08T12:00:00"),  # sem fuso
    ],
)
def test_values_outside_the_closed_lists_and_ranges_are_422_validation_failed_without_echo(client, store, bad):
    response = client.post(URL, json={"records": [bad]}, headers=AUTH)
    assert response.status_code == 422 and code(response) == "validation_failed"
    assert MARKER not in response.text and stored(store) == []


def test_missing_required_field_empty_batch_and_oversized_batch_are_422(client, store):
    for body in ({"records": []}, {"records": [item()] * 4},  # o máximo configurado é 3
                 {"records": [{k: v for k, v in item().items() if k != "outcome"}]}):
        response = client.post(URL, json=body, headers=AUTH)
        assert response.status_code == 422 and code(response) == "validation_failed"
    assert stored(store) == []
    assert client.post(URL, json={"records": [item()] * 3}, headers=AUTH).status_code == 204


def test_the_batch_route_needs_the_internal_credential_and_refuses_any_origin(client, store):
    assert client.post(URL, json={"records": [item()]}).status_code == 401
    assert client.post(URL, json={"records": [item()]}, headers={"Authorization": f"Bearer {APP_TOKEN}"}).status_code == 401
    refused = client.post(URL, json={"records": [item()]}, headers={**AUTH, "Origin": "https://evil.example"})
    assert refused.status_code == 403 and code(refused) == "origin_not_allowed"
    assert stored(store) == []


def test_no_marker_reaches_the_api_log_even_when_the_batch_is_refused(client, caplog):
    with caplog.at_level(logging.DEBUG, logger="artigo2md.api"):
        client.post(URL, json={"records": [item(outcome=MARKER, route=MARKER)]}, headers=AUTH)
        client.post(URL, json={"records": [item(), {"extra": MARKER}]}, headers=AUTH)
        client.post(URL, json={"records": [item(origin=MARKER)]}, headers=AUTH)
    assert MARKER not in caplog.text
