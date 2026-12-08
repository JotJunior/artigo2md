"""Rotas `/v1/conversations` do assistente do acervo (`docs/specs/chat-engine/contracts/chat-http.md`; chat-engine,
fase 6; FR-001, FR-004 a FR-007, FR-009, FR-023 a FR-027, FR-033; SC-009).

Autorização igual à de `/v1/assistant` (`api/security.py`): toda rota exige o token do app; `POST` e `DELETE` recusam
qualquer `Origin`. Entrada com `extra="forbid"`; saída serializada à mão por `api/chat/serialize.py`. O que o modelo
escreveu (`content`, `reason`) e o texto dos trechos são conteúdo não confiável: saem como estão, e quem exibe não
executa HTML nem carrega recurso remoto (ver contrato).

Nada aqui registra em log pergunta, resposta, trecho, argumento ou resultado de ferramenta: só ids, estados e códigos.
`artigo2md.llm` e o motor do chat só são importados dentro dos handlers que geram texto.
"""
from __future__ import annotations

import unicodedata
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from ...store import errors as store_errors
from ..chat import cost as chat_cost
from ..chat.serialize import conversation_to_json, message_to_json, proposal_to_json
from ..deps import Services, get_services
from ..errors import ApiError
from ..security import require_assistant_read, require_assistant_write

MAX_ID = 2**63 - 1  # bigint do banco
MAX_CONTENT_CHARS = 4000  # pergunta (contrato, "POST .../messages", item 2)
MAX_PAGE = 500
DEFAULT_PAGE = 100

ConversationId = Annotated[int, Path(gt=0, le=MAX_ID)]
ProposalId = Annotated[int, Path(gt=0, le=MAX_ID)]

router = APIRouter(prefix="/conversations", tags=["conversations"])
_read = [Depends(require_assistant_read)]
_write = [Depends(require_assistant_write)]


# ── entrada ─────────────────────────────────────────────────────────────────────
class ConversationBody(BaseModel):
    """`{"project_id", "title", "mode"}`. Formato errado (tipo, id não positivo, campo desconhecido) é 400; `title`
    vazio ou longo e `mode` fora da lista são recusas de DOMÍNIO (422), decididas pelo `store`."""

    model_config = ConfigDict(extra="forbid")
    project_id: int | None = Field(default=None, gt=0, le=MAX_ID, strict=True)
    title: str | None = None
    mode: str | None = None


class MessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    content: str


def parse_content(raw: str) -> str:
    """Pergunta validada (contrato, item 2): 1 a 4000 caracteres depois de remover os espaços das pontas, sem NUL,
    sem substituto isolado e sem caractere de controle além de tabulação e quebra de linha. A recusa (422) cita só o
    NOME do campo, nunca o valor."""
    text = raw.strip()
    if not 1 <= len(text) <= MAX_CONTENT_CHARS:
        raise ApiError("validation_failed", f"O campo content precisa ter entre 1 e {MAX_CONTENT_CHARS} caracteres.")
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        raise ApiError("validation_failed", "O campo content tem um caractere inválido.") from None
    for char in text:
        if char in "\t\n\r":
            continue
        if unicodedata.category(char) == "Cc":  # inclui NUL e os controles C1
            raise ApiError("validation_failed", "O campo content tem um caractere inválido.")
    return text


# ── leitura compartilhada ───────────────────────────────────────────────────────
async def _job_of(store: Any, proposal: Any) -> Any | None:
    """Estado ATUAL do job da proposta (lido de `jobs` na hora); `None` sem job ou se ele foi removido."""
    if proposal.job_id is None:
        return None
    try:
        return await store.get_job(proposal.job_id)
    except store_errors.StoreNotFoundError:
        return None


async def _proposals_by_message(store: Any, conversation_id: int, message_id: int | None = None) -> dict[int, list]:
    grouped: dict[int, list] = {}
    for proposal in await store.list_proposals(conversation_id, message_id):
        grouped.setdefault(proposal.message_id, []).append((proposal, await _job_of(store, proposal)))
    return grouped


async def _conversation_json(services: Services, store: Any, conversation: Any) -> dict[str, Any]:
    totals = chat_cost.totals_from_store(await store.conversation_cost_totals(conversation.id))
    return conversation_to_json(conversation, generating=services.chat.is_active(conversation.id), cost=totals)


async def _open(services: Services) -> Any:
    """`Store` aberto e, na primeira operação depois da partida, recuperadas as respostas órfãs (Decision 15)."""
    store = await services.get_store()
    await services.chat.ensure_recovered()
    return store


# ── conversas ───────────────────────────────────────────────────────────────────
@router.post("", status_code=201, dependencies=_write)
async def create_conversation(
    body: Annotated[ConversationBody | None, Body()] = None, services: Services = Depends(get_services)
) -> dict[str, Any]:
    body = body or ConversationBody()
    store = await _open(services)
    # Projeto inexistente -> 404, arquivado -> 409, `title`/`mode` inválidos -> 422: tudo decidido no `store`.
    conversation = await store.create_conversation(body.project_id, body.title, body.mode or "full")
    return await _conversation_json(services, store, conversation)


@router.get("", dependencies=_read)
async def list_conversations(
    project_id: Annotated[int | None, Query(gt=0, le=MAX_ID)] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await _open(services)
    conversations = await store.list_conversations(project_id, False, limit, offset)
    return {"conversations": [await _conversation_json(services, store, item) for item in conversations]}


@router.get("/{conversation_id}", dependencies=_read)
async def get_conversation(conversation_id: ConversationId, services: Services = Depends(get_services)) -> dict[str, Any]:
    store = await _open(services)
    return await _conversation_json(services, store, await store.get_conversation(conversation_id))


@router.get("/{conversation_id}/messages", dependencies=_read)
async def list_messages(
    conversation_id: ConversationId,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = DEFAULT_PAGE,
    offset: Annotated[int, Query(ge=0)] = 0,
    services: Services = Depends(get_services),
) -> dict[str, Any]:
    store = await _open(services)
    await store.get_conversation(conversation_id)  # 404 também com a página vazia
    messages = await store.list_messages(conversation_id, limit, offset)
    proposals = await _proposals_by_message(store, conversation_id)
    return {"messages": [message_to_json(item, proposals.get(item.id, ())) for item in messages]}


@router.delete("/{conversation_id}", status_code=204, dependencies=_write)
async def delete_conversation(conversation_id: ConversationId, services: Services = Depends(get_services)) -> Response:
    store = await _open(services)
    await store.get_conversation(conversation_id)  # 404 antes de qualquer outra recusa
    if services.chat.is_active(conversation_id):
        raise ApiError("conversation_busy")
    await store.delete_conversation(conversation_id)  # cascata; jobs já criados por propostas não são tocados
    return Response(status_code=204)
