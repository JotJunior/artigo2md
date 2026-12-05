"""Isolamento do broker com o RabbitMQ de verdade (feature document-index, tarefa 7.3.3; FR-033), só com `ARTIGO2MD_STACK=1`.

Rode APENAS contra uma stack isolada, com as credenciais e a porta no AMBIENTE (nunca lidas de `stack/.env`):

    ARTIGO2MD_STACK=1 RABBITMQ_DEFAULT_USER=... RABBITMQ_DEFAULT_PASS=... ARTIGO2MD_RABBITMQ_PORT=<porta> \\
        uv run pytest tests/test_index_broker_isolation_integration.py

O teste recusa a porta padrão da stack real (5672) e qualquer configuração que não venha do ambiente. Ele declara a
topologia "real" da indexação no broker em que roda (o broker isolado é o "real" da simulação), confere que NENHUM
consumidor está ligado nas filas reais (o `embed-worker` real está parado), publica no escopo de teste e confirma que
as filas reais ficaram inalteradas. Só apaga objetos cujo nome começa por `artigo2md.test.<token>.`.
"""
from __future__ import annotations

import os
import secrets
from pathlib import Path

import pytest

from artigo2md.embedding import topology as t
from artigo2md.jobqueue import amqp
from artigo2md.jobqueue import topology as conversion_topology
from artigo2md.jobqueue.settings import ConfigError, resolve_credentials, resolve_port

pytestmark = pytest.mark.skipif(
    not os.environ.get("ARTIGO2MD_STACK"), reason="usa um RabbitMQ isolado: defina ARTIGO2MD_STACK=1 (ver o docstring)"
)

REAL_STACK_PORT = 5672  # porta publicada pela stack real do operador; este teste nunca roda nela


def _settings(tmp_path: Path):
    from types import SimpleNamespace

    environ = {k: v for k, v in os.environ.items() if k != "ARTIGO2MD_STACK_ENV"}
    for var in ("RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS", "ARTIGO2MD_RABBITMQ_PORT"):
        if not environ.get(var, "").strip():
            pytest.fail(f"Defina {var} no ambiente, apontando para um RabbitMQ ISOLADO (nunca a stack real).",
                        pytrace=False)
    try:
        credentials = resolve_credentials(environ, tmp_path)  # `tmp_path` não tem stack/.env: só o ambiente vale
        port = resolve_port(environ, tmp_path)
    except ConfigError as exc:
        pytest.fail(str(exc), pytrace=False)
    if port == REAL_STACK_PORT:
        pytest.fail("Recusado: a porta é a da stack real (5672); use um broker isolado.", pytrace=False)
    return SimpleNamespace(host="127.0.0.1", port=port, credentials=credentials)


def _counts(connection, queue: str) -> tuple[int, int]:
    """`(mensagens, consumidores)` de uma fila, por declaração passiva num canal próprio (falha fecha só o canal)."""
    channel = connection.channel()
    try:
        frame = channel.queue_declare(queue=queue, passive=True)
        return frame.method.message_count, frame.method.consumer_count
    finally:
        if channel.is_open:
            channel.close()


def test_publishing_in_the_test_scope_with_the_real_worker_stopped_leaves_every_real_queue_unchanged(tmp_path):
    settings = _settings(tmp_path)
    token = "it" + secrets.token_hex(5)
    scoped = t.scoped_test_topology(token)
    connection = amqp.open_connection(settings)
    try:
        channel = connection.channel()
        t.declare(channel, t.REAL)  # a topologia real da indexação, no broker isolado
        real_queues = [q.name for q in t.REAL.queues]
        # O embed-worker real está parado: nenhuma fila real tem consumidor (senão o teste não prova nada).
        before = {name: _counts(connection, name) for name in real_queues}
        assert all(consumers == 0 for _, consumers in before.values()), before
        conversion = [q.name for q in conversion_topology.QUEUES]
        try:
            conversion_before = {name: _counts(connection, name) for name in conversion}
        except Exception:  # noqa: BLE001 - a conversão pode não estar declarada neste broker; só vale se existir
            conversion_before = {}

        try:
            t.declare(channel, scoped)
            channel.confirm_delivery()
            for exchange, key in (
                (scoped.exchange_index, t.RK_EMBED), (scoped.exchange_dead, t.RK_DEAD),
                (scoped.exchange_events, "index.batch_embedded"),
            ):
                channel.basic_publish(exchange, key, b'{"schema_version": 1, "type": "index_batch"}',
                                      amqp.make_properties(), mandatory=True)  # `mandatory`: não roteada = erro
            for queue in (scoped.queue_rpc_embed_query, scoped.queue_rpc_rerank):
                channel.basic_publish("", queue, b"{}", amqp.make_properties(), mandatory=True)

            after = {name: _counts(connection, name) for name in real_queues}
            assert after == before  # nenhuma fila real mudou (mensagens e consumidores)
            if conversion_before:
                assert {name: _counts(connection, name) for name in conversion} == conversion_before
            # O escopo de teste recebeu de fato (o isolamento não é por falta de roteamento).
            assert _counts(connection, scoped.queue_embed)[0] == 1
            assert _counts(connection, scoped.queue_dead)[0] == 1
            assert _counts(connection, scoped.queue_events)[0] == 1
            assert _counts(connection, scoped.queue_rpc_embed_query)[0] == 1
        finally:
            cleanup = connection.channel()
            for queue in (q.name for q in scoped.queues):
                assert queue.startswith(f"{t.TEST_PREFIX}{token}.")  # só apaga o que é do escopo de teste
                cleanup.queue_delete(queue)
            for exchange in (e.name for e in scoped.exchanges):
                assert exchange.startswith(f"{t.TEST_PREFIX}{token}.")
                cleanup.exchange_delete(exchange)
    finally:
        connection.close()
