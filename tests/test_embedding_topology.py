"""Topologia da indexação (tarefa 6.2 de `document-index`): canal falso, sem broker."""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

import fake_amqp
from artigo2md.embedding import topology
from artigo2md.embedding.topology import ScopeError, TopologyMismatch
from artigo2md.jobqueue import topology as conversion_topology

SPEC = Path(__file__).resolve().parent.parent / "docs" / "specs" / "document-index"


def _channel(broker=None):
    broker = broker or fake_amqp.FakeBroker()
    return broker, broker.connection().channel()


def _snapshot(broker):
    return (dict(broker.exchanges), {n: (q.durable, dict(q.arguments)) for n, q in broker.queues.items()},
            sorted(broker.bindings))


def test_declares_the_new_objects_with_the_expected_arguments():
    broker, channel = _channel()
    topology.declare(channel)
    assert {n: (e["type"], e["durable"], e["arguments"]) for n, e in broker.exchanges.items()} == {
        "artigo2md.index": ("direct", True, {}),
        "artigo2md.index.retry": ("direct", True, {}),
        "artigo2md.index.dead": ("direct", True, {}),
        "artigo2md.events": ("topic", True, {}),
    }
    classic = {"x-queue-type": "classic"}
    assert {n: (q.durable, q.arguments) for n, q in broker.queues.items()} == {
        "artigo2md.index.embed": (True, classic),
        "artigo2md.index.embed.retry": (True, {**classic, "x-dead-letter-exchange": "artigo2md.index",
                                               "x-dead-letter-routing-key": "embed"}),
        "artigo2md.index.embed.dead": (True, classic),
        "artigo2md.index.events": (True, classic),
        "artigo2md.rpc.embed_query": (True, classic),
        "artigo2md.rpc.rerank": (True, classic),
    }
    assert set(broker.bindings) == {
        ("artigo2md.index", "artigo2md.index.embed", "embed"),
        ("artigo2md.index.retry", "artigo2md.index.embed.retry", "embed"),
        ("artigo2md.index.dead", "artigo2md.index.embed.dead", "dead"),
        ("artigo2md.events", "artigo2md.index.events", "index.#"),
    }


def test_retry_queue_has_no_ttl_so_retry_delay_never_changes_the_topology():
    for queue in topology.QUEUES:
        assert not any(key.startswith("x-message-ttl") or key == "x-expires" for key in queue.arguments)


def test_declaration_is_idempotent_across_channels_and_connections():
    broker, channel = _channel()
    topology.declare(channel)
    snapshot = _snapshot(broker)
    topology.declare(channel)
    topology.declare(broker.connection().channel())
    assert _snapshot(broker) == snapshot


def test_declaring_does_not_change_the_conversion_topology_and_works_on_top_of_it():
    broker, channel = _channel()
    conversion_topology.declare(channel)
    before = _snapshot(broker)
    topology.declare(channel)
    after = _snapshot(broker)
    for name in ("artigo2md.jobs", "artigo2md.retry", "artigo2md.dead", "artigo2md.events"):
        assert after[0][name] == before[0][name]
    for name, spec in before[1].items():
        assert after[1][name] == spec
    assert set(before[2]) <= set(after[2])
    # a conversão declarada depois da indexação continua idempotente
    conversion_topology.declare(channel)
    assert _snapshot(broker) == after


@pytest.mark.parametrize("kind,name,preexisting", [
    ("queue", "artigo2md.index.embed", dict(durable=False)),
    ("queue", "artigo2md.index.embed.retry", dict(durable=True, arguments={"x-message-ttl": 5000})),
    ("queue", "artigo2md.rpc.rerank", dict(durable=False)),
    ("exchange", "artigo2md.index", dict(exchange_type="topic", durable=True)),
])
def test_incompatible_existing_object_raises_topology_mismatch_and_nothing_changes(kind, name, preexisting):
    broker, channel = _channel()
    if kind == "queue":
        channel.queue_declare(queue=name, **preexisting)
    else:
        channel.exchange_declare(exchange=name, **preexisting)
    before = _snapshot(broker)
    with pytest.raises(TopologyMismatch) as info:
        topology.declare(broker.connection().channel())
    assert info.value.object_name == name
    assert "configuração diferente" in info.value.message and "Nada foi alterado" in info.value.message
    after = _snapshot(broker)
    for n, e in before[0].items():
        assert after[0][n] == e
    for n, q in before[1].items():
        assert after[1][n] == q


def test_other_errors_are_not_masked_as_topology_mismatch():
    broker, channel = _channel()
    broker.set_down()
    with pytest.raises(Exception) as info:
        topology.declare(channel)
    assert not isinstance(info.value, TopologyMismatch)


# ── a fila de eventos da conversão não recebe `index.*` (6.2.3) ──────────────────────────────────────────────────
def test_conversion_events_queue_does_not_receive_index_events_and_the_reverse():
    broker, channel = _channel()
    conversion_topology.declare(channel)
    topology.declare(channel)
    for key in ("index.batch_embedded", "index.batch_failed"):
        channel.basic_publish("artigo2md.events", key, b"{}", SimpleNamespace(expiration=None))
    channel.basic_publish("artigo2md.events", "job.result", b"{}", SimpleNamespace(expiration=None))
    assert broker.depth("artigo2md.events.all") == 1  # só o `job.result`
    assert broker.depth("artigo2md.index.events") == 2  # só os dois `index.*`
    assert not fake_amqp.topic_matches("job.#", "index.batch_embedded")
    assert fake_amqp.topic_matches("index.#", "index.batch_failed")


def test_embed_message_expiring_in_retry_returns_to_the_embed_queue_with_the_clock():
    clock = fake_amqp.FakeClock()
    broker = fake_amqp.FakeBroker(clock=clock)
    channel = broker.connection().channel()
    topology.declare(channel)
    channel.basic_publish("artigo2md.index.retry", "embed", b"{}", SimpleNamespace(expiration="30000"))
    assert broker.depth("artigo2md.index.embed.retry") == 1 and broker.depth("artigo2md.index.embed") == 0
    clock.advance(31)
    assert broker.depth("artigo2md.index.embed.retry") == 0 and broker.depth("artigo2md.index.embed") == 1


# ── escopo de teste com prefixo próprio (FR-033, dec-032) ─────────────────────────────────────────────────────────
def test_test_scope_renames_every_object_including_the_events_exchange():
    scoped = topology.scoped_test_topology("abc123")
    real_names = {e.name for e in topology.REAL.exchanges} | {q.name for q in topology.REAL.queues}
    scoped_names = {e.name for e in scoped.exchanges} | {q.name for q in scoped.queues}
    assert scoped_names.isdisjoint(real_names)
    assert all(n.startswith("artigo2md.test.abc123.") for n in scoped_names)
    assert scoped.exchange_events == "artigo2md.test.abc123.events"
    assert scoped.queue_events == "artigo2md.test.abc123.index.events"
    assert scoped.scope == "test" and topology.REAL.scope == "real"


def test_test_scope_messages_never_reach_the_real_queues():
    broker, channel = _channel()
    topology.declare(channel)
    scoped = topology.scoped_test_topology("abc123")
    topology.declare(channel, scoped)
    channel.basic_publish(scoped.exchange_index, "embed", b"{}", SimpleNamespace(expiration=None))
    channel.basic_publish(scoped.exchange_events, "index.batch_embedded", b"{}", SimpleNamespace(expiration=None))
    assert broker.depth(scoped.queue_embed) == 1 and broker.depth(scoped.queue_events) == 1
    for real_queue in ("artigo2md.index.embed", "artigo2md.index.events", "artigo2md.index.embed.retry",
                       "artigo2md.index.embed.dead"):
        assert broker.depth(real_queue) == 0
    # e o contrário: mensagem real não chega à fila de teste
    channel.basic_publish("artigo2md.index", "embed", b"{}", SimpleNamespace(expiration=None))
    assert broker.depth("artigo2md.index.embed") == 1 and broker.depth(scoped.queue_embed) == 1


def test_two_test_scopes_are_isolated_from_each_other():
    broker, channel = _channel()
    a, b = topology.scoped_test_topology("aaaaaa"), topology.scoped_test_topology("bbbbbb")
    topology.declare(channel, a)
    topology.declare(channel, b)
    channel.basic_publish(a.exchange_index, "embed", b"{}", SimpleNamespace(expiration=None))
    assert broker.depth(a.queue_embed) == 1 and broker.depth(b.queue_embed) == 0


@pytest.mark.parametrize("token", ["", "ab", "ABCDEF", "abc-123", "abc.123", "a" * 33, "../real", "abc 123", None, 5])
def test_invalid_test_scope_token_is_refused_in_portuguese_before_declaring_anything(token):
    with pytest.raises(ScopeError) as info:
        topology.scoped_test_topology(token)
    assert "escopo de teste" in str(info.value)


def test_declaring_a_scoped_topology_with_a_mismatch_reports_the_scoped_name():
    broker, channel = _channel()
    scoped = topology.scoped_test_topology("abc123")
    channel.queue_declare(queue=scoped.queue_rpc_rerank, durable=False)
    with pytest.raises(TopologyMismatch) as info:
        topology.declare(broker.connection().channel(), scoped)
    assert info.value.object_name == scoped.queue_rpc_rerank


# ── documento e código não divergem ───────────────────────────────────────────────────────────────────────────────
def test_names_match_the_queue_index_contract_table():
    text = (SPEC / "contracts" / "queue-index.md").read_text(encoding="utf-8")
    section = text.split("## Topologia nova", 1)[1].split("\n## ", 1)[0]
    rows = re.findall(r"^\| (Exchange|Fila) \| (?:direct|topic|classic) \| `(artigo2md\.[\w.]+)` \|", section,
                      flags=re.M)
    documented = {name for _, name in rows}
    code = {e.name for e in topology.REAL.exchanges if e.name != "artigo2md.events"} | {
        q.name for q in topology.REAL.queues}
    assert documented == code
    for key in (topology.RK_EMBED, topology.RK_DEAD, topology.RK_INDEX_EVENTS):
        assert f"`{key}`" in section, key


def test_module_does_not_import_pika_or_heavy_modules():
    code = ("import sys, artigo2md.embedding.topology, artigo2md.embedding.settings\n"
            "bad = ('pika','psutil','torch','sentence_transformers','httpx','docling')\n"
            "print([m for m in sys.modules if m.split('.')[0] in bad or m.startswith('artigo2md.llm')])")
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == "[]"
