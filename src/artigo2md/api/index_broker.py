"""Publicadora de `index_batch` da API (`contracts/queue-index.md`; feature `document-index`, tarefa 8.2).

Mesma mecânica de `api/broker.py` (`BrokerPublisher`: UMA thread, `confirm_delivery()`, `mandatory=True`, recuo
exponencial, falha imediata com o broker fora), com outro destino: exchange `artigo2md.index`, routing key `embed`, na
topologia do índice (`topology_for_scope`: nomes de exchange e fila NUNCA são montados à mão). A mensagem é
persistente (`delivery_mode=2`, o padrão de `amqp.make_properties`) e o corpo vai até 512 KiB
(`contract.MAX_INDEX_BATCH_BYTES`).

Todo motivo de falha é um texto fixo em português: nada do driver nem da mensagem chega ao chamador. Quem chama
traduz `PublishFailed` para 503 `index_queue_unavailable` (nunca `broker_unavailable`: a mensagem desse fala da fila
de conversão) com `publish_index_batches`, que ainda marca a run como falha para ela não ficar presa em `pending`.

Não importa `pika` (carregado sob demanda por `jobqueue.amqp`) nem as bibliotecas de modelo.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from typing import Any

from ..embedding import contract, topology as index_topology
from .broker import BrokerPublisher, PublishFailed
from .errors import ApiError

logger = logging.getLogger("artigo2md.api")

_SERIALIZE_CEILING = 64 * 1024 * 1024  # só evita serializar sem limite; o teto do contrato é conferido logo depois
QUEUE_UNAVAILABLE_REASON = "A fila de indexação não está disponível no momento."


class IndexBatchPublisher(BrokerPublisher):
    """Publicadora do `index_batch`. `topology` padrão = escopo real (a API só serve índice real, FR-033)."""

    _MSG_UNAVAILABLE = QUEUE_UNAVAILABLE_REASON
    _MSG_UNCONFIRMED = "A fila de indexação não confirmou a mensagem a tempo."
    _MSG_REFUSED = "A fila de indexação recusou a mensagem do lote."
    _MSG_CANNOT_BUILD = "A mensagem do lote não pôde ser montada."
    _MSG_TOO_LARGE = "A mensagem do lote excede o tamanho máximo permitido pela fila."
    _LOG_SUBJECT = "fila de indexação"

    def __init__(self, settings: Any, *, topology: index_topology.Topology | None = None, **kwargs: Any) -> None:
        super().__init__(settings, **kwargs)
        self._topology = topology if topology is not None else index_topology.topology_for_scope("real")

    @property
    def topology(self) -> index_topology.Topology:
        return self._topology

    def _encode(self, message: dict[str, Any]) -> bytes:
        try:
            body = contract.encode(message, max_bytes=_SERIALIZE_CEILING)
        except contract.ContractError:
            raise PublishFailed(self._MSG_CANNOT_BUILD) from None
        if len(body) > contract.MAX_INDEX_BATCH_BYTES:
            raise PublishFailed(self._MSG_TOO_LARGE)
        try:
            contract.parse_index_batch(body)  # o mesmo validador do consumidor: nada inválido chega à fila
        except contract.ContractError:
            raise PublishFailed(self._MSG_CANNOT_BUILD) from None
        return body

    def _declare(self, channel: Any) -> None:
        index_topology.declare(channel, self._topology)

    def _target(self) -> tuple[str, str]:
        return self._topology.exchange_index, index_topology.RK_EMBED


async def publish_index_batches(
    publisher: Any,
    messages: Iterable[dict[str, Any]],
    *,
    on_failure: Callable[[], Awaitable[None]] | None = None,
) -> int:
    """Publica os lotes de UMA run, em ordem, e devolve quantos foram confirmados.

    A primeira falha interrompe a publicação (os demais lotes não esperam o prazo de novo — regra S-05) e:
    1. chama `on_failure` (quem abriu a run a marca `failed`, para ela não ficar em `pending`); uma falha dele nunca
       mascara a original;
    2. levanta 503 `index_queue_unavailable`.
    `publisher` ausente (a API subiu sem broker) falha do mesmo jeito."""
    done = 0
    try:
        if publisher is None:
            raise PublishFailed(QUEUE_UNAVAILABLE_REASON)
        for message in messages:
            await publisher.publish(message)
            done += 1
    except PublishFailed:
        if on_failure is not None:
            try:
                await on_failure()
            except Exception as exc:  # a falha ao marcar a run nunca esconde o 503
                logger.warning("Falha ao marcar a run como falha depois de a fila recusar (%s).", type(exc).__name__)
        raise ApiError("index_queue_unavailable") from None
    return done
