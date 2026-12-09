"""Roundtrip do gateway externo contra a stack REAL em container (chat-gateway, tarefas 9.1.1, 9.1.2 e 9.1.4; quickstart 7.4;
FR-027, SC-009).

Só roda com `ARTIGO2MD_STACK=1` E `ARTIGO2MD_DB_TESTS=1` (precisa de Docker, das imagens do Postgres e do RabbitMQ já locais e
da imagem da API construída a partir do código atual):

    ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 uv run pytest tests/test_gateway_stack_integration.py

O que é real: o projeto Compose ISOLADO `artigo2md-it-<hex>` (Postgres com pgvector migrado, RabbitMQ, API e GATEWAY em
container, imagem de tag própria, guarda de `tests/stack_isolation.py`) e o HTTP de verdade. O que é simulado: o provedor de
LLM, como um servidor Ollama falso num socket do host (mesmo de `test_chat_stack_integration.py`); nenhuma rede externa.

O gateway NÃO publica porta (FR-001, SC-009): o cliente externo é um `python` executado DENTRO do contêiner do gateway
(`docker compose exec`), que fala com o app em 127.0.0.1:8000; o token do gateway viaja por stdin, nunca pela linha de comando.

NÃO sobe o perfil `tunnel` nem contata a Cloudflare (instrução do operador): o perfil é conferido sem subir nada por
`test_gateway_stack_files.py` (`docker compose --profile tunnel config`); o túnel real é conferência manual do operador
(tarefa 7.3.6). Nunca toca a stack do operador, a imagem `artigo2md-api:local`, `stack/up.sh`/`down.sh` nem as portas 5432,
5672, 8778 e 15672. Ao fim, o `launch_stack` derruba só o projeto isolado e confere que nada sobrou (tarefa 9.1.4).
"""
from __future__ import annotations

import asyncio
import json
import os
import secrets
import subprocess
from datetime import datetime, timedelta, timezone

import pytest
from index_support import basis, eligible_document, project_with_source
from test_api_search import _model, index_texts
from test_chat_stack_integration import ANSWER, MODEL, SENTINEL_QUESTION, FakeOllamaHost, Rig, search_then_answer
from test_stack_integration import SERVICES, _free_port, launch_stack

from artigo2md.store.repository import Store

pytestmark = pytest.mark.skipif(
    not (os.environ.get("ARTIGO2MD_STACK") and os.environ.get("ARTIGO2MD_DB_TESTS")),
    reason="usa Docker e o banco da stack isolada: defina ARTIGO2MD_STACK=1 e ARTIGO2MD_DB_TESTS=1",
)

# Chaves de gateway-external-http.md, seções "Representações" e "POST /v1/conversations/{id}/messages".
CONVERSATION_KEYS = {"id", "project_id", "project_name", "title", "mode", "created_at", "updated_at", "generating"}
MESSAGE_KEYS = {"id", "conversation_id", "role", "content", "status", "status_reason", "error", "annotations", "notices",
                "created_at", "finished_at"}
MESSAGE_REQUIRED = {"id", "conversation_id", "role", "content", "status", "annotations", "created_at"}
MESSAGE_DISCARDED = {"provider", "model", "usage", "cost", "proposals"}
PASSAGE_KEYS = {"ref", "project_name", "document_name", "page_kind", "page_start", "page_end", "text", "outdated",
                "document_absent", "document_state"}
PASSAGE_DISCARDED = {"project_id", "document_id", "path", "download_url", "markdown"}
FRAME_KEYS = {
    "message_started": {"conversation_id", "user_message_id", "message_id"},
    "text_delta": {"message_id", "text"},
    "tool_round": {"message_id", "round"},
    "message_final": {"message"},
}

# Cliente externo mínimo: roda DENTRO do contêiner do gateway (a imagem tem `python`); lê o pedido em JSON por stdin.
CLIENT = r"""
import http.client, json, sys
req = json.load(sys.stdin)
headers = dict(req.get("headers") or {})
data = None
if req.get("body") is not None:
    data = json.dumps(req["body"]).encode()
    headers["Content-Type"] = "application/json"
conn = http.client.HTTPConnection("127.0.0.1", 8000, timeout=90)
conn.request(req["method"], req["path"], body=data, headers=headers)
resp = conn.getresponse()
text = resp.read().decode("utf-8")
print(json.dumps({"status": resp.status, "headers": {k.lower(): v for k, v in resp.getheaders()}, "text": text}))
"""


def gateway_call(rig: Rig, method: str, path: str, *, token: str | None = None, body: dict | None = None) -> dict:
    """Um pedido ao gateway pela rede do Compose (de dentro do contêiner `gateway`). Devolve status, cabeçalhos e texto."""
    st = rig.st
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    command = st.compose().command("exec", "-T", "gateway", "python", "-c", CLIENT)  # a guarda valida o projeto isolado
    done = subprocess.run(
        command, input=json.dumps({"method": method, "path": path, "headers": headers, "body": body}), capture_output=True,
        text=True, env=st.env, cwd=st.work, timeout=150,
    )
    assert done.returncode == 0, st.show(done)
    return json.loads(done.stdout.strip().splitlines()[-1])


def sse_frames(text: str) -> list[tuple[str, dict]]:
    frames: list[tuple[str, dict]] = []
    for block in text.split("\n\n"):
        event, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event is not None and data is not None:
            frames.append((event, data))
    return frames


def _wait_tables(st) -> None:
    import time

    end = time.monotonic() + 90
    while time.monotonic() < end:
        res = st.psql("SELECT to_regclass('gateway_tokens') IS NOT NULL AND to_regclass('chat_messages') IS NOT NULL")
        if res.returncode == 0 and res.stdout.strip() == "t":
            return
        time.sleep(1)
    pytest.fail("as tabelas do gateway e do chat não existem no banco da stack isolada")


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    app_token = secrets.token_hex(24)  # token do app só desta execução
    ollama = FakeOllamaHost(_free_port())
    ollama.start()
    extra = {"ARTIGO2MD_API_APP_TOKEN": app_token, "ARTIGO2MD_OLLAMA_PORT": str(ollama.port)}
    try:
        with launch_stack(tmp_path_factory, extra_env=extra) as st:
            up = st.dc("up", "--detach", "--wait", "--wait-timeout", "240", "--no-build", "--pull", "never")  # nunca up.sh
            assert up.returncode == 0, st.show(up)
            instance = Rig(st, app_token, ollama)
            instance.wait_health()
            _wait_tables(st)
            yield instance
            instance.http.close()
    finally:
        ollama.stop()


@pytest.fixture(scope="module")
def seeded(rig):
    """Projeto P com um documento indexado (trechos gravados no Postgres isolado) e um projeto Q fora do escopo."""
    settings = rig.db_settings()

    async def go():
        async with await Store.open(settings) as store:
            model = await _model(store)
            project, source = await project_with_source(store, "Acervo do roundtrip do gateway")
            other, _ = await project_with_source(store, "Projeto fora do escopo")
            request = await store.create_index_request(project.id, "full_load", 1)
            document, job = await eligible_document(store, project.id, source.id, "/pdfs/contrato.pdf")
            await index_texts(store, request.id, document, job, model.id,
                              [("O contrato CPF-2024 define o prazo de entrega.", basis(0)),
                               ("Anexo com a tabela de preços.", basis(1))])
            return project, other

    project, other = asyncio.run(go())
    return {"project": project, "other": other}


@pytest.fixture(scope="module")
def issued(rig, seeded):
    """Token do gateway emitido PELO APP (token do app), só para o projeto P; o valor só existe nesta resposta."""
    assert rig.http.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-4-5",
                                                       "local_model": MODEL}).status_code == 200
    assert rig.http.get("/v1/assistant/availability").json()["state"] == "ready"
    expires = (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()
    response = rig.http.post("/v1/gateway/tokens", json={
        "label": "roundtrip", "project_ids": [seeded["project"].id], "expires_at": expires, "cost_cap_usd": "1"})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["token"].startswith("a2m_gw_") and body["state"] == "active"
    return {"token": body["token"], "id": body["id"]}


# ── 9.1.2: portas, endurecimento e redes na stack real ──────────────────────────────────────────────────────────
def _inspect_json(rig: Rig, service: str, fmt: str):
    ident = rig.st.container_ids()[service]
    return json.loads(rig.st.inspect(ident, "{{json " + fmt + "}}"))


def test_9_1_2_the_stack_is_up_with_the_gateway_and_publishes_nothing_outside_loopback(rig):
    assert rig.st.service_table() == {svc: ("running", "healthy") for svc in SERVICES}
    assert "cloudflared" not in rig.st.container_ids() and not rig.st.dc("ps", "--all", "-q", "cloudflared").stdout.strip()
    for service in SERVICES:
        ports = _inspect_json(rig, service, ".NetworkSettings.Ports") or {}
        for bindings in ports.values():
            for binding in bindings or []:
                assert binding["HostIp"] == "127.0.0.1", (service, binding)  # SC-009
    gateway_ports = _inspect_json(rig, "gateway", ".NetworkSettings.Ports") or {}
    assert all(not bindings for bindings in gateway_ports.values())  # o gateway não publica porta alguma (FR-001)


def test_9_1_2_the_gateway_runs_read_only_without_tmpfs_as_the_unprivileged_user_and_only_it_is_on_edge(rig):
    ident = rig.st.container_ids()["gateway"]
    assert rig.st.inspect(ident, "{{.HostConfig.ReadonlyRootfs}}") == "true"
    assert _inspect_json(rig, "gateway", ".HostConfig.Tmpfs") in (None, {})  # `read_only` sem tmpfs: o serviço sobe e responde
    assert rig.st.inspect(ident, "{{.Config.User}}") == "10001:10001"
    edge, default = f"{rig.st.project}_edge", f"{rig.st.project}_default"
    assert set(_inspect_json(rig, "gateway", ".NetworkSettings.Networks")) == {default, edge}
    for service in ("api", "postgres", "rabbitmq"):
        assert set(_inspect_json(rig, service, ".NetworkSettings.Networks")) == {default}, service


# ── 9.1.2: o roundtrip real, campo a campo contra o contrato ────────────────────────────────────────────────────
def test_9_1_2_health_needs_no_token_and_the_app_token_is_refused_by_the_gateway(rig, issued):
    health = gateway_call(rig, "GET", "/health")
    assert health["status"] == 200
    assert set(json.loads(health["text"])) == {"status", "service", "version"}
    assert json.loads(health["text"])["service"] == "artigo2md-gateway"
    refused = gateway_call(rig, "GET", "/v1/conversations/1", token=rig.token)  # o token do app não vale no gateway
    assert refused["status"] == 401 and json.loads(refused["text"])["error"]["code"] == "gateway_token_invalid"
    missing = gateway_call(rig, "GET", "/v1/conversations/1")
    assert missing["status"] == 401 and missing["text"] == refused["text"]  # mesmo corpo, sem revelar a causa


def test_9_1_2_roundtrip_through_the_real_gateway_matches_the_external_contract(rig, seeded, issued):
    token = issued["token"]
    outside = gateway_call(rig, "POST", "/v1/conversations", token=token, body={"project_id": seeded["other"].id})
    assert outside["status"] == 403 and json.loads(outside["text"])["error"]["code"] == "gateway_project_not_allowed"
    mode = gateway_call(rig, "POST", "/v1/conversations", token=token,
                        body={"project_id": seeded["project"].id, "mode": "full"})
    assert mode["status"] == 400 and json.loads(mode["text"])["error"]["code"] == "invalid_request"

    created = gateway_call(rig, "POST", "/v1/conversations", token=token,
                           body={"project_id": seeded["project"].id, "title": "Contrato"})
    assert created["status"] == 201, created["text"]
    conversation = json.loads(created["text"])
    assert set(conversation) == CONVERSATION_KEYS and conversation["mode"] == "read_only" and conversation["title"] == "Contrato"
    assert "cost" not in conversation  # descartado em relação à chat-engine
    conversation_id = conversation["id"]

    rig.ollama.scripts[:] = search_then_answer()
    asked = gateway_call(rig, "POST", f"/v1/conversations/{conversation_id}/messages", token=token,
                         body={"content": SENTINEL_QUESTION})
    assert asked["status"] == 200, asked["text"]
    assert asked["headers"]["content-type"].startswith("text/event-stream")
    assert asked["headers"]["cache-control"] == "no-cache" and asked["headers"]["x-accel-buffering"] == "no"
    frames = sse_frames(asked["text"])
    names = [name for name, _ in frames]
    assert names[0] == "message_started" and names[-1] == "message_final" and names.count("message_final") == 1
    assert set(names) <= set(FRAME_KEYS)  # nenhum `proposal_created` nem evento desconhecido chega ao cliente externo
    for name, data in frames:
        assert set(data) == FRAME_KEYS[name], (name, sorted(data))
    streamed = "".join(data["text"] for name, data in frames if name == "text_delta")
    final = frames[-1][1]["message"]
    assert streamed == final["content"] == ANSWER and final["status"] == "completed"
    assert set(final) <= MESSAGE_KEYS and MESSAGE_REQUIRED <= set(final)
    assert not MESSAGE_DISCARDED & set(final)  # provider, model, usage, cost e proposals nunca saem (SC-003)
    citations = final["annotations"]["citations"]
    assert citations and all(set(c["passage"]) == PASSAGE_KEYS for c in citations)
    assert not PASSAGE_DISCARDED & {key for c in citations for key in c["passage"]}
    assert any("CPF-2024" in c["passage"]["text"] for c in citations)

    listed = gateway_call(rig, "GET", f"/v1/conversations/{conversation_id}/messages", token=token)
    assert listed["status"] == 200
    messages = json.loads(listed["text"])["messages"]
    assert set(json.loads(listed["text"])) == {"messages"} and [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["id"] == final["id"] and all(set(m) <= MESSAGE_KEYS for m in messages)
    assert all(not MESSAGE_DISCARDED & set(m) for m in messages)
    one = gateway_call(rig, "GET", f"/v1/conversations/{conversation_id}", token=token)
    assert one["status"] == 200 and set(json.loads(one["text"])) == CONVERSATION_KEYS

    # o pedido ao provedor (servidor falso, no host) não levou ferramenta de proposta: o canal externo é só leitura (SC-003)
    first_request = rig.ollama.chat_bodies[-2]
    assert "propose_action" not in {t["function"]["name"] for t in first_request.get("tools", [])}

    # superfície negativa na stack real: listar conversas, apagar e qualquer rota fora do contrato respondem 404
    for method, path in (("GET", "/v1/conversations"), ("DELETE", f"/v1/conversations/{conversation_id}"),
                         ("GET", "/openapi.json"), ("POST", "/v1/gateway/tokens")):
        other = gateway_call(rig, method, path, token=token, body={} if method == "POST" else None)
        assert other["status"] == 404 and json.loads(other["text"])["error"]["code"] == "not_found", (method, path)


def test_9_1_2_the_gateway_logs_never_hold_the_token_the_question_or_the_answer(rig, issued):
    logs = rig.st.dc("logs", "--no-color", "gateway", timeout=60)
    text = logs.stdout + logs.stderr
    assert issued["token"] not in text and rig.token not in text
    assert "pergunta-sentinela" not in text and "CPF-2024" not in text
    api_logs = rig.st.dc("logs", "--no-color", "api", timeout=60)
    api_text = api_logs.stdout + api_logs.stderr
    assert issued["token"] not in api_text and "pergunta-sentinela" not in api_text


def test_9_1_2_a_revoked_token_is_refused_with_the_same_401_by_the_real_gateway(rig, seeded, issued):
    revoked = rig.http.post(f"/v1/gateway/tokens/{issued['id']}/revoke")
    assert revoked.status_code == 200, revoked.text  # contrato local: `200 {token, cancelled_generations}`
    after = gateway_call(rig, "POST", "/v1/conversations", token=issued["token"], body={"project_id": seeded["project"].id})
    assert after["status"] == 401 and json.loads(after["text"])["error"]["code"] == "gateway_token_invalid"
