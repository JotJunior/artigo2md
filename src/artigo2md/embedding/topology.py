"""Topologia da indexação no RabbitMQ: nomes, argumentos e declaração idempotente (`contracts/queue-index.md`).

Mesmo padrão de `jobqueue/topology.py`: classic queues, declaração sempre com os mesmos argumentos e
`TopologyMismatch` (reaproveitada da conversão) quando o broker já tem um objeto com configuração diferente. Não
importa `pika`. NADA da topologia da conversão muda: o exchange `artigo2md.events` é o mesmo (declarado igual,
`topic`, durável) e a fila `artigo2md.events.all` (binding `job.#`) segue sem receber as chaves `index.*`.

Nomes de exchanges, filas e routing keys são `[PROPOSTA — a validar na implementação]` do contrato; os do escopo real
são exatamente os da tabela "Topologia nova".

## Filas RPC

`artigo2md.rpc.embed_query` e `artigo2md.rpc.rerank` não têm exchange nem binding: a API publica no exchange padrão
(`""`) com a routing key igual ao nome da fila, e a resposta volta por Direct Reply-To (`reply_to`).

## Escopo de teste (FR-033, dec-032)

Os testes que usam banco de teste NÃO usam os nomes reais no broker: `scoped_test_topology(token)` devolve a mesma
topologia com um prefixo próprio (`artigo2md.test.<token>.`), inclusive o exchange de eventos, de modo que nenhuma
mensagem de teste chega ao `embed-worker` real nem ao consumidor de eventos do índice real. O `token` é validado
(minúsculas e dígitos); um prefixo que não segue a regra é recusado antes de declarar qualquer coisa.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..jobqueue.topology import (
    CLASSIC,
    EXCHANGE_EVENTS,
    BindingSpec,
    ExchangeSpec,
    QueueSpec,
    TopologyMismatch,  # noqa: F401 - reexportada: é o erro que `declare` levanta
)
from ..jobqueue.topology import declare as _declare

REAL_PREFIX = "artigo2md."
TEST_PREFIX = "artigo2md.test."
TEST_TOKEN_RE = re.compile(r"^[a-z0-9]{6,32}$")

# exchanges (escopo real)
EXCHANGE_INDEX = "artigo2md.index"
EXCHANGE_INDEX_RETRY = "artigo2md.index.retry"
EXCHANGE_INDEX_DEAD = "artigo2md.index.dead"

# filas (escopo real)
QUEUE_EMBED = "artigo2md.index.embed"
QUEUE_EMBED_RETRY = "artigo2md.index.embed.retry"
QUEUE_EMBED_DEAD = "artigo2md.index.embed.dead"
QUEUE_INDEX_EVENTS = "artigo2md.index.events"
QUEUE_RPC_EMBED_QUERY = "artigo2md.rpc.embed_query"
QUEUE_RPC_RERANK = "artigo2md.rpc.rerank"

# routing keys
RK_EMBED = "embed"
RK_DEAD = "dead"
RK_INDEX_EVENTS = "index.#"


class ScopeError(ValueError):
    """Token de escopo de teste inválido. A mensagem está em português."""


@dataclass(frozen=True)
class Topology:
    """Nomes e especificações de uma topologia (real ou de teste)."""

    scope: str  # `real` ou `test`
    exchange_index: str
    exchange_retry: str
    exchange_dead: str
    exchange_events: str
    queue_embed: str
    queue_retry: str
    queue_dead: str
    queue_events: str
    queue_rpc_embed_query: str
    queue_rpc_rerank: str
    exchanges: tuple[ExchangeSpec, ...]
    queues: tuple[QueueSpec, ...]
    bindings: tuple[BindingSpec, ...]


def _rename(name: str, prefix: str) -> str:
    """`artigo2md.index.embed` -> `<prefixo>index.embed` (o prefixo substitui o `artigo2md.` inicial)."""
    assert name.startswith(REAL_PREFIX)
    return prefix + name[len(REAL_PREFIX):]


def _build(scope: str, prefix: str) -> Topology:
    n = lambda name: _rename(name, prefix)  # noqa: E731 - renomeia só para o escopo de teste
    events = EXCHANGE_EVENTS if scope == "real" else n(EXCHANGE_EVENTS)
    ex_index, ex_retry, ex_dead = n(EXCHANGE_INDEX), n(EXCHANGE_INDEX_RETRY), n(EXCHANGE_INDEX_DEAD)
    q_embed, q_retry, q_dead = n(QUEUE_EMBED), n(QUEUE_EMBED_RETRY), n(QUEUE_EMBED_DEAD)
    q_events, q_embed_query, q_rerank = n(QUEUE_INDEX_EVENTS), n(QUEUE_RPC_EMBED_QUERY), n(QUEUE_RPC_RERANK)
    exchanges = (
        ExchangeSpec(ex_index, "direct"),
        ExchangeSpec(ex_retry, "direct"),
        ExchangeSpec(ex_dead, "direct"),
        ExchangeSpec(events, "topic"),  # no escopo real é o mesmo exchange da conversão, declarado igual
    )
    # Sem `x-message-ttl` na fila de retry: a expiração é por mensagem (`expiration`), como na conversão.
    queues = (
        QueueSpec(q_embed, dict(CLASSIC)),
        QueueSpec(q_retry, {**CLASSIC, "x-dead-letter-exchange": ex_index, "x-dead-letter-routing-key": RK_EMBED}),
        QueueSpec(q_dead, dict(CLASSIC)),
        QueueSpec(q_events, dict(CLASSIC)),
        QueueSpec(q_embed_query, dict(CLASSIC)),
        QueueSpec(q_rerank, dict(CLASSIC)),
    )
    bindings = (
        BindingSpec(q_embed, ex_index, RK_EMBED),
        BindingSpec(q_retry, ex_retry, RK_EMBED),
        BindingSpec(q_dead, ex_dead, RK_DEAD),
        BindingSpec(q_events, events, RK_INDEX_EVENTS),
    )
    return Topology(scope, ex_index, ex_retry, ex_dead, events, q_embed, q_retry, q_dead, q_events,
                    q_embed_query, q_rerank, exchanges, queues, bindings)


REAL = _build("real", REAL_PREFIX)
EXCHANGES, QUEUES, BINDINGS = REAL.exchanges, REAL.queues, REAL.bindings


def scoped_test_topology(token: str) -> Topology:
    """Topologia de teste com prefixo próprio (`artigo2md.test.<token>.`), isolada da real no broker."""
    if not isinstance(token, str) or not TEST_TOKEN_RE.match(token):
        raise ScopeError("O escopo de teste do broker deve ter de 6 a 32 letras minúsculas ou dígitos.")
    return _build("test", f"{TEST_PREFIX}{token}.")


def topology_for_scope(index_scope: str, token: str | None = None) -> Topology:
    """Topologia que o lado da API (e qualquer cliente) usa para o escopo do índice (FR-033): é o ÚNICO ponto que
    decide entre nomes reais e de teste no broker.

    - `real` → nomes reais; um `token` de teste junto com escopo real é ambíguo e é recusado (nada é declarado);
    - `test` → SEMPRE a topologia com prefixo próprio (`artigo2md.test.<token>.`); sem `token` válido recusa, e a
      topologia real nunca é devolvida para um banco de teste;
    - qualquer outro valor (marca ausente, ilegível) → recusa (falha fechada)."""
    if index_scope == "real":
        if token is not None:
            raise ScopeError("Recusado: um escopo de teste do broker foi informado com o índice marcado como real.")
        return REAL
    if index_scope == "test":
        if token is None:
            raise ScopeError("Recusado: o índice de teste exige um escopo de teste do broker; nada foi declarado.")
        return scoped_test_topology(token)
    raise ScopeError("Recusado: o escopo do índice é desconhecido; nada foi declarado no broker.")


def declare(channel, topology: Topology = REAL) -> None:
    """Declara exchanges, filas e bindings da indexação. Idempotente; nunca apaga nem altera objeto existente.

    Depois de um `TopologyMismatch` o canal foi fechado pelo broker: quem chama deve abrir outro.
    """
    _declare(channel, topology.exchanges, topology.queues, topology.bindings)
