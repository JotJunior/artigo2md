"""Cliente RPC da busca (`api/rpc.py`; document-index, tarefa 9.1) com o corretor falso e o worker falso.

O `FakeBroker` imita o Direct Reply-To (`tests/fake_amqp.py`): o worker falso (`tests/fake_embedder.py`) responde no
exchange padrão com a routing key igual ao `reply_to` do pedido, como o worker real (`embedding/service.py`).
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from types import SimpleNamespace

import pytest
from fake_amqp import FakeBroker
from fake_embedder import FakeEmbedder, FakeEmbedWorker

from artigo2md.api.rpc import REPLY_TO, UNAVAILABLE_MESSAGES, RpcClient, RpcUnavailable
from artigo2md.embedding import contract, topology as index_topology

SECRET = "TEXTO-LIVRE-DO-WORKER-NAO-PODE-VAZAR"


def wait_for(predicate, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(0.005)
    return False


class Responder:
    """Thread que serve o worker falso e entrega as respostas de RPC no exchange padrão."""

    def __init__(self, broker, embedder=None, *, reply_delay=0.0, override=None, topology=index_topology.REAL):
        self.embedder = embedder or FakeEmbedder()
        self.worker = FakeEmbedWorker(broker, self.embedder, topology=topology)
        self.reply_delay = reply_delay
        self.override = override  # (RpcReply) -> bytes | None: troca o corpo da resposta
        self.paused = False
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        while not self._stop.is_set():
            if self.paused:
                time.sleep(0.005)
                continue
            self.worker.step()
            while self.worker.rpc_replies:
                reply = self.worker.rpc_replies.pop(0)
                body = reply.body if self.override is None else self.override(reply)
                if self.reply_delay:
                    time.sleep(self.reply_delay)
                props = SimpleNamespace(content_type="application/json", delivery_mode=1, headers=None,
                                        expiration=None, correlation_id=reply.correlation_id)
                try:
                    self.worker.channel.basic_publish("", reply.reply_to, body, props, mandatory=True)
                except Exception:  # solicitante ausente: descartado sem erro, como o broker real
                    pass
            time.sleep(0.002)

    def stop(self):
        self._stop.set()
        self._thread.join(2)


@pytest.fixture()
def broker():
    return FakeBroker()


@pytest.fixture()
def stack(broker):
    created: list = []

    def make(*, timeout=1.0, responder=True, **kwargs):
        client = RpcClient(SimpleNamespace(), timeout=timeout, connect=lambda settings: broker.connection(),
                           backoff_start=0.01, backoff_max=0.05)
        created.append(client)
        client.start()
        assert wait_for(lambda: client.connected)
        served = None
        if responder:
            served = Responder(broker, **kwargs)
            created.append(served)
        return client, served

    yield make
    for item in created:
        (item.stop)()


def embed_model(embedder=None):
    return (embedder or FakeEmbedder()).model


def reranker_model(embedder=None):
    return (embedder or FakeEmbedder()).reranker


def call(coro):
    return asyncio.run(coro)


def unavailable(coro) -> RpcUnavailable:
    with pytest.raises(RpcUnavailable) as caught:
        call(coro)
    return caught.value


# ── caminho feliz ───────────────────────────────────────────────────────────────────────────────────────────────
def test_embed_query_returns_the_vector_and_uses_direct_reply_to(broker, stack):
    client, served = stack()
    values = call(client.embed_query(embed_model(), "sigla ABC-123"))
    assert list(values) == served.embedder.vector("sigla ABC-123") and len(values) == 768
    exchange, routing_key, _, props = [e for e in broker.publish_log if e[1] == index_topology.QUEUE_RPC_EMBED_QUERY][0]
    assert exchange == "" and routing_key == index_topology.QUEUE_RPC_EMBED_QUERY
    assert props.reply_to.startswith(REPLY_TO + ".")  # reescrito pelo broker a partir de `amq.rabbitmq.reply-to`
    assert props.delivery_mode == 1 and props.expiration == "1000" and len(props.correlation_id) == 32


def test_each_request_uses_a_fresh_correlation_id(broker, stack):
    client, _ = stack()
    call(client.embed_query(embed_model(), "a"))
    call(client.embed_query(embed_model(), "b"))
    ids = [e[3].correlation_id for e in broker.publish_log if e[1] == index_topology.QUEUE_RPC_EMBED_QUERY]
    assert len(ids) == 2 and ids[0] != ids[1]


def test_rerank_returns_one_score_per_requested_id(broker, stack):
    client, served = stack()
    passages = [(7, "primeiro trecho"), (9, "segundo trecho"), (11, "terceiro")]
    scores = call(client.rerank(reranker_model(), "primeiro trecho", passages))
    assert set(scores) == {7, 9, 11}
    assert scores[7] == pytest.approx(served.embedder.score("primeiro trecho", "primeiro trecho"))
    assert max(scores, key=scores.get) == 7


def test_test_scope_topology_uses_only_prefixed_queues(broker):
    scoped = index_topology.scoped_test_topology("abc123")
    client = RpcClient(SimpleNamespace(), topology=scoped, timeout=1.0, connect=lambda s: broker.connection(),
                       backoff_start=0.01)
    client.start()
    try:
        assert wait_for(lambda: client.connected)
        served = Responder(broker, topology=scoped)
        worker = served.worker
        call(client.embed_query(worker.embedder.model, "consulta"))
        served.stop()
        assert index_topology.QUEUE_RPC_EMBED_QUERY not in broker.queues
        assert broker.publish_log[0][1] == scoped.queue_rpc_embed_query
    finally:
        client.stop()


# ── resposta inválida, tardia, órfã ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("variant", ["nan", "short", "missing", "wrong_model"])
def test_invalid_embed_query_response_is_unavailable_never_an_exception_of_another_kind(stack, variant):
    embedder = FakeEmbedder()
    embedder.fail("invalid", variant=variant, ops=("query",))
    client, _ = stack(embedder=embedder)
    error = unavailable(client.embed_query(embedder.model, "consulta"))
    assert error.code == "invalid_response" and error.reason == UNAVAILABLE_MESSAGES["invalid_response"]


@pytest.mark.parametrize("variant", ["nan", "missing", "wrong_ids", "wrong_model"])
def test_invalid_rerank_response_is_unavailable(stack, variant):
    embedder = FakeEmbedder()
    embedder.fail("invalid", variant=variant, ops=("rerank",))
    client, _ = stack(embedder=embedder)
    error = unavailable(client.rerank(embedder.reranker, "consulta", [(1, "a"), (2, "b")]))
    assert error.code == "invalid_response"


def test_response_with_a_different_dimension_than_the_current_model_is_refused(stack):
    # o worker serve um modelo de 8 dimensões, a API espera 768: o pedido já nasce com modelo diferente
    embedder = FakeEmbedder(dimension=8)
    client, _ = stack(embedder=embedder)
    error = unavailable(client.embed_query(contract.ModelRef(embedder.model.name, embedder.model.revision, 768), "x"))
    assert error.code == "model_mismatch"  # o worker recusa; a API só traduz o código


def test_rpc_error_is_translated_to_a_fixed_message_and_the_worker_text_never_leaks(stack, caplog):
    def rpc_error(reply):
        return contract.encode(contract.build_rpc_error("inference_failed", SECRET), max_bytes=4096)

    client, _ = stack(override=rpc_error)
    with caplog.at_level(logging.DEBUG):
        error = unavailable(client.embed_query(embed_model(), "consulta"))
    assert error.code == "inference_failed" and error.reason == UNAVAILABLE_MESSAGES["inference_failed"]
    assert SECRET not in str(error) and SECRET not in error.reason and SECRET not in caplog.text


def test_response_with_unknown_type_or_garbage_is_unavailable(stack):
    client, _ = stack(override=lambda reply: b"\xff\xfenot json")
    assert unavailable(client.embed_query(embed_model(), "x")).code == "invalid_response"
    client2, _ = stack(override=lambda reply: b'{"schema_version":1,"type":"rerank_result","model":{},"scores":[]}')
    assert unavailable(client2.embed_query(embed_model(), "x")).code == "invalid_response"


def test_oversized_response_is_refused_without_parsing(stack):
    client, _ = stack(override=lambda reply: b"{" + b" " * (contract.MAX_RPC_RESPONSE_BYTES + 10) + b"}")
    assert unavailable(client.embed_query(embed_model(), "x")).code == "invalid_response"


def test_late_response_is_discarded_and_the_client_keeps_working(broker, stack):
    client, served = stack(timeout=0.2, reply_delay=0.6)
    assert unavailable(client.embed_query(embed_model(), "tardia")).code == "timeout"
    time.sleep(0.8)  # a resposta tardia chega agora, sem pedido em espera
    served.reply_delay = 0.0
    values = call(client.embed_query(embed_model(), "pontual"))
    assert list(values) == served.embedder.vector("pontual")


def test_orphan_response_with_unknown_correlation_id_is_discarded(broker, stack):
    client, served = stack()
    call(client.embed_query(embed_model(), "abre a fila de resposta"))
    reply_queue = next(name for name in broker.queues if name.startswith(REPLY_TO + "."))
    body = contract.encode(contract.build_embed_query_result(embed_model(), served.embedder.vector("x")),
                           max_bytes=contract.MAX_RPC_RESPONSE_BYTES)
    props = SimpleNamespace(content_type="application/json", delivery_mode=1, headers=None, expiration=None,
                            correlation_id="desconhecido")
    served.worker.channel.basic_publish("", reply_queue, body, props, mandatory=True)
    time.sleep(0.1)
    assert list(call(client.embed_query(embed_model(), "depois"))) == served.embedder.vector("depois")


def test_a_response_for_another_pending_request_is_not_mixed_up(stack):
    client, served = stack()

    async def both():
        return await asyncio.gather(client.embed_query(embed_model(), "um"), client.embed_query(embed_model(), "dois"))

    first, second = call(both())
    assert list(first) == served.embedder.vector("um") and list(second) == served.embedder.vector("dois")


# ── prazo, broker fora, recusa ──────────────────────────────────────────────────────────────────────────────────
def test_timeout_without_any_response_is_unavailable_and_does_not_retry(broker, stack):
    client, served = stack(timeout=0.2)
    served.paused = True
    started = time.monotonic()
    assert unavailable(client.embed_query(embed_model(), "sem resposta")).code == "timeout"
    assert time.monotonic() - started < 2.0
    assert len([e for e in broker.publish_log if e[1] == index_topology.QUEUE_RPC_EMBED_QUERY]) == 1  # sem reenvio


def test_client_not_started_is_unavailable_without_waiting(broker):
    client = RpcClient(SimpleNamespace(), timeout=5.0, connect=lambda s: broker.connection())
    started = time.monotonic()
    assert unavailable(client.embed_query(embed_model(), "x")).code == "not_connected"
    assert time.monotonic() - started < 0.5


def test_broker_down_at_start_then_up_reconnects(broker):
    broker.set_down()
    client = RpcClient(SimpleNamespace(), timeout=1.0, connect=lambda s: broker.connection(), backoff_start=0.01,
                       backoff_max=0.05)
    client.start()
    try:
        time.sleep(0.1)
        assert not client.connected
        assert unavailable(client.embed_query(embed_model(), "x")).code == "not_connected"
        broker.set_up()
        assert wait_for(lambda: client.connected)
    finally:
        client.stop()


def test_connection_lost_with_a_request_pending_fails_it_fast(broker, stack):
    client, served = stack(timeout=5.0)
    served.paused = True
    threading.Timer(0.15, broker.set_down).start()
    started = time.monotonic()
    assert unavailable(client.embed_query(embed_model(), "x")).code == "not_connected"
    assert time.monotonic() - started < 3.0


def test_publication_refused_by_the_broker_is_unavailable(broker, stack):
    client, _ = stack()
    broker.nack_next_publishes = 1
    assert unavailable(client.embed_query(embed_model(), "x")).code == "publish_failed"
    assert list(call(client.embed_query(embed_model(), "de novo"))) != []


def test_request_outside_the_contract_is_refused_before_publishing(broker, stack):
    client, _ = stack()
    assert unavailable(client.embed_query(embed_model(), "")).code == "invalid_message"
    assert unavailable(client.embed_query(embed_model(), "x" * 1001)).code == "invalid_message"
    assert unavailable(client.rerank(reranker_model(), "q", [(1, "p" * 2001)])).code == "invalid_message"
    assert unavailable(client.rerank(reranker_model(), "q", [])).code == "invalid_message"
    assert not [e for e in broker.publish_log if e[0] == ""]


def test_stop_fails_whatever_is_pending(broker, stack):
    client, served = stack(timeout=5.0)
    served.paused = True
    threading.Timer(0.1, client.stop).start()
    assert unavailable(client.embed_query(embed_model(), "x")).code in ("stopped", "not_connected")


def test_unknown_code_falls_back_to_a_known_fixed_message():
    error = RpcUnavailable("qualquer-coisa-que-o-worker-mande")
    assert error.code == "invalid_response" and error.reason == UNAVAILABLE_MESSAGES["invalid_response"]
