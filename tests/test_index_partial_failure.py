"""Falha parcial e degradação do índice (document-index, tarefa 13.4; SC-009, SC-011; US3 cenário 4; quickstart Scenario 3).

Sistema inteiro SEM Docker e sem modelo: API (rotas e serviço de indexação reais), `FakeStore`, corretor AMQP falso, a
consumidora de eventos real da API e o dublê do worker (`FakeEmbedWorker`, com nova tentativa pela fila `retry`, fila de
mensagens mortas e eventos `batch_failed`). Só a geração dos vetores é falsa e programável.

- 13.4.1: um documento quebra o gerador de propósito; só ele falha (com motivo em português) e 100% dos demais concluem.
- 13.4.2: geração do embedding da CONSULTA indisponível: 200 com aviso em português e só resultados por palavra exata.
- 13.4.3: mensagem que falha sempre: 3 tentativas, fila de mensagens mortas, documento `failed`; o `retry` posterior o
  indexa quando o gerador volta.
"""
from __future__ import annotations

import asyncio
import threading
import time

import pytest
from fake_amqp import FakeClock
from fake_embedder import FakeEmbedder, FakeEmbedWorker, FakeInferenceError
from fastapi.testclient import TestClient
from test_api_index_sample import PAGES
from test_index_service import World, wait_for

from artigo2md.api.app import create_app
from artigo2md.api.index_consumer import BATCH_FAILED_MESSAGES, IndexEventConsumer, IndexEventHandler
from artigo2md.api.rpc import RpcUnavailable
from artigo2md.api.search_service import WARNING_SEMANTIC
from artigo2md.embedding import topology as index_topology
from artigo2md.embedding.contract import ModelRef

POISON = "zzvenenozz"
RETRY_DELAY = 30.0


class PoisonedEmbedder(FakeEmbedder):
    """Quebra qualquer lote que contenha o texto envenenado; os demais lotes seguem normalmente."""

    def embed_batch(self, texts):
        if any(POISON in text for text in texts):
            raise FakeInferenceError("lote envenenado")
        return super().embed_batch(texts)


class EmbedderRpc:
    """Cliente RPC da busca por cima do gerador falso (o do worker): a falha dele vira `RpcUnavailable`."""

    def __init__(self, embedder: FakeEmbedder) -> None:
        self.embedder = embedder

    async def embed_query(self, model, query):
        try:
            return tuple(self.embedder.embed_query(query).vectors[0])
        except FakeInferenceError:
            raise RpcUnavailable("inference_failed") from None

    async def rerank(self, model, query, passages):
        try:
            return dict(self.embedder.rerank(query, list(passages)).scores)
        except FakeInferenceError:
            raise RpcUnavailable("inference_failed") from None


class System:
    """A API de pé com a consumidora de eventos real e o worker falso: `pump` anda o relógio e os passos do worker."""

    def __init__(self, tmp_path, embedder_class=FakeEmbedder) -> None:
        self.world = World(tmp_path)
        self.clock = FakeClock()
        self.world.broker.clock = self.clock
        config = self.world.services.settings.index
        self.embedder = embedder_class(
            model=ModelRef(config.embedding_model, config.embedding_revision, 768),
            reranker=ModelRef(config.reranker_model, config.reranker_revision),
        )
        self.worker = FakeEmbedWorker(self.world.broker, self.embedder, retry_delay=RETRY_DELAY)
        self.topology = index_topology.topology_for_scope("real")
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self.loop.run_forever, daemon=True)
        self.thread.start()
        handler = IndexEventHandler(self.world.services)
        self.consumer = IndexEventConsumer(
            None, handler.handle, self.loop, connect=lambda s: self.world.broker.connection(),
            backoff_start=0.01, backoff_max=0.05, poll=0.02)
        self.consumer.start()
        assert wait_for(lambda: self.consumer.connected)

    def close(self) -> None:
        self.consumer.stop()
        self.loop.call_soon_threadsafe(self.loop.stop)
        self.thread.join(timeout=5)
        self.world.close()

    def client(self, rpc_client=None):
        app = create_app(self.world.services.settings, store=self.world.store, index_broker=self.world.publisher,
                         rpc_client=rpc_client)
        return TestClient(app, base_url="http://127.0.0.1")

    def pump(self, until, timeout: float = 20.0) -> None:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if until():
                return
            if not self.worker.step():
                self.clock.advance(RETRY_DELAY + 1)  # sem trabalho: deixa a mensagem da fila `retry` voltar
                time.sleep(0.01)
        raise AssertionError("o sistema não chegou ao estado esperado a tempo")

    def listing(self, client) -> dict[int, dict]:
        reply = client.get(f"/v1/projects/{self.world.project.id}/index/documents")
        assert reply.status_code == 200, reply.text
        return {d["document_id"]: d for d in reply.json()["documents"]}


@pytest.fixture()
def system_factory(tmp_path):
    made: list[System] = []

    def make(embedder_class=FakeEmbedder) -> System:
        instance = System(tmp_path, embedder_class)
        made.append(instance)
        return instance

    yield make
    for instance in made:
        instance.close()


def add(system: System, name: str, pages: list[str]):
    return asyncio.run(system.world.document(name, pages))


def settled(system: System, client, states: set[str]):
    def check():
        listing = system.listing(client)
        return len(listing) > 0 and {d["state"] for d in listing.values()} <= states and all(
            d["state"] in {"indexed", "failed"} for d in listing.values())
    return check


# ── 13.4.1 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_one_document_that_breaks_the_generator_fails_alone_with_a_portuguese_reason_and_the_rest_all_conclude(system_factory):
    system = system_factory(PoisonedEmbedder)
    good = [add(system, f"bom{n}", PAGES * (n % 3 + 1)) for n in range(11)]
    bad = add(system, "ruim", PAGES + [f"Página com o texto {POISON} que derruba o gerador."])
    with system.client() as client:
        sample = client.post(f"/v1/projects/{system.world.project.id}/index/sample")
        assert sample.status_code == 202
        system.pump(lambda: sum(d["state"] in {"indexed", "failed"} for d in system.listing(client).values()) >= 5
                    and not any(d["state"] == "in_progress" for d in system.listing(client).values()))
        full = client.post(f"/v1/projects/{system.world.project.id}/index/full-load",
                           json={"confirm": True, "sample_request_id": sample.json()["request_id"]})
        assert full.status_code == 202, full.text  # a falha de um documento da amostra não trava a carga completa
        system.pump(lambda: all(d["state"] in {"indexed", "failed"} for d in system.listing(client).values()))
        listing = system.listing(client)
    states = {doc_id: item["state"] for doc_id, item in listing.items()}
    assert states[bad.id] == "failed"
    assert [states[d.id] for d in good] == ["indexed"] * len(good)  # 100% dos válidos concluem
    failed = listing[bad.id]
    assert failed["chunk_count"] == 0 and failed["message"] == BATCH_FAILED_MESSAGES["inference_failed"]
    assert POISON not in str(listing) and "lote envenenado" not in str(listing)  # nada do texto de baixo nível sai
    assert system.worker.failed == 1 and system.worker.retried == 2  # 3 tentativas do lote ruim, nenhuma dos outros


# ── 13.4.2 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_query_embedding_unavailable_warns_in_portuguese_and_returns_only_exact_word_results(system_factory):
    system = system_factory()
    docs = [add(system, f"doc{n}", PAGES) for n in range(3)]
    with system.client(EmbedderRpc(system.embedder)) as client:
        client.post(f"/v1/projects/{system.world.project.id}/index/sample")
        system.pump(settled(system, client, {"indexed"}))
        path = f"/v1/projects/{system.world.project.id}/search"
        healthy = client.post(path, json={"query": "redes"}).json()
        assert healthy["semantic"] == "ok" and any(r["scores"]["semantic"] is not None for r in healthy["results"])

        system.embedder.fail("error", times=None, ops=("query", "rerank"))  # o worker não gera o vetor da consulta
        reply = client.post(path, json={"query": "redes"})
        assert reply.status_code == 200
        body = reply.json()
    assert body["semantic"] == "unavailable" and body["keyword"] == "ok"
    assert WARNING_SEMANTIC in body["warnings"] and "sentido" in WARNING_SEMANTIC.lower()
    assert body["results"] and {r["document_id"] for r in body["results"]} <= {d.id for d in docs}
    assert all(r["match"] == "keyword" for r in body["results"])  # só palavra exata
    assert all(r["scores"]["semantic"] is None for r in body["results"])  # nenhum resultado semântico simulado
    assert all("redes" in r["text"].lower() for r in body["results"])


# ── 13.4.3 ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_message_that_always_fails_goes_dead_after_three_attempts_and_a_later_retry_indexes_the_document(system_factory):
    system = system_factory()
    document = add(system, "sempre", PAGES)
    system.embedder.fail("error", times=None, ops=("batch",))
    with system.client() as client:
        sample = client.post(f"/v1/projects/{system.world.project.id}/index/sample")
        assert sample.status_code == 202
        system.pump(settled(system, client, {"failed"}))
        assert (system.worker.retried, system.worker.failed) == (2, 1)  # 3 tentativas no total
        assert system.world.broker.depth(system.topology.queue_dead) == 1  # a mensagem fica na fila de mortas
        assert system.world.broker.depth(system.topology.queue_retry) == 0
        failed = system.listing(client)[document.id]
        assert failed["state"] == "failed" and failed["message"] == BATCH_FAILED_MESSAGES["inference_failed"]
        assert failed["chunk_count"] == 0

        system.embedder.clear_failures()  # o gerador voltou
        retry = client.post(f"/v1/projects/{system.world.project.id}/index/retry")
        assert retry.status_code == 202 and retry.json()["document_count"] == 1
        system.pump(settled(system, client, {"indexed"}))
        done = system.listing(client)[document.id]
    assert done["state"] == "indexed" and done["chunk_count"] >= 1
    assert system.world.broker.depth(system.topology.queue_dead) == 1  # a morta anterior segue guardada para auditoria
