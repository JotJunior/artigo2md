"""Gerador de embeddings falso e consumidor falso (tarefa 6.3 de `document-index`): sem modelo, sem rede."""
from __future__ import annotations

import math
import subprocess
import sys
from types import SimpleNamespace

import pytest

import fake_amqp
from fake_embedder import (
    FakeEmbedder,
    FakeEmbedWorker,
    FakeInferenceError,
)

from artigo2md.embedding import contract
from artigo2md.embedding import topology as embed_topology
from artigo2md.embedding.contract import Chunk, ContractError, ModelRef

NONCE = "Zm9vYmFyYmF6cXV4MTIzNA"


# ── gerador ───────────────────────────────────────────────────────────────────────────────────────────────────────
def test_same_text_gives_the_same_vector_and_distinct_texts_give_distinct_vectors():
    fake = FakeEmbedder()
    assert fake.vector("a mesma frase") == fake.vector("a mesma frase")
    assert FakeEmbedder().vector("a mesma frase") == fake.vector("a mesma frase")  # outra instância, mesmo valor
    texts = [f"texto {i}" for i in range(50)] + ["", " ", "Texto 0", "texto 0 "]
    vectors = {tuple(fake.vector(t)) for t in texts}
    assert len(vectors) == len(texts)


def test_vector_has_768_floats_and_unit_norm():
    fake = FakeEmbedder()
    for text in ("a", "uma frase maior com acentuação: ação, índice", "\U0001F600" * 10):
        vector = fake.vector(text)
        assert len(vector) == 768 == fake.model.dimension
        assert all(math.isfinite(v) for v in vector)
        assert abs(math.sqrt(sum(v * v for v in vector)) - 1.0) < 1e-6


def test_vector_survives_the_wire_format_exactly():
    fake = FakeEmbedder()
    vector = fake.vector("ida e volta")
    assert list(contract.decode_embedding(contract.encode_embedding(vector), 768)) == vector


def test_dimension_is_configurable_and_follows_the_model():
    fake = FakeEmbedder(dimension=8)
    assert len(fake.vector("x")) == 8 and fake.model.dimension == 8


def test_embed_batch_and_query_return_the_loaded_model_and_one_vector_per_text():
    fake = FakeEmbedder(dimension=8)
    out = fake.embed_batch(["um", "dois", "três"])
    assert out.model == fake.model and [len(v) for v in out.vectors] == [8, 8, 8]
    assert out.vectors[0] == fake.vector("um")
    assert fake.embed_query("um").vectors == [fake.vector("um")]
    assert fake.calls == [("batch", 3), ("query", 1)]


def test_reranker_scores_are_deterministic_and_rank_the_same_text_first():
    fake = FakeEmbedder()
    passages = [(1, "banana prata"), (2, "pergunta sobre o índice"), (3, "outro assunto")]
    first = fake.rerank("pergunta sobre o índice", passages)
    assert first.model == fake.reranker and first.model.dimension is None
    assert first.scores == fake.rerank("pergunta sobre o índice", passages).scores
    ranked = sorted(first.scores, key=lambda item: item[1], reverse=True)
    assert ranked[0][0] == 2 and ranked[0][1] == pytest.approx(1.0, abs=1e-5)
    assert all(math.isfinite(s) for _, s in first.scores)


# ── modos de falha ────────────────────────────────────────────────────────────────────────────────────────────────
def test_error_mode_raises_for_the_programmed_number_of_calls_only():
    fake = FakeEmbedder(dimension=8)
    fake.fail("error", times=2)
    for _ in range(2):
        with pytest.raises(FakeInferenceError):
            fake.embed_batch(["x"])
    assert fake.embed_batch(["x"]).vectors == [fake.vector("x")]
    fake.fail("error", times=None, ops=("rerank",))
    for _ in range(3):
        with pytest.raises(FakeInferenceError):
            fake.rerank("q", [(1, "p")])
    assert fake.embed_query("q").vectors  # outra operação não é afetada


def test_slow_mode_waits_through_the_injected_sleep_without_real_time():
    clock = fake_amqp.FakeClock()
    fake = FakeEmbedder(dimension=8, sleep=clock.advance)
    start = clock()
    fake.fail("slow", times=1, delay=2.5, ops=("query",))
    fake.embed_query("q")
    assert clock() - start == 2.5 and fake.slept == [2.5]
    fake.embed_query("q")
    assert clock() - start == 2.5  # só uma chamada era lenta


@pytest.mark.parametrize("variant", ["nan", "short", "missing", "wrong_model"])
def test_invalid_mode_produces_responses_the_api_side_validators_refuse(variant):
    fake = FakeEmbedder(dimension=8)
    fake.fail("invalid", variant=variant)
    out = fake.embed_batch(["um", "dois"])
    if variant == "nan":
        assert math.isnan(out.vectors[0][0])
        with pytest.raises(ContractError):
            contract.encode_embedding(out.vectors[0])
    elif variant == "short":
        assert len(out.vectors[0]) == 7
        with pytest.raises(ContractError):
            contract.decode_embedding(_b64(out.vectors[0]), 8)
    elif variant == "missing":
        assert len(out.vectors) == 1
    else:
        assert out.model != fake.model
    # a chamada seguinte volta ao normal
    assert fake.embed_batch(["um"]).vectors == [fake.vector("um")] and fake.embed_batch(["um"]).model == fake.model


def _b64(values):
    import base64
    import struct

    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode("ascii")


@pytest.mark.parametrize("variant", ["nan", "missing", "wrong_ids", "wrong_model"])
def test_invalid_rerank_variants_change_exactly_what_they_say(variant):
    fake = FakeEmbedder(dimension=8)
    fake.fail("invalid", variant=variant, ops=("rerank",))
    out = fake.rerank("q", [(1, "a"), (2, "b")])
    if variant == "nan":
        assert math.isnan(out.scores[0][1])
    elif variant == "missing":
        assert len(out.scores) == 1
    elif variant == "wrong_ids":
        assert {i for i, _ in out.scores} != {1, 2}
    else:
        assert out.model != fake.reranker


def test_unknown_failure_mode_variant_or_operation_is_a_programming_error():
    fake = FakeEmbedder(dimension=8)
    for kwargs in ({"mode": "explode"}, {"mode": "invalid"}, {"mode": "invalid", "variant": "x"},
                   {"mode": "error", "ops": ("outra",)}):
        with pytest.raises(ValueError):
            fake.fail(**kwargs)
    fake.fail("error")
    fake.clear_failures()
    assert fake.embed_batch(["x"]).vectors


# ── consumidor falso ──────────────────────────────────────────────────────────────────────────────────────────────
def _setup(dimension=8, **worker_kwargs):
    clock = fake_amqp.FakeClock()
    broker = fake_amqp.FakeBroker(clock=clock)
    embedder = FakeEmbedder(dimension=dimension)
    worker = FakeEmbedWorker(broker, embedder, **worker_kwargs)
    api = broker.connection().channel()
    return clock, broker, embedder, worker, api


def _batch(embedder, texts=("um", "dois"), attempt=1, **overrides):
    chunks = [Chunk(i, t) for i, t in enumerate(texts)]
    message = contract.build_index_batch(9, NONCE, 0, 1, embedder.model, chunks, attempt)
    message.update(overrides)
    return contract.encode(message, max_bytes=contract.MAX_INDEX_BATCH_BYTES)


def _publish_batch(api, body, topology=embed_topology.REAL):
    api.basic_publish(topology.exchange_index, "embed", body, SimpleNamespace(expiration=None), mandatory=True)


def _put_rpc(broker, queue, body, correlation_id="corr-1"):
    props = SimpleNamespace(reply_to="amq.rabbitmq.reply-to", correlation_id=correlation_id, expiration="3000")
    broker.queues[queue].messages.append(fake_amqp.Message(body, props, queue))


def _events(broker, queue="artigo2md.index.events"):
    return [m.body for m in broker.peek(queue)]


def test_worker_publishes_batch_embedded_before_acking_the_source_message():
    clock, broker, embedder, worker, api = _setup()
    seen_at_ack = []
    original_ack = worker.channel.basic_ack
    worker.channel.basic_ack = lambda tag, *a, **k: (seen_at_ack.append(broker.depth("artigo2md.index.events")),
                                                      original_ack(tag, *a, **k))[1]
    _publish_batch(api, _batch(embedder))
    assert worker.run() == 1
    assert seen_at_ack == [1]  # o evento já estava na fila de eventos quando o ack saiu
    assert broker.depth("artigo2md.index.embed") == 0 and worker.channel.unacked == {}
    [body] = _events(broker)
    event = contract.parse_batch_embedded(body)
    assert (event.run_id, event.run_nonce, event.batch_index, event.batch_count, event.attempt) == (9, NONCE, 0, 1, 1)
    assert event.model == embedder.model
    assert [v.ordinal for v in event.vectors] == [0, 1]
    assert list(event.vectors[0].values) == embedder.vector("um")
    assert list(event.vectors[1].values) == embedder.vector("dois")
    assert worker.embedded == 1 and worker.batches_seen == [(9, 0, 1)]


def test_error_triggers_retry_through_the_retry_queue_with_delay_and_then_succeeds():
    clock, broker, embedder, worker, api = _setup(retry_delay=30.0)
    embedder.fail("error", times=1)
    _publish_batch(api, _batch(embedder))
    worker.run()
    assert worker.retried == 1 and broker.depth("artigo2md.index.events") == 0
    [retry_msg] = broker.peek("artigo2md.index.embed.retry")
    assert retry_msg.properties.expiration == "30000"
    assert contract.parse_index_batch(retry_msg.body).attempt == 2
    clock.advance(31)
    assert worker.run() == 1  # a mensagem voltou à fila `embed` pelo dead-letter e o worker a consome
    assert worker.batches_seen == [(9, 0, 1), (9, 0, 2)] and worker.embedded == 1
    assert contract.parse_batch_embedded(_events(broker)[0]).attempt == 2


def test_after_the_last_attempt_the_batch_goes_to_dead_with_batch_failed_and_no_text():
    clock, broker, embedder, worker, api = _setup(max_attempts=3)
    embedder.fail("error", times=None)
    _publish_batch(api, _batch(embedder, texts=("TRECHO-CONFIDENCIAL",)))
    for _ in range(3):
        worker.run()
        clock.advance(31)
    worker.run()
    assert worker.retried == 2 and worker.failed == 1 and worker.embedded == 0
    assert broker.depth("artigo2md.index.embed.dead") == 1
    [body] = _events(broker)
    failed = contract.parse_batch_failed(body)
    assert (failed.run_id, failed.run_nonce, failed.attempt, failed.code) == (9, NONCE, 3, "inference_failed")
    assert "TRECHO-CONFIDENCIAL" not in body.decode("utf-8")


def test_model_mismatch_is_not_retried():
    clock, broker, embedder, worker, api = _setup()
    other = ModelRef("outro-modelo", "rev-x", embedder.model.dimension)
    _publish_batch(api, contract.encode(
        contract.build_index_batch(9, NONCE, 0, 1, other, [Chunk(0, "x")], 1),
        max_bytes=contract.MAX_INDEX_BATCH_BYTES))
    worker.run()
    assert worker.retried == 0 and worker.failed == 1 and embedder.calls == []
    assert contract.parse_batch_failed(_events(broker)[0]).code == "model_mismatch"
    assert broker.depth("artigo2md.index.embed.dead") == 1


def test_invalid_message_goes_straight_to_dead_without_inference():
    clock, broker, embedder, worker, api = _setup()
    _publish_batch(api, b"nao-e-json")
    _publish_batch(api, _batch(embedder, chunks=[]))
    worker.run()
    assert worker.refused == 2 and embedder.calls == [] and broker.depth("artigo2md.index.events") == 0
    assert broker.depth("artigo2md.index.embed.dead") == 2


def test_invalid_mode_makes_the_worker_emit_an_event_the_api_validator_refuses():
    clock, broker, embedder, worker, api = _setup()
    embedder.fail("invalid", variant="nan")
    _publish_batch(api, _batch(embedder))
    worker.run()
    [body] = _events(broker)
    with pytest.raises(ContractError):
        contract.parse_batch_embedded(body)
    embedder.fail("invalid", variant="missing")
    _publish_batch(api, _batch(embedder))
    worker.run()
    event = contract.parse_batch_embedded(_events(broker)[1])  # válido na forma, mas falta um ordinal
    assert [v.ordinal for v in event.vectors] == [0]


def test_rpc_is_served_before_the_batch_even_when_the_batch_arrived_first():
    clock, broker, embedder, worker, api = _setup()
    _publish_batch(api, _batch(embedder))
    query = contract.encode(contract.build_embed_query(embedder.model, "consulta"),
                            max_bytes=contract.MAX_RPC_REQUEST_BYTES)
    _put_rpc(broker, "artigo2md.rpc.embed_query", query)
    assert worker.step() is True
    assert [c[0] for c in embedder.calls] == ["query", "batch"]
    assert len(worker.rpc_replies) == 1 and worker.embedded == 1


def test_embed_query_rpc_reply_is_valid_and_echoes_the_correlation_id():
    clock, broker, embedder, worker, api = _setup()
    _put_rpc(broker, "artigo2md.rpc.embed_query",
             contract.encode(contract.build_embed_query(embedder.model, "pergunta"),
                             max_bytes=contract.MAX_RPC_REQUEST_BYTES), correlation_id="abc")
    worker.run()
    [reply] = worker.rpc_replies
    assert (reply.reply_to, reply.correlation_id) == ("amq.rabbitmq.reply-to", "abc")
    result = contract.parse_rpc_response(reply.body, contract.TYPE_EMBED_QUERY_RESULT,
                                         expected_model=embedder.model)
    assert list(result.values) == embedder.vector("pergunta")
    assert broker.depth("artigo2md.rpc.embed_query") == 0 and worker.channel.unacked == {}


def test_rerank_rpc_reply_matches_the_scores_and_is_valid():
    clock, broker, embedder, worker, api = _setup()
    passages = [contract.Passage(5, "alfa"), contract.Passage(6, "pergunta")]
    _put_rpc(broker, "artigo2md.rpc.rerank",
             contract.encode(contract.build_rerank(embedder.reranker, "pergunta", passages),
                             max_bytes=contract.MAX_RPC_REQUEST_BYTES))
    worker.run()
    result = contract.parse_rpc_response(worker.rpc_replies[0].body, contract.TYPE_RERANK_RESULT,
                                         expected_model=embedder.reranker, expected_ids=frozenset({5, 6}))
    assert dict(result.scores)[6] > dict(result.scores)[5]


def test_rpc_with_other_model_invalid_body_or_inference_error_gets_an_rpc_error_not_silence():
    clock, broker, embedder, worker, api = _setup()
    other = ModelRef("outro", "rev", embedder.model.dimension)
    _put_rpc(broker, "artigo2md.rpc.embed_query",
             contract.encode(contract.build_embed_query(other, "q"), max_bytes=contract.MAX_RPC_REQUEST_BYTES))
    _put_rpc(broker, "artigo2md.rpc.embed_query", b"lixo")
    embedder.fail("error", ops=("query",))
    _put_rpc(broker, "artigo2md.rpc.embed_query",
             contract.encode(contract.build_embed_query(embedder.model, "q"),
                             max_bytes=contract.MAX_RPC_REQUEST_BYTES))
    worker.run()
    codes = [contract.parse_rpc_response(r.body, contract.TYPE_EMBED_QUERY_RESULT,
                                         expected_model=embedder.model).code for r in worker.rpc_replies]
    assert codes == ["model_mismatch", "invalid_message", "inference_failed"]


@pytest.mark.parametrize("variant", ["nan", "short", "missing", "wrong_model"])
def test_invalid_query_replies_are_refused_by_the_api_side_check(variant):
    clock, broker, embedder, worker, api = _setup()
    embedder.fail("invalid", variant=variant, ops=("query",))
    _put_rpc(broker, "artigo2md.rpc.embed_query",
             contract.encode(contract.build_embed_query(embedder.model, "q"),
                             max_bytes=contract.MAX_RPC_REQUEST_BYTES))
    worker.run()
    with pytest.raises(ContractError):
        contract.parse_rpc_response(worker.rpc_replies[0].body, contract.TYPE_EMBED_QUERY_RESULT,
                                    expected_model=embedder.model)


@pytest.mark.parametrize("variant", ["nan", "missing", "wrong_ids", "wrong_model"])
def test_invalid_rerank_replies_are_refused_by_the_api_side_check(variant):
    clock, broker, embedder, worker, api = _setup()
    embedder.fail("invalid", variant=variant, ops=("rerank",))
    _put_rpc(broker, "artigo2md.rpc.rerank",
             contract.encode(contract.build_rerank(embedder.reranker, "q", [contract.Passage(1, "a"),
                                                                           contract.Passage(2, "b")]),
                             max_bytes=contract.MAX_RPC_REQUEST_BYTES))
    worker.run()
    with pytest.raises(ContractError):
        contract.parse_rpc_response(worker.rpc_replies[0].body, contract.TYPE_RERANK_RESULT,
                                    expected_model=embedder.reranker, expected_ids=frozenset({1, 2}))


def test_slow_mode_advances_the_clock_and_is_reported_in_seconds_of_the_event():
    clock, broker, embedder, worker, api = _setup()
    embedder.sleep = clock.advance
    embedder.fail("slow", delay=4.0, ops=("batch",))
    _publish_batch(api, _batch(embedder))
    worker.run()
    assert contract.parse_batch_embedded(_events(broker)[0]).seconds == 4.0


def test_scoped_worker_only_sees_its_own_scope():
    clock = fake_amqp.FakeClock()
    broker = fake_amqp.FakeBroker(clock=clock)
    embedder = FakeEmbedder(dimension=8)
    scoped = embed_topology.scoped_test_topology("abc123")
    worker = FakeEmbedWorker(broker, embedder, topology=scoped)
    real = FakeEmbedWorker(broker, FakeEmbedder(dimension=8))
    api = broker.connection().channel()
    _publish_batch(api, _batch(embedder), scoped)
    assert real.run() == 0 and worker.run() == 1
    assert broker.depth(scoped.queue_events) == 1 and broker.depth("artigo2md.index.events") == 0


def test_fake_embedder_does_not_import_heavy_modules():
    code = ("import sys; sys.path.insert(0, 'tests'); import fake_embedder\n"
            "bad = ('pika','psutil','torch','sentence_transformers','transformers','httpx','docling')\n"
            "print([m for m in sys.modules if m.split('.')[0] in bad])")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
