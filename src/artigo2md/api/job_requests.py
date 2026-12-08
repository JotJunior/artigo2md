"""Criação e publicação de job compartilhadas (rota manual `POST /v1/documents/{id}/jobs`, lote do projeto e
confirmação de proposta do assistente; `chat-engine`, tarefa 4.1, research Decision 11).

Fluxo por documento (`research.md` da `project-api`, Decision 8): (1) `create_job` (COMMIT próprio); (2) publicação da
mensagem de job, com confirmação do broker; (3) confirmada -> `mark_job_published`; não confirmada (broker fora, recusa,
prazo estourado) -> `fail_job` com motivo em português. O job nunca fica `pending` sem mensagem confirmada por mais que
a janela de uma queda da própria API, e essa janela é fechada na partida/reconexão seguinte (`list_unpublished_jobs`).

Este módulo concentra as regras de pedido de job para que a rota manual e a confirmação de proposta usem o MESMO código
("mesmas regras do pedido manual", FR-024): `check_engine`, a criação do job, a publicação e o desfecho. Nada aqui
muda uma regra de jobs: o corpo veio, sem alteração, de `api/routes/jobs.py`.

`pdf_path` da mensagem é o caminho ABSOLUTO DO HOST gravado no documento (FR-011; o worker é nativo e lê o disco do
host).

Fluxo ao vivo (`live-events.md`): a criação emite `job_state pending` (`attempt` nulo); publicação não confirmada
emite `job_state failed`. Sempre DEPOIS da gravação.
"""
from __future__ import annotations

import logging
from typing import Any

from ..jobqueue import schema
from ..store import errors as store_errors
from ..store.models import REQUESTED_ENGINES
from .broker import PublishFailed
from .deps import Services
from .errors import ApiError
from .live import MSG_JOB_CREATED

logger = logging.getLogger("artigo2md.api")

FAILED_SUMMARY = "Não foi possível enviar o job para a fila. O documento pode ser enfileirado de novo."
FAILED_MESSAGE = "Falha ao enviar o job para a fila."
BROKER_DOWN = "A fila de conversão não está disponível no momento."
STACK_HINT = "Se a fila estiver fora do ar, suba a stack com: sh stack/up.sh"  # FR-032


def check_engine(engine: str) -> None:
    if engine not in REQUESTED_ENGINES:
        raise ApiError("validation_failed", f"O motor precisa ser um de: {', '.join(REQUESTED_ENGINES)}.")


class _Unavailable:
    """Publicadora ausente (ainda não iniciada): toda publicação falha na hora, como a publicadora desconectada."""

    async def publish(self, message: dict[str, Any]) -> None:
        raise PublishFailed(BROKER_DOWN)


def publisher_of(services: Services) -> Any:
    return services.broker if services.broker is not None else _Unavailable()


async def finalize_publish(
    services: Services, store: Any, job: Any, publisher: Any, document_path: str, engine: str
) -> tuple[Any, bool]:
    """Enquanto publica, o job fica em `services.inflight` (a republicação de fundo o pula); ver `publish_outcome`."""
    services.inflight.add(job.id)
    services.live.job_state(job.project_id, job.id, job.document_id, "pending", MSG_JOB_CREATED)
    try:
        outcome, published = await publish_outcome(store, job, publisher, document_path, engine)
    finally:
        services.inflight.discard(job.id)
    if not published and outcome.status == "failed":
        services.live.job_state(outcome.project_id, outcome.id, outcome.document_id, "failed", FAILED_MESSAGE)
    return outcome, published


async def publish_outcome(store: Any, job: Any, publisher: Any, document_path: str, engine: str) -> tuple[Any, bool]:
    """Publica o job e grava o desfecho. Devolve `(job, publicado)`. Erro do banco ao gravar o desfecho NÃO desfaz a
    publicação (a mensagem já está na fila) e, se a publicação falhou, o job `pending` sem `published_at` é republicado
    na reconexão (R-06)."""
    message = schema.build_job(str(job.id), document_path, engine, 1)
    try:
        await publisher.publish(message)
    except PublishFailed as failure:
        try:
            summary = f"{FAILED_SUMMARY} Motivo: {failure.reason} {STACK_HINT}"
            failed, _event = await store.fail_job(job.id, summary, FAILED_MESSAGE)
        except (store_errors.InvalidJobTransitionError, store_errors.JobNotFoundError):
            failed = await store.get_job(job.id)  # cancelado/excluído no intervalo: devolve o estado real
        return failed, False
    try:
        job = await store.mark_job_published(job.id)
    except store_errors.StoreError as exc:
        logger.warning("Job %s publicado, mas a marcação de publicação falhou (%s); será conferido na reconexão.",
                       job.id, type(exc).__name__)
    return job, True


async def request_document_job(
    services: Services, store: Any, document_id: int, engine: str
) -> tuple[Any, bool]:
    """Pedido de job de UM documento, pelas regras da rota manual: lê o documento (404 antes de qualquer recusa de
    domínio), confere o motor (400), cria o job (409 `active_job_exists` se já há job ativo) e publica.
    Devolve `(job, publicado)`; `publicado` falso com `job.status == "failed"` é a fila fora do ar."""
    document = await store.get_document(document_id)
    check_engine(engine)
    job = await store.create_job(document.id, engine)
    return await finalize_publish(services, store, job, publisher_of(services), document.path, engine)
