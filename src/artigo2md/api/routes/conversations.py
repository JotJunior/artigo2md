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

import asyncio
import logging
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Body, Depends, Path, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from ...store import errors as store_errors
from ..chat import cost as chat_cost
from ..chat.serialize import conversation_to_json, message_to_json, proposal_to_json
from ..deps import Services, get_services, require_real_index
from ..errors import ApiError
from ..live import KEEPALIVE_FRAME, KEEPALIVE_SECONDS, format_event
from ..security import require_assistant_read, require_assistant_write
from .assistant import compute_assistant_availability
from .events import SSE_HEADERS

logger = logging.getLogger("artigo2md.api")

MAX_ID = 2**63 - 1  # bigint do banco
MAX_CONTENT_CHARS = 4000  # pergunta (contrato, "POST .../messages", item 2)
MAX_PAGE = 500
CANCEL_WAIT_S = 5.0  # espera pelo estado final gravado depois de pedir o cancelamento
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


# ── pergunta e resposta em streaming ────────────────────────────────────────────
async def _load_final_message(store: Any, conversation_id: int, message_id: int) -> Any | None:
    """A resposta como ficou gravada, COM as citações conferidas (o `FinalEvent` do ciclo não as traz)."""
    offset = 0
    while True:
        page = await store.list_messages(conversation_id, MAX_PAGE, offset)
        for message in page:
            if message.id == message_id:
                return message
        if len(page) < MAX_PAGE:
            return None
        offset += len(page)


async def _final_frame(store: Any, event: Any) -> str:
    """`message_final`: a mensagem gravada, com citações e propostas. Falha de leitura depois de aberto o fluxo nunca
    vira status HTTP: cai para a mensagem do ciclo (sem as citações) e registra só o tipo do erro."""
    message = event.message
    proposals: Any = ()
    try:
        message = await _load_final_message(store, message.conversation_id, message.id) or message
        proposals = (await _proposals_by_message(store, message.conversation_id, message.id)).get(message.id, ())
    except Exception as exc:  # noqa: BLE001 — o fluxo já foi aberto
        logger.warning("Não foi possível reler a resposta %d para o quadro final (%s).", message.id, type(exc).__name__)
    return format_event("message_final", {"message": message_to_json(message, proposals)})


def _frame_of(event: Any) -> str | None:
    """Quadro SSE de um evento do ciclo (exceto o final). Só dados da conversa: nenhum argumento nem resultado de
    ferramenta e nenhum trecho passa por aqui."""
    from ..chat.cycle import ProposalEvent, TextEvent, ToolRoundEvent

    if isinstance(event, TextEvent):
        return format_event("text_delta", {"message_id": event.message_id, "text": event.text})
    if isinstance(event, ToolRoundEvent):
        calls = [{"name": name, "outcome": outcome} for name, outcome in event.calls]
        return format_event("tool_round", {"message_id": event.message_id, "round": event.round, "calls": calls})
    if isinstance(event, ProposalEvent):
        return format_event("proposal_created", {"proposal": proposal_to_json(event.proposal)})
    return None


async def _answer_frames(stream: Any, store: Any, keepalive: float = KEEPALIVE_SECONDS) -> AsyncIterator[str]:
    """Corpo SSE da resposta. Termina no `message_final`; no `finally` (cliente que saiu ou fluxo encerrado) a
    desconexão cancela a geração, que a tarefa do motor grava como `interrupted`."""
    from ..chat.cycle import FinalEvent

    events = stream.events()
    pending: asyncio.Future | None = None
    try:
        yield format_event("message_started", {
            "conversation_id": stream.conversation_id, "user_message_id": stream.user_message_id,
            "message_id": stream.message_id, "provider": stream.provider, "model": stream.model,
        })
        while True:
            if pending is None:
                pending = asyncio.ensure_future(events.__anext__())
            done, _ = await asyncio.wait({pending}, timeout=keepalive)
            if not done:
                yield KEEPALIVE_FRAME
                continue
            task, pending = pending, None
            try:
                event = task.result()
            except StopAsyncIteration:
                return  # a tarefa terminou sem quadro final (erro interno ao gravar): nada mais a enviar
            if isinstance(event, FinalEvent):
                yield await _final_frame(store, event)
                return
            frame = _frame_of(event)
            if frame is not None:
                yield frame
    finally:
        stream.close()
        if pending is not None:
            pending.cancel()


async def _chat_provider(services: Services) -> tuple[Any, str]:
    """Provedor e modelo da pergunta, depois de conferida a disponibilidade (contrato, item 7). Indisponível, ou modelo
    local sem ferramentas -> 503 `assistant_unavailable`; nada é enviado a provedor algum."""
    from ...llm import errors as llm_errors

    availability = await compute_assistant_availability(services)
    if not availability.ready:
        raise ApiError("assistant_unavailable", availability.message)
    store = await services.get_store()
    settings = await store.get_assistant_settings()
    model = settings.remote_model if availability.provider == "anthropic" else settings.local_model
    try:
        provider = services.build_llm_provider(settings)
    except ValueError:
        raise ApiError("assistant_unavailable") from None  # modelo escolhido inválido: a mensagem padrão basta
    if availability.provider == "ollama":
        try:
            capabilities = await provider.capabilities(model)
        except Exception as exc:  # noqa: BLE001 — a sonda local falhou: indisponível, nunca 500
            await _close_provider(provider)
            message = exc.message if isinstance(exc, llm_errors.LLMError) else None
            raise ApiError("assistant_unavailable", message) from None
        if capabilities.tools == "unsupported":
            await _close_provider(provider)
            raise ApiError("assistant_unavailable", llm_errors.MESSAGES["tools_not_supported"])
    return provider, model


async def _close_provider(provider: Any) -> None:
    closer = getattr(provider, "aclose", None)
    if closer is not None:
        await closer()


async def start_answer(
    services: Services,
    store: Any,
    conversation: Any,
    content: str,
    *,
    on_finish: Callable[[], Awaitable[None]] | None = None,
) -> StreamingResponse:
    """Passos 4 a 7 da pergunta e o início da geração, compartilhados pela rota do app e pela rota interna do gateway
    (chat-gateway, tarefa 4.2): conversa ocupada (409), projeto arquivado (409), marca do índice (503), provedor e
    modelo (503) e `ChatEngine.ask`. Devolve o SSE da resposta. `conversation` já foi lida e AUTORIZADA por quem chama
    (404 e propriedade são decididos antes); `content` já passou por `parse_content`.

    `on_finish` (opcional) roda uma vez quando a geração termina, depois de fechado o provedor; o gateway o usa para
    tirar a geração do registro do token. Se a geração nem começa (recusa ou erro antes do primeiro quadro), o
    provedor é fechado e a exceção propaga: o chamador que registrou algo por conta própria desfaz."""
    chat = services.chat
    if chat.is_active(conversation.id):
        raise ApiError("conversation_busy")  # 4
    if conversation.project_id is not None and (await store.get_project(conversation.project_id)).status == "archived":
        raise ApiError("project_archived", "O projeto desta conversa está arquivado; desarquive para perguntar.")  # 5
    await require_real_index(store)  # 6: 503 index_test_scope
    provider, model = await _chat_provider(services)  # 7: 503 assistant_unavailable

    async def finish() -> None:
        try:
            await _close_provider(provider)
        finally:
            if on_finish is not None:
                await on_finish()

    try:
        stream = await chat.ask(conversation, content, provider=provider, model=model, on_finish=finish)
    except BaseException:
        await _close_provider(provider)
        raise
    return StreamingResponse(
        _answer_frames(stream, store),
        media_type="text/event-stream",
        headers=SSE_HEADERS,
        background=BackgroundTask(stream.close),  # cliente que sai antes do primeiro quadro: o gerador nunca roda
    )


@router.post("/{conversation_id}/messages", dependencies=_write)
async def post_message(
    conversation_id: ConversationId, body: MessageBody, services: Services = Depends(get_services)
) -> StreamingResponse:
    content = parse_content(body.content)  # 1 (formato, pelo FastAPI) e 2 (conteúdo, 422)
    store = await _open(services)
    conversation = await store.get_conversation(conversation_id)  # 3: 404
    return await start_answer(services, store, conversation, content)


# ── cancelamento e propostas ────────────────────────────────────────────────────
@router.post("/{conversation_id}/cancel", dependencies=_write)
async def cancel_generation(conversation_id: ConversationId, services: Services = Depends(get_services)) -> dict[str, Any]:
    """Cancela a geração ativa (idempotente). Espera, até `CANCEL_WAIT_S`, o estado final `interrupted` ser gravado."""
    store = await _open(services)
    await store.get_conversation(conversation_id)  # 404
    chat = services.chat
    message_id = await chat.cancel(conversation_id)
    if message_id is not None:
        try:
            await chat.wait(conversation_id, CANCEL_WAIT_S)
        except asyncio.TimeoutError:
            logger.warning("A resposta %d ainda não gravou o estado final depois do cancelamento.", message_id)
    return {"cancelled": message_id is not None, "message_id": message_id}


@router.post("/{conversation_id}/proposals/{proposal_id}/confirm", dependencies=_write)
async def confirm_proposal(
    conversation_id: ConversationId, proposal_id: ProposalId, services: Services = Depends(get_services)
) -> dict[str, Any]:
    """Única forma de executar uma proposta. As recusas 404 e 409 e a idempotência vêm do `store`; aqui só entram a
    marca do índice e a publicação do job depois do COMMIT."""
    from ..chat.proposals import confirm_and_publish

    store = await _open(services)
    await store.get_conversation(conversation_id)  # 404 antes de qualquer outra recusa
    await require_real_index(store)  # 503 index_test_scope
    confirmed = await confirm_and_publish(services, store, conversation_id, proposal_id)
    return proposal_to_json(confirmed.proposal, confirmed.job)


@router.post("/{conversation_id}/proposals/{proposal_id}/decline", dependencies=_write)
async def decline_proposal(
    conversation_id: ConversationId, proposal_id: ProposalId, services: Services = Depends(get_services)
) -> dict[str, Any]:
    store = await _open(services)
    proposal = await store.decline_proposal(conversation_id, proposal_id)
    return proposal_to_json(proposal, await _job_of(store, proposal))
