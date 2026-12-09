"""Serialização das conversas do assistente, à mão, com os nomes `snake_case` de `contracts/chat-http.md` (chat-engine,
tarefa 6.1; FR-016, FR-018, FR-020). Nenhum campo fora do contrato sai daqui: dataclass nunca é serializada por
reflexão (`asdict`), porque um campo novo do store viraria campo público sem passar pelo contrato.

`Message.annotations` guarda só o que a conferência produziu além das citações (`numbers`, `rejected_citations`,
`unverified_numbers`); as citações vêm de `chat_citations` (`ChatMessage.citations`), com o `document_state` do trecho
calculado na leitura (FR-015). Conteúdo não confiável (`content`, `passage.text`, `reason`) segue inalterado: o cliente é
quem o exibe sem executar HTML nem carregar recurso remoto.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any

from ...store.models import ActionProposal, ChatMessage, Citation, Conversation, Job, RetrievedPassage
from ..routes.jobs import job_to_json
from .cost import ConversationCost, format_amount

_ERROR_STATUSES = ("error", "incomplete")  # só estes carregam `error` (code = status_reason, message em português)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def conversation_to_json(conversation: Conversation, *, generating: bool, cost: ConversationCost) -> dict[str, Any]:
    return {
        "id": conversation.id,
        "project_id": conversation.project_id,
        "project_name": conversation.project_name,
        "title": conversation.title,
        "mode": conversation.mode,
        "gateway_token_id": conversation.gateway_token_id,
        "created_at": _iso(conversation.created_at),
        "updated_at": _iso(conversation.updated_at),
        "generating": bool(generating),
        "cost": {
            "computed_usd": cost.computed_usd,
            "computed_messages": cost.computed_messages,
            "local_zero_messages": cost.local_zero_messages,
            "unknown_messages": cost.unknown_messages,
            "unavailable_messages": cost.unavailable_messages,
        },
    }


def passage_to_json(passage: RetrievedPassage) -> dict[str, Any]:
    """Trecho como o cliente o vê: tudo vem do registro; página desconhecida não tem número (FR-017)."""
    return {
        "ref": passage.ref,
        "project_id": passage.project_id,
        "project_name": passage.project_name,
        "document_id": passage.document_id,
        "document_name": passage.document_name,
        "page_kind": passage.page_kind,
        "page_start": passage.page_start,
        "page_end": passage.page_end,
        "text": passage.text,
        "outdated": passage.outdated,
        "document_absent": passage.document_absent,
        "document_state": passage.document_state,
    }


def citation_to_json(citation: Citation) -> dict[str, Any]:
    return {
        "ref": citation.ref,
        "start": citation.span_start,
        "end": citation.span_end,
        "status": citation.status,
        "passage": None if citation.passage is None else passage_to_json(citation.passage),
    }


def annotations_to_json(message: ChatMessage) -> dict[str, Any] | None:
    """`Annotations` da resposta, ou `None` quando a conferência não rodou (resposta sem texto, ainda gerando)."""
    stored = message.annotations
    if stored is None:
        return None
    return {
        "citations": [citation_to_json(item) for item in message.citations],
        "numbers": [
            {"start": item["start"], "end": item["end"], "text": item["text"], "status": item["status"]}
            for item in stored.get("numbers", [])
        ],
        "rejected_citations": int(stored.get("rejected_citations", 0)),
        "unverified_numbers": int(stored.get("unverified_numbers", 0)),
    }


def proposal_to_json(proposal: ActionProposal, job: Job | None = None) -> dict[str, Any]:
    """`ActionProposal`; `job` é o estado ATUAL do job (lido de `jobs` por quem chama), `None` sem job."""
    failure = None
    if proposal.status == "failed":
        failure = {"code": proposal.failure_code, "message": proposal.failure_message}
    return {
        "id": proposal.id,
        "conversation_id": proposal.conversation_id,
        "message_id": proposal.message_id,
        "kind": proposal.kind,
        "document_id": proposal.document_id,
        "document_name": proposal.document_name,
        "project_id": proposal.project_id,
        "engine": proposal.engine,
        "reason": proposal.reason,
        "status": proposal.status,
        "failure": failure,
        "job": None if job is None else job_to_json(job),
        "created_at": _iso(proposal.created_at),
        "decided_at": _iso(proposal.decided_at),
    }


def message_to_json(
    message: ChatMessage, proposals: Sequence[tuple[ActionProposal, Job | None]] = ()
) -> dict[str, Any]:
    """`Message`. Pergunta (`role = user`): `provider`, `model`, `usage`, `cost` e `annotations` nulos e `proposals`
    vazio. Resposta ainda `generating`: `usage` vazio e `cost` e `annotations` nulos."""
    assistant = message.role == "assistant"
    error = None
    if message.status in _ERROR_STATUSES and message.error_message is not None:
        error = {"code": message.status_reason, "message": message.error_message}
    cost = None
    if assistant and message.cost_status is not None:
        amount = message.cost_amount_usd
        cost = {
            "status": message.cost_status,
            "amount_usd": None if amount is None else format_amount(amount),
            "calls": list(message.cost_calls or []),
        }
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "role": message.role,
        "content": message.content,
        "status": message.status,
        "status_reason": message.status_reason,
        "error": error,
        "provider": message.provider if assistant else None,
        "model": message.model if assistant else None,
        "usage": list(message.usage or []) if assistant else None,
        "cost": cost,
        "annotations": annotations_to_json(message) if assistant else None,
        "notices": [{"code": item["code"], "message": item["message"]} for item in message.notices],
        "proposals": [proposal_to_json(proposal, job) for proposal, job in proposals] if assistant else [],
        "created_at": _iso(message.created_at),
        "finished_at": _iso(message.finished_at),
    }
