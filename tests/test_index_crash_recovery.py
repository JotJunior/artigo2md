"""Queda e reinício da indexação (document-index, tarefas 13.2.1 e 13.2.2; SC-004, US3; quickstart.md, Scenario 5).

Sem Docker, sem banco e sem modelo: `FakeStore` (paridade com o Postgres conferida em tests/test_fake_store_parity.py),
corretor AMQP falso e os mesmos eventos que o worker publica (`embedding/contract.py`). O que se afirma aqui é o
invariante do SC-004, lido pela própria API (`GET .../index` e `GET .../index/documents`): a contagem de indexados é
igual ao número de documentos com TODOS os trechos gravados e nenhum trecho aparece duplicado, depois de:

- processo de embeddings morto no meio da run (faltam lotes);
- API reiniciada (um `IndexEventHandler` novo, sem memória) com mensagens ainda pendentes na fila;
- mensagem reentregue (o broker entrega de novo o evento já tratado);
- erro de gravação (disco cheio ou banco recusando a escrita) no meio da run.

A repetição com a stack real e o processo do worker morto de fato é de tests/test_index_worker_kill_integration.py
(13.2.3).
"""
from __future__ import annotations

import asyncio
from collections import Counter
from datetime import timedelta

import pytest
from test_api_index_consumer import embedded, handle, run_of, start_run
from test_api_index_sample import client_for
from test_index_service import World, wait_for

from artigo2md.api.index_consumer import MESSAGE_BATCH_TIMEOUT, IndexEventConsumer, IndexEventHandler
from artigo2md.api.index_service import BATCH_SIZE
from artigo2md.embedding import contract, topology as index_topology
from artigo2md.jobqueue.topology import EXCHANGE_EVENTS
from artigo2md.store import errors as store_errors

BODY = "palavra " * 9000  # mais de um lote de 32 trechos


@pytest.fixture()
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


def status(world: World) -> dict:
    with client_for(world) as client:
        reply = client.get(f"/v1/projects/{world.project.id}/index")
        assert reply.status_code == 200, reply.text
        return reply.json()


def documents(world: World) -> dict[int, dict]:
    with client_for(world) as client:
        reply = client.get(f"/v1/projects/{world.project.id}/index/documents")
        assert reply.status_code == 200, reply.text
        return {item["document_id"]: item for item in reply.json()["documents"]}


def stored(world: World, run) -> list:
    return [c.chunk for c in world.store._state.chunks.values() if c.chunk.run_id == run.id]


def assert_invariant(world: World, runs: dict[int, object], expected_indexed: int) -> None:
    """SC-004: indexados do status = documentos com todos os trechos da run ativa; nenhum ordinal repetido."""
    listing = documents(world)
    complete = [
        doc_id for doc_id, run in runs.items()
        if listing[doc_id]["state"] == "indexed" and listing[doc_id]["chunk_count"] == run.chunk_count
        and sorted(c.ordinal for c in stored(world, run)) == list(range(run.chunk_count))
    ]
    assert status(world)["counts"]["indexed"] == expected_indexed == len(complete)
    for run in runs.values():
        ordinals = Counter(c.ordinal for c in stored(world, run))
        assert all(times == 1 for times in ordinals.values()), "trecho duplicado"


def deliver(world: World, run, indexes, handler=None):
    return [handle(world, embedded(world, run, i), handler) for i in indexes]


def test_worker_dies_midway_nothing_partial_counts_and_the_restart_completes_without_duplicates(world):
    full_doc, full = start_run(world, "inteiro", BODY)
    half_doc, half = start_run(world, "meio", BODY)
    first_doc, first = start_run(world, "primeiro", BODY)
    assert min(full.batch_count, half.batch_count, first.batch_count) >= 2
    runs = {full_doc.id: full, half_doc.id: half, first_doc.id: first}

    deliver(world, full, range(full.batch_count))  # este documento chegou ao fim
    deliver(world, half, range(half.batch_count - 1))  # o worker morreu antes do último lote
    deliver(world, first, [0])
    assert_invariant(world, runs, expected_indexed=1)
    listing = documents(world)
    assert listing[half_doc.id]["state"] == "in_progress" and listing[half_doc.id]["chunk_count"] == 0
    assert listing[first_doc.id]["state"] == "in_progress"
    assert asyncio.run(world.store.get_index_document(half_doc.id)) is None  # ponteiro intocado antes do fim
    assert run_of(world, half).status == "running"

    # o worker volta: reentrega o que o broker não viu confirmado (duplicatas) e entrega o que faltava
    restarted = IndexEventHandler(world.services)  # a API também foi reiniciada: handler sem memória
    deliver(world, half, [half.batch_count - 2], restarted)  # reentrega do lote anterior
    deliver(world, half, [half.batch_count - 1], restarted)
    deliver(world, first, range(first.batch_count), restarted)  # o lote 0 vem de novo, os demais pela primeira vez
    assert_invariant(world, runs, expected_indexed=3)
    assert {item["state"] for item in documents(world).values()} == {"indexed"}


def test_redelivered_final_event_after_the_run_ended_changes_nothing(world):
    document, run = start_run(world, "reentrega", BODY)
    deliver(world, run, range(run.batch_count))
    before = (status(world)["counts"], len(stored(world, run)))
    again = deliver(world, run, range(run.batch_count), IndexEventHandler(world.services))
    assert {outcome.action for outcome in again} == {"discarded"}
    assert (status(world)["counts"], len(stored(world, run))) == before
    assert_invariant(world, {document.id: run}, expected_indexed=1)


def test_api_restarted_with_events_still_in_the_queue_processes_them_once(world):
    document, run = start_run(world, "pendente", BODY)
    topology = index_topology.topology_for_scope("real")
    key = contract.ROUTING_KEYS[contract.TYPE_BATCH_EMBEDDED]
    bodies = [embedded(world, run, i) for i in range(run.batch_count)]

    def consumer(handler: IndexEventHandler, loop) -> IndexEventConsumer:
        return IndexEventConsumer(None, handler.handle, loop, connect=lambda s: world.broker.connection(),
                                  backoff_start=0.01, backoff_max=0.05, poll=0.02)

    async def main():
        loop = asyncio.get_running_loop()
        first = consumer(IndexEventHandler(world.services), loop)
        first.start()
        await asyncio.to_thread(wait_for, lambda: first.connected)
        await asyncio.to_thread(first.stop)  # a API caiu: a fila de eventos existe e ninguém a consome
        channel = world.broker.connection().channel()
        for body in (bodies[0], bodies[0], *bodies[1:], bodies[-1]):  # com reentregas no meio e no fim
            channel.basic_publish(EXCHANGE_EVENTS, key, body)
        assert world.broker.depth(topology.queue_events) == len(bodies) + 2
        second = consumer(IndexEventHandler(world.services), loop)  # a API volta, com handler novo
        second.start()
        try:
            await asyncio.to_thread(
                wait_for, lambda: world.broker.depth(topology.queue_events) == 0
                and world.store._state.index_runs[run.id].status == "succeeded", 10.0)
        finally:
            await asyncio.to_thread(second.stop)

    asyncio.run(main())
    assert world.broker.depth(topology.queue_events) == 0
    assert_invariant(world, {document.id: run}, expected_indexed=1)
    assert len(stored(world, run)) == run.chunk_count


# ── 13.2.2: erro de gravação no meio da run (disco cheio) ────────────────────────────────────────────────────────
def test_write_error_midway_leaves_no_half_written_document_counted_and_the_timeout_fails_it_in_portuguese(world):
    document, run = start_run(world, "disco", BODY)
    other_doc, other = start_run(world, "vizinho", BODY)
    deliver(world, other, range(other.batch_count))  # o vizinho conclui normalmente
    deliver(world, run, [0])
    stored_before = len(stored(world, run))

    # o disco enche (ou o banco recusa a escrita) na próxima gravação de vetores
    world.store.inject_failure("write_index_vectors", store_errors.StoreDatabaseError("disco cheio"), times=1)
    outcome = None
    for i in range(1, run.batch_count):
        outcome = handle(world, embedded(world, run, i))
        if outcome.reason == "erro-inesperado":
            break
    assert outcome is not None and outcome.reason == "erro-inesperado"
    assert len(stored(world, run)) == stored_before  # a transação foi desfeita: nenhum vetor meio gravado
    assert run_of(world, run).status == "running"
    listing = documents(world)
    assert listing[document.id]["state"] == "in_progress" and listing[document.id]["chunk_count"] == 0
    assert asyncio.run(world.store.get_index_document(document.id)) is None  # nunca contado como indexado
    assert status(world)["counts"]["indexed"] == 1  # só o vizinho

    # a run que não fecha é encerrada pela varredura de prazo, com motivo fixo em português
    handler = IndexEventHandler(world.services)
    started = run_of(world, run).started_at
    assert asyncio.run(handler.sweep_timeouts(600, now=started + timedelta(seconds=601))) == 1
    failed = documents(world)[document.id]
    assert failed["state"] == "failed" and failed["chunk_count"] == 0
    assert failed["message"] == MESSAGE_BATCH_TIMEOUT and "indexar de novo" in failed["message"]
    assert "disco" not in failed["message"].lower()  # o texto do erro de baixo nível nunca vai ao operador
    counts = status(world)["counts"]
    assert counts["indexed"] == 1 and counts["failed"] == 1
    assert_invariant(world, {other_doc.id: other}, expected_indexed=1)


def test_batch_size_is_the_documented_32_so_the_two_batch_bodies_above_really_have_several_batches():
    assert BATCH_SIZE == 32
