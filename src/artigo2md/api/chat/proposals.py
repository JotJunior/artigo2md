"""Confirmação de proposta do assistente: transação no `Store` e publicação do job depois do COMMIT (chat-engine,
tarefa 4.2; research Decision 11, FR-023, FR-024, FR-029).

`Store.confirm_proposal` decide tudo dentro de UMA transação (revalidação, criação do job pelas regras do pedido
manual e marcação `confirmed` com o `job_id`). Este módulo só faz o que vem depois do COMMIT: publicar a mensagem de
job pelo MESMO caminho da rota manual (`api/job_requests.py`). Fila fora do ar deixa o job `failed` e a proposta
`confirmed` (o job existe); confirmação repetida não cria nem publica nada.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...store.models import ActionProposal, Job
from ..deps import Services
from ..job_requests import finalize_publish, publisher_of


@dataclass(frozen=True)
class ConfirmedProposal:
    """Proposta como ficou depois da confirmação e o job dela (estado lido depois da publicação; `None` se a
    proposta falhou ou o job foi removido)."""

    proposal: ActionProposal
    job: Job | None


async def confirm_and_publish(
    services: Services, store: Any, conversation_id: int, proposal_id: int
) -> ConfirmedProposal:
    """Confirma a proposta e, só se esta chamada criou o job, publica a mensagem depois do COMMIT."""
    confirmation = await store.confirm_proposal(conversation_id, proposal_id)
    job = confirmation.job
    if confirmation.job_created and job is not None and confirmation.document_path is not None:
        job, _published = await finalize_publish(
            services, store, job, publisher_of(services), confirmation.document_path, job.requested_engine
        )
    return ConfirmedProposal(confirmation.proposal, job)
