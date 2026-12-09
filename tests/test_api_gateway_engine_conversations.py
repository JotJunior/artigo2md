"""Rotas internas de conversa do gateway (chat-gateway, tarefa 4.3; gateway-engine-http.md; FR-006, FR-010, FR-011,
FR-016; SC-002): criar, ler e listar mensagens.

Provedor e rede não existem aqui: só as rotas de leitura e criação. O acervo é o `World` de `test_chat_read_tools`
(projetos A e B ativos, C arquivado). Nada recusado cria conversa nem revela se o projeto ou a conversa existe.
"""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_chat_read_tools import World, run

from artigo2md.api.app import create_app
from artigo2md.api.gateway import tokens
from artigo2md.api.settings import ApiSettings

APP_TOKEN = "tok-do-app-ABCDEF0123456789"
ENGINE_KEY = "chave-interna-0123456789-ABCDEF"
BASE = "/v1/gateway-engine"


def settings(**extra: str) -> ApiSettings:
    env = {"ARTIGO2MD_API_APP_TOKEN": APP_TOKEN, "ARTIGO2MD_GATEWAY_ENGINE_KEY": ENGINE_KEY, **extra}
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


def make_client(world: World, **extra: str) -> TestClient:
    extra = {"ARTIGO2MD_GATEWAY_RATE_LIMIT": "10000", **extra}  # o padrão (30/60 s) só vale nos testes de limite
    return TestClient(
        create_app(settings(**extra), store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1")


@pytest.fixture()
def world():
    return World()


@pytest.fixture()
def client(world):
    with make_client(world) as test_client:
        yield test_client


def issue(world: World, projects, *, millis: int = 86_400_000):
    value = tokens.generate_token()
    token = run(world.store.create_gateway_token(
        "Cliente", tokens.hash_token(value), "1", datetime.now(timezone.utc) + timedelta(milliseconds=millis),
        [p.id for p in projects]))
    return value, token


def headers(value: str | None, **extra: str) -> dict[str, str]:
    result = {"Authorization": f"Bearer {ENGINE_KEY}", **extra}
    if value is not None:
        result["X-Gateway-Token"] = value
    return result


def code(response) -> str:
    return response.json()["error"]["code"]


def records(world: World, token_id: int):
    return run(world.store.list_gateway_access_records(token_id, 100, 0))


# ── POST /conversations ─────────────────────────────────────────────────────────
def test_create_returns_a_read_only_external_conversation_the_app_can_identify(world, client):
    value, token = issue(world, [world.a])
    response = client.post(f"{BASE}/conversations", json={"project_id": world.a.id, "title": "Dúvida"}, headers=headers(value))
    assert response.status_code == 201
    body = response.json()
    assert (body["mode"], body["project_id"], body["project_name"], body["title"]) == ("read_only", world.a.id, "Acervo A", "Dúvida")
    assert body["gateway_token_id"] == token.id and body["generating"] is False
    # a conversa existe só para o token que a criou e o app a vê identificada como externa
    seen = client.get(f"/v1/conversations/{body['id']}", headers={"Authorization": f"Bearer {APP_TOKEN}"}).json()
    assert seen["gateway_token_id"] == token.id
    [record] = records(world, token.id)
    assert (record.outcome, record.status, record.source, record.route) == (
        "accepted", 201, "api", "/v1/conversations")


def test_the_token_is_touched_only_by_accepted_requests(world, client):
    value, token = issue(world, [world.a])
    assert run(world.store.get_gateway_token(token.id)).last_used_at is None
    client.post(f"{BASE}/conversations", json={"project_id": world.b.id}, headers=headers(value))  # recusado
    assert run(world.store.get_gateway_token(token.id)).last_used_at is None
    client.post(f"{BASE}/conversations", json={"project_id": world.a.id}, headers=headers(value))
    assert run(world.store.get_gateway_token(token.id)).last_used_at is not None


@pytest.mark.parametrize(
    "body",
    [
        {"project_id": 1, "mode": "full"},  # `mode` nunca é aceito, nem o valor permitido
        {"project_id": 1, "mode": "read_only"},
        {"project_id": 1, "extra": 1},
        {"project_id": "1"},
        {"project_id": True},
        {"project_id": 1, "title": 5},
        [],
        "texto",
    ],
)
def test_malformed_bodies_are_400_invalid_request_naming_only_the_field(world, client, body):
    value, token = issue(world, [world.a])
    response = client.post(f"{BASE}/conversations", json=body, headers=headers(value))
    assert response.status_code == 400 and code(response) == "invalid_request"
    assert "full" not in response.text.replace("O campo", "")  # o valor enviado nunca é refletido
    assert run(world.store.list_conversations(None, False, 100, 0)) == []
    [record] = records(world, token.id)
    assert (record.outcome, record.status) == ("invalid_request", 400)


@pytest.mark.parametrize(
    "body",
    [{}, {"title": "sem projeto"}, {"project_id": 0}, {"project_id": -3}, {"project_id": 2**63}, {"project_id": None}],
)
def test_missing_or_out_of_range_known_fields_are_422_validation_failed_and_recorded(world, client, body):
    """Regra única de corpo (11.3): campo obrigatório ausente/nulo ou fora de `1..2^63-1` é 422; o registro grava `validation_failed`."""
    value, token = issue(world, [world.a])
    response = client.post(f"{BASE}/conversations", json=body, headers=headers(value))
    assert response.status_code == 422 and code(response) == "validation_failed"
    assert "project_id" in response.json()["error"]["message"]
    assert run(world.store.list_conversations(None, False, 100, 0)) == []
    [record] = records(world, token.id)
    assert (record.outcome, record.status) == ("validation_failed", 422)


def test_a_missing_or_null_question_is_422_and_a_wrong_type_is_400_on_the_internal_surface(world, client):
    value, token = issue(world, [world.a])
    conversation = external_conversation(world, token)
    url = f"{BASE}/conversations/{conversation.id}/messages"
    for body, status, outcome in [({}, 422, "validation_failed"), ({"content": None}, 422, "validation_failed"),
                                  ({"content": 5}, 400, "invalid_request"), ({"content": "x", "mode": "full"}, 400, "invalid_request")]:
        response = client.post(url, json=body, headers=headers(value))
        assert (response.status_code, code(response)) == (status, outcome), body
    assert [(r.outcome, r.status) for r in records(world, token.id)][:4].count(("validation_failed", 422)) == 2
    assert run(world.store.list_messages(conversation.id, 100, 0))[-1].role == "user"  # nada foi gerado


def test_invalid_json_and_empty_body_are_400(world, client):
    value, _ = issue(world, [world.a])
    for content in (b"{", b"", b"null"):
        response = client.post(
            f"{BASE}/conversations", content=content, headers={**headers(value), "Content-Type": "application/json"})
        assert response.status_code == 400 and code(response) == "invalid_request"


def test_body_is_never_evaluated_before_the_token(world, client):
    """Ordem de decisão (1.1): token -> corpo. Corpo inválido com token inválido responde 401, não 400."""
    response = client.post(f"{BASE}/conversations", json={"mode": "full"}, headers=headers("a2m_gw_" + "x" * 43))
    assert response.status_code == 401 and code(response) == "gateway_token_invalid"


def test_title_rules_are_domain_422_decided_by_the_store(world, client):
    value, _ = issue(world, [world.a])
    response = client.post(f"{BASE}/conversations", json={"project_id": world.a.id, "title": "x" * 500}, headers=headers(value))
    assert response.status_code == 422 and code(response) == "validation_failed"


def test_fifty_out_of_scope_or_unknown_projects_get_the_same_403_without_creating_anything(world, client):
    value, token = issue(world, [world.a])
    other_value, other_token = issue(world, [world.b])
    attempts = [world.b.id, world.c.id, 999_999, 2**62] * 12 + [world.b.id, world.c.id]
    bodies = set()
    for project_id in attempts:
        response = client.post(f"{BASE}/conversations", json={"project_id": project_id}, headers=headers(value))
        assert response.status_code == 403 and code(response) == "gateway_project_not_allowed"
        bodies.add(response.text)
    assert len(attempts) == 50 and len(bodies) == 1  # existir ou não, estar arquivado ou não: indistinguível
    assert run(world.store.list_conversations(None, False, 100, 0)) == []
    assert {r.outcome for r in records(world, token.id)} == {"project_not_allowed"}
    assert records(world, other_token.id) == []


def test_archived_project_inside_the_scope_is_409_project_archived(world, client):
    value, token = issue(world, [world.a, world.b])
    run(world.store.archive_project(world.a.id))
    response = client.post(f"{BASE}/conversations", json={"project_id": world.a.id}, headers=headers(value))
    assert response.status_code == 409 and code(response) == "project_archived"
    assert records(world, token.id)[0].outcome == "project_archived"


def test_deleted_project_is_403_like_any_project_outside_the_scope(world, client):
    value, token = issue(world, [world.b])
    run(world.store.delete_project(world.b.id))
    response = client.post(f"{BASE}/conversations", json={"project_id": world.b.id}, headers=headers(value))
    assert response.status_code == 403 and code(response) == "gateway_project_not_allowed"


@pytest.mark.parametrize("origin", ["https://evil.example", "null"])
def test_post_refuses_any_origin_and_creates_nothing(world, client, origin):
    value, _ = issue(world, [world.a])
    response = client.post(
        f"{BASE}/conversations", json={"project_id": world.a.id}, headers={**headers(value), "Origin": origin})
    assert response.status_code == 403 and code(response) == "origin_not_allowed"
    assert run(world.store.list_conversations(None, False, 100, 0)) == []


# ── token: um 401 só ────────────────────────────────────────────────────────────
def test_every_token_failure_is_the_same_401_and_only_the_record_tells_them_apart(world, client):
    good, good_token = issue(world, [world.a])
    expired, expired_token = issue(world, [world.a], millis=150)
    revoked, revoked_token = issue(world, [world.a])
    run(world.store.revoke_gateway_token(revoked_token.id))
    time.sleep(0.3)
    cases = {
        "token_invalid": [None, "", "a2m_gw_curto", tokens.generate_token()],  # ausente, vazio, formato, desconhecido
        "token_expired": [expired],
        "token_revoked": [revoked],
    }
    bodies = set()
    for outcome, values in cases.items():
        for value in values:
            hdrs = headers(value) if value else headers(None)
            response = client.post(f"{BASE}/conversations", json={"project_id": world.a.id}, headers=hdrs)
            assert response.status_code == 401 and code(response) == "gateway_token_invalid", (outcome, value)
            bodies.add(response.text)
    assert len(bodies) == 1
    assert [r.outcome for r in records(world, expired_token.id)] == ["token_expired"]
    assert [r.outcome for r in records(world, revoked_token.id)] == ["token_revoked"]
    assert records(world, good_token.id) == []
    assert run(world.store.list_conversations(None, False, 100, 0)) == []


def test_a_repeated_token_header_is_refused_as_an_invalid_token(world, client):
    value, _ = issue(world, [world.a])
    response = client.post(
        f"{BASE}/conversations", json={"project_id": world.a.id},
        headers=[("Authorization", f"Bearer {ENGINE_KEY}"), ("X-Gateway-Token", value), ("X-Gateway-Token", value)])
    assert response.status_code == 401 and code(response) == "gateway_token_invalid"


def test_rate_limit_is_per_token_with_an_integer_retry_after(world):
    with make_client(world, ARTIGO2MD_GATEWAY_RATE_LIMIT="3", ARTIGO2MD_GATEWAY_RATE_WINDOW_SECONDS="60") as client:
        value, token = issue(world, [world.a])
        other, _ = issue(world, [world.a])
        statuses = [client.get(f"{BASE}/conversations/1", headers=headers(value)).status_code for _ in range(5)]
        assert statuses == [404, 404, 404, 429, 429]
        limited = client.get(f"{BASE}/conversations/1", headers=headers(value))
        assert code(limited) == "gateway_rate_limited" and int(limited.headers["Retry-After"]) >= 1
        assert client.get(f"{BASE}/conversations/1", headers=headers(other)).status_code == 404  # outro token, outra janela
        assert "rate_limited" in {r.outcome for r in records(world, token.id)}


# ── GET /conversations/{id} e /messages ─────────────────────────────────────────
def external_conversation(world: World, token, project=None):
    conversation = run(world.store.create_gateway_conversation(token.id, (project or world.a).id, "Externa"))
    run(world.store.add_user_message(conversation.id, "pergunta"))
    return conversation


def test_read_returns_only_the_conversation_of_the_calling_token(world, client):
    value, token = issue(world, [world.a])
    conversation = external_conversation(world, token)
    response = client.get(f"{BASE}/conversations/{conversation.id}", headers=headers(value))
    assert response.status_code == 200 and response.json()["id"] == conversation.id
    assert response.json()["mode"] == "read_only" and response.json()["gateway_token_id"] == token.id


def test_fifty_foreign_or_unknown_conversations_get_the_same_404(world, client):
    value, token = issue(world, [world.a])
    other_value, other_token = issue(world, [world.a])
    foreign = [external_conversation(world, other_token).id for _ in range(20)]
    app_owned = [run(world.store.create_conversation(world.a.id, "do app", "full")).id for _ in range(10)]
    unknown = [900_000 + n for n in range(20)]
    bodies = set()
    for conversation_id in foreign + app_owned + unknown:
        for suffix in ("", "/messages"):
            response = client.get(f"{BASE}/conversations/{conversation_id}{suffix}", headers=headers(value))
            assert response.status_code == 404 and code(response) == "not_found"
            bodies.add(response.text)
    assert len(foreign + app_owned + unknown) == 50 and len(bodies) == 1
    assert {r.outcome for r in records(world, token.id)} == {"not_found"}
    # e o dono continua lendo as suas
    assert client.get(f"{BASE}/conversations/{foreign[0]}", headers=headers(other_value)).status_code == 200


def test_messages_are_paginated_and_never_carry_proposals(world, client):
    value, token = issue(world, [world.a])
    conversation = external_conversation(world, token)
    run(world.store.start_assistant_message(conversation.id))
    page = client.get(f"{BASE}/conversations/{conversation.id}/messages", headers=headers(value))
    assert page.status_code == 200
    messages = page.json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant"] and all(m["proposals"] == [] for m in messages)
    second = client.get(f"{BASE}/conversations/{conversation.id}/messages?limit=1&offset=1", headers=headers(value))
    assert [m["id"] for m in second.json()["messages"]] == [messages[1]["id"]]
    empty = client.get(f"{BASE}/conversations/{conversation.id}/messages?offset=10", headers=headers(value))
    assert empty.status_code == 200 and empty.json() == {"messages": []}


@pytest.mark.parametrize("query", ["limit=0", "limit=501", "offset=-1", "limit=abc"])
def test_pagination_limits_are_400_and_the_refusal_is_recorded(world, client, query):
    value, token = issue(world, [world.a])
    conversation = external_conversation(world, token)
    response = client.get(f"{BASE}/conversations/{conversation.id}/messages?{query}", headers=headers(value))
    assert response.status_code == 400 and code(response) == "invalid_request"
    [record] = records(world, token.id)  # 11.4: recusa reconhecida gera registro de acesso (`source = 'api'`)
    assert (record.outcome, record.status, record.source) == ("invalid_request", 400, "api")


def test_conversation_id_must_be_positive_int_and_the_refusal_is_recorded_after_the_token(world, client):
    value, token = issue(world, [world.a])
    for bad in ("0", "-1", "abc", str(2**63)):
        assert client.get(f"{BASE}/conversations/{bad}", headers=headers(value)).status_code == 400
        assert client.get(f"{BASE}/conversations/{bad}/messages", headers=headers(value)).status_code == 400
        assert client.post(f"{BASE}/conversations/{bad}/messages", json={"content": "x"}, headers=headers(value)).status_code == 400
    stored = records(world, token.id)
    assert len(stored) == 12 and {(r.outcome, r.status) for r in stored} == {("invalid_request", 400)}


def test_a_bad_path_or_pagination_value_never_precedes_the_token(world, client):
    """O token é avaliado primeiro: id/paginação inválidos com token inválido respondem 401 (e nada vai ao registro do token)."""
    bad = headers("a2m_gw_" + "x" * 43)
    assert client.get(f"{BASE}/conversations/abc", headers=bad).status_code == 401
    assert client.get(f"{BASE}/conversations/1/messages?limit=0", headers=bad).status_code == 401


def test_get_routes_accept_no_origin_outside_the_general_rule(world, client):
    """`GET` segue o `OriginGuard` geral: `Origin` fora da lista (aqui, vazia) é recusado antes de qualquer efeito."""
    value, token = issue(world, [world.a])
    response = client.get(f"{BASE}/conversations/1", headers={**headers(value), "Origin": "https://evil.example"})
    assert response.status_code == 403 and code(response) == "origin_not_allowed"
    assert records(world, token.id) == []


# ── ferramentas de leitura confinadas ao escopo do token (1.5, SC-002) ───────────────────────────────────────────
def gateway_conversation(world: World, project):
    _, token = issue(world, [project])
    conversation = run(world.store.create_gateway_conversation(token.id, project.id, "Externa"))
    run(world.store.add_user_message(conversation.id, "pergunta"))
    answer = run(world.store.start_assistant_message(conversation.id))
    return conversation, answer.id


def test_search_stats_and_neighbor_of_a_gateway_conversation_never_reach_another_project(world):
    conversation, message_id = gateway_conversation(world, world.a)
    assert conversation.mode == "read_only"
    # `ref` de trecho visto por OUTRA conversa (inclusive de outro projeto) é desconhecido nesta
    other, other_message = gateway_conversation(world, world.b)
    foreign_ref = world.search(other, other_message, query="CPF-2024", limit=1).result["passages"][0]["ref"]
    outcome = world.neighbor(conversation, message_id, ref=foreign_ref, direction="next")
    assert outcome.is_error and outcome.result["error"]["code"] == "invalid_arguments"
    embedded_before = list(world.rpc.embedded)
    for foreign in (world.b.id, world.c.id, 999_999):
        found = world.search(conversation, message_id, query="CPF-2024", project_id=foreign)
        assert found.is_error and found.result["error"]["code"] == "out_of_scope"
        stats = world.stats(conversation, project_id=foreign)
        assert stats.is_error and stats.result["error"]["code"] == "out_of_scope"
    assert world.rpc.embedded == embedded_before  # recusado antes de qualquer busca
    # sem project_id a busca fica no projeto da conversa: nenhum trecho do projeto B ("alheio.pdf") aparece
    result = world.search(conversation, message_id, query="CPF-2024")
    assert {p["project_id"] for p in result.result["passages"]} == {world.a.id}
    assert [p["project_id"] for p in world.stats(conversation).result["projects"]] == [world.a.id]
