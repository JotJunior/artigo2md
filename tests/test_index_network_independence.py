"""Rede e independência do Ollama no índice e na busca (document-index, tarefa 13.3; FR-038, SC-005).

- 13.3.1: indexar, buscar, ver o status e repetir falhas, tudo sob o guarda de rede (`tests/network_guard.py`): ZERO
  tentativas de conexão (nem loopback: o fluxo usa só o armazenamento e o corretor falsos). O guarda automático do
  `conftest.py` (só loopback) continua ativo no resto da suíte; com a stack isolada, o teste ponta a ponta
  (tests/test_index_stack_integration.py) registra cada `connect` e afirma que todos foram a 127.0.0.1.
- 13.3.2: o mesmo fluxo com o Ollama inalcançável de propósito (porta apontada para um número sem servidor e nenhum
  nome resolvível): passa igual, sem nenhuma tentativa de alcançá-lo.
- 13.3.3: nenhuma variável, host ou porta do Ollama é lida ou citada pelos caminhos NOVOS do índice (código-fonte e,
  em execução, as leituras do ambiente feitas por configuração do índice e pelo fluxo completo).
"""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

import pytest
from network_guard import network_guard
from test_api_index_sample import add_documents, client_for, finish_runs
from test_index_service import World

from artigo2md.api import settings as api_settings

ROOT = Path(__file__).resolve().parent.parent / "src" / "artigo2md"
# Os caminhos novos da feature (o código novo; `llm/`, `api/settings.py` da assistente e `api/routes/assistant.py` não são).
NEW_PATHS = (
    ROOT / "embedding", ROOT / "indexing",
    ROOT / "api" / "index_actions.py", ROOT / "api" / "index_broker.py", ROOT / "api" / "index_consumer.py",
    ROOT / "api" / "index_service.py", ROOT / "api" / "index_support.py", ROOT / "api" / "removal_guard.py",
    ROOT / "api" / "rpc.py", ROOT / "api" / "search_service.py",
    ROOT / "api" / "routes" / "index.py", ROOT / "api" / "routes" / "search.py",
    ROOT / "store" / "migrations" / "0005_document_index.sql",
)
FORBIDDEN = re.compile(r"ollama|11434|host\.docker\.internal", re.IGNORECASE)


@pytest.fixture()
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


def full_flow(world: World) -> None:
    """Amostra, indexação (o papel do worker é do teste), busca, status, falha e retry, sem rede."""
    add_documents(world, 4)
    with client_for(world) as client:
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample")
        assert sample.status_code == 202, sample.text
        sampled = sorted({r.document_id for r in world.store._state.index_runs.values()})
        finish_runs(world, sample.json()["request_id"], fail={sampled[0]})
        listing = client.get(f"/v1/projects/{world.project.id}/index/documents").json()["documents"]
        assert {d["state"] for d in listing} == {"indexed", "failed"}
        assert client.get(f"/v1/projects/{world.project.id}/index").status_code == 200
        found = client.post(f"/v1/projects/{world.project.id}/search", json={"query": "redes"})
        assert found.status_code == 200 and found.json()["results"]
        retry = client.post(f"/v1/projects/{world.project.id}/index/retry")
        assert retry.status_code == 202
        finish_runs(world, retry.json()["request_id"])
        assert {d["state"] for d in client.get(f"/v1/projects/{world.project.id}/index/documents").json()["documents"]} == {"indexed"}


@pytest.mark.parametrize("ollama_unreachable", [False, True], ids=["sem-configuracao", "ollama-inalcancavel"])
def test_indexing_and_search_open_zero_connections_even_with_ollama_unreachable(world, monkeypatch, ollama_unreachable):
    if ollama_unreachable:
        monkeypatch.setenv("ARTIGO2MD_OLLAMA_PORT", "1")  # porta sem servidor; o host (host.docker.internal) nem resolve aqui
    else:
        monkeypatch.delenv("ARTIGO2MD_OLLAMA_PORT", raising=False)
    with network_guard() as guard:  # `expected` vazio: nenhuma tentativa é aceita
        full_flow(world)
    guard.assert_no_connection()
    assert guard.attempts == []


class _EnvSpy(Mapping):
    """Ambiente que registra cada chave consultada (leitura por `get`, `[]`, `in` ou iteração)."""

    def __init__(self, base: Mapping[str, str]) -> None:
        self._base = dict(base)
        self.read: list[str] = []

    def __getitem__(self, key):
        self.read.append(str(key))
        return self._base[key]

    def get(self, key, default=None):
        self.read.append(str(key))
        return self._base.get(key, default)

    def __contains__(self, key):
        self.read.append(str(key))
        return key in self._base

    def __iter__(self):
        return iter(self._base)

    def __len__(self):
        return len(self._base)


def test_index_configuration_never_reads_an_ollama_variable():
    env = _EnvSpy({"ARTIGO2MD_OLLAMA_PORT": "9999", "ARTIGO2MD_EMBEDDING_MODEL": "org/modelo",
                   "ARTIGO2MD_EMBEDDING_REVISION": "a" * 40})
    config = api_settings._load_index(env, [])
    assert config.embedding_model == "org/modelo"  # a leitura de verdade aconteceu...
    assert env.read and not [k for k in env.read if "OLLAMA" in k.upper()]  # ...e nenhuma foi do Ollama


def test_the_whole_index_flow_never_reads_the_environment_for_ollama(world):
    real = os.environ
    spy = _EnvSpy(real)
    os.environ = spy  # type: ignore[assignment]  # trocado SÓ durante o fluxo e restaurado antes de qualquer teardown
    try:
        with network_guard() as guard:
            full_flow(world)
    finally:
        os.environ = real
    guard.assert_no_connection()
    print(f"\n[13.3.3] variáveis lidas no fluxo: {len(spy.read)} leituras, {len(set(spy.read))} nomes distintos")
    assert not [k for k in spy.read if "OLLAMA" in k.upper()], sorted(set(spy.read))


def test_new_paths_do_not_mention_ollama_its_port_or_its_host():
    files: list[Path] = []
    for path in NEW_PATHS:
        assert path.exists(), path
        files += sorted(path.rglob("*.py")) if path.is_dir() else [path]
    assert len(files) > 20
    offenders = [f"{f.relative_to(ROOT)}:{n}" for f in files
                 for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if FORBIDDEN.search(line)]
    assert offenders == [], offenders
