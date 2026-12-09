"""Aceitação do quickstart do chat-gateway, ponta a ponta sem rede e sem Docker (tarefas 8.3.1 a 8.3.3; cenários 1 a 6).

Cadeia real cliente externo -> gateway -> API (`tests/gateway_chain.py`), com `FakeStore` e `FakeProvider`. O guarda de rede
(`tests/network_guard.py`) continua ativo: nenhum soquete real é aberto. Os cenários 7 (compose) e o roundtrip com stack real
são cobertos por `test_gateway_stack_files.py` e pela tarefa 9.1 (opt-in).
"""
from __future__ import annotations

import json
import logging

import pytest
from fake_llm import FakeProvider
from gateway_chain import ENGINE_KEY, Chain, bearer
from test_chat_read_tools import World, run

from artigo2md.llm.types import TextDelta, ToolCall

SEARCH = ToolCall("s1", "search_passages", {"query": "CPF-2024"})


def frames(text: str) -> list[tuple[str, dict]]:
    return [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in text.split("\n\n") if b.startswith("event:")]


def answering(text: str = "O contrato define o prazo [ref:1].", rounds: int = 6) -> FakeProvider:
    return FakeProvider([[SEARCH], [TextDelta(text)]] * rounds)


@pytest.fixture()
def chain():
    instance = Chain(answering())
    yield instance
    instance.close()


def start(chain: Chain, value: str, project=None) -> int:
    response = chain.gateway.post("/v1/conversations", json={"project_id": (project or chain.world.a).id}, headers=bearer(value))
    assert response.status_code == 201, response.text
    return response.json()["id"]


def ask(chain: Chain, value: str, conversation_id: int, content: str = "Qual o prazo?"):
    return chain.gateway.post(f"/v1/conversations/{conversation_id}/messages", json={"content": content}, headers=bearer(value))


def error_code(response) -> str:
    return response.json()["error"]["code"]


# ── cenário 1: conversar com projeto autorizado e receber citações ─────────────────────────────────────────────
def test_scenario_1_conversation_with_citations_and_no_internal_fields(chain):
    value, _ = chain.issue(chain.world.a)
    created = chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id}, headers=bearer(value))
    assert created.status_code == 201 and created.json()["mode"] == "read_only"
    conversation_id = created.json()["id"]
    response = ask(chain, value, conversation_id)
    assert response.status_code == 200 and response.headers["content-type"].startswith("text/event-stream")
    parsed = frames(response.text)
    names = [name for name, _ in parsed]
    assert names[0] == "message_started" and names[-1] == "message_final" and "text_delta" in names
    final = parsed[-1][1]["message"]
    citations = final["annotations"]["citations"]
    assert final["status"] == "completed" and citations and citations[0]["status"] == "verified", final
    assert citations[0]["passage"]["text"] and "document_name" in citations[0]["passage"]
    for forbidden in ("provider", "model", "usage", "cost", "proposals", "file_path", "download", "document_id", "project_id"):
        assert f'"{forbidden}"' not in response.text, forbidden
    listed = chain.gateway.get(f"/v1/conversations/{conversation_id}/messages", headers=bearer(value))
    assert listed.status_code == 200
    assistant = [m for m in listed.json()["messages"] if m["role"] == "assistant"][0]
    assert assistant["annotations"] == final["annotations"]  # as mesmas citações na leitura


def test_scenario_1_out_of_scope_and_foreign_access_are_refused_without_side_effects(chain):
    value, _ = chain.issue(chain.world.a)
    other, _ = chain.issue(chain.world.a)
    outside = chain.gateway.post("/v1/conversations", json={"project_id": chain.world.b.id}, headers=bearer(value))
    missing = chain.gateway.post("/v1/conversations", json={"project_id": 987654}, headers=bearer(value))
    assert outside.status_code == missing.status_code == 403 and outside.text == missing.text
    assert error_code(outside) == "gateway_project_not_allowed"
    assert chain.gateway.post("/v1/conversations", json={}, headers=bearer(value)).status_code == 422
    conversation_id = start(chain, value)
    ours = chain.gateway.get(f"/v1/conversations/{conversation_id}", headers=bearer(value))
    foreign = chain.gateway.get(f"/v1/conversations/{conversation_id}", headers=bearer(other))
    unknown = chain.gateway.get("/v1/conversations/999999", headers=bearer(other))
    assert ours.status_code == 200 and foreign.status_code == unknown.status_code == 404 and foreign.text == unknown.text
    assert ask(chain, other, conversation_id).status_code == 404
    assert chain.provider.requests == []


def test_scenario_1_unknown_body_fields_are_refused(chain):
    value, _ = chain.issue(chain.world.a)
    for extra in ({"mode": "full"}, {"foo": 1}):
        assert chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id, **extra}, headers=bearer(value)).status_code == 400
    conversation_id = start(chain, value)
    assert chain.gateway.post(f"/v1/conversations/{conversation_id}/messages", json={"content": "x", "foo": 1}, headers=bearer(value)).status_code == 400
    assert chain.gateway.post(f"/v1/conversations/{conversation_id}/messages", json={"content": ""}, headers=bearer(value)).status_code == 422


def test_scenario_1_read_tools_never_reach_another_project():
    world = World()
    other_answer = "Nada encontrado."
    stats = ToolCall("t1", "get_collection_stats", {"project_id": world.b.id})
    search = ToolCall("t2", "search_passages", {"query": "CPF-2024", "project_id": world.b.id})
    provider = FakeProvider([[stats, search], [TextDelta(other_answer)]])
    chain = Chain(provider, world)
    try:
        value, _ = chain.issue(world.a)
        text = ask(chain, value, start(chain, value)).text
        assert "alheio" not in text and "Acervo B" not in text and "outro projeto" not in text
        assert "out_of_scope" not in text  # o resultado da ferramenta nunca chega ao cliente externo
    finally:
        chain.close()


# ── cenário 2: credenciais separadas ─────────────────────────────────────────────────────────────────────────
def test_scenario_2_app_token_and_internal_key_are_not_gateway_credentials_and_vice_versa(chain):
    from test_api_gateway_engine_messages import APP_TOKEN

    value, _ = chain.issue(chain.world.a)
    for credential in (APP_TOKEN, ENGINE_KEY, "a2m_gw_" + "Z" * 43, ""):
        response = chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id}, headers=bearer(credential))
        assert response.status_code == 401 and error_code(response) == "gateway_token_invalid"
    for path in ("/v1/conversations", "/v1/gateway/tokens"):
        response = chain.api.get(path, headers=bearer(value))
        assert response.status_code == 401 and error_code(response) == "app_token_invalid", path
    assert chain.provider.requests == []


def test_scenario_2_fifty_requests_without_a_valid_credential_are_all_refused_sc001(chain):
    chain.world.a  # acervo semeado
    value, _ = chain.issue(chain.world.a)
    revoked, revoked_token = chain.issue(chain.world.a)
    run(chain.world.store.revoke_gateway_token(revoked_token.id))
    credentials = [None, "", "a2m_gw_curto", "a2m_gw_" + "Q" * 43, revoked]
    seen = []
    for number in range(50):
        credential = credentials[number % len(credentials)]
        headers = {} if credential is None else bearer(credential)
        response = chain.gateway.get("/v1/conversations/1", headers={**headers, "CF-Connecting-IP": f"203.0.113.{number + 1}"})
        assert response.status_code == 401, (number, response.status_code)
        seen.append(response.text)
    assert len(set(seen)) == 1 and chain.provider.requests == []
    assert value not in "".join(seen)


@pytest.mark.parametrize("method,path", [
    ("PUT", "/v1/conversations/1"), ("DELETE", "/v1/conversations/1"), ("PATCH", "/v1/conversations/1"),
    ("POST", "/v1/conversations/1/cancel"), ("POST", "/v1/conversations/1/proposals/1/confirm"), ("POST", "/v1/projects"),
    ("POST", "/v1/convert"), ("GET", "/v1/gateway/tokens"), ("POST", "/v1/gateway/tokens"), ("GET", "/v1/documents/1/download"),
])
def test_scenario_2_write_conversion_management_and_download_routes_do_not_exist(chain, method, path):
    value, _ = chain.issue(chain.world.a)
    response = chain.gateway.request(method, path, json={}, headers=bearer(value))
    assert response.status_code == 404 and error_code(response) == "not_found"


# ── cenário 3 e 4: revogar, teto de custo, limites ─────────────────────────────────────────────────────────
def test_scenario_3_revoking_blocks_the_next_request(chain):
    value, token = chain.issue(chain.world.a)
    conversation_id = start(chain, value)
    assert ask(chain, value, conversation_id).status_code == 200
    run(chain.world.store.revoke_gateway_token(token.id))
    for response in (ask(chain, value, conversation_id), chain.gateway.get(f"/v1/conversations/{conversation_id}", headers=bearer(value))):
        assert response.status_code == 401 and error_code(response) == "gateway_token_invalid"


def test_scenario_4_cost_cap_reached_refuses_only_the_question_and_never_calls_the_provider_again():
    chain = Chain(answering())
    try:
        value, token = chain.issue(chain.world.a, cap="1")
        conversation_id = start(chain, value)
        assert ask(chain, value, conversation_id).status_code == 200
        calls = len(chain.provider.requests)

        async def spend():
            await chain.world.store.add_user_message(conversation_id, "p")
            answer = await chain.world.store.start_assistant_message(conversation_id)
            await chain.world.store.finish_assistant_message(answer.id, status="completed", content="r", cost_status="computed", cost_amount_usd="5")

        run(spend())
        refused = ask(chain, value, conversation_id)
        assert refused.status_code == 403 and error_code(refused) == "gateway_cost_cap_reached"
        assert len(chain.provider.requests) == calls
        # as leituras das próprias conversas seguem funcionando (cenário 1.10)
        assert chain.gateway.get(f"/v1/conversations/{conversation_id}", headers=bearer(value)).status_code == 200
        assert chain.gateway.get(f"/v1/conversations/{conversation_id}/messages", headers=bearer(value)).status_code == 200
        assert chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id}, headers=bearer(value)).status_code == 201
    finally:
        chain.close()


def test_scenario_4_requests_above_the_window_limit_get_429_with_retry_after_and_other_tokens_are_unaffected():
    chain = Chain(answering(), ARTIGO2MD_GATEWAY_RATE_LIMIT="3", ARTIGO2MD_GATEWAY_RATE_WINDOW_SECONDS="60")
    try:
        value, _ = chain.issue(chain.world.a)
        other, _ = chain.issue(chain.world.a)
        statuses = [chain.gateway.get("/v1/conversations/1", headers=bearer(value)).status_code for _ in range(5)]
        assert statuses == [404, 404, 404, 429, 429]
        limited = chain.gateway.get("/v1/conversations/1", headers=bearer(value))
        assert error_code(limited) == "gateway_rate_limited" and int(limited.headers["Retry-After"]) >= 1
        assert chain.gateway.get("/v1/conversations/1", headers=bearer(other)).status_code == 404
    finally:
        chain.close()


def test_scenario_4_every_api_failure_reaches_the_client_as_the_same_503():
    import httpx

    world = World()
    chain = Chain(answering(), world)
    try:
        value, _ = chain.issue(world.a)
        replies = [
            httpx.Response(401, json={"error": {"code": "gateway_engine_key_invalid", "message": "x"}}),
            httpx.Response(503, json={"error": {"code": "gateway_not_configured", "message": "x"}}),
            httpx.Response(503, json={"error": {"code": "database_unavailable", "message": "x"}}),
            httpx.Response(500, json={"error": {"code": "internal_error", "message": "x"}}),
            httpx.Response(418, json={"error": {"code": "codigo_desconhecido", "message": "x"}}),
        ]
        bodies = set()
        for reply in replies:
            chain.app.state.upstream._client = httpx.AsyncClient(  # noqa: SLF001 - troca só o transporte do cliente do gateway
                base_url="http://api:8000", transport=httpx.MockTransport(lambda request, reply=reply: reply))
            response = chain.gateway.post("/v1/conversations", json={"project_id": world.a.id}, headers=bearer(value))
            assert response.status_code == 503 and error_code(response) == "gateway_unavailable", reply.status_code
            bodies.add(response.text)
        assert len(bodies) == 1
        for leaked in ("gateway_engine_key_invalid", "gateway_not_configured", "database_unavailable", "codigo_desconhecido"):
            assert leaked not in "".join(bodies)
    finally:
        chain.close()


# ── cenário 5: registro sem conteúdo ─────────────────────────────────────────────────────────────────────────
def test_scenario_5_unique_markers_never_appear_in_records_logs_or_stdout(chain, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    marker_question, unique = "MARCADOR-PERGUNTA-7f3a91", "MARCADOR-TOKEN-5c2e88"
    marker_token = "-".join(["a2m", "gw", unique]) + "_" * 15  # montado em tempo de execução: não é um literal de chave
    value, token = chain.issue(chain.world.a)
    conversation_id = start(chain, value)
    assert ask(chain, value, conversation_id, f"Qual o prazo? {marker_question}").status_code == 200
    chain.gateway.get("/v1/conversations/999", headers=bearer(value))  # not_found
    chain.gateway.get("/v1/conversations/1", headers=bearer(marker_token))  # token inválido
    chain.gateway.get("/rota-inexistente", headers=bearer(value))
    chain.gateway.post("/v1/conversations", content=b"{}", headers={**bearer(value), "Content-Type": "text/plain"})
    records = run(chain.world.store.list_gateway_access_records(token.id, 100, 0))
    assert records, "pedidos aceitos e recusados deviam gerar registros"
    dump = json.dumps([r.__dict__ if hasattr(r, "__dict__") else str(r) for r in records], default=str)
    out = capsys.readouterr()
    haystack = "\n".join([dump, caplog.text, out.out, out.err])
    for marker in (marker_question, unique, value, "O contrato define o prazo", "CPF-2024"):
        assert marker not in haystack, marker
    assert {"accepted", "not_found"} <= {r.outcome for r in records}


def test_scenario_5_health_is_not_recorded_nor_forwarded_nor_limited(chain):
    before = len(chain.transport.seen)
    for number in range(40):
        assert chain.gateway.get("/health", headers={"CF-Connecting-IP": "198.51.100.7"}).status_code == 200
    assert len(chain.transport.seen) == before  # nenhuma chamada à API
    value, _ = chain.issue(chain.world.a)
    assert chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id},
                              headers={**bearer(value), "CF-Connecting-IP": "198.51.100.7"}).status_code == 201


# ── cenário 6: borda ─────────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "gateway:8000", "chat.exemplo.invalid"])
def test_scenario_6_any_well_formed_host_is_accepted(chain, host):
    value, _ = chain.issue(chain.world.a)
    response = chain.gateway.post("/v1/conversations", json={"project_id": chain.world.a.id}, headers={**bearer(value), "Host": host})
    assert response.status_code == 201


def test_scenario_6_origin_content_type_and_size_are_refused_at_the_edge(chain):
    value, _ = chain.issue(chain.world.a)
    good = {"project_id": chain.world.a.id}
    refused = chain.gateway.post("/v1/conversations", json=good, headers={**bearer(value), "Origin": "https://exemplo.invalid"})
    assert refused.status_code == 403 and error_code(refused) == "origin_not_allowed"
    wrong_type = chain.gateway.post("/v1/conversations", content=b"project_id=1", headers={**bearer(value), "Content-Type": "application/x-www-form-urlencoded"})
    assert wrong_type.status_code == 415
    huge = chain.gateway.post("/v1/conversations", content=b'{"project_id":1,"x":"' + b"a" * 200_000 + b'"}', headers={**bearer(value), "Content-Type": "application/json"})
    assert huge.status_code == 413
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert chain.gateway.get(path).status_code == 404
    assert chain.provider.requests == []
