"""Consumidor de eventos do worker de embeddings (`api/index_consumer.py`; document-index, tarefa 8.4).

Mesmo padrão de tests/test_api_consumer.py: `FakeStore`, corretor AMQP falso e nenhum modelo. Cada evento é montado com
as funções de `embedding/contract.py` (as mesmas que o worker usa).
"""
from __future__ import annotations

import asyncio
import base64
import logging
import struct
import time
from datetime import timedelta

import pytest
from index_support import basis
from test_index_service import World, wait_for

from artigo2md.api.consumer import TransientStoreError
from artigo2md.api.index_consumer import (
    BATCH_FAILED_MESSAGES,
    ERROR_BATCH_REFUSED,
    ERROR_BATCH_TIMEOUT,
    IndexEventConsumer,
    IndexEventHandler,
    expected_ordinals,
)
from artigo2md.api.index_service import BATCH_SIZE
from artigo2md.embedding import contract, topology as index_topology
from artigo2md.jobqueue.topology import EXCHANGE_EVENTS
from artigo2md.store import errors as store_errors

WORKER_TEXT = "TEXTO-LIVRE-DO-WORKER com /caminho/interno e trecho secreto"


@pytest.fixture()
def world(tmp_path):
    created = World(tmp_path)
    yield created
    created.close()


def model_ref(world, **changes):
    model = asyncio.run(world.services.get_embedding_model())
    values = dict(name=model.name, revision=model.revision, dimension=model.dimension) | changes
    return contract.ModelRef(**values)


def start_run(world, name="doc", body="palavra " * 600):
    document = asyncio.run(world.document(name, [body]))
    outcome = world.start(document)
    return document, outcome.run


def embedded(world, run, batch_index=0, *, ordinals=None, **changes):
    wanted = expected_ordinals(batch_index, run.batch_count, run.chunk_count, BATCH_SIZE)
    chosen = wanted if ordinals is None else ordinals
    fields = dict(
        run_id=run.id, run_nonce=run.run_nonce, batch_index=batch_index, batch_count=run.batch_count, attempt=1,
        model=model_ref(world), vectors=[contract.Vector(o, basis(o % 700)) for o in chosen], seconds=0.5,
    ) | changes
    return contract.encode(contract.build_batch_embedded(**fields), max_bytes=contract.MAX_EVENT_BYTES)


def failed_event(run, code="inference_failed", message=WORKER_TEXT, nonce=None):
    return contract.encode(
        contract.build_batch_failed(run.id, nonce or run.run_nonce, 0, 3, code, message),
        max_bytes=contract.MAX_EVENT_BYTES,
    )


def handle(world, body, handler=None):
    return asyncio.run((handler or IndexEventHandler(world.services)).handle(body))


def run_of(world, run):
    return asyncio.run(world.store.get_index_run(run.id))


def history(world, document):
    return [e.event_type for e in asyncio.run(world.store.list_events(document_id=document.id))
            if e.event_type.startswith("index_")]


# ── run concluída e troca atômica ───────────────────────────────────────────────
def test_valid_event_writes_vectors_concludes_the_run_and_swaps_the_pointer(world):
    document, run = start_run(world)
    assert run.batch_count == 1
    outcome = handle(world, embedded(world, run))
    assert (outcome.action, outcome.reason) == ("applied", "run-concluida")
    done = run_of(world, run)
    assert done.status == "succeeded" and done.finished_at is not None
    assert asyncio.run(world.store.get_index_document(document.id)).active_run_id == run.id
    assert all(c.embedding is not None for c in world.store._state.chunks.values())
    assert history(world, document) == ["index_succeeded"]


def test_reindexing_swaps_atomically_and_removes_the_previous_runs_chunks(world):
    document, first = start_run(world, "troca", "palavra " * 600)
    handle(world, embedded(world, first))
    old_chunks = {c.chunk.id for c in world.store._state.chunks.values() if c.chunk.run_id == first.id}
    second = world.start(document).run  # novo pedido: a run anterior já terminou
    assert second.id != first.id
    handle(world, embedded(world, second))
    remaining = [c.chunk for c in world.store._state.chunks.values()]
    assert {c.run_id for c in remaining} == {second.id} and not ({c.id for c in remaining} & old_chunks)
    assert asyncio.run(world.store.get_index_document(document.id)).active_run_id == second.id


def test_two_batches_conclude_only_with_the_second_in_any_order(world):
    _, run = start_run(world, "dois", "palavra " * 9000)
    assert run.batch_count == 2
    first = handle(world, embedded(world, run, 1))
    assert (first.action, first.reason) == ("applied", "lote-gravado") and run_of(world, run).status == "running"
    second = handle(world, embedded(world, run, 0))
    assert second.reason == "run-concluida" and run_of(world, run).status == "succeeded"


def test_search_never_sees_a_half_swapped_document_until_the_last_batch(world):
    document, run = start_run(world, "meia", "palavra " * 9000)
    handle(world, embedded(world, run, 0))
    assert asyncio.run(world.store.get_index_document(document.id)) is None  # ponteiro intocado antes do fim


# ── duplicata e reentrega ───────────────────────────────────────────────────────
def test_redelivered_event_is_a_no_op_and_never_duplicates_chunks(world):
    _, run = start_run(world, "dup", "palavra " * 9000)
    body = embedded(world, run, 0)
    handle(world, body)
    chunks_before = len(world.store._state.chunks)
    again = handle(world, body, IndexEventHandler(world.services))  # outro handler = reinício da API
    assert (again.action, again.reason) == ("discarded", "duplicata")
    assert len(world.store._state.chunks) == chunks_before and run_of(world, run).status == "running"


def test_duplicate_of_the_last_batch_after_a_crash_before_concluding_still_concludes_the_run(world):
    _, run = start_run(world, "crash", "palavra " * 9000)
    handle(world, embedded(world, run, 0))
    wanted = expected_ordinals(1, run.batch_count, run.chunk_count, BATCH_SIZE)
    asyncio.run(world.store.write_index_vectors(run.id, [(o, basis(o % 700)) for o in wanted]))  # gravou e caiu
    assert run_of(world, run).status == "running"
    outcome = handle(world, embedded(world, run, 1))
    assert outcome.reason == "run-concluida" and run_of(world, run).status == "succeeded"


def test_event_for_a_finished_run_is_discarded(world):
    _, run = start_run(world)
    body = embedded(world, run)
    handle(world, body)
    again = handle(world, body)
    assert (again.action, again.reason) == ("discarded", "run-final")


# ── identidade e conteúdo ───────────────────────────────────────────────────────
def test_wrong_nonce_is_only_discarded_and_cannot_touch_the_run(world):
    _, run = start_run(world)
    forged = embedded(world, run, run_nonce="B" * 22)
    assert handle(world, forged).reason == "nonce-diferente"
    assert handle(world, failed_event(run, nonce="B" * 22)).reason == "nonce-diferente"
    assert run_of(world, run).status == "running"


@pytest.mark.parametrize("body", [b"", b"nao e json", b'{"type": 5}', b'[1, 2]', b'{"type": "batch_embedded"}'])
def test_garbage_is_discarded_as_outside_the_contract(world, body):
    assert handle(world, body).reason == "fora-do-contrato"


def test_oversized_body_is_discarded_without_parsing(world):
    assert handle(world, b"x" * (contract.MAX_EVENT_BYTES + 1)).reason == "corpo-grande"


def test_unknown_run_is_discarded(world):
    _, run = start_run(world)
    missing = contract.encode(contract.build_batch_failed(999999, run.run_nonce, 0, 1, "inference_failed", "x"),
                              max_bytes=contract.MAX_EVENT_BYTES)
    assert handle(world, missing).reason == "run-inexistente"


@pytest.mark.parametrize("case", ["modelo", "revisao", "dimensao", "lote-a-menos", "lote-a-mais", "batch-count"])
def test_content_refused_marks_the_run_failed_with_batch_refused(world, case, caplog):
    document, run = start_run(world, f"recusa-{case}")
    wanted = expected_ordinals(0, run.batch_count, run.chunk_count, BATCH_SIZE)
    kwargs = {
        "modelo": dict(model=model_ref(world, name="outro/modelo")),
        "revisao": dict(model=model_ref(world, revision="f" * 40)),
        "dimensao": dict(model=model_ref(world, dimension=512), vectors=[contract.Vector(o, [0.5] * 512) for o in wanted]),
        "lote-a-menos": dict(ordinals=wanted[:-1]),
        "lote-a-mais": dict(ordinals=[*wanted, run.chunk_count + 5]),
        "batch-count": dict(batch_count=run.batch_count + 1),
    }[case]
    with caplog.at_level(logging.DEBUG):
        outcome = handle(world, embedded(world, run, **kwargs))
    assert (outcome.action, outcome.reason) == ("applied", "lote-recusado")
    failed = run_of(world, run)
    assert (failed.status, failed.error_code) == ("failed", ERROR_BATCH_REFUSED)
    assert history(world, document) == ["index_failed"] and world.store._state.chunks == {}
    assert run.run_nonce not in caplog.text and "palavra" not in caplog.text


def test_nan_and_wrong_size_vectors_refuse_the_batch(world):
    _, run = start_run(world, "nan")
    good = embedded(world, run).decode()
    nan_vector = base64.b64encode(struct.pack("<768f", *([float("nan")] + [0.0] * 767))).decode()
    first = contract.parse_batch_embedded(good.encode()).vectors[0]
    plain = base64.b64encode(struct.pack("<768f", *first.values)).decode()
    assert plain in good
    outcome = handle(world, good.replace(plain, nan_vector).encode())
    assert outcome.reason == "lote-recusado" and run_of(world, run).error_code == ERROR_BATCH_REFUSED
    _, other = start_run(world, "curto")
    short = base64.b64encode(struct.pack("<10f", *([0.0] * 10))).decode()
    plain = base64.b64encode(struct.pack("<768f", *contract.parse_batch_embedded(embedded(world, other)).vectors[0].values)).decode()
    assert handle(world, embedded(world, other).decode().replace(plain, short).encode()).reason == "lote-recusado"


# ── batch_failed ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("code", sorted(contract.BATCH_FAILED_CODES))
def test_batch_failed_stores_the_fixed_message_for_the_code_and_never_the_workers_text(world, code, caplog):
    document, run = start_run(world, f"falha-{code}")
    with caplog.at_level(logging.DEBUG):
        outcome = handle(world, failed_event(run, code))
    assert (outcome.action, outcome.reason) == ("applied", "lote-falhou")
    failed = run_of(world, run)
    assert (failed.status, failed.error_code, failed.error_message) == ("failed", code, BATCH_FAILED_MESSAGES[code])
    assert "TEXTO-LIVRE" not in failed.error_message and "/caminho" not in failed.error_message
    assert "TEXTO-LIVRE" not in caplog.text
    events = asyncio.run(world.store.list_events(document_id=document.id))
    assert all("TEXTO-LIVRE" not in e.message for e in events)
    assert history(world, document) == ["index_failed"]


def test_every_worker_code_has_a_fixed_message():
    assert set(BATCH_FAILED_MESSAGES) == set(contract.BATCH_FAILED_CODES)


# ── prazo ───────────────────────────────────────────────────────────────────────
def test_run_without_all_batches_by_the_deadline_fails_with_batch_timeout_and_frees_a_new_attempt(world):
    document, run = start_run(world, "prazo", "palavra " * 9000)
    handler = IndexEventHandler(world.services)
    started = asyncio.run(world.store.get_index_run(run.id)).started_at  # o relógio do FakeStore é o do teste
    assert asyncio.run(handler.sweep_timeouts(600, now=started + timedelta(seconds=10))) == 0
    later = started + timedelta(seconds=601)
    assert asyncio.run(handler.sweep_timeouts(600, now=later)) == 1
    timed_out = run_of(world, run)
    assert (timed_out.status, timed_out.error_code) == ("failed", ERROR_BATCH_TIMEOUT)
    assert history(world, document) == ["index_failed"]
    assert asyncio.run(world.store.get_open_index_run(document.id)) is None
    assert world.start(document).status == "started"  # a nova tentativa abre outra run


def test_activity_from_a_valid_event_postpones_the_deadline(world):
    _, run = start_run(world, "ativa", "palavra " * 9000)
    clock = [1000.0]
    handler = IndexEventHandler(world.services, clock=lambda: clock[0])
    handle(world, embedded(world, run, 0), handler)
    clock[0] += 500
    assert asyncio.run(handler.sweep_timeouts(600)) == 0
    clock[0] += 200  # 700 s sem evento
    assert asyncio.run(handler.sweep_timeouts(600)) == 1


# ── banco fora ──────────────────────────────────────────────────────────────────
def test_database_down_repeats_the_same_message_instead_of_discarding_it(world):
    _, run = start_run(world)
    body = embedded(world, run)
    world.store.inject_failure("get_index_run", store_errors.DatabaseUnavailableError("fora"))
    with pytest.raises(TransientStoreError):
        handle(world, body)
    assert run_of(world, run).status == "running"
    assert handle(world, body).reason == "run-concluida"  # a repetição da MESMA mensagem funciona


def test_unexpected_failure_discards_without_blocking_the_queue(world, monkeypatch):
    _, run = start_run(world)

    async def boom(*args, **kwargs):
        raise RuntimeError("segredo-do-driver")

    monkeypatch.setattr(world.store, "get_index_run", boom)
    assert handle(world, embedded(world, run)).reason == "erro-inesperado"


# ── consumidora com o corretor falso ────────────────────────────────────────────
def test_consumer_acks_only_after_the_run_was_written_and_a_duplicate_does_not_duplicate(world):
    document, run = start_run(world, "fila", "palavra " * 100)
    topology = index_topology.topology_for_scope("real")
    body = embedded(world, run)

    async def main():
        handler = IndexEventHandler(world.services)
        consumer = IndexEventConsumer(
            None, handler.handle, asyncio.get_running_loop(), connect=lambda s: world.broker.connection(),
            backoff_start=0.01, backoff_max=0.05, poll=0.02,
        )
        consumer.start()
        try:
            for _ in range(200):
                if consumer.connected:
                    break
                await asyncio.sleep(0.01)
            assert consumer.connected
            channel = world.broker.connection().channel()
            for _ in range(2):  # a segunda é a reentrega da mesma mensagem
                channel.basic_publish(EXCHANGE_EVENTS, contract.ROUTING_KEYS[contract.TYPE_BATCH_EMBEDDED], body)
            # Espera a fila vazia E nada em processamento: a duplicata entregue e ainda sem `ack` não conta em
            # `depth`, e o `stop()` a devolveria à fila (corrida vista no runner macOS do CI).
            for _ in range(1000):
                if (world.broker.depth(topology.queue_events) == 0
                        and world.broker.in_flight(topology.queue_events) == 0
                        and run_of_sync(world, run).status == "succeeded"):
                    break
                await asyncio.sleep(0.01)
        finally:
            await asyncio.to_thread(consumer.stop)

    def run_of_sync(w, r):
        return w.store._state.index_runs[r.id]

    asyncio.run(main())
    assert world.store._state.index_runs[run.id].status == "succeeded"
    assert world.broker.depth(topology.queue_events) == 0
    assert len([c for c in world.store._state.chunks.values() if c.chunk.run_id == run.id]) == run.chunk_count


def test_expected_ordinals_cuts_batches_of_32_and_refuses_inconsistent_counts():
    assert expected_ordinals(0, 2, 40, 32) == list(range(32)) and expected_ordinals(1, 2, 40, 32) == list(range(32, 40))
    assert expected_ordinals(2, 2, 40, 32) == [] and expected_ordinals(0, 3, 40, 32) == []


# ── ciclo de vida da API (8.4.6) ────────────────────────────────────────────────
def test_lifespan_starts_the_index_consumer_and_publisher_and_stops_them(world):
    import dataclasses
    from pathlib import Path

    from fastapi.testclient import TestClient

    from artigo2md.api.app import create_app
    from artigo2md.api.settings import ApiSettings, BrokerSettings
    from artigo2md.jobqueue.settings import Credentials

    base = ApiSettings.from_env({}, Path("/nonexistent-cwd-for-tests"))
    settings = dataclasses.replace(
        base, broker=BrokerSettings(host="127.0.0.1", port=5672, credentials=Credentials("u", "p", "ambiente"))
    )
    options = {"connect": lambda s: world.broker.connection(), "backoff_start": 0.01, "backoff_max": 0.05, "poll": 0.02}
    app = create_app(settings, store=world.store, background=True, background_options=options)
    topology = index_topology.topology_for_scope("real")
    with TestClient(app, base_url="http://127.0.0.1"):
        services = app.state.services
        assert wait_for(lambda: topology.queue_events in world.broker.queues)
        assert services.index_broker is not None and wait_for(lambda: services.index_broker.connected)
        assert services.get_index_broker() is services.index_broker
    assert not services.index_broker.connected  # parar a API encerra a publicadora do índice
