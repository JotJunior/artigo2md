"""Rotas CRUD de `/v1/conversations` com `FakeStore` (chat-engine, tarefa 6.2; contracts/chat-http.md; FR-001, FR-009,
FR-026, FR-033, SC-005).

Sem Docker, sem rede e sem provedor de LLM: as conversas e as mensagens são semeadas direto no `FakeStore`.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from fake_store import FakeStore
from fastapi.testclient import TestClient

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
# `gateway_token_id`: emenda aditiva do chat-gateway (chat-http.md; `null` = conversa do próprio app).
CONVERSATION_FIELDS = {"id", "project_id", "project_name", "title", "mode", "gateway_token_id", "created_at", "updated_at",
                       "generating", "cost"}
COST_FIELDS = {"computed_usd", "computed_messages", "local_zero_messages", "unknown_messages", "unavailable_messages"}
MESSAGE_FIELDS = {"id", "conversation_id", "role", "content", "status", "status_reason", "error", "provider", "model",
                  "usage", "cost", "annotations", "notices", "proposals", "created_at", "finished_at"}


def make_settings(token: str | None = TOKEN) -> ApiSettings:
    env = {"ARTIGO2MD_API_APP_TOKEN": token} if token is not None else {}
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


def make_client(store: FakeStore) -> TestClient:
    return TestClient(create_app(make_settings(), store=store), base_url="http://127.0.0.1")


@pytest.fixture()
def store():
    return FakeStore()


@pytest.fixture()
def client(store):
    with make_client(store) as c:
        yield c


def run(coro):
    return asyncio.run(coro)


def code(response):
    return response.json()["error"]["code"]


def create(client, **body):
    return client.post("/v1/conversations", json=body, headers=AUTH)


def project(client, name="Acervo A"):
    return client.post("/v1/projects", json={"name": name}).json()["id"]


# -- criação (6.2.1) ----------------------------------------------------------------------------------------


def test_create_returns_the_conversation_with_defaults_and_empty_cost(client):
    pid = project(client)
    response = create(client, project_id=pid)
    assert response.status_code == 201
    body = response.json()
    assert set(body) == CONVERSATION_FIELDS and set(body["cost"]) == COST_FIELDS
    assert (body["project_id"], body["project_name"], body["mode"], body["generating"]) == (pid, "Acervo A", "full", False)
    assert body["gateway_token_id"] is None
    assert body["cost"] == {"computed_usd": "0", "computed_messages": 0, "local_zero_messages": 0,
                            "unknown_messages": 0, "unavailable_messages": 0}


def test_create_without_project_is_the_all_projects_scope_and_accepts_no_body(client):
    first = create(client, title="  Geral  ", mode="read_only").json()
    assert (first["project_id"], first["project_name"], first["title"], first["mode"]) == (None, None, "Geral", "read_only")
    second = client.post("/v1/conversations", headers=AUTH)
    assert second.status_code == 201 and second.json()["project_id"] is None and second.json()["mode"] == "full"


def test_create_refuses_bad_format_with_400_and_bad_domain_with_422(client):
    for body in ({"project_id": 0}, {"project_id": -3}, {"project_id": "1"}, {"project_id": True}, {"title": 5},
                 {"mode": 7}, {"surprise": 1}):
        response = create(client, **body)
        assert response.status_code == 400 and code(response) == "invalid_request", body
    for body in ({"title": ""}, {"title": "   "}, {"title": "x" * 201}, {"mode": "admin"}):
        response = create(client, **body)
        assert response.status_code == 422 and code(response) == "validation_failed", body
        assert "admin" not in response.text and "xxxx" not in response.text  # nenhum valor volta


def test_create_in_a_missing_or_archived_project_is_404_or_409(client):
    assert create(client, project_id=999).status_code == 404
    pid = project(client)
    assert client.post(f"/v1/projects/{pid}/archive").status_code == 200
    response = create(client, project_id=pid)
    assert response.status_code == 409 and code(response) == "project_archived"


def test_the_mode_cannot_be_changed_by_any_route(client):
    cid = create(client, mode="read_only").json()["id"]
    for method in ("put", "patch"):
        response = getattr(client, method)(f"/v1/conversations/{cid}", json={"mode": "full"}, headers=AUTH)
        assert response.status_code == 405
    assert client.get(f"/v1/conversations/{cid}", headers=AUTH).json()["mode"] == "read_only"


# -- listagem e leitura (6.2.2) -----------------------------------------------------------------------------


def test_list_orders_by_updated_at_then_id_descending_and_filters_by_project(client, store):
    a, b = project(client, "A"), project(client, "B")
    first = create(client, project_id=a, title="primeira").json()["id"]
    second = create(client, project_id=b, title="segunda").json()["id"]
    everything = create(client, title="todos").json()["id"]
    listed = client.get("/v1/conversations", headers=AUTH).json()["conversations"]
    assert [item["id"] for item in listed] == [everything, second, first]
    only_a = client.get("/v1/conversations", params={"project_id": a}, headers=AUTH).json()["conversations"]
    assert [item["id"] for item in only_a] == [first]  # escopo "todos" não entra no filtro por projeto
    run(store.add_user_message(first, "pergunta"))  # atividade recente move a conversa para o topo
    top = client.get("/v1/conversations", headers=AUTH).json()["conversations"]
    assert top[0]["id"] == first


def test_list_paginates_and_rejects_out_of_range_parameters(client):
    ids = [create(client, title=f"c{i}").json()["id"] for i in range(3)]
    page = client.get("/v1/conversations", params={"limit": 2, "offset": 1}, headers=AUTH).json()["conversations"]
    assert [item["id"] for item in page] == [ids[1], ids[0]]
    for params in ({"limit": 0}, {"limit": 501}, {"offset": -1}, {"project_id": 0}, {"limit": "x"}):
        response = client.get("/v1/conversations", params=params, headers=AUTH)
        assert response.status_code == 400 and code(response) == "invalid_request", params


def test_conversation_of_an_archived_project_is_readable_and_listed(client):
    pid = project(client)
    cid = create(client, project_id=pid).json()["id"]
    client.post(f"/v1/projects/{pid}/archive")
    assert client.get(f"/v1/conversations/{cid}", headers=AUTH).status_code == 200
    ids = [item["id"] for item in client.get("/v1/conversations", headers=AUTH).json()["conversations"]]
    assert cid in ids
    only = client.get("/v1/conversations", params={"project_id": pid}, headers=AUTH).json()["conversations"]
    assert [item["id"] for item in only] == [cid]


def test_get_reports_the_aggregate_cost_without_counting_unknown_as_zero(client, store):
    cid = create(client).json()["id"]
    for status, amount in (("computed", "0.0123"), ("computed", "0.0100"), ("unknown", None), ("unavailable", None),
                           ("local_zero", "0")):
        run(store.add_user_message(cid, "p"))
        answer = run(store.start_assistant_message(cid))
        run(store.finish_assistant_message(answer.id, status="completed", content="r", cost_status=status,
                                           cost_amount_usd=amount))
    cost = client.get(f"/v1/conversations/{cid}", headers=AUTH).json()["cost"]
    assert cost == {"computed_usd": "0.0223", "computed_messages": 2, "local_zero_messages": 1,
                    "unknown_messages": 1, "unavailable_messages": 1}


def test_get_a_missing_conversation_is_404(client):
    for path in ("/v1/conversations/999", "/v1/conversations/999/messages"):
        response = client.get(path, headers=AUTH)
        assert response.status_code == 404 and code(response) == "not_found"
    assert client.get("/v1/conversations/0", headers=AUTH).status_code == 400


# -- mensagens (6.2.3) --------------------------------------------------------------------------------------


def seed_exchange(store, cid, question="pergunta", answer="resposta"):
    run(store.add_user_message(cid, question))
    started = run(store.start_assistant_message(cid, "anthropic", "modelo-teste"))
    run(store.finish_assistant_message(started.id, status="completed", content=answer, provider="anthropic",
                                       model="modelo-teste", cost_status="unknown"))
    return started.id


def test_messages_come_in_conversation_order_with_the_contract_shape(client, store):
    cid = create(client).json()["id"]
    seed_exchange(store, cid, "p1", "r1")
    seed_exchange(store, cid, "p2", "r2")
    messages = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
    assert [m["content"] for m in messages] == ["p1", "r1", "p2", "r2"]
    assert [m["id"] for m in messages] == sorted(m["id"] for m in messages)
    assert all(set(m) == MESSAGE_FIELDS for m in messages)
    user, assistant = messages[0], messages[1]
    assert (user["role"], user["provider"], user["usage"], user["cost"], user["annotations"], user["proposals"]) == (
        "user", None, None, None, None, [])
    assert (assistant["status"], assistant["provider"], assistant["model"], assistant["error"]) == (
        "completed", "anthropic", "modelo-teste", None)
    page = client.get(f"/v1/conversations/{cid}/messages", params={"limit": 2, "offset": 2}, headers=AUTH).json()
    assert [m["content"] for m in page["messages"]] == ["p2", "r2"]
    assert client.get(f"/v1/conversations/{cid}/messages", params={"limit": 501}, headers=AUTH).status_code == 400


def test_a_generating_answer_shows_the_text_already_stored_with_empty_usage(client, store):
    cid = create(client).json()["id"]
    run(store.add_user_message(cid, "pergunta"))
    run(store.start_assistant_message(cid, "anthropic", "modelo-teste"))
    messages = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
    answer = messages[1]
    assert answer["status"] == "generating" and answer["content"] == ""
    assert answer["cost"] is None and answer["annotations"] is None and answer["finished_at"] is None
    assert client.get(f"/v1/conversations/{cid}", headers=AUTH).json()["generating"] is False  # órfã recuperada


def test_delete_cascades_to_messages_and_keeps_the_other_conversations(client, store):
    cid, other = create(client).json()["id"], create(client).json()["id"]
    seed_exchange(store, cid)
    seed_exchange(store, other)
    response = client.delete(f"/v1/conversations/{cid}", headers=AUTH)
    assert response.status_code == 204 and response.content == b""
    assert client.get(f"/v1/conversations/{cid}", headers=AUTH).status_code == 404
    assert client.get(f"/v1/conversations/{other}/messages", headers=AUTH).json()["messages"]
    assert client.delete(f"/v1/conversations/{cid}", headers=AUTH).status_code == 404


def test_delete_with_an_active_generation_is_409_conversation_busy(client, store):
    cid = create(client).json()["id"]
    client.app.state.services.chat._active[cid] = object()  # geração ativa registrada no motor
    try:
        response = client.delete(f"/v1/conversations/{cid}", headers=AUTH)
        assert response.status_code == 409 and code(response) == "conversation_busy"
        assert client.get(f"/v1/conversations/{cid}", headers=AUTH).json()["generating"] is True
    finally:
        client.app.state.services.chat._active.pop(cid)
    assert client.delete(f"/v1/conversations/{cid}", headers=AUTH).status_code == 204


# -- projeto e persistência (6.2.5) -------------------------------------------------------------------------


def test_deleting_a_project_removes_only_its_conversations(store, tmp_path):
    mount = tmp_path / "data"
    mount.mkdir()
    env = {"ARTIGO2MD_API_APP_TOKEN": TOKEN, "ARTIGO2MD_DATA_DIR_HOST": "/Users/teste/dados",
           "ARTIGO2MD_DATA_DIR_MOUNT": str(mount)}
    settings = ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))
    with TestClient(create_app(settings, store=store), base_url="http://127.0.0.1") as client:
        _delete_project_scenario(client)


def _delete_project_scenario(client):
    a, b = project(client, "A"), project(client, "B")
    in_a, in_b, in_all = (create(client, project_id=a).json()["id"], create(client, project_id=b).json()["id"],
                          create(client).json()["id"])
    assert client.delete(f"/v1/projects/{a}").status_code in (200, 204)
    ids = {item["id"] for item in client.get("/v1/conversations", headers=AUTH).json()["conversations"]}
    assert ids == {in_b, in_all} and in_a not in ids


def test_conversations_and_messages_survive_recreating_the_app_over_the_same_store(store):
    with make_client(store) as first:
        cid = create(first, title="persistente").json()["id"]
        seed_exchange(store, cid, "p", "r")
    with make_client(store) as second:
        assert second.get(f"/v1/conversations/{cid}", headers=AUTH).json()["title"] == "persistente"
        contents = [m["content"] for m in second.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]]
    assert contents == ["p", "r"]


def test_a_generation_left_orphaned_by_a_restart_is_interrupted_on_the_first_read(store):
    with make_client(store) as first:
        cid = create(first).json()["id"]
        run(store.add_user_message(cid, "pergunta"))
        run(store.start_assistant_message(cid, "anthropic", "modelo-teste"))
    with make_client(store) as second:  # a API reiniciou: ninguém está gerando
        answer = second.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"][1]
    assert (answer["status"], answer["status_reason"]) == ("interrupted", "api_restarted")
    assert [n["code"] for n in answer["notices"]] == ["api_restarted"]
