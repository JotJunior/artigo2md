"""Processo principal do `embed-worker` (tarefa 6.4 de `document-index`): broker, filho e relógio falsos."""
from __future__ import annotations

import subprocess
import sys
from types import SimpleNamespace

import pytest

import fake_amqp
from fake_embedder import FakeChild, FakeEmbedder

from artigo2md.embedding import contract, service as svc
from artigo2md.embedding import topology as embed_topology
from artigo2md.embedding.contract import Chunk, ModelRef, Passage
from artigo2md.embedding.settings import Credentials, EmbedSettings
from artigo2md.jobqueue.memory import MemoryGate, MemoryReading

NONCE = "Zm9vYmFyYmF6cXV4MTIzNA"
SECRET = "TRECHO-CONFIDENCIAL-NAO-LOGAR"
EMBED, RETRY, DEAD = "artigo2md.index.embed", "artigo2md.index.embed.retry", "artigo2md.index.embed.dead"
EVENTS = "artigo2md.index.events"


def _props(**kw):
    return SimpleNamespace(**kw)


class Env:
    def __init__(self, *, min_free_memory_mb=0, max_attempts=3, retry_delay=30.0, gate=None, test_scope=None):
        self.clock = fake_amqp.FakeClock()
        self.broker = fake_amqp.FakeBroker(clock=self.clock)
        self.embedder = FakeEmbedder(dimension=8)
        self.child = FakeChild(self.embedder)
        self.logs: list[str] = []
        self.settings = EmbedSettings(
            port=5672, credentials=Credentials("u", "p", "ambiente"), min_free_memory_mb=min_free_memory_mb,
            retry_delay=retry_delay, max_attempts=max_attempts, test_scope=test_scope)
        self.service = svc.EmbedService(
            self.settings, self.child, gate=gate, connect=lambda s: self.broker.connection(), properties=_props,
            log=self.logs.append, clock=self.clock, wait=lambda s: None, poll_interval=0)
        self.api = self.broker.connection().channel()
        self.topology = self.settings.topology

    def start(self):
        for _ in range(3):
            self.service.step()
        assert self.service.state == svc.READY
        return self

    def steps(self, n=6):
        for _ in range(n):
            self.service.step()

    def batch_body(self, texts=("um", "dois"), attempt=1, **overrides):
        message = contract.build_index_batch(
            9, NONCE, 0, 1, self.embedder.model, [Chunk(i, t) for i, t in enumerate(texts)], attempt)
        message.update(overrides)
        return contract.encode(message, max_bytes=contract.MAX_INDEX_BATCH_BYTES)

    def publish(self, body):
        self.api.basic_publish(self.topology.exchange_index, "embed", body, _props(expiration=None), mandatory=True)

    def put(self, queue, body, props=None, redelivered=False):
        self.broker.queues[queue].messages.append(fake_amqp.Message(body, props or _props(expiration=None), queue,
                                                                    redelivered))

    def rpc(self, queue, message, reply_to="reply-q", correlation_id="corr-1", redelivered=False):
        props = _props(reply_to=reply_to, correlation_id=correlation_id, expiration="3000")
        self.put(queue, contract.encode(message, max_bytes=contract.MAX_RPC_REQUEST_BYTES), props, redelivered)

    def events(self):
        return [m.body for m in self.broker.peek(EVENTS)]


@pytest.fixture
def env():
    return Env().start()


# ── lote: evento antes do ack ───────────────────────────────────────────────────────────────────────────────────
def test_event_is_published_with_confirmation_before_the_ack(env):
    seen = []
    original = env.service._channel.basic_ack
    env.service._channel.basic_ack = lambda delivery_tag, *a, **k: (
        seen.append(env.broker.depth(EVENTS)), original(delivery_tag, *a, **k))[1]
    env.publish(env.batch_body())
    env.steps(2)
    assert seen == [1]
    assert env.service._channel.confirm is True and env.service._channel.prefetch_count == 1
    event = contract.parse_batch_embedded(env.events()[0])
    assert (event.run_id, event.run_nonce, event.attempt, event.model) == (9, NONCE, 1, env.embedder.model)
    assert list(event.vectors[0].values) == env.embedder.vector("um") and event.seconds == 0.25
    assert env.broker.depth(EMBED) == 0 and env.service._channel.unacked == {}


def test_broker_that_does_not_confirm_the_event_leaves_the_batch_unacked_and_reconnects(env):
    env.broker.nack_next_publishes = 1
    env.publish(env.batch_body())
    env.steps(1)
    assert env.service.state == svc.RECONNECTING and env.broker.depth(EVENTS) == 0
    assert env.broker.depth(EMBED) == 1  # voltou à fila sem ack
    env.steps(8)  # reconecta; a reentrega chega `redelivered` e conta como tentativa (sinal de queda)
    assert env.child.calls == ["batch"]  # o lote NÃO rodou de novo: a reentrega virou tentativa falha
    [retry] = env.broker.peek(RETRY)
    assert contract.parse_index_batch(retry.body).attempt == 2


# ── tentativas, retry e dead ────────────────────────────────────────────────────────────────────────────────────
def _settle(env, seconds=31):
    env.clock.advance(seconds)
    env.broker.depth(RETRY)
    env.steps(3)


def test_inference_error_goes_to_retry_with_delay_then_succeeds(env):
    env.embedder.fail("error", times=1)
    env.publish(env.batch_body())
    env.steps(3)
    [retry] = env.broker.peek(RETRY)
    assert retry.properties.expiration == "30000" and contract.parse_index_batch(retry.body).attempt == 2
    assert env.broker.depth(EVENTS) == 0 and env.broker.depth(DEAD) == 0
    _settle(env)
    assert contract.parse_batch_embedded(env.events()[0]).attempt == 2


def test_after_three_attempts_batch_goes_to_dead_with_batch_failed_and_no_text():
    env = Env().start()
    env.embedder.fail("error", times=None)
    env.publish(env.batch_body(texts=(SECRET,)))
    env.steps(3)
    for _ in range(2):
        _settle(env)
    [body] = env.events()
    failed = contract.parse_batch_failed(body)
    assert (failed.run_id, failed.run_nonce, failed.attempt, failed.code) == (9, NONCE, 3, "inference_failed")
    [dead] = env.broker.peek(DEAD)
    assert contract.parse_index_batch(dead.body).attempt == 3  # a mensagem de origem, intacta
    assert dead.properties.headers[svc.CODE_HEADER] == "inference_failed"
    assert env.broker.depth(RETRY) == 0 and env.broker.depth(EMBED) == 0
    assert SECRET not in body.decode() and SECRET not in " ".join(env.logs)
    assert SECRET not in str(dead.properties.headers)


def test_max_attempts_one_means_no_retry():
    env = Env(max_attempts=1).start()
    env.embedder.fail("error", times=None)
    env.publish(env.batch_body())
    env.steps(3)
    assert env.broker.depth(RETRY) == 0 and env.broker.depth(DEAD) == 1


def test_child_death_counts_as_a_failed_attempt_worker_crashed():
    env = Env().start()
    env.child.crash(times=1)
    env.publish(env.batch_body())
    env.steps(3)
    assert env.child.alive is False and env.broker.depth(RETRY) == 1 and env.broker.depth(EVENTS) == 0
    _settle(env)  # o filho é recriado na próxima chamada e a nova tentativa funciona
    assert contract.parse_batch_embedded(env.events()[0]).attempt == 2 and env.child.alive is True


def test_child_that_keeps_dying_ends_in_dead_with_code_worker_crashed():
    env = Env().start()
    env.child.crash(times=99)
    env.publish(env.batch_body())
    env.steps(3)
    for _ in range(2):
        _settle(env)
    failed = contract.parse_batch_failed(env.events()[0])
    assert (failed.code, failed.attempt) == ("worker_crashed", 3) and env.broker.depth(DEAD) == 1


def test_redelivered_delivery_counts_as_attempt_and_does_not_run_the_batch(env):
    env.put(EMBED, env.batch_body(), redelivered=True)
    env.steps(3)
    assert env.child.calls == []
    assert contract.parse_index_batch(env.broker.peek(RETRY)[0].body).attempt == 2


def test_redelivered_on_the_last_attempt_goes_to_dead_with_batch_failed(env):
    env.put(EMBED, env.batch_body(attempt=3), redelivered=True)
    env.steps(3)
    assert env.child.calls == [] and env.broker.depth(DEAD) == 1
    assert contract.parse_batch_failed(env.events()[0]).code == "worker_crashed"


def test_model_mismatch_is_final_no_retry(env):
    other = ModelRef("outro-modelo", "rev", env.embedder.model.dimension)
    message = contract.build_index_batch(9, NONCE, 0, 1, other, [Chunk(0, "x")], 1)
    env.publish(contract.encode(message, max_bytes=contract.MAX_INDEX_BATCH_BYTES))
    env.steps(3)
    assert env.broker.depth(RETRY) == 0 and env.broker.depth(DEAD) == 1
    assert contract.parse_batch_failed(env.events()[0]).code == "model_mismatch"


def test_invalid_message_with_attributable_run_goes_to_dead_with_batch_failed(env):
    env.publish(env.batch_body(chunks=[]))
    env.steps(3)
    assert env.child.calls == [] and env.broker.depth(DEAD) == 1 and env.broker.depth(RETRY) == 0
    failed = contract.parse_batch_failed(env.events()[0])
    assert (failed.run_id, failed.code) == (9, "invalid_message")


def test_unparseable_message_goes_to_dead_without_event_and_unsupported_version_has_its_code(env):
    env.publish(b"nao-e-json")
    env.publish(env.batch_body(schema_version=2))
    env.steps(5)
    assert env.broker.depth(DEAD) == 2 and env.child.calls == []
    assert [contract.parse_batch_failed(b).code for b in env.events()] == ["unsupported_schema_version"]
    assert env.service._channel.unacked == {}


@pytest.mark.parametrize("variant,retried,dead_code", [
    ("nan", True, "inference_failed"), ("short", True, "inference_failed"), ("missing", True, "inference_failed"),
    ("wrong_model", False, "model_mismatch")])
def test_bad_child_output_never_becomes_an_event(variant, retried, dead_code):
    env = Env(max_attempts=1 if not retried else 2).start()
    env.embedder.fail("invalid", variant=variant, ops=("batch",), times=None)
    env.publish(env.batch_body())
    env.steps(3)
    if retried:
        assert env.broker.depth(RETRY) == 1 and env.broker.depth(EVENTS) == 0
    else:
        assert env.broker.depth(DEAD) == 1
        assert contract.parse_batch_failed(env.events()[0]).code == dead_code
    assert not any(b'"batch_embedded"' in b for b in env.events())


# ── portão de memória ───────────────────────────────────────────────────────────────────────────────────────────
def test_low_memory_requeues_without_counting_an_attempt_and_resumes_later():
    reading = {"mb": 100.0}
    gate = MemoryGate(1000, reader=lambda: MemoryReading(reading["mb"], 65536.0))
    env = Env(min_free_memory_mb=1000, gate=gate).start()
    env.publish(env.batch_body())
    env.steps(3)
    assert env.child.calls == [] and env.broker.depth(RETRY) == 0 and env.broker.depth(DEAD) == 0
    assert env.broker.depth(EMBED) == 1 and env.broker.peek(EMBED)[0].redelivered is True
    assert any("Memória livre insuficiente" in line for line in env.logs)
    env.steps(5)  # ainda dentro dos 10 s de espera: não consome nem repete a tentativa
    assert env.child.calls == [] and env.broker.depth(EMBED) == 1
    reading["mb"] = 8000.0
    env.clock.advance(11)
    env.steps(4)
    event = contract.parse_batch_embedded(env.events()[0])
    assert event.attempt == 1 and env.broker.depth(RETRY) == 0  # a reentrega própria NÃO contou como tentativa
    assert gate.reserved_mb == 0  # a reserva foi liberada depois do carregamento


def test_gate_is_not_consulted_when_the_child_is_already_loaded_or_the_minimum_is_zero():
    def reader():
        raise AssertionError("o portão não deve ler a memória")

    env = Env(min_free_memory_mb=0, gate=MemoryGate(0, reader=reader)).start()
    env.publish(env.batch_body())
    env.steps(3)
    assert env.broker.depth(EVENTS) == 1
    warm = Env(min_free_memory_mb=1000, gate=MemoryGate(1000, reader=reader)).start()
    warm.child.alive = True
    warm.publish(warm.batch_body())
    warm.steps(3)
    assert warm.broker.depth(EVENTS) == 1


# ── RPC ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _reply_queue(env, name="reply-q"):
    env.api.queue_declare(queue=name, durable=True)
    return name


def _reply(env, name="reply-q"):
    [msg] = env.broker.peek(name)
    return msg


def test_rpc_is_served_before_a_batch_that_arrived_first(env):
    _reply_queue(env)
    env.publish(env.batch_body())
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, "pergunta"))
    env.steps(3)
    assert env.child.calls == ["embed_query", "batch"]


def test_embed_query_reply_is_valid_non_persistent_and_carries_the_correlation_id(env):
    _reply_queue(env)
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, "pergunta"),
            correlation_id="abc")
    env.steps(2)
    msg = _reply(env)
    assert msg.properties.correlation_id == "abc" and msg.properties.delivery_mode == 1
    result = contract.parse_rpc_response(msg.body, contract.TYPE_EMBED_QUERY_RESULT, expected_model=env.embedder.model)
    assert list(result.values) == env.embedder.vector("pergunta")
    assert env.service._channel.unacked == {}


def test_rerank_reply_has_exactly_the_requested_ids(env):
    _reply_queue(env)
    request = contract.build_rerank(env.embedder.reranker, "pergunta", [Passage(5, "alfa"), Passage(6, "pergunta")])
    env.rpc("artigo2md.rpc.rerank", request)
    env.steps(2)
    result = contract.parse_rpc_response(_reply(env).body, contract.TYPE_RERANK_RESULT,
                                         expected_model=env.embedder.reranker, expected_ids=frozenset({5, 6}))
    assert dict(result.scores)[6] > dict(result.scores)[5]


def test_rpc_crash_is_discarded_never_requeued_and_the_service_keeps_working(env):
    _reply_queue(env)
    env.child.crash(times=1)
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, SECRET))
    env.steps(3)
    assert env.broker.depth("reply-q") == 0 and env.broker.depth("artigo2md.rpc.embed_query") == 0
    assert env.service._channel.unacked == {} and env.child.alive is False
    assert SECRET not in " ".join(env.logs)
    env.publish(env.batch_body())
    env.steps(3)
    assert env.broker.depth(EVENTS) == 1 and env.child.alive is True


@pytest.mark.parametrize("kind", ["no_reply_to", "no_correlation", "redelivered"])
def test_rpc_without_destination_or_redelivered_is_discarded_without_calling_the_child(env, kind):
    _reply_queue(env)
    message = contract.build_embed_query(env.embedder.model, "q")
    if kind == "no_reply_to":
        env.rpc("artigo2md.rpc.embed_query", message, reply_to="")
    elif kind == "no_correlation":
        env.rpc("artigo2md.rpc.embed_query", message, correlation_id="")
    else:
        env.rpc("artigo2md.rpc.embed_query", message, redelivered=True)
    env.steps(3)
    assert env.child.calls == [] and env.broker.depth("reply-q") == 0
    assert env.broker.depth("artigo2md.rpc.embed_query") == 0 and env.service._channel.unacked == {}


def test_rpc_errors_come_back_as_rpc_error_with_stable_codes(env):
    _reply_queue(env)
    other = ModelRef("outro", "rev", env.embedder.model.dimension)
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(other, "q"))
    env.put("artigo2md.rpc.embed_query", b"lixo", _props(reply_to="reply-q", correlation_id="c2", expiration=None))
    env.embedder.fail("error", ops=("query",))
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, "q"), correlation_id="c3")
    env.steps(6)
    codes = [contract.parse_rpc_response(m.body, contract.TYPE_EMBED_QUERY_RESULT,
                                         expected_model=env.embedder.model).code for m in env.broker.peek("reply-q")]
    assert codes == ["model_mismatch", "invalid_message", "inference_failed"]
    assert [m.properties.correlation_id for m in env.broker.peek("reply-q")] == ["corr-1", "c2", "c3"]


@pytest.mark.parametrize("variant,code", [("nan", "inference_failed"), ("short", "inference_failed"),
                                          ("missing", "inference_failed"), ("wrong_model", "model_mismatch")])
def test_bad_query_output_from_the_child_becomes_rpc_error_never_a_bad_vector(env, variant, code):
    _reply_queue(env)
    env.embedder.fail("invalid", variant=variant, ops=("query",))
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, "q"))
    env.steps(2)
    result = contract.parse_rpc_response(_reply(env).body, contract.TYPE_EMBED_QUERY_RESULT,
                                         expected_model=env.embedder.model)
    assert result.code == code


@pytest.mark.parametrize("variant,code", [("nan", "inference_failed"), ("missing", "inference_failed"),
                                          ("wrong_ids", "inference_failed"), ("wrong_model", "model_mismatch")])
def test_bad_rerank_output_from_the_child_becomes_rpc_error(env, variant, code):
    _reply_queue(env)
    env.embedder.fail("invalid", variant=variant, ops=("rerank",))
    env.rpc("artigo2md.rpc.rerank", contract.build_rerank(env.embedder.reranker, "q",
                                                          [Passage(1, "a"), Passage(2, "b")]))
    env.steps(2)
    result = contract.parse_rpc_response(_reply(env).body, contract.TYPE_RERANK_RESULT,
                                         expected_model=env.embedder.reranker, expected_ids=frozenset({1, 2}))
    assert result.code == code


def test_requester_gone_is_not_an_error_and_the_request_is_acked(env):
    env.rpc("artigo2md.rpc.embed_query", contract.build_embed_query(env.embedder.model, "q"),
            reply_to="amq.rabbitmq.reply-to")  # nenhuma fila com esse nome no fake: não roteável
    env.steps(3)
    assert env.service.state == svc.READY and env.service._channel.unacked == {}
    assert any("solicitante ausente" in line for line in env.logs)


# ── FR-006 / FR-040 ─────────────────────────────────────────────────────────────────────────────────────────────
def test_logs_never_contain_chunk_or_query_text():
    env = Env().start()
    env.embedder.fail("error", times=None)
    env.publish(env.batch_body(texts=(SECRET,)))
    env.publish(b'{"run_id": 1, "run_nonce": "' + SECRET.encode() + b'"}')
    env.steps(4)
    _settle(env)
    assert env.logs == [] or SECRET not in " ".join(env.logs)
    for message in env.broker.peek(EVENTS) + env.broker.peek(DEAD)[1:]:
        assert SECRET not in str(message.properties)


def test_main_process_never_loads_heavy_or_database_modules():
    code = ("import sys, artigo2md.embedding.service\n"
            "bad = ('pika','psutil','torch','sentence_transformers','transformers','docling','pymupdf4llm',"
            "'psycopg','psycopg_pool','httpx','pypdfium2')\n"
            "print([m for m in sys.modules if m.split('.')[0] in bad or m.startswith(('artigo2md.store',"
            "'artigo2md.llm','artigo2md.api','artigo2md.router','artigo2md.engines'))])")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"


# ── ciclo de vida, códigos de saída ────────────────────────────────────────────────────────────────────────────
def test_stop_cancels_consumers_closes_and_kills_the_child_with_exit_zero():
    env = Env().start()
    env.service.request_stop()
    assert env.service.run(install_signals=False) == 0
    assert env.service.state == svc.STOPPED and env.child.killed and env.child.shut_down
    assert all(not q.consumers for q in env.broker.queues.values())


def test_incompatible_topology_exits_with_code_5_and_credentials_refused_with_code_4():
    env = Env()
    env.api.queue_declare(queue=EMBED, durable=False)
    assert env.service.run(install_signals=False) == 5
    assert any("configuração diferente" in line for line in env.logs)

    class ProbableAuthenticationError(Exception):
        pass

    refused = Env()
    refused.service._connect = lambda s: (_ for _ in ()).throw(ProbableAuthenticationError("x"))
    assert refused.service.run(install_signals=False) == 4
    assert all("senha" not in line.lower() for line in refused.logs)


def test_broker_down_backs_off_and_recovers():
    env = Env()
    env.broker.set_down()
    env.steps(2)
    assert env.service.state == svc.RECONNECTING and any("RabbitMQ inacessível" in l for l in env.logs)
    env.broker.set_up()
    env.clock.advance(60)
    env.steps(3)
    assert env.service.state == svc.READY


def test_test_scope_service_uses_only_its_own_queues():
    env = Env(test_scope="abc123").start()
    scoped = env.topology
    assert scoped.queue_embed.startswith("artigo2md.test.abc123.")
    real = Env.__new__(Env)  # nenhuma fila real foi declarada por este serviço
    assert EMBED not in env.broker.queues and scoped.queue_embed in env.broker.queues
    env.api.basic_publish(scoped.exchange_index, "embed", env.batch_body(), _props(expiration=None), mandatory=True)
    env.steps(2)
    assert env.broker.depth(scoped.queue_events) == 1
    del real


def test_mirrored_constants_still_match_the_conversion_slot():
    from artigo2md.jobqueue import slot

    for name in ("BACKOFF_START", "BACKOFF_MAX", "CODE_HEADER", "REASON_HEADER", "ATTEMPTS_HEADER",
                 "FAILED_AT_HEADER", "BROKER_DOWN"):
        assert getattr(svc, name) == getattr(slot, name), name
    assert svc.CredentialsRefused("x").message == slot.CredentialsRefused("x").message
