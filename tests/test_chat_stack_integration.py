"""Roundtrip de ponta a ponta do assistente contra a API REAL em container (chat-engine, tarefas 8.1.1 a 8.1.5;
quickstart, cenários 4 e 12; SC-005, SC-009).

Só roda com `ARTIGO2MD_STACK=1` (precisa de Docker, das imagens do Postgres e do RabbitMQ já locais e da imagem da API
construída a partir do código atual):

    ARTIGO2MD_STACK=1 uv run pytest tests/test_chat_stack_integration.py

O que é real: o projeto Compose ISOLADO `artigo2md-it-<hex>` (Postgres com pgvector migrado até `0006_chat.sql`, RabbitMQ
e a API em container, imagem de tag própria, guarda de `tests/stack_isolation.py`), o HTTP de verdade em `127.0.0.1` e o
SSE. O que é simulado: o provedor de LLM, como um servidor Ollama falso num socket do host (`ARTIGO2MD_OLLAMA_PORT` aponta
a API para ele por `host.docker.internal`); nenhuma rede externa. Sem o `embed-worker`, a busca da API degrada para a
parte léxica (aviso fixo, `search_service`): os trechos de teste são gravados direto no Postgres isolado e a citação é
conferida do mesmo jeito. Nunca toca a stack do operador, a imagem `artigo2md-api:local`, `stack/up.sh`/`down.sh` nem as
portas 5432, 5672, 8778 e 15672.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import statistics
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
from fake_llm import ollama_chunk, ollama_done, ollama_tool_chunk
from index_support import basis, eligible_document, project_with_source
from stack_isolation import assert_no_operator_ports
from test_api_chat_contract import CONTRACT, assert_matches
from test_api_search import _model, index_texts
from test_stack_integration import SERVICES, _free_port, launch_stack

from artigo2md.store import DbSettings
from artigo2md.store.repository import Store

pytestmark = pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="usa Docker: defina ARTIGO2MD_STACK=1")

MODEL = "fake-model"
SENTINEL_QUESTION = "O que o contrato CPF-2024 diz sobre o prazo? [pergunta-sentinela]"
ANSWER = "O contrato CPF-2024 define o prazo [ref:1]. Há 4242 cláusulas no total."


# ── provedor Ollama falso num socket do host (alcançado pela API por host.docker.internal) ─────────────────────────
class FakeOllamaHost:
    """Servidor HTTP real em 127.0.0.1 que fala o mínimo de `/api/version`, `/api/tags`, `/api/show` e `/api/chat`."""

    def __init__(self, port: int) -> None:
        self.port = port
        self.chat_bodies: list[dict] = []
        self.scripts: list[list[bytes | float]] = []  # `float` = pausa (segundos) entre dois pedaços
        self.write_times: list[list[float]] = []  # por geração: `perf_counter` de cada pedaço escrito
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:  # silencioso
                pass

            def _send(self, status: int, payload: dict) -> None:
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/api/version":
                    self._send(200, {"version": "0.0.0-fake"})
                elif self.path == "/api/tags":
                    self._send(200, {"models": [{"name": MODEL}]})
                else:
                    self._send(404, {"error": "rota desconhecida"})

            def do_POST(self) -> None:  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
                if self.path == "/api/show":
                    self._send(200, {"details": {}, "capabilities": ["completion", "tools"]})
                elif self.path == "/api/chat":
                    with outer._lock:
                        outer.chat_bodies.append(body)
                        script = outer.scripts.pop(0) if outer.scripts else None
                    if script is None:
                        self._send(500, {"error": "sem roteiro"})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.end_headers()
                    times: list[float] = []
                    with outer._lock:
                        outer.write_times.append(times)
                    try:
                        for chunk in script:
                            if isinstance(chunk, float):
                                time.sleep(chunk)
                                continue
                            times.append(time.perf_counter())
                            self.wfile.write(chunk)
                            self.wfile.flush()
                    except OSError:  # a API fechou a conexão (cancelamento): fim do roteiro
                        return
                else:
                    self._send(404, {"error": "rota desconhecida"})

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            block_on_close = False  # uma geração em pausa nunca segura o encerramento do teste

        self.server = Server(("127.0.0.1", port), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()


def search_then_answer() -> list[list[bytes]]:
    """Duas gerações do modelo: busca + estatísticas, depois a resposta com uma citação e um número fora do acervo."""
    first = [ollama_tool_chunk("search_passages", {"query": "CPF-2024", "limit": 1}, model=MODEL),
             ollama_tool_chunk("get_collection_stats", {}, model=MODEL), ollama_done(model=MODEL)]
    second = [ollama_chunk(ANSWER[:30], model=MODEL), ollama_chunk(ANSWER[30:], model=MODEL), ollama_done(model=MODEL)]
    return [first, second]


# ── a stack isolada ───────────────────────────────────────────────────────────────────────────────────────────────
class Rig:
    def __init__(self, st, token: str, ollama: FakeOllamaHost) -> None:
        self.st, self.token, self.ollama = st, token, ollama
        assert_no_operator_ports([st.ports["ARTIGO2MD_API_PORT"], st.ports["ARTIGO2MD_POSTGRES_PORT"],
                                  st.ports["ARTIGO2MD_RABBITMQ_PORT"]])
        self.base = f"http://127.0.0.1:{st.ports['ARTIGO2MD_API_PORT']}"
        self.headers = {"Authorization": f"Bearer {token}"}
        self.http = httpx.Client(base_url=self.base, headers=self.headers, timeout=60)

    def db_settings(self) -> DbSettings:
        env = {"ARTIGO2MD_STACK_ENV": str(self.st.work / "stack" / ".env"), "ARTIGO2MD_POSTGRES_HOST": "127.0.0.1"}
        settings = DbSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))
        assert str(settings.port) == str(self.st.ports["ARTIGO2MD_POSTGRES_PORT"])
        assert_no_operator_ports([settings.port])
        return settings

    def ask(self, conversation_id: int, content: str) -> list[tuple[str, dict]]:
        frames: list[tuple[str, dict]] = []
        with self.http.stream("POST", f"/v1/conversations/{conversation_id}/messages", json={"content": content}) as r:
            assert r.status_code == 200, r.read()
            assert r.headers["content-type"].startswith("text/event-stream")
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: "):
                    frames.append((event or "", json.loads(line[6:])))
        return frames

    def snapshot(self) -> dict:
        listed = self.http.get("/v1/conversations").json()["conversations"]
        messages = {c["id"]: self.http.get(f"/v1/conversations/{c['id']}/messages").json()["messages"] for c in listed}
        return {"conversations": listed, "messages": messages}

    def wait_health(self, timeout: float = 90.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            try:
                if httpx.get(f"{self.base}/health", timeout=3).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(1)
        pytest.fail("a API não respondeu a /health a tempo")


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    token = secrets.token_hex(24)  # token do app só desta execução
    ollama = FakeOllamaHost(_free_port())
    ollama.start()
    extra = {"ARTIGO2MD_API_APP_TOKEN": token, "ARTIGO2MD_OLLAMA_PORT": str(ollama.port)}
    try:
        with launch_stack(tmp_path_factory, extra_env=extra) as st:
            up = st.dc("up", "--detach", "--wait", "--wait-timeout", "240", "--no-build", "--pull", "never")  # nunca up.sh
            assert up.returncode == 0, st.show(up)
            instance = Rig(st, token, ollama)
            instance.wait_health()
            yield instance
            instance.http.close()
    finally:
        ollama.stop()


def _contract_frame_keys() -> dict[str, set[str]]:
    """Chaves de `data` de cada evento SSE simples, lidas da tabela de `chat-http.md`."""
    keys: dict[str, set[str]] = {}
    for row in re.finditer(r"^\| `([a-z_]+)` \| `(\{[^`]*\})` \|", CONTRACT.read_text(encoding="utf-8"), re.M):
        top = re.sub(r"\[\{[^}]*\}\]", "[]", row.group(2))  # os itens de lista aninhada são conferidos à parte
        keys[row.group(1)] = set(re.findall(r'"([a-z_]+)":', top))
        keys[row.group(1) + "[]"] = set(re.findall(r'"([a-z_]+)":', row.group(2))) - keys[row.group(1)]
    return keys


def _wait_chat_tables(rig: Rig) -> None:
    end = time.monotonic() + 60
    while time.monotonic() < end:
        res = rig.st.psql("SELECT to_regclass('chat_conversations') IS NOT NULL AND to_regclass('chat_messages') IS NOT NULL")
        if res.returncode == 0 and res.stdout.strip() == "t":
            return
        time.sleep(1)
    pytest.fail("as tabelas de 0006_chat.sql não existem no banco da stack isolada")


def test_8_1_1_the_isolated_stack_is_up_with_the_chat_schema_and_only_the_isolated_project(rig):
    st = rig.st
    assert st.service_table() == {svc: ("running", "healthy") for svc in SERVICES}  # inclui o `gateway` (chat-gateway, 7.1)
    _wait_chat_tables(rig)
    migrations = rig.st.psql("SELECT count(*) FROM information_schema.tables WHERE table_name LIKE 'chat\\_%'")
    assert migrations.returncode == 0 and int(migrations.stdout.strip()) >= 5, st.show(migrations)
    assert re.fullmatch(r"artigo2md-it-[a-z0-9]{6,32}", st.project) and st.project != "artigo2md"
    # sem token a API recusa (a rota existe e é protegida)
    assert httpx.get(f"{rig.base}/v1/conversations", timeout=10).status_code == 401


@pytest.fixture(scope="module")
def seeded(rig):
    """Projeto P com um documento indexado (trechos gravados no Postgres isolado), projeto Q vazio."""
    settings = rig.db_settings()

    async def go():
        async with await Store.open(settings) as store:
            model = await _model(store)
            project, source = await project_with_source(store, "Acervo do roundtrip")
            other, _ = await project_with_source(store, "Projeto vazio")
            request = await store.create_index_request(project.id, "full_load", 1)
            document, job = await eligible_document(store, project.id, source.id, "/pdfs/contrato.pdf")
            await index_texts(store, request.id, document, job, model.id,
                              [("O contrato CPF-2024 define o prazo de entrega.", basis(0)),
                               ("Anexo com a tabela de preços.", basis(1))])
            return project, other, document

    project, other, document = asyncio.run(go())
    return {"project": project, "other": other, "document": document}


def test_8_1_2_and_8_1_3_real_http_roundtrip_matches_the_contract(rig, seeded):
    assert rig.http.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-4-5",
                                                       "local_model": MODEL}).status_code == 200
    availability = rig.http.get("/v1/assistant/availability").json()
    assert availability["state"] == "ready", availability
    scoped = rig.http.post("/v1/conversations", json={"project_id": seeded["project"].id, "title": "Contrato"})
    everywhere = rig.http.post("/v1/conversations", json={})
    assert scoped.status_code == 201 and everywhere.status_code == 201
    seeded["scoped_id"], seeded["all_id"] = scoped.json()["id"], everywhere.json()["id"]
    assert_matches("Conversation", [scoped.json(), everywhere.json()])

    rig.ollama.scripts[:] = search_then_answer()
    frames = rig.ask(seeded["scoped_id"], SENTINEL_QUESTION)
    names = [name for name, _ in frames]
    assert names[0] == "message_started" and names[-1] == "message_final" and names.count("message_final") == 1
    assert set(names) <= {"message_started", "text_delta", "tool_round", "proposal_created", "message_final"}
    keys = _contract_frame_keys()
    for name, data in frames:
        if name in ("message_started", "text_delta", "tool_round"):
            assert set(data) == keys[name], (name, sorted(data))
            if name == "tool_round":
                assert all(set(call) == keys["tool_round[]"] for call in data["calls"])
    streamed = "".join(data["text"] for name, data in frames if name == "text_delta")
    final = frames[-1][1]["message"]
    assert streamed == final["content"] == ANSWER and final["status"] == "completed"
    assert [[c["name"] for c in d["calls"]] for n, d in frames if n == "tool_round"] == [
        ["search_passages", "get_collection_stats"]]
    cites = {c["ref"]: c for c in final["annotations"]["citations"]}
    assert cites[1]["status"] == "verified" and "CPF-2024" in cites[1]["passage"]["text"]
    assert final["annotations"]["unverified_numbers"] == 1  # 4242 não está no acervo
    assert final["cost"]["status"] == "local_zero" and final["provider"] == "ollama"

    rig.ollama.scripts[:] = search_then_answer()
    rig.ask(seeded["all_id"], SENTINEL_QUESTION)

    listed = rig.http.get(f"/v1/conversations/{seeded['scoped_id']}/messages").json()["messages"]
    assert [m["role"] for m in listed] == ["user", "assistant"] and listed[1]["id"] == final["id"]
    assert_matches("Message", [*listed, final], require_all=False)
    conversations = rig.http.get("/v1/conversations").json()["conversations"]
    assert_matches("Conversation", conversations, require_all=False)
    by_id = {c["id"]: c for c in conversations}
    assert by_id[seeded["scoped_id"]]["cost"]["local_zero_messages"] == 1 and by_id[seeded["scoped_id"]]["generating"] is False
    # o pedido ao provedor (servidor falso, no host) só levou a pergunta e as ferramentas de leitura e proposta
    first_request = rig.ollama.chat_bodies[0]
    assert {t["function"]["name"] for t in first_request["tools"]} == {
        "search_passages", "get_collection_stats", "get_neighbor_passage", "propose_action"}
    assert any(SENTINEL_QUESTION in m.get("content", "") for m in first_request["messages"])
    # o log do container nunca guarda pergunta, resposta nem trecho (FR-036)
    logs = rig.st.dc("logs", "--no-color", "api", timeout=60)
    text = logs.stdout + logs.stderr
    assert "pergunta-sentinela" not in text and "CPF-2024" not in text and rig.token not in text


def test_8_1_4_restarting_the_api_over_the_same_database_keeps_list_messages_and_order(rig, seeded):
    before = rig.snapshot()
    assert {seeded["scoped_id"], seeded["all_id"]} <= {c["id"] for c in before["conversations"]}
    restarted = rig.st.dc("restart", "api", timeout=180)
    assert restarted.returncode == 0, rig.st.show(restarted)
    rig.wait_health()
    after = rig.snapshot()
    assert after == before  # SC-005: mesma lista, mesmas mensagens, mesma ordem


def _summary(values: list[float]) -> str:
    ordered = sorted(values)
    p95 = ordered[min(len(ordered) - 1, int(round(0.95 * (len(ordered) - 1))))]
    return (f"n={len(ordered)} mín={ordered[0] * 1000:.1f} ms mediana={statistics.median(ordered) * 1000:.1f} ms "
            f"p95={p95 * 1000:.1f} ms máx={ordered[-1] * 1000:.1f} ms")


def test_8_2_latency_through_the_container_api_and_the_real_database(rig):
    """SC-006 medido na API REAL em container (Postgres real, Docker Desktop entre o host e o container). Imprime os
    valores (`pytest -s`) e reprova se alguma amostra passar das metas fechadas de 500 ms e de 2 s (dec-061,
    checklists/api.md CHK012; tarefa 10.2). Opt-in: só roda com `ARTIGO2MD_STACK=1` na stack isolada."""
    samples, hold = 15, 1.0
    assert rig.http.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-4-5",
                                                       "local_model": MODEL}).status_code == 200
    first_delta: list[float] = []
    for _ in range(samples):
        cid = rig.http.post("/v1/conversations", json={}).json()["id"]
        rig.ollama.scripts[:] = [[ollama_chunk("primeiro ", model=MODEL), hold, ollama_chunk("segundo", model=MODEL),
                                  ollama_done(model=MODEL)]]
        written = len(rig.ollama.write_times)
        arrived = None
        with rig.http.stream("POST", f"/v1/conversations/{cid}/messages", json={"content": "Medição"}) as r:
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event == "text_delta":
                    arrived = time.perf_counter()
                    assert json.loads(line[6:])["text"] == "primeiro "
                    break
        assert arrived is not None
        emitted = rig.ollama.write_times[written][0]
        assert arrived < emitted + hold, "o primeiro pedaço foi represado até o seguinte"
        first_delta.append(arrived - emitted)
    print(f"\n[SC-006 / 8.2.1 container] provedor (Ollama falso no host) -> quadro text_delta no cliente: "
          f"{_summary(first_delta)}")
    assert max(first_delta) <= 0.5, f"SC-006: o primeiro pedaço levou {max(first_delta) * 1000:.1f} ms; a meta é 500 ms"

    interrupted: list[float] = []
    for _ in range(samples):
        cid = rig.http.post("/v1/conversations", json={}).json()["id"]
        rig.ollama.scripts[:] = [[ollama_chunk("parte 1 ", model=MODEL), 20.0, ollama_chunk("nunca chega", model=MODEL),
                                  ollama_done(model=MODEL)]]
        with rig.http.stream("POST", f"/v1/conversations/{cid}/messages", json={"content": "Medição"}) as r:
            event = None
            for line in r.iter_lines():
                if line.startswith("event: "):
                    event = line[7:]
                elif line.startswith("data: ") and event == "text_delta":
                    break
            closed_at = time.perf_counter()
            r.close()
        deadline = time.monotonic() + 15
        while True:
            messages = rig.http.get(f"/v1/conversations/{cid}/messages").json()["messages"]
            if len(messages) == 2 and messages[1]["status"] == "interrupted":
                break
            assert time.monotonic() < deadline, "a resposta não foi gravada como interrupted a tempo"
            time.sleep(0.005)
        interrupted.append(time.perf_counter() - closed_at)  # inclui a leitura de confirmação (uma ida e volta HTTP)
        assert messages[1]["content"] == "parte 1 "
    print(f"\n[SC-006 / 8.2.2 container] desconexão do cliente -> `interrupted` visível por GET (Postgres real): "
          f"{_summary(interrupted)}")
    # a medida inclui uma ida e volta HTTP de confirmação, então é um limite superior do cancelamento
    assert max(interrupted) <= 2.0, f"SC-006: o cancelamento levou {max(interrupted) * 1000:.1f} ms; a meta é 2000 ms"


def test_8_1_4_deleting_a_conversation_and_a_project_has_the_documented_effects(rig, seeded):
    st = rig.st
    extra = rig.http.post("/v1/conversations", json={"project_id": seeded["project"].id, "title": "Descartável"}).json()
    other_scoped = rig.http.post("/v1/conversations", json={"project_id": seeded["other"].id, "title": "Do Q"}).json()
    assert rig.http.delete(f"/v1/conversations/{extra['id']}").status_code == 204  # cenário 4
    assert rig.http.get(f"/v1/conversations/{extra['id']}").status_code == 404
    kept = rig.http.get(f"/v1/conversations/{seeded['scoped_id']}/messages").json()["messages"]
    assert len(kept) == 2  # as mensagens de outra conversa ficam intactas

    # cenário 5: excluir o projeto Q remove só a conversa de escopo Q
    assert rig.http.delete(f"/v1/projects/{seeded['other'].id}").status_code == 204
    assert rig.http.get(f"/v1/conversations/{other_scoped['id']}").status_code == 404
    assert rig.http.get(f"/v1/conversations/{seeded['all_id']}").status_code == 200

    # excluir o projeto P (tem índice: pede a confirmação da trava contra remoção em massa)
    path = f"/v1/projects/{seeded['project'].id}"
    refused = rig.http.delete(path)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "index_removal_confirmation_required"
    data = refused.json()["confirmation"]
    headers = {"X-Index-Removal-Token": data["token"], "X-Index-Removal-Documents": str(data["documents"]),
               "X-Index-Removal-Chunks": str(data["chunks"])}
    assert rig.http.delete(path, headers=headers).status_code == 204
    assert rig.http.get(f"/v1/conversations/{seeded['scoped_id']}").status_code == 404  # escopo P foi junto
    survivors = {c["id"] for c in rig.http.get("/v1/conversations").json()["conversations"]}
    assert seeded["all_id"] in survivors and seeded["scoped_id"] not in survivors
    kept_all = rig.http.get(f"/v1/conversations/{seeded['all_id']}/messages").json()["messages"]
    citation = kept_all[1]["annotations"]["citations"][0]
    assert citation["status"] == "verified" and citation["passage"]["document_state"] == "deleted"
    left = st.psql("SELECT count(*) FROM chat_conversations WHERE project_id IS NOT NULL")
    assert left.returncode == 0 and left.stdout.strip() == "0", st.show(left)
