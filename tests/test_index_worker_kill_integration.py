"""Queda REAL do processo do worker de embeddings no meio da indexação (document-index, tarefa 13.2.3; SC-004;
quickstart.md, Scenario 5). Só com `ARTIGO2MD_STACK=1` + `ARTIGO2MD_DB_TESTS=1` + `ARTIGO2MD_STACK_ENV` da stack ISOLADA.

COMANDO:  ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 ARTIGO2MD_STACK_ENV=<env isolado> \\
              uv run pytest tests/test_index_worker_kill_integration.py

O worker (`tests/embed_worker_subprocess.py`, o `EmbedService` real com inferência falsa) roda como PROCESSO PRÓPRIO,
iniciado por este teste; só o PID que o próprio teste capturou (`Popen.pid`) recebe `SIGKILL`. Nunca `pkill`/`killall`
por nome, nunca processo de outra origem. Depois da queda, o broker devolve à fila a mensagem não confirmada; um segundo
worker a entrega. Invariante (SC-004): indexados do status = documentos com todos os trechos gravados, sem duplicata.
"""
from __future__ import annotations

import asyncio
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
import store_db
from test_index_stack_integration import (
    FAKE_MODEL,
    FAKE_RERANKER,
    RARE,
    Rig,
    _all_in,
    _documents,
    _wait,
)

pytestmark = [
    store_db.requires_db,
    pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="exige a stack ISOLADA: defina ARTIGO2MD_STACK=1"),
]

SCRIPT = Path(__file__).resolve().parent / "embed_worker_subprocess.py"
BATCH_DELAY = 1.5


class Child:
    """Um worker em processo próprio; guarda o PID capturado e só ele é sinalizado."""

    def __init__(self, rig: Rig, delay: float) -> None:
        values = rig.values
        env = {
            "PATH": os.environ.get("PATH", ""), "HOME": os.environ.get("HOME", ""),
            "ARTIGO2MD_RABBITMQ_PORT": values["ARTIGO2MD_RABBITMQ_PORT"],
            "RABBITMQ_DEFAULT_USER": values["RABBITMQ_DEFAULT_USER"],
            "RABBITMQ_DEFAULT_PASS": values["RABBITMQ_DEFAULT_PASS"],
            "EMBED_TEST_SCOPE": rig.token, "EMBED_BATCH_DELAY": str(delay),
            "EMBED_MODEL_NAME": FAKE_MODEL.name, "EMBED_MODEL_REVISION": FAKE_MODEL.revision,
            "EMBED_RERANKER_NAME": FAKE_RERANKER.name, "EMBED_RERANKER_REVISION": FAKE_RERANKER.revision,
        }
        self.process = subprocess.Popen(
            [sys.executable, str(SCRIPT)], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, cwd=str(Path(__file__).resolve().parent.parent),
        )
        self.pid = self.process.pid
        assert self.process.stdout.readline().strip() == "pronto"

    def kill(self) -> None:
        assert self.process.poll() is None, "o worker já tinha terminado antes da queda"
        os.kill(self.pid, signal.SIGKILL)  # SÓ o PID capturado deste Popen
        assert self.process.wait(timeout=15) == -signal.SIGKILL

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=15)
            except subprocess.TimeoutExpired:
                os.kill(self.pid, signal.SIGKILL)
                self.process.wait(timeout=15)


@pytest.fixture(scope="module")
def rig(tmp_path_factory):
    instance = Rig()
    try:
        instance.start(tmp_path_factory.mktemp("index-kill"), thread_worker=False)
        yield instance
    finally:
        instance.stop()


async def _scalar(rig: Rig, sql: str) -> int:
    base = store_db_settings_for(rig)
    connection = await store_db._connect(base, rig.db_name)
    try:
        return await connection.fetchval(sql)
    finally:
        await connection.close()


def store_db_settings_for(rig: Rig):
    from test_index_stack_integration import store_db_settings

    return store_db_settings(rig.values)


def test_killing_the_worker_process_midway_then_a_new_worker_finishes_without_duplicates_or_false_indexed(rig):
    children: list[Child] = []
    try:
        first = Child(rig, BATCH_DELAY)
        children.append(first)
        reply = rig.client.post(f"/v1/projects/{rig.project_id}/index/sample")
        assert reply.status_code == 202, reply.text
        # espera o primeiro documento fechar (lote lento) e mata o processo com os outros ainda em curso
        _wait(lambda: any(d["state"] == "indexed" for d in _documents(rig).values()), 30)
        first.kill()
        after_kill = _documents(rig)
        indexed_now = [d for d in after_kill.values() if d["state"] == "indexed"]
        assert 1 <= len(indexed_now) < 3, after_kill  # morreu no meio: nem todos fecharam
        assert all(d["chunk_count"] >= 4 for d in indexed_now)
        assert all(d["chunk_count"] == 0 for d in after_kill.values() if d["state"] != "indexed")  # nada pela metade
        status = rig.client.get(f"/v1/projects/{rig.project_id}/index").json()
        assert status["counts"]["indexed"] == len(indexed_now)

        second = Child(rig, 0.0)  # worker novo, sem lentidão
        children.append(second)
        _wait(lambda: _all_in(rig, "indexed"), 60)
        listing = _documents(rig)
        total = sum(d["chunk_count"] for d in listing.values())
        assert rig.client.get(f"/v1/projects/{rig.project_id}/index").json()["counts"]["indexed"] == 3
        duplicated = asyncio.run(_scalar(
            rig, "SELECT count(*) FROM (SELECT run_id, ordinal FROM chunks GROUP BY run_id, ordinal HAVING count(*) > 1) t"))
        assert duplicated == 0
        # cada trecho da run ativa tem vetor; a soma por documento bate com o que está no banco
        with_vector = asyncio.run(_scalar(rig, "SELECT count(*) FROM chunks WHERE embedding IS NOT NULL"))
        assert with_vector == total
        hits = [r for r in rig.client.post(f"/v1/projects/{rig.project_id}/search", json={"query": RARE}).json()["results"]
                if RARE in r["text"]]
        assert len(hits) == 1  # a sigla aparece uma só vez: nada duplicado pela reentrega
    finally:
        for child in children:
            child.stop()
        assert all(child.process.poll() is not None for child in children), "worker iniciado por este teste ainda vivo"
