"""Scenario 10 do quickstart: roundtrip de ponta a ponta com Docling REAL e embed-worker REAL (document-index, 13.1.3).

Só roda com `ARTIGO2MD_STACK=1` E `ARTIGO2MD_SLOW=1` (modelos reais, já no cache; `HF_HUB_OFFLINE=1`: nada é baixado):

    ARTIGO2MD_STACK=1 ARTIGO2MD_SLOW=1 HF_HUB_OFFLINE=1 uv run pytest tests/test_index_real_roundtrip.py

O que é real: o projeto Compose ISOLADO `artigo2md-it-<hex>` (Postgres com pgvector, RabbitMQ e a API em container, imagem de
tag própria; guarda de `tests/stack_isolation.py`, nunca a stack do operador), o `artigo2md worker` (Docling de verdade), o
`artigo2md embed-worker` (modelos de embeddings e de reordenação de verdade) e a API HTTP. O que não entra: provedor de LLM
(não há chamada) e Ollama (o teste passa sem ele).

Desvio deliberado: o embed-worker roda SEM `--test-scope`. A API em container consome a topologia REAL do broker (não há
variável para trocá-la), então um worker de escopo de teste nunca receberia os lotes. Isso é seguro porque o broker é o
ISOLADO deste teste (porta livre, volume próprio, derrubado ao final): nenhuma fila do operador é tocada.

Rede (SC-005): enquanto indexa e busca, os processos do host (worker, embed-worker e filhos) só podem ter conexões com
endereços de loopback; o teste amostra `psutil` durante a espera e falha se achar outro destino.
"""
from __future__ import annotations

import os
import subprocess
import sys
from importlib.util import find_spec

import psutil
import pytest
from test_api_integration import (
    Api,
    Worker,
    add_folder,
    create_project,
    make_pdfs,
    queue_info,
    wait_document,
    wait_for,
)
from test_stack_integration import Stack, launch_stack

pytestmark = [
    pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="usa Docker: defina ARTIGO2MD_STACK=1"),
    pytest.mark.skipif(not os.environ.get("ARTIGO2MD_SLOW"), reason="usa modelos reais: defina ARTIGO2MD_SLOW=1"),
]

EMBED_QUEUE = "artigo2md.index.embed"
INDEX_DEADLINE = 900.0  # segundos: carga dos modelos + indexação de 2 documentos curtos
LOOPBACK = ("127.", "::1", "::ffff:127.")


def assert_loopback_only(pids: list[int]) -> list[str]:
    """Destinos remotos das conexões de cada processo (e filhos); falha se algum não for loopback."""
    seen: list[str] = []
    for pid in pids:
        try:
            proc = psutil.Process(pid)
            procs = [proc, *proc.children(recursive=True)]
        except psutil.NoSuchProcess:
            continue
        for item in procs:
            try:
                connections = item.net_connections(kind="inet")
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            for conn in connections:
                if conn.raddr:
                    seen.append(conn.raddr.ip)
    outside = sorted({ip for ip in seen if not ip.startswith(LOOPBACK)})
    assert not outside, f"conexão fora de 127.0.0.1: {outside}"
    return seen


def assert_index_status_shape(body: dict) -> None:
    assert set(body) >= {"project_id", "embedding_model", "counts", "searchable_chunks", "auto_index",
                         "full_load_confirmed_at", "current_request"}, sorted(body)
    assert set(body["embedding_model"]) == {"name", "revision", "dimension"}
    assert set(body["counts"]) == {"total", "eligible", "indexed", "failed", "pending", "in_progress", "outdated",
                                   "not_eligible", "absent"}
    assert all(isinstance(v, int) for v in body["counts"].values())


def assert_search_shape(body: dict) -> None:
    """Shape de `POST /v1/projects/{id}/search` conforme contracts/http-index.md (chaves snake_case e tipos)."""
    assert set(body) == {"results", "coverage", "keyword", "semantic", "rerank", "warnings"}, sorted(body)
    assert set(body["coverage"]) == {"indexed", "eligible"}
    assert all(isinstance(v, int) for v in body["coverage"].values())
    assert body["keyword"] in ("ok", "unavailable") and body["semantic"] in ("ok", "unavailable")
    assert body["rerank"] in ("ok", "unavailable", "not_requested") and isinstance(body["warnings"], list)
    for item in body["results"]:
        assert set(item) == {"chunk_id", "document_id", "document_name", "page_kind", "page_start", "page_end",
                             "char_start", "char_end", "text", "match", "scores", "reranked", "outdated",
                             "document_absent"}, sorted(item)
        assert item["page_kind"] in ("page", "range", "unknown") and item["match"] in ("semantic", "keyword", "both")
        assert set(item["scores"]) == {"semantic", "keyword", "fused", "rerank"}
        assert all(v is None or isinstance(v, float) for v in item["scores"].values())
        assert isinstance(item["text"], str) and isinstance(item["reranked"], bool)
        assert isinstance(item["outdated"], bool) and isinstance(item["document_absent"], bool)


class EmbedWorker:
    """`artigo2md embed-worker` do host (modelos reais do cache local), apontado para o broker ISOLADO do teste."""

    def __init__(self, stack: Stack) -> None:
        self.stack = stack
        self.process: subprocess.Popen[str] | None = None
        self.log_path = stack.work / "embed-worker.log"

    def start(self) -> None:
        env = {
            **self.stack.env,
            "RABBITMQ_DEFAULT_USER": self.stack.user,
            "RABBITMQ_DEFAULT_PASS": self.stack.password,
            "ARTIGO2MD_RABBITMQ_PORT": str(self.stack.ports["ARTIGO2MD_RABBITMQ_PORT"]),
            "HF_HUB_OFFLINE": "1",
            "PYTHONUNBUFFERED": "1",
        }
        code = ("import sys; from artigo2md.cli import main; "
                "sys.exit(main(['embed-worker', '--min-free-memory', '0', '--retry-delay', '3']))")
        log = open(self.log_path, "ab")
        self.process = subprocess.Popen([sys.executable, "-c", code], env=env, cwd=self.stack.work, stdout=log,
                                        stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True)

    def tail(self, size: int = 1500) -> str:
        try:
            return self.stack._scrub(self.log_path.read_text(errors="replace")[-size:])
        except OSError:
            return ""

    def stop(self) -> None:
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=90)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=30)
        self.process = None


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    if find_spec("sentence_transformers") is None:
        pytest.skip("o extra `embeddings` não está instalado (uv sync --extra embeddings)")
    with launch_stack(tmp_path_factory) as st:
        up = st.dc("up", "--detach", "--wait", "--wait-timeout", "180", "--no-build", "--pull", "never")
        assert up.returncode == 0, st.show(up)
        yield st


def test_scenario_10_real_roundtrip_converts_indexes_and_searches_with_the_real_api(stack: Stack):
    api = Api(stack)
    conversion, embed = Worker(stack), EmbedWorker(stack)
    pids: list[int] = []
    try:
        conversion.start(workers=1)
        embed.start()
        pids += [conversion.process.pid, embed.process.pid]
        wait_for(lambda: queue_info(stack, EMBED_QUEUE)["consumers"] >= 1 or embed.process.poll() is not None,
                 INDEX_DEADLINE, 2.0, "embed-worker consumindo a fila de lotes")
        assert embed.process.poll() is None, f"o embed-worker terminou: {embed.tail()}"

        folder = stack.work / "pdfs-s10"
        pdfs = make_pdfs(folder, 2, "s10")
        project = create_project(api, "Scenario 10")
        created = add_folder(api, project["id"], folder, pdfs)["documents"]["created"]
        for document in created:
            job = api.ok(api.post(f"/v1/documents/{document['id']}/jobs", {"engine": "auto"}), 202)
            assert job["id"]
        for document in created:
            wait_document(api, document["id"])  # conversão real (Docling) até `succeeded`

        pid = project["id"]
        sample = api.ok(api.post(f"/v1/projects/{pid}/index/sample", {}), 202)
        assert sample["kind"] == "sample" and sample["document_count"] >= 1

        def indexed() -> dict | None:
            assert embed.process.poll() is None, f"o embed-worker terminou: {embed.tail()}"
            assert_loopback_only(pids)
            status = api.ok(api.get(f"/v1/projects/{pid}/index"), 200)
            return status if status["current_request"] is None and status["counts"]["indexed"] >= 1 else None

        status = wait_for(indexed, INDEX_DEADLINE, 3.0, "índice com documentos `indexed`")
        assert_index_status_shape(status)
        assert status["searchable_chunks"] >= 1 and status["counts"]["failed"] == 0, status

        found = api.ok(api.post(f"/v1/projects/{pid}/search",
                                {"query": "randomized trial with 120 participants", "limit": 5}), 200)
        assert_search_shape(found)
        assert found["semantic"] == "ok" and found["rerank"] == "ok", (found["semantic"], found["rerank"], found["warnings"])
        assert found["keyword"] == "ok" and found["results"], found
        assert found["coverage"]["indexed"] >= 1 and found["coverage"]["eligible"] >= found["coverage"]["indexed"]
        assert any("participants" in item["text"] for item in found["results"])
        assert all(item["page_kind"] in ("page", "range", "unknown") for item in found["results"])
        assert_loopback_only(pids)
    finally:
        embed.stop()
        conversion.stop()
