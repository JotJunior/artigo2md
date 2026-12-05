"""Isolamento do broker nos testes com banco de teste (feature document-index, tarefa 7.3.2; FR-033).

Sem broker: o `fake_amqp` faz de conta de RabbitMQ. A regra: a topologia de teste (`artigo2md.test.<token>.`) nunca
coincide, em nome algum, com a real, e nenhuma mensagem publicada no escopo de teste chega a uma fila real — nem na
fila de indexação do `embed-worker`, nem na de eventos do índice, nem nas filas da conversão. A escolha da topologia
pelo escopo do índice (`topology_for_scope`) é o ponto único que impede um banco de teste de resolver para nomes reais.
"""
from __future__ import annotations

import dataclasses
import re
from types import SimpleNamespace

import fake_amqp
import pytest

from artigo2md.embedding import topology as t
from artigo2md.embedding.topology import REAL, ScopeError, scoped_test_topology, topology_for_scope
from artigo2md.jobqueue import topology as conversion_topology

TOKEN = "isol8abc123"
OTHER_TOKEN = "outro456xyz"


def _names(topology: t.Topology) -> set[str]:
    return (
        {e.name for e in topology.exchanges}
        | {q.name for q in topology.queues}
        | {topology.exchange_events, topology.queue_rpc_embed_query, topology.queue_rpc_rerank}
    )


def _all_conversion_names() -> set[str]:
    return (
        {e.name for e in conversion_topology.EXCHANGES}
        | {q.name for q in conversion_topology.QUEUES}
        | {b.exchange for b in conversion_topology.BINDINGS}
        | {b.queue for b in conversion_topology.BINDINGS}
    )


def test_no_test_name_equals_a_real_name_in_the_index_or_the_conversion_topology():
    scoped = scoped_test_topology(TOKEN)
    real_names = _names(REAL) | _all_conversion_names()
    assert _names(scoped) and not (_names(scoped) & real_names)
    # Inclusive o exchange de eventos: no escopo de teste ele NÃO é o `artigo2md.events` da conversão.
    assert REAL.exchange_events == conversion_topology.EXCHANGE_EVENTS != scoped.exchange_events
    for name in _names(scoped):
        assert name.startswith(f"{t.TEST_PREFIX}{TOKEN}.")
    for spec in scoped.bindings:
        assert {spec.exchange, spec.queue} <= _names(scoped)  # nenhum binding de teste aponta para objeto real


def test_two_test_scopes_do_not_share_names_either():
    assert not (_names(scoped_test_topology(TOKEN)) & _names(scoped_test_topology(OTHER_TOKEN)))


def test_test_names_follow_the_documented_shape_and_keep_the_real_suffixes():
    scoped = scoped_test_topology(TOKEN)
    assert re.fullmatch(rf"artigo2md\.test\.{TOKEN}\.index\.embed", scoped.queue_embed)
    assert scoped.queue_embed.removeprefix(f"{t.TEST_PREFIX}{TOKEN}.") == REAL.queue_embed.removeprefix(t.REAL_PREFIX)
    assert scoped.scope == "test" and REAL.scope == "real"


@pytest.mark.parametrize("token", ["", "AB", "abcde", "ABCDEF", "abc def", "abc.def1", "a" * 33, None, 5])
def test_invalid_scope_token_is_refused_before_declaring_anything(token):
    with pytest.raises(ScopeError, match="6 a 32"):
        scoped_test_topology(token)


def _publish_everything(channel, topology: t.Topology) -> int:
    """Publica uma mensagem em cada exchange/fila do escopo, com `mandatory`; devolve quantas foram roteadas."""
    props = SimpleNamespace(delivery_mode=2, expiration=None)
    routed = 0
    for exchange, key in (
        (topology.exchange_index, t.RK_EMBED), (topology.exchange_retry, t.RK_EMBED),
        (topology.exchange_dead, t.RK_DEAD), (topology.exchange_events, "index.batch_embedded"),
        ("", topology.queue_rpc_embed_query), ("", topology.queue_rpc_rerank),
    ):
        channel.basic_publish(exchange, key, b'{"schema_version": 1, "type": "index_batch"}', props, mandatory=False)
        routed += 1
    return routed


def test_messages_published_in_the_test_scope_never_reach_a_real_queue():
    broker = fake_amqp.FakeBroker()
    channel = broker.connection().channel()
    t.declare(channel, REAL)
    conversion_topology.declare(channel, conversion_topology.EXCHANGES, conversion_topology.QUEUES,
                                conversion_topology.BINDINGS)
    t.declare(channel, scoped_test_topology(TOKEN))
    real_queues = {q.name for q in REAL.queues} | {q.name for q in conversion_topology.QUEUES}
    before = {name: broker.depth(name) for name in real_queues}
    assert set(before) <= set(broker.queues) and all(depth == 0 for depth in before.values())

    scoped = scoped_test_topology(TOKEN)
    _publish_everything(channel, scoped)

    assert {name: broker.depth(name) for name in real_queues} == before  # nenhuma fila real recebeu nada
    # ... e as filas de teste receberam (o isolamento não é por falta de roteamento).
    assert broker.depth(scoped.queue_embed) == 1 and broker.depth(scoped.queue_events) == 1
    assert broker.depth(scoped.queue_dead) == 1 and broker.depth(scoped.queue_retry) == 1
    assert broker.depth(scoped.queue_rpc_embed_query) == 1 and broker.depth(scoped.queue_rpc_rerank) == 1
    # Todo publish do escopo de teste usou só nomes de teste.
    assert {exchange or key for exchange, key, *_ in broker.publish_log} <= _names(scoped)


def test_real_scope_publish_does_not_reach_the_test_queues_either():
    broker = fake_amqp.FakeBroker()
    channel = broker.connection().channel()
    scoped = scoped_test_topology(TOKEN)
    t.declare(channel, REAL)
    t.declare(channel, scoped)
    channel.basic_publish(REAL.exchange_index, t.RK_EMBED, b"{}", SimpleNamespace(delivery_mode=2, expiration=None))
    assert broker.depth(REAL.queue_embed) == 1 and broker.depth(scoped.queue_embed) == 0


def test_a_test_scope_publish_to_a_real_exchange_name_is_impossible_by_construction():
    """Um publish no escopo de teste só tem nomes de teste: o exchange real nem é conhecido da topologia de teste."""
    scoped = scoped_test_topology(TOKEN)
    assert REAL.exchange_index not in {e.name for e in scoped.exchanges}
    assert conversion_topology.EXCHANGE_EVENTS not in {e.name for e in scoped.exchanges}


# --- escolha da topologia pelo escopo do índice (o lado da API) ---------------------------------------------------


def test_index_scope_selects_the_topology_and_never_crosses():
    assert topology_for_scope("real") is REAL
    assert topology_for_scope("test", TOKEN) == scoped_test_topology(TOKEN)
    assert topology_for_scope("test", TOKEN) is not REAL
    for refused in (("test", None), ("real", TOKEN), (None, None), (None, TOKEN), ("talvez", TOKEN), ("", None)):
        with pytest.raises(ScopeError, match="nada foi declarado|marcado como real"):
            topology_for_scope(*refused)


def test_a_test_marked_index_never_gets_a_real_name_whatever_the_token():
    for token in (TOKEN, OTHER_TOKEN, "abcdef"):
        assert not (_names(topology_for_scope("test", token)) & _names(REAL))
    assert dataclasses.is_dataclass(REAL) and topology_for_scope("test", TOKEN).scope == "test"
