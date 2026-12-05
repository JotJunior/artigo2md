"""Ponta a ponta do índice com Postgres (pgvector) e RabbitMQ REAIS, só em stack ISOLADA (document-index, tarefa 13.1;
FR-034, SC-012; quickstart.md, Scenario 10 e os cenários de 1 a 7).

COMANDO EXATO (a stack isolada é de quem roda; as credenciais ficam num arquivo de ambiente modo 600 FORA do repositório):

    ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 ARTIGO2MD_STACK_ENV=<arquivo de ambiente isolado> \\
        uv run pytest tests/test_index_stack_integration.py

CONDIÇÃO DE SKIP: sem `ARTIGO2MD_STACK` (ou sem `ARTIGO2MD_DB_TESTS=1`) o módulo inteiro é pulado, com motivo em
português. Com as duas variáveis, `ARTIGO2MD_STACK_ENV` é obrigatório e é RECUSADO (falha, sem conectar) se apontar para
as portas da stack real do operador (Postgres 5432, RabbitMQ 5672, API 8778).

O QUE É REAL: o Postgres (banco `artigo2md_test_<16 hex>` criado e apagado aqui, marcado `scope = 'test'`), o RabbitMQ
(topologia do escopo de teste `artigo2md.test.<token>.*`, apagada ao final), a API (`create_app` com publicadora,
consumidora, cliente RPC e varredura de prazo reais) e o `EmbedService` do worker de embeddings (o serviço de verdade,
em thread). O QUE É FALSO: só a inferência (`FakeChild`/`FakeEmbedder`, determinístico e sem modelo) e a conversão (o
resultado de cada documento é gravado pelo store, como o worker de conversão o faria; o Docling real não entra aqui).

Desvio deliberado e único: a API só serve um índice marcado `real` (FR-033, `require_real_index`). Aqui o banco é de
teste, então a dependência é trocada por uma que não recusa (`dependency_overrides`); a recusa em si é coberta por
tests/test_api_index_scope.py e tests/test_index_scope_integration.py. Nenhum nome de fila real é tocado: o teste confere
que as filas reais continuam sem mensagens novas.
"""
from __future__ import annotations

import asyncio
import os
import secrets
import socket
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
import store_db
from fake_embedder import FakeChild, FakeEmbedder
from fastapi.testclient import TestClient

from artigo2md.api.app import create_app
from artigo2md.api.deps import require_real_index
from artigo2md.api.settings import ApiSettings
from artigo2md.embedding import service as embed_service
from artigo2md.embedding import topology as index_topology
from artigo2md.embedding.contract import ModelRef
from artigo2md.embedding.settings import EmbedSettings
from artigo2md.jobqueue import amqp
from artigo2md.jobqueue.memory import MemoryGate
from artigo2md.jobqueue.settings import Credentials
from artigo2md.store import Store, apply_migrations
from artigo2md.store.models import PageMapEntryRecord, PageMapRecord, QualityRecord

pytestmark = [
    store_db.requires_db,
    pytest.mark.skipif(
        not os.environ.get("ARTIGO2MD_STACK"),
        reason="exige a stack ISOLADA no ar: defina ARTIGO2MD_STACK=1 (ver o docstring do módulo)",
    ),
]

OPERATOR_PORTS = {"ARTIGO2MD_POSTGRES_PORT": "5432", "ARTIGO2MD_RABBITMQ_PORT": "5672", "ARTIGO2MD_API_PORT": "8778"}
HOST = "/Users/teste/dados"  # caminho "do computador" que a API traduz para a pasta de dados temporária
QUALITY = QualityRecord(90.0, True, 1, 1, 1200.0, ())
REAL_TOPOLOGY = index_topology.REAL  # capturada no import: o teste troca `REAL` pelo escopo de teste durante a execução
FAKE_MODEL = ModelRef("fake-org/fake-embedder", "a" * 40, 768)
FAKE_RERANKER = ModelRef("fake-org/fake-reranker", "b" * 40)
RARE = "zqxsiglararo"  # só aparece na página 3 do primeiro documento
TOKEN, DOCS, CHUNKS = "X-Index-Removal-Token", "X-Index-Removal-Documents", "X-Index-Removal-Chunks"


def _read_env_file(path: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip()
    return values


def _isolated_values() -> dict[str, str]:
    """Valores do arquivo de ambiente isolado; falha ANTES de qualquer conexão se ele apontar para a stack do operador."""
    path = os.environ.get("ARTIGO2MD_STACK_ENV", "").strip()
    if not path:
        pytest.fail("Defina ARTIGO2MD_STACK_ENV com o arquivo de ambiente da stack ISOLADA (nunca a real).", pytrace=False)
    values = _read_env_file(path)
    for var, operator_port in OPERATOR_PORTS.items():
        if not values.get(var) and var != "ARTIGO2MD_API_PORT":
            pytest.fail(f"{var} não está no arquivo de ambiente isolado.", pytrace=False)
        if values.get(var) == operator_port:
            pytest.fail(f"Recusado: {var}={operator_port} é a porta da stack real do operador.", pytrace=False)
    return values


def _wait(predicate, timeout: float = 60.0, interval: float = 0.2):
    end = time.monotonic() + timeout
    last = None
    while time.monotonic() < end:
        last = predicate()
        if last:
            return last
        time.sleep(interval)
    raise AssertionError(f"condição não atingida em {timeout:.0f} s (último valor: {last!r})")


class Rig:
    """Tudo o que os testes do módulo compartilham: banco, broker de teste, worker, API e um projeto com 3 documentos."""

    def __init__(self) -> None:
        self.values = _isolated_values()
        self.token = "it" + secrets.token_hex(5)
        self.topology = index_topology.scoped_test_topology(self.token)
        self.embedder = FakeEmbedder(model=FAKE_MODEL, reranker=FAKE_RERANKER)
        self.mount: Path | None = None
        self.settings = None
        self.client: TestClient | None = None
        self.service: embed_service.EmbedService | None = None
        self.thread: threading.Thread | None = None
        self.project_id = 0
        self.doc_ids: list[int] = []
        self.db_name = ""
        self.real_depths_before: dict[str, int] = {}
        self.connections: list = []

    def broker_settings(self):
        values = self.values
        credentials = Credentials(values["RABBITMQ_DEFAULT_USER"], values["RABBITMQ_DEFAULT_PASS"], "arquivo")
        return SimpleNamespace(host="127.0.0.1", port=int(values["ARTIGO2MD_RABBITMQ_PORT"]), credentials=credentials)

    def api_env(self, database: str, mount: Path) -> dict[str, str]:
        values = self.values
        return {
            "ARTIGO2MD_DATA_DIR_HOST": HOST, "ARTIGO2MD_DATA_DIR_MOUNT": str(mount),
            "ARTIGO2MD_POSTGRES_HOST": "127.0.0.1", "ARTIGO2MD_POSTGRES_PORT": values["ARTIGO2MD_POSTGRES_PORT"],
            "POSTGRES_USER": values["POSTGRES_USER"], "POSTGRES_PASSWORD": values["POSTGRES_PASSWORD"],
            "POSTGRES_DB": database,
            "ARTIGO2MD_RABBITMQ_HOST": "127.0.0.1", "ARTIGO2MD_RABBITMQ_PORT": values["ARTIGO2MD_RABBITMQ_PORT"],
            "RABBITMQ_DEFAULT_USER": values["RABBITMQ_DEFAULT_USER"],
            "RABBITMQ_DEFAULT_PASS": values["RABBITMQ_DEFAULT_PASS"],
            "ARTIGO2MD_EMBEDDING_MODEL": FAKE_MODEL.name, "ARTIGO2MD_EMBEDDING_REVISION": FAKE_MODEL.revision,
            "ARTIGO2MD_RERANKER_MODEL": FAKE_RERANKER.name, "ARTIGO2MD_RERANKER_REVISION": FAKE_RERANKER.revision,
            "ARTIGO2MD_SEARCH_RPC_TIMEOUT": "10",
        }

    async def seed_documents(self, store, mount: Path) -> None:
        project = await store.create_project("Acervo de ponta a ponta")
        source = await store.add_source(project.id, "folder", "in_place", "/pdfs")
        self.project_id = project.id
        (mount / "saida").mkdir(exist_ok=True)
        for number in range(3):
            pages = [f"Documento {number} página {page} sobre redes neurais e aprendizado." for page in (1, 2, 3, 4)]
            if number == 0:
                pages[2] = f"Documento 0 página 3 cita a sigla {RARE} uma única vez."
            markdown, entries = "", []
            for page, body in enumerate(pages, 1):
                markdown += f"<!-- artigo2md:page={page} -->\n"
                start = len(markdown)
                markdown += body
                entries.append(PageMapEntryRecord(start, len(markdown), (page,), "content", "engine"))
                markdown += "\n"
            name = f"doc{number}"
            (mount / "saida" / f"{name}.md").write_bytes(markdown.encode("utf-8"))
            document, _ = await store.add_document(project.id, source.id, f"/pdfs/{name}.pdf")
            job = await store.create_job(document.id, "auto")
            await store.start_job(job.id)
            await store.complete_job(job.id, f"{HOST}/saida/{name}.md", "docling", QUALITY, "ok",
                                     page_map=PageMapRecord("present", 4, tuple(entries), (), ()))
            self.doc_ids.append(document.id)

    def start(self, tmp_dir: Path, *, thread_worker: bool = True) -> None:
        base = store_db_settings(self.values)
        self.db_name = store_db.new_test_db_name()
        asyncio.run(store_db.create_database(base, self.db_name))
        test_settings = store_db.settings_for(base, self.db_name)
        asyncio.run(apply_migrations(test_settings))
        asyncio.run(store_db.prepare_test_index(test_settings))  # marca `scope = 'test'`
        self.mount = tmp_dir / "mount"
        self.mount.mkdir()

        async def seed():
            async with await Store.open(test_settings) as store:
                scope = await store.get_index_scope()
                assert scope.scope == "test"
                await self.seed_documents(store, self.mount)

        asyncio.run(seed())
        # Fila reais: profundidade ANTES (o worker real do operador/estado da stack isolada não pode mudar por causa daqui).
        connection = amqp.open_connection(self.broker_settings())
        try:
            channel = connection.channel()
            index_topology.declare(channel, REAL_TOPOLOGY)  # só na stack ISOLADA; só para conferir profundidade
            self.real_depths_before = {q.name: _depth(connection, q.name) for q in REAL_TOPOLOGY.queues}
        finally:
            connection.close()
        self.settings = ApiSettings.from_env(self.api_env(self.db_name, self.mount), tmp_dir)
        assert self.settings.db is not None and self.settings.broker is not None, self.settings.warnings
        if thread_worker:
            self.start_thread_worker()
        self._patched = pytest.MonkeyPatch()
        real_connect = socket.socket.connect
        self.connections = connections = []  # todo `connect` do processo durante o teste (13.3.1, SC-005)

        def recording_connect(sock, address):
            connections.append(address)
            return real_connect(sock, address)

        self._patched.setattr(socket.socket, "connect", recording_connect)
        self._patched.setattr(index_topology, "REAL", self.topology)  # a API usa só o escopo de teste neste processo
        app = create_app(self.settings)
        app.dependency_overrides[require_real_index] = lambda: None  # desvio deliberado (docstring do módulo)
        self.client = TestClient(app, base_url="http://127.0.0.1")
        self.client.__enter__()
        _wait(lambda: self.client.get("/v1/status").json().get("broker", {}).get("connected", True), 30)

    def start_thread_worker(self) -> None:
        """Worker de embeddings: o `EmbedService` real, em thread, no escopo de teste, com o filho falso."""
        values = self.values
        embed_settings = EmbedSettings(
            port=int(values["ARTIGO2MD_RABBITMQ_PORT"]),
            credentials=Credentials(values["RABBITMQ_DEFAULT_USER"], values["RABBITMQ_DEFAULT_PASS"], "arquivo"),
            min_free_memory_mb=0, retry_delay=0.3, max_attempts=3, test_scope=self.token,
        )
        self.service = embed_service.EmbedService(
            embed_settings, FakeChild(self.embedder), gate=MemoryGate(0), log=lambda message: None, poll_interval=0.05
        )
        self.thread = threading.Thread(target=self.service.run, kwargs={"install_signals": False}, daemon=True)
        self.thread.start()
        _wait(lambda: self.service.state == embed_service.READY, 30)

    def stop(self) -> None:
        errors: list[str] = []
        try:
            if self.client is not None:
                self.client.__exit__(None, None, None)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"api: {type(exc).__name__}")
        if getattr(self, "_patched", None) is not None:
            self._patched.undo()
        if self.service is not None:
            self.service.request_stop()
        if self.thread is not None:
            self.thread.join(timeout=20)
            if self.thread.is_alive():
                errors.append("worker não encerrou")
        try:
            connection = amqp.open_connection(self.broker_settings())
            try:
                channel = connection.channel()
                for queue in (q.name for q in self.topology.queues):
                    assert queue.startswith(f"{index_topology.TEST_PREFIX}{self.token}.")  # só apaga o de teste
                    channel.queue_delete(queue)
                for exchange in (e.name for e in self.topology.exchanges):
                    assert exchange.startswith(f"{index_topology.TEST_PREFIX}{self.token}.")
                    channel.exchange_delete(exchange)
            finally:
                connection.close()
        except Exception as exc:  # noqa: BLE001
            errors.append(f"broker: {type(exc).__name__}")
        if self.db_name:
            try:
                asyncio.run(store_db.drop_database(store_db_settings(self.values), self.db_name))
            except Exception as exc:  # noqa: BLE001
                errors.append(f"banco: {type(exc).__name__}")
        assert not errors, errors


def store_db_settings(values: dict[str, str]):
    from artigo2md.store import DbSettings

    base = DbSettings.from_env({"ARTIGO2MD_STACK_ENV": os.environ["ARTIGO2MD_STACK_ENV"],
                                "ARTIGO2MD_POSTGRES_HOST": "127.0.0.1"}, Path("/nonexistent-cwd-for-tests"))
    assert str(base.port) == values["ARTIGO2MD_POSTGRES_PORT"] and str(base.port) != OPERATOR_PORTS[
        "ARTIGO2MD_POSTGRES_PORT"], "o banco configurado não é o da stack isolada"
    return base


def _depth(connection, queue: str) -> int:
    channel = connection.channel()
    try:
        return channel.queue_declare(queue=queue, passive=True).method.message_count
    finally:
        if channel.is_open:
            channel.close()


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    instance = Rig()
    try:
        instance.start(tmp_path_factory.mktemp("index-stack"))
        yield instance
    finally:
        instance.stop()


def _documents(rig: Rig) -> dict[int, dict]:
    reply = rig.client.get(f"/v1/projects/{rig.project_id}/index/documents")
    assert reply.status_code == 200, reply.text
    return {item["document_id"]: item for item in reply.json()["documents"]}


def _all_in(rig: Rig, state: str) -> bool:
    docs = _documents(rig)
    return len(docs) == 3 and all(item["state"] == state for item in docs.values())


# ── os passos, na ordem do arquivo (compartilham a mesma infraestrutura) ─────────────────────────────────────────────
def test_01_sample_with_a_failing_generator_fails_every_document_in_portuguese_and_counts_none_as_indexed(rig):
    rig.embedder.fail("error", times=None, ops=("batch",))
    reply = rig.client.post(f"/v1/projects/{rig.project_id}/index/sample")
    assert reply.status_code == 202, reply.text
    assert reply.json()["document_count"] == 3  # 3 aptos <= 5: a amostra é a carga completa
    _wait(lambda: _all_in(rig, "failed"))
    docs = _documents(rig)
    for item in docs.values():
        assert item["chunk_count"] == 0 and item["message"] and "falh" in item["message"].lower()
    status = rig.client.get(f"/v1/projects/{rig.project_id}/index")
    assert status.status_code == 200
    assert rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE}).json()["results"] == []


def test_02_retry_after_the_generator_recovers_indexes_every_document_page_by_page(rig):
    rig.embedder.clear_failures()
    reply = rig.client.post(f"/v1/projects/{rig.project_id}/index/retry")
    assert reply.status_code == 202, reply.text
    assert reply.json()["document_count"] == 3
    _wait(lambda: _all_in(rig, "indexed"))
    again = rig.client.post(f"/v1/projects/{rig.project_id}/index/retry")
    assert again.status_code in (200, 202, 409)  # nada mais falhado: sem trabalho novo
    for item in _documents(rig).values():
        assert item["chunk_count"] >= 4  # ao menos um trecho por página (nenhum trecho cruza página)


def test_03_search_finds_the_rare_acronym_on_page_3_and_reports_the_real_shape(rig):
    reply = rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["semantic"] == "ok" and body["keyword"] == "ok", body.get("warnings")
    assert body["coverage"] == {"indexed": 3, "eligible": 3}
    # A ordem entre os resultados depende dos vetores falsos (aleatórios para o sentido): o que o teste garante é que o
    # trecho com a sigla veio, na página 3 do primeiro documento, por palavra exata.
    hits = [r for r in body["results"] if RARE in r["text"]]
    assert len(hits) == 1
    first = hits[0]
    assert first["page_start"] == 3 and first["page_end"] == 3 and first["match"] in ("keyword", "both")
    assert first["document_id"] == rig.doc_ids[0]
    assert body["results"] and all(isinstance(r["scores"], dict) for r in body["results"])
    assert any(r["reranked"] is True for r in body["results"]) and body["rerank"] == "ok"


def test_04_search_without_the_embedding_worker_degrades_to_exact_words_with_a_warning(rig):
    rig.service.request_stop()
    rig.thread.join(timeout=20)
    assert not rig.thread.is_alive()
    reply = rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE})
    assert reply.status_code == 200, reply.text
    body = reply.json()
    assert body["semantic"] == "unavailable" and body["warnings"], body
    assert body["results"] and all(r["match"] == "keyword" for r in body["results"])
    assert all(r["scores"]["semantic"] is None for r in body["results"])


def test_05_rebuild_asks_confirmation_then_removes_and_the_index_is_rebuilt_by_a_new_worker(rig):
    # novo worker (o anterior foi parado no passo 4)
    values = rig.values
    settings = EmbedSettings(
        port=int(values["ARTIGO2MD_RABBITMQ_PORT"]),
        credentials=Credentials(values["RABBITMQ_DEFAULT_USER"], values["RABBITMQ_DEFAULT_PASS"], "arquivo"),
        min_free_memory_mb=0, retry_delay=0.3, max_attempts=3, test_scope=rig.token,
    )
    rig.service = embed_service.EmbedService(settings, FakeChild(rig.embedder), gate=MemoryGate(0),
                                             log=lambda message: None, poll_interval=0.05)
    rig.thread = threading.Thread(target=rig.service.run, kwargs={"install_signals": False}, daemon=True)
    rig.thread.start()
    _wait(lambda: rig.service.state == embed_service.READY, 30)
    path = f"/v1/projects/{rig.project_id}/index/rebuild"
    refused = rig.client.post(path)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "index_removal_confirmation_required"
    data = refused.json()["confirmation"]
    assert _all_in(rig, "indexed")  # a recusa não mexeu em nada
    headers = {TOKEN: data["token"], DOCS: str(data["documents"]), CHUNKS: str(data["chunks"])}
    accepted = rig.client.post(path, headers=headers)
    assert accepted.status_code == 202, accepted.text
    _wait(lambda: _all_in(rig, "indexed"))
    found = rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE}).json()
    assert found["semantic"] == "ok" and any(r["page_start"] == 3 and RARE in r["text"] for r in found["results"])


def test_06_clearing_the_index_asks_confirmation_and_then_empties_it_keeping_the_documents(rig):
    path = f"/v1/projects/{rig.project_id}/index"
    refused = rig.client.delete(path)
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "index_removal_confirmation_required"
    data = refused.json()["confirmation"]
    assert data["documents"] == 3
    assert _all_in(rig, "indexed")
    headers = {TOKEN: data["token"], DOCS: str(data["documents"]), CHUNKS: str(data["chunks"])}
    assert rig.client.delete(path, headers=headers).status_code == 204
    # índice já vazio: não há o que remover, então repetir o pedido não exige confirmação (tests/test_api_index_delete.py,
    # `test_empty_index_deletes_without_confirmation...`); o reuso do token com índice cheio é do teste da trava (7.4).
    assert rig.client.delete(path).status_code == 204
    docs = _documents(rig)
    assert len(docs) == 3 and all(item["chunk_count"] == 0 and item["state"] != "indexed" for item in docs.values())
    assert rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE}).json()["results"] == []


def test_07_the_real_queues_were_never_touched_and_no_batch_is_left_behind(rig):
    connection = amqp.open_connection(rig.broker_settings())
    try:
        after = {q.name: _depth(connection, q.name) for q in REAL_TOPOLOGY.queues}
        assert after == rig.real_depths_before, (rig.real_depths_before, after)
        assert _depth(connection, rig.topology.queue_embed) == 0
        assert _depth(connection, rig.topology.queue_events) == 0
    finally:
        connection.close()


def test_08_every_connection_made_during_indexing_and_search_went_to_loopback(rig):
    """SC-005: zero conexões fora de 127.0.0.1 (guarda de rede do conftest fica desligado com `ARTIGO2MD_STACK`)."""
    assert rig.connections, "nenhuma conexão registrada: o registro não está funcionando"
    ports = {a[1] for a in rig.connections if isinstance(a, tuple)}
    outside = [a for a in rig.connections if isinstance(a, tuple) and a[0] not in ("127.0.0.1", "::1", "localhost")]
    assert outside == [], outside
    assert ports <= {int(rig.values["ARTIGO2MD_POSTGRES_PORT"]), int(rig.values["ARTIGO2MD_RABBITMQ_PORT"])}, ports
    assert 11434 not in ports  # nenhuma tentativa de alcançar o Ollama
