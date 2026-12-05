"""Publicadora de `index_batch` da API com o corretor falso (`api/index_broker.py`; document-index, tarefa 8.2)."""
from __future__ import annotations

import asyncio
import time
from types import SimpleNamespace

import pytest
from fake_amqp import FakeBroker

from artigo2md.api.broker import PublishFailed
from artigo2md.api.deps import Services
from artigo2md.api.errors import ApiError
from artigo2md.api.index_broker import IndexBatchPublisher, publish_index_batches
from artigo2md.api.settings import ApiSettings
from artigo2md.embedding import contract, topology as index_topology
from artigo2md.jobqueue import topology as jobs_topology

NONCE = "A" * 22
MODEL = contract.ModelRef("dono/modelo", "a" * 40, 768)


def batch(index: int = 0, count: int = 1, text: str = "texto do trecho"):
    return contract.build_index_batch(1, NONCE, index, count, MODEL, [contract.Chunk(0, text)])


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.01)
    return False


@pytest.fixture()
def broker():
    return FakeBroker()


@pytest.fixture()
def make(broker):
    created = []

    def factory(**kwargs):
        kwargs.setdefault("connect", lambda settings: broker.connection())
        kwargs.setdefault("backoff_start", 0.01)
        kwargs.setdefault("backoff_max", 0.05)
        kwargs.setdefault("poll", 0.02)
        publisher = IndexBatchPublisher(SimpleNamespace(), **kwargs)
        created.append(publisher)
        return publisher

    yield factory
    for publisher in created:
        publisher.stop()


def started(make, **kwargs):
    publisher = make(**kwargs)
    publisher.start()
    assert wait_for(lambda: publisher.connected)
    return publisher


def test_valid_batch_is_published_persistent_to_the_index_exchange_with_confirmation(broker, make):
    publisher = started(make)
    message = batch()
    asyncio.run(publisher.publish(message))
    queued = broker.peek(index_topology.QUEUE_EMBED)
    assert len(queued) == 1
    assert contract.parse_index_batch(queued[0].body).run_nonce == NONCE
    exchange, routing_key, _, props = broker.publish_log[-1]
    assert (exchange, routing_key) == (index_topology.EXCHANGE_INDEX, index_topology.RK_EMBED)
    assert props.delivery_mode == 2 and props.content_type == "application/json"
    assert broker.connections[0].channels[0].confirm is True


def test_conversion_queue_is_untouched_by_the_index_publisher(broker, make):
    publisher = started(make)
    asyncio.run(publisher.publish(batch()))
    assert jobs_topology.QUEUE_JOBS not in broker.queues or broker.depth(jobs_topology.QUEUE_JOBS) == 0


def test_test_scope_topology_publishes_only_to_prefixed_names(broker, make):
    scoped = index_topology.scoped_test_topology("abc123")
    publisher = started(make, topology=scoped)
    asyncio.run(publisher.publish(batch()))
    assert broker.depth(scoped.queue_embed) == 1
    assert index_topology.QUEUE_EMBED not in broker.queues
    assert broker.publish_log[-1][0] == scoped.exchange_index


def test_broker_nack_is_refused_with_a_fixed_portuguese_reason(broker, make):
    publisher = started(make)
    broker.nack_next_publishes = 1
    with pytest.raises(PublishFailed) as caught:
        asyncio.run(publisher.publish(batch()))
    assert caught.value.reason == "A fila de indexação recusou a mensagem do lote."
    assert "conversão" not in caught.value.reason


def test_unroutable_message_is_refused(broker, make):
    publisher = started(make)
    broker.bindings.clear()  # a fila deixa de receber da exchange: `mandatory` devolve a mensagem
    with pytest.raises(PublishFailed) as caught:
        asyncio.run(publisher.publish(batch()))
    assert caught.value.reason == "A fila de indexação recusou a mensagem do lote."
    assert broker.depth(index_topology.QUEUE_EMBED) == 0


def test_body_over_512_kib_is_refused_without_publishing(broker, make):
    publisher = started(make)
    chunks = [contract.Chunk(i, "x" * 2000) for i in range(32)]
    message = {**batch(), "chunks": [{"ordinal": c.ordinal, "text": c.text} for c in chunks]}
    message["chunks"][0]["text"] = "ç" * 2000  # 2000 code points válidos; o corpo total ainda cabe
    assert len(contract.encode(message, max_bytes=10**9)) < contract.MAX_INDEX_BATCH_BYTES
    # Passa do limite de 512 KiB só com o corpo inflado por um campo extra: o validador também recusa.
    inflated = {**message, "extra": "y" * (contract.MAX_INDEX_BATCH_BYTES + 1)}
    publishes_before = len(broker.publish_log)
    with pytest.raises(PublishFailed) as caught:
        asyncio.run(publisher.publish(inflated))
    assert caught.value.reason == "A mensagem do lote excede o tamanho máximo permitido pela fila."
    assert len(broker.publish_log) == publishes_before


def test_message_that_is_not_a_valid_index_batch_never_reaches_the_queue(broker, make):
    publisher = started(make)
    bad = {**batch(), "run_nonce": "curto"}
    with pytest.raises(PublishFailed) as caught:
        asyncio.run(publisher.publish(bad))
    assert caught.value.reason == "A mensagem do lote não pôde ser montada."
    assert broker.depth(index_topology.QUEUE_EMBED) == 0


def test_publisher_not_connected_refuses_at_once_with_the_index_queue_reason(make):
    publisher = make()  # sem start(): nunca conectou
    with pytest.raises(PublishFailed) as caught:
        asyncio.run(publisher.publish(batch()))
    assert caught.value.reason == "A fila de indexação não está disponível no momento."


# ── publish_index_batches: tradução para 503 e run que não fica em pending ──────────────────────────
def test_publish_index_batches_publishes_in_order_and_counts(broker, make):
    publisher = started(make)
    sent = asyncio.run(publish_index_batches(publisher, [batch(0, 2), batch(1, 2)]))
    assert sent == 2
    assert [contract.parse_index_batch(m.body).batch_index for m in broker.peek(index_topology.QUEUE_EMBED)] == [0, 1]


def test_failure_marks_the_run_through_the_callback_and_answers_503_index_queue_unavailable(broker, make):
    publisher = started(make)
    broker.nack_next_publishes = 1
    calls = []

    async def fail_run():
        calls.append("failed")

    with pytest.raises(ApiError) as caught:
        asyncio.run(publish_index_batches(publisher, [batch(0, 2), batch(1, 2)], on_failure=fail_run))
    assert (caught.value.code, caught.value.status) == ("index_queue_unavailable", 503)
    assert calls == ["failed"]
    assert broker.depth(index_topology.QUEUE_EMBED) == 0  # o segundo lote nem foi tentado


def test_failure_of_the_callback_never_hides_the_503(make):
    async def broken():
        raise RuntimeError("segredo-do-banco")

    with pytest.raises(ApiError) as caught:
        asyncio.run(publish_index_batches(None, [batch()], on_failure=broken))
    assert caught.value.code == "index_queue_unavailable"
    assert "segredo" not in caught.value.message


def test_services_without_an_index_publisher_answer_index_queue_unavailable_not_broker_unavailable():
    services = Services(ApiSettings.from_env({}, None))
    with pytest.raises(ApiError) as caught:
        services.get_index_broker()
    assert caught.value.code == "index_queue_unavailable"
