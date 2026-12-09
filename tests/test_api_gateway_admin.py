"""Gestão local dos tokens do gateway (chat-gateway, tarefas 5.1 a 5.3; gateway-local-http.md; FR-008, FR-009,
FR-012 a FR-014, FR-021, SC-007).

Sem rede nem banco: o acervo é o `World` de `test_chat_read_tools` (projetos A e B ativos, C arquivado) sobre o
`FakeStore`. A revogação durante a geração roda numa única malha de eventos, chamando o miolo da rota direto, porque o
`TestClient` não segura uma resposta aberta (mesma técnica de `test_api_gateway_engine_messages`). Os limites de
política vêm da configuração do app em teste, nunca de números fixados aqui.
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fake_llm import FakeProvider, Pause
from fastapi.testclient import TestClient
from test_api_gateway_engine_messages import Scene, drain
from test_chat_read_tools import World, run

from artigo2md.api.app import create_app
from artigo2md.api.gateway import tokens
from artigo2md.api.gateway.service import GatewayRefusal, RequestInfo
from artigo2md.api.routes.gateway_admin import revoke_all_tokens, revoke_token
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.types import TextDelta

APP_TOKEN = "tok-do-app-ABCDEF0123456789"
APP = {"Authorization": f"Bearer {APP_TOKEN}"}
ENGINE_KEY = "chave-interna-0123456789-ABCDEF"
BASE = "/v1/gateway/tokens"
ENGINE = "/v1/gateway-engine"
MAX_DAYS = 30
MAX_CAP = "5"
TOKEN_KEYS = {
    "id", "label", "project_ids", "expires_at", "cost_cap_usd", "state", "computed_usd", "unpriced_responses",
    "unpriced_limit", "local_zero_responses", "blocked_reason", "created_at", "revoked_at", "last_used_at",
}
RECORD_KEYS = {"id", "occurred_at", "method", "route", "status", "outcome", "origin", "occurrences", "source"}


def settings(*, app_token: str | None = APP_TOKEN, **extra: str) -> ApiSettings:
    env = {
        "ARTIGO2MD_GATEWAY_ENGINE_KEY": ENGINE_KEY, "ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS": str(MAX_DAYS),
        "ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD": MAX_CAP, "ARTIGO2MD_GATEWAY_RATE_LIMIT": "10000", **extra,
    }
    if app_token is not None:
        env["ARTIGO2MD_API_APP_TOKEN"] = app_token
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


@pytest.fixture()
def world():
    return World()


@pytest.fixture()
def client(world):
    with TestClient(
        create_app(settings(), store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1"
    ) as test_client:
        yield test_client


def future(days: float = 1) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).isoformat()


def body(world: World, **override) -> dict:
    payload = {"label": "Parceiro", "project_ids": [world.a.id], "expires_at": future(), "cost_cap_usd": "2.5"}
    payload.update(override)
    return {key: value for key, value in payload.items() if value is not ...}


def emit(client, world: World, **override):
    return client.post(BASE, json=body(world, **override), headers=APP)


def code(response) -> str:
    return response.json()["error"]["code"]


def stored(world: World, *, project=None, millis: int = 86_400_000, cap: str = "1"):
    """Token emitido direto no store (sem passar pela rota), com o valor para chamar a superfície interna."""
    value = tokens.generate_token()
    token = run(world.store.create_gateway_token(
        "Direto", tokens.hash_token(value), cap, datetime.now(timezone.utc) + timedelta(milliseconds=millis),
        [(project or world.a).id]))
    return value, token


def engine(value: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {ENGINE_KEY}", "X-Gateway-Token": value}


# ── 5.1 emissão ─────────────────────────────────────────────────────────────────
def test_emission_returns_the_value_once_and_the_full_token_representation(world, client):
    response = emit(client, world, project_ids=[world.b.id, world.a.id])
    assert response.status_code == 201
    data = response.json()
    value = data.pop("token")
    assert tokens.is_valid_token_format(value)
    assert set(data) == TOKEN_KEYS
    assert (data["label"], data["project_ids"], data["cost_cap_usd"], data["state"]) == (
        "Parceiro", sorted([world.a.id, world.b.id]), "2.5", "active")
    assert (data["computed_usd"], data["unpriced_responses"], data["local_zero_responses"]) == ("0", 0, 0)
    assert (data["blocked_reason"], data["revoked_at"], data["last_used_at"]) == (None, None, None)
    assert data["unpriced_limit"] == client.app.state.settings.gateway.unpriced_limit
    assert datetime.fromisoformat(data["expires_at"]).tzinfo is not None
    # o banco guarda só o hash: o valor emitido autentica na superfície interna e em nenhum outro lugar
    found = run(world.store.find_gateway_token_by_hash(tokens.hash_token(value)))
    assert found is not None and found.id == data["id"]


def test_the_value_is_never_in_the_listing_nor_in_the_log(world, client, caplog):
    caplog.set_level(logging.DEBUG)
    emission = emit(client, world)
    value = emission.json()["token"]
    listing = client.get(BASE, headers=APP)
    assert listing.status_code == 200
    assert value not in listing.text and "token" not in listing.json()["tokens"][0]
    assert value not in caplog.text and tokens.hash_token(value).hex() not in caplog.text
    assert "Parceiro" not in caplog.text  # nem o rótulo


def test_emission_twice_gives_two_distinct_tokens(world, client):
    first, second = emit(client, world).json(), emit(client, world).json()
    assert first["token"] != second["token"] and first["id"] != second["id"]


@pytest.mark.parametrize(
    "field", ["label", "project_ids", "expires_at", "cost_cap_usd"],
)
def test_emission_without_a_required_field_is_a_domain_refusal_naming_only_the_field(world, client, field):
    response = emit(client, world, **{field: ...})
    assert response.status_code == 422 and code(response) == "validation_failed"
    assert field in response.json()["error"]["message"]


def test_emission_refuses_a_scope_validity_cap_or_label_out_of_the_domain(world, client):
    cases = {
        "project_ids": [[], [world.a.id, world.a.id], [0], [-1], [world.c.id], [world.a.id, 999999]],
        "expires_at": [future(-1), future(MAX_DAYS + 1), "2030-01-01T00:00:00"],  # passado, além do máximo, sem fuso
        "cost_cap_usd": ["0", "0.00", "-1", "1e2", ".5", "1,5", " 1", "NaN", "Infinity", "1.1234567", "5.000001", "5.01"],
        "label": ["", "   ", "x" * 201],
    }
    for field, values in cases.items():
        for value in values:
            response = emit(client, world, **{field: value})
            assert response.status_code == 422, (field, value)
            assert code(response) == "validation_failed", (field, value)
            assert str(value) not in response.json()["error"]["message"] or value in ("", "NaN")
    assert run(world.store.list_gateway_tokens(100, 0)) == []  # nada recusado emite token


def test_emission_accepts_the_limits_themselves_and_the_documented_decimal_formats(world, client):
    for cap in ("5", "5.00", "0.000001", "2.25"):
        assert emit(client, world, cost_cap_usd=cap, expires_at=future(MAX_DAYS - 0.01)).status_code == 201, cap
    assert emit(client, world, expires_at=future(1).replace("+00:00", "Z")).status_code == 201


@pytest.mark.parametrize(
    "payload",
    [
        {"cost_cap_usd": 2.5},  # número JSON no lugar do texto: tipo errado
        {"cost_cap_usd": None},
        {"label": 5},
        {"project_ids": "1"},
        {"project_ids": [True]},
        {"project_ids": ["1"]},
        {"expires_at": 1893456000},
        {"expires_at": "amanhã"},
        {"extra": 1},
    ],
)
def test_emission_with_a_wrong_format_is_a_400_invalid_request(world, client, payload):
    response = emit(client, world, **payload)
    assert response.status_code == 400 and code(response) == "invalid_request"


@pytest.mark.parametrize("raw", [b"", b"nao e json", b"[]", b"null", b'"texto"'])
def test_emission_with_a_body_that_is_not_an_object_is_a_400(client, raw):
    response = client.post(BASE, content=raw, headers={**APP, "Content-Type": "application/json"})
    assert response.status_code == 400 and code(response) == "invalid_request"


def test_the_gateway_token_and_a_missing_or_wrong_app_token_are_refused_on_every_route(world, client):
    value, token = stored(world)
    routes = [
        ("GET", BASE), ("POST", BASE), ("POST", f"{BASE}/{token.id}/revoke"), ("POST", f"{BASE}/revoke-all"),
        ("GET", f"{BASE}/{token.id}/access-records"), ("DELETE", f"{BASE}/{token.id}/access-records"),
    ]
    for method, path in routes:
        for auth in ({}, {"Authorization": f"Bearer {value}"}, {"Authorization": f"Bearer {ENGINE_KEY}"},
                     {"Authorization": "Bearer errado"}):
            response = client.request(method, path, headers=auth, json={} if method == "POST" else None)
            assert (response.status_code, code(response)) == (401, "app_token_invalid"), (method, path, auth)
    assert run(world.store.get_gateway_token(token.id)).revoked_at is None  # nenhuma recusa teve efeito


def test_writes_refuse_any_origin_and_reads_follow_the_general_origin_rule(world, client):
    _, token = stored(world)
    foreign = {**APP, "Origin": "https://exemplo.test"}
    for method, path in (("POST", BASE), ("POST", f"{BASE}/{token.id}/revoke"), ("POST", f"{BASE}/revoke-all"),
                         ("DELETE", f"{BASE}/{token.id}/access-records")):
        response = client.request(method, path, headers=foreign, json=body(world) if path == BASE else None)
        assert (response.status_code, code(response)) == (403, "origin_not_allowed"), (method, path)
    assert client.get(BASE, headers=foreign).status_code == 403  # `Origin` não permitido também na leitura
    assert run(world.store.get_gateway_token(token.id)).revoked_at is None


def test_without_the_app_token_configured_the_routes_answer_503_and_the_rest_of_the_api_keeps_working(world):
    with TestClient(
        create_app(settings(app_token=None), store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1"
    ) as bare:
        response = bare.get(BASE, headers=APP)
        assert (response.status_code, code(response)) == (503, "assistant_not_configured")
        assert bare.get("/v1/projects").status_code == 200


# ── 5.1 listagem e estado derivado ──────────────────────────────────────────────
def test_listing_is_paginated_newest_first_and_validates_its_parameters(world, client):
    ids = [emit(client, world).json()["id"] for _ in range(5)]
    everything = client.get(BASE, headers=APP).json()["tokens"]
    assert [item["id"] for item in everything] == sorted(ids, reverse=True)
    assert all(set(item) == TOKEN_KEYS for item in everything)
    page = client.get(BASE, params={"limit": 2, "offset": 1}, headers=APP).json()["tokens"]
    assert [item["id"] for item in page] == sorted(ids, reverse=True)[1:3]
    assert client.get(BASE, params={"offset": 99}, headers=APP).json() == {"tokens": []}
    for params in ({"limit": 0}, {"limit": 501}, {"offset": -1}):
        response = client.get(BASE, params=params, headers=APP)
        assert (response.status_code, code(response)) == (422, "validation_failed"), params
    assert code(client.get(BASE, params={"limit": "x"}, headers=APP)) == "invalid_request"  # não é inteiro: formato


def test_state_follows_revoked_over_expired_over_active_and_an_empty_listing_is_valid(world, client):
    assert client.get(BASE, headers=APP).json() == {"tokens": []}
    _, active = stored(world)
    _, expiring = stored(world, millis=30)
    _, revoked_and_expired = stored(world, millis=30)
    run(world.store.revoke_gateway_token(revoked_and_expired.id))
    import time

    time.sleep(0.1)
    states = {item["id"]: item for item in client.get(BASE, headers=APP).json()["tokens"]}
    assert states[active.id]["state"] == "active"
    assert states[expiring.id]["state"] == "expired" and states[expiring.id]["revoked_at"] is None
    assert states[revoked_and_expired.id]["state"] == "revoked"  # revogado vence expirado
    assert states[revoked_and_expired.id]["revoked_at"] is not None


def test_listing_shows_accumulated_cost_unpriced_responses_block_reason_and_last_use(world, client):
    value, token = stored(world, cap="1")
    over = run(world.store.create_gateway_conversation(token.id, world.a.id, "Externa"))

    async def answer(status: str, amount: str | None = None) -> None:
        await world.store.add_user_message(over.id, "p")
        message = await world.store.start_assistant_message(over.id)
        await world.store.finish_assistant_message(
            message.id, status="completed", content="r", cost_status=status, cost_amount_usd=amount)

    run(answer("computed", "0.4"))
    run(answer("computed", "0.35"))
    run(answer("unknown"))
    run(answer("unavailable"))
    run(answer("local_zero"))
    [item] = client.get(BASE, headers=APP).json()["tokens"]
    assert item["computed_usd"] == "0.75"  # só `computed` soma
    assert (item["unpriced_responses"], item["local_zero_responses"]) == (2, 1)
    assert item["blocked_reason"] is None and item["last_used_at"] is None
    run(answer("computed", "0.3"))
    [item] = client.get(BASE, headers=APP).json()["tokens"]
    assert item["computed_usd"] == "1.05" and item["blocked_reason"] == "cost_cap_reached"
    assert item["state"] == "active"  # o bloqueio não muda o estado
    # só pedido aceito na superfície interna marca o último uso
    assert client.get(f"{ENGINE}/conversations/{over.id}", headers=engine(value)).status_code == 200
    [item] = client.get(BASE, headers=APP).json()["tokens"]
    assert item["last_used_at"] is not None


def test_unpriced_limit_blocks_when_the_cap_is_not_reached(world):
    with TestClient(
        create_app(settings(ARTIGO2MD_GATEWAY_UNPRICED_LIMIT="1"), store=world.store, rpc_client=world.rpc),
        base_url="http://127.0.0.1",
    ) as limited:
        _, token = stored(world, cap="9")
        conversation = run(world.store.create_gateway_conversation(token.id, world.a.id, "E"))

        async def one() -> None:
            await world.store.add_user_message(conversation.id, "p")
            message = await world.store.start_assistant_message(conversation.id)
            await world.store.finish_assistant_message(
                message.id, status="completed", content="r", cost_status="unknown")

        run(one())
        [item] = limited.get(BASE, headers=APP).json()["tokens"]
        assert (item["unpriced_limit"], item["blocked_reason"]) == (1, "unpriced_limit_reached")


# ── 5.2 revogação ───────────────────────────────────────────────────────────────
def test_revoking_has_immediate_effect_on_the_next_request_and_is_idempotent(world, client):
    value, token = stored(world)
    conversation = run(world.store.create_gateway_conversation(token.id, world.a.id, "Externa"))
    url = f"{ENGINE}/conversations/{conversation.id}"
    assert client.get(url, headers=engine(value)).status_code == 200
    first = client.post(f"{BASE}/{token.id}/revoke", headers=APP)
    assert first.status_code == 200
    assert set(first.json()) == {"token", "cancelled_generations"} and first.json()["cancelled_generations"] == 0
    assert set(first.json()["token"]) == TOKEN_KEYS and first.json()["token"]["state"] == "revoked"
    stamp = first.json()["token"]["revoked_at"]
    response = client.get(url, headers=engine(value))  # o pedido seguinte: o 401 único
    assert (response.status_code, code(response)) == (401, "gateway_token_invalid")
    again = client.post(f"{BASE}/{token.id}/revoke", headers=APP)
    assert again.status_code == 200 and again.json()["token"]["revoked_at"] == stamp  # sem efeito novo


def test_an_expired_token_can_be_revoked_and_an_unknown_one_is_404(world, client):
    import time

    _, token = stored(world, millis=20)
    time.sleep(0.08)
    assert client.get(BASE, headers=APP).json()["tokens"][0]["state"] == "expired"
    response = client.post(f"{BASE}/{token.id}/revoke", headers=APP)
    assert response.status_code == 200 and response.json()["token"]["state"] == "revoked"
    missing = client.post(f"{BASE}/999999/revoke", headers=APP)
    assert (missing.status_code, code(missing)) == (404, "not_found")
    for bad in ("0", "-1", "abc"):
        assert code(client.post(f"{BASE}/{bad}/revoke", headers=APP)) == "invalid_request"  # id fora do formato


def test_revoke_all_counts_only_active_tokens_and_is_idempotent(world, client):
    assert client.post(f"{BASE}/revoke-all", headers=APP).json() == {"revoked_tokens": 0, "cancelled_generations": 0}
    values = [stored(world) for _ in range(3)]
    already = stored(world)[1]
    run(world.store.revoke_gateway_token(already.id))
    import time

    _, expiring = stored(world, millis=20)
    time.sleep(0.08)
    response = client.post(f"{BASE}/revoke-all", headers=APP)
    assert response.json() == {"revoked_tokens": 3, "cancelled_generations": 0}  # nem o revogado nem o expirado
    for value, token in values:
        conversation = run(world.store.create_gateway_conversation(token.id, world.a.id, "E"))
        refused = client.get(f"{ENGINE}/conversations/{conversation.id}", headers=engine(value))
        assert (refused.status_code, code(refused)) == (401, "gateway_token_invalid")
    assert client.post(f"{BASE}/revoke-all", headers=APP).json() == {"revoked_tokens": 0, "cancelled_generations": 0}
    assert run(world.store.get_gateway_token(expiring.id)).revoked_at is None


def test_revoking_and_revoking_all_end_the_generations_in_progress_sc007():
    slow = [TextDelta("parte "), Pause(0.5), TextDelta("nunca chega")]
    slower = [TextDelta("parte "), Pause(1.5), TextDelta("nunca chega")]  # ainda em curso quando o `revoke-all` roda
    scene = Scene(FakeProvider([slow, slow, slower]), ARTIGO2MD_GATEWAY_MAX_CONCURRENT_GENERATIONS="2")
    try:
        world = scene.world
        one_value, one = stored(world)
        _, two = stored(world)
        mine = [run(world.store.create_gateway_conversation(one.id, world.a.id, "E")) for _ in range(2)]
        theirs = run(world.store.create_gateway_conversation(two.id, world.a.id, "E"))

        async def main():
            gateway = await scene.services.get_gateway()
            streams = [asyncio.ensure_future(drain(await scene.ask(one, c))) for c in mine]
            other = asyncio.ensure_future(drain(await scene.ask(two, theirs)))
            await asyncio.sleep(0.2)
            revoked = await revoke_token(one.id, scene.services)  # a rota, chamada direto na mesma malha
            assert revoked["cancelled_generations"] == 2 and revoked["token"]["state"] == "revoked"
            for frames in await asyncio.wait_for(asyncio.gather(*streams), 10):
                final = frames[-1][1]["message"]
                assert frames[-1][0] == "message_final" and final["status"] == "interrupted"
                assert final["content"] == "parte "
            assert gateway.generation_running(one.id, mine[0].id) is False
            with pytest.raises(GatewayRefusal) as refusal:
                await gateway.authenticate(one_value, RequestInfo(method="GET", route=None))
            assert (refusal.value.status, refusal.value.outcome) == (401, "token_revoked")
            # `revoke-all` encerra a geração do outro token e ignora o já revogado
            overall = await revoke_all_tokens(scene.services)
            assert overall == {"revoked_tokens": 1, "cancelled_generations": 1}
            final = (await asyncio.wait_for(other, 10))[-1][1]["message"]
            assert final["status"] == "interrupted"
            assert await revoke_all_tokens(scene.services) == {"revoked_tokens": 0, "cancelled_generations": 0}

        asyncio.run(main())
        for token in (one, two):
            assert run(world.store.get_gateway_usage(token.id)).active_generations == 0
    finally:
        scene.close()


def test_revoking_clears_the_token_memory_state(world, client):
    value, token = stored(world)
    conversation = run(world.store.create_gateway_conversation(token.id, world.a.id, "E"))
    assert client.get(f"{ENGINE}/conversations/{conversation.id}", headers=engine(value)).status_code == 200
    gateway = client.app.state.services._gateway
    client.post(f"{BASE}/{token.id}/revoke", headers=APP)
    assert gateway.generation_running(token.id, conversation.id) is False
    assert not gateway._generations.conversations(token.id)


# ── 5.3 registros de acesso ─────────────────────────────────────────────────────
def seed_records(world: World, token_id: int, count: int, *, origin: str | None = "203.0.113.7") -> None:
    async def go() -> None:
        for index in range(count):
            await world.store.record_gateway_access(
                method="POST", route="/v1/conversations/{conversation_id}/messages", status=200 + index,
                outcome="accepted", source="api", token_id=token_id, origin=origin)

    run(go())


def test_access_records_are_listed_newest_first_paginated_and_carry_no_content(world, client):
    value, token = stored(world)
    seed_records(world, token.id, 5)
    response = client.get(f"{BASE}/{token.id}/access-records", headers=APP)
    assert response.status_code == 200
    data = response.json()
    assert set(data) == {"token", "access_records"} and set(data["token"]) == TOKEN_KEYS and data["token"]["id"] == token.id
    records = data["access_records"]
    assert [item["status"] for item in records] == [204, 203, 202, 201, 200]  # mais recente primeiro
    assert all(set(item) == RECORD_KEYS for item in records)
    assert records[0]["origin"] == "203.0.113.7" and records[0]["source"] == "api"
    assert value not in response.text and "Direto" not in json.dumps(records)
    page = client.get(f"{BASE}/{token.id}/access-records", params={"limit": 2, "offset": 2}, headers=APP).json()
    assert [item["status"] for item in page["access_records"]] == [202, 201]
    for params in ({"limit": 0}, {"limit": 501}, {"offset": -1}):
        refused = client.get(f"{BASE}/{token.id}/access-records", params=params, headers=APP)
        assert (refused.status_code, code(refused)) == (422, "validation_failed"), params
    empty = client.get(f"{BASE}/{stored(world)[1].id}/access-records", headers=APP).json()
    assert empty["access_records"] == []


def test_origin_is_only_a_valid_ip_or_null_in_the_records(world, client):
    _, token = stored(world)
    seed_records(world, token.id, 1, origin=None)
    seed_records(world, token.id, 1, origin="2001:db8::1")
    items = client.get(f"{BASE}/{token.id}/access-records", headers=APP).json()["access_records"]
    assert [item["origin"] for item in items] == ["2001:db8::1", None]
    seed_records(world, token.id, 1, origin="https://exemplo.test")  # texto que não é IP nunca chega à lista
    items = client.get(f"{BASE}/{token.id}/access-records", headers=APP).json()["access_records"]
    assert items[0]["origin"] is None and "exemplo" not in json.dumps(items)


def test_records_of_the_requests_made_through_the_engine_appear_for_that_token_only(world, client):
    value, token = stored(world)
    _, other = stored(world)
    conversation = run(world.store.create_gateway_conversation(token.id, world.a.id, "E"))
    client.get(f"{ENGINE}/conversations/{conversation.id}", headers=engine(value))
    client.get(f"{ENGINE}/conversations/{conversation.id}", headers=engine("a2m_gw_invalido"))  # sem token reconhecido
    mine = client.get(f"{BASE}/{token.id}/access-records", headers=APP).json()["access_records"]
    assert [(item["outcome"], item["status"], item["source"]) for item in mine] == [("accepted", 200, "api")]
    assert client.get(f"{BASE}/{other.id}/access-records", headers=APP).json()["access_records"] == []


def test_deleting_the_records_keeps_the_token_other_tokens_and_the_unattributed_rows_and_is_idempotent(world, client):
    _, token = stored(world)
    _, other = stored(world)
    seed_records(world, token.id, 3)
    seed_records(world, other.id, 2)
    run(world.store.record_gateway_access(
        method="GET", route="/v1/conversations/{conversation_id}", status=401, outcome="token_invalid", source="api",
        token_id=None, origin="203.0.113.9", unattributed_cap=100))
    url = f"{BASE}/{token.id}/access-records"
    first = client.delete(url, headers=APP)
    assert first.status_code == 204 and first.content == b""
    again = client.delete(url, headers=APP)
    assert again.status_code == 204
    assert client.get(url, headers=APP).json()["access_records"] == []
    assert client.get(url, headers=APP).json()["token"]["state"] == "active"  # o token permanece
    assert run(world.store.get_gateway_token(token.id)).revoked_at is None
    assert len(client.get(f"{BASE}/{other.id}/access-records", headers=APP).json()["access_records"]) == 2
    assert len(run(world.store.list_gateway_access_records(other.id, 100, 0))) == 2
    # a linha sem token não é alcançada por esta rota
    unattributed = [r for r in world.store._state.gateway_access.values() if r.token_id is None]
    assert len(unattributed) == 1


def test_records_of_an_unknown_token_are_404_on_both_verbs(world, client):
    for verb in ("GET", "DELETE"):
        response = client.request(verb, f"{BASE}/999999/access-records", headers=APP)
        assert (response.status_code, code(response)) == (404, "not_found"), verb
