"""Ciclo de geração de uma resposta: provedor, ferramentas, provedor (chat-engine, tarefa 5.5; FR-003, FR-013, FR-019,
FR-020, FR-032, SC-004, SC-008; research Decisions 12 e 16; `contracts/chat-tools.md`, "Ciclo de uma resposta").

Uma `Generation` por chamada ao provedor. Texto entra em `text_delta` na ordem recebida e o texto gravado é a
concatenação deles (FR-005); a conferência de citações e números (3.1 e 3.2) roda só no fim e vai para `annotations` e
`notices`, nunca reescreve texto já enviado. Sem nova tentativa e sem troca de provedor (FR-032): erro do provedor
termina a resposta em `error` com a explicação em português. A resposta SEMPRE termina gravada num estado final.

Este módulo não conhece SSE nem tarefa `asyncio`: recebe um `emit` assíncrono e expõe `cancel()` (a tarefa por pergunta,
o registro de gerações e a fila de eventos são do `ChatEngine`, tarefa 5.6).
"""
from __future__ import annotations

import asyncio
import dataclasses
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from ...llm import errors as llm_errors
from ...llm.types import (
    DEFAULT_MAX_TOKENS,
    Final,
    Message,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
)
from ...store.models import ActionProposal, ChatMessage, Conversation
from ..settings import DEFAULT_LLM_MAX_REQUEST_CHARS
from . import cost, dispatch, prompt, tools, verify

logger = logging.getLogger("artigo2md.api")

DEFAULT_MAX_TOOL_ROUNDS = 5  # `ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS` (tarefa 6.1) [PROPOSTA — a validar]

REASON_TOOL_ROUND_LIMIT = "tool_round_limit"
REASON_CANCELLED = "cancelled"
REASON_EMPTY_RESPONSE = "empty_response"
REASON_INTERNAL_ERROR = "internal_error"

MESSAGE_TOOL_ROUND_LIMIT = "O assistente atingiu o limite de rodadas de ferramentas antes de terminar a resposta."
MESSAGE_MAX_TOKENS = "A resposta foi cortada porque atingiu o tamanho máximo permitido ao modelo."
MESSAGE_REFUSAL = "O modelo recusou-se a responder a este pedido."
MESSAGE_INCOMPLETE = "O modelo encerrou a resposta antes de terminar."
MESSAGE_EMPTY_RESPONSE = "O modelo não devolveu texto."
MESSAGE_CANCELLED = "A geração foi cancelada."
MESSAGE_INTERNAL_ERROR = "Ocorreu um erro interno ao gerar a resposta."

# Avisos postos pelo SERVIDOR (independem do que o modelo escreveu); ordem fixa da tabela de `chat-http.md`.
NOTICE_MESSAGES = {
    "history_trimmed": "O histórico foi recortado para caber no limite; as perguntas mais antigas não foram enviadas "
                       "ao modelo.",
    "partial_coverage": "O índice cobre só parte dos documentos elegíveis; a resposta pode estar incompleta.",
    "empty_index": "Ainda não há documento indexado no escopo pesquisado; não há trechos para responder.",
    "search_failed": "Uma busca ou leitura do acervo falhou; a resposta pode estar incompleta.",
    "tool_result_truncated": "Um resultado de ferramenta foi cortado por tamanho; só parte dos trechos foi usada.",
    "citations_rejected": "Há citações que não apontam para um trecho recuperado nesta conversa.",
    "numbers_unverified": "Há números na resposta que não puderam ser conferidos com os dados do acervo.",
}
NOTICE_ORDER = tuple(NOTICE_MESSAGES)

# `finish_reason` do provedor -> (estado, motivo, texto de `error_message`): research, Decision 16.
_FINISH_TABLE: dict[str, tuple[str, str | None, str | None]] = {
    "end_turn": ("completed", None, None),
    "stop_sequence": ("completed", None, None),
    "max_tokens": ("incomplete", "max_tokens", MESSAGE_MAX_TOKENS),
    "refusal": ("incomplete", "refusal", MESSAGE_REFUSAL),
    "pause_turn": ("incomplete", "pause_turn", MESSAGE_INCOMPLETE),
    "other": ("incomplete", "other", MESSAGE_INCOMPLETE),
}


# --- Eventos entregues ao chamador ---------------------------------------------------------------------------


@dataclass(frozen=True)
class TextEvent:
    message_id: int
    text: str


@dataclass(frozen=True)
class ToolRoundEvent:
    """Depois de executar as ferramentas de uma rodada: só nome e resultado, nunca argumentos nem resultados."""

    message_id: int
    round: int
    calls: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class ProposalEvent:
    proposal: ActionProposal


@dataclass(frozen=True)
class FinalEvent:
    """Último evento: a mensagem como ficou gravada (exatamente um por resposta)."""

    message: ChatMessage


CycleEvent = TextEvent | ToolRoundEvent | ProposalEvent | FinalEvent


@dataclass(frozen=True)
class CycleSettings:
    max_tool_rounds: int = DEFAULT_MAX_TOOL_ROUNDS
    max_tool_result_chars: int = dispatch.DEFAULT_MAX_TOOL_RESULT_CHARS
    max_request_chars: int = DEFAULT_LLM_MAX_REQUEST_CHARS
    max_tokens: int = DEFAULT_MAX_TOKENS


def _usage_dict(usage: Any) -> dict[str, Any]:
    return dataclasses.asdict(usage)


def notices_for(codes: Sequence[str]) -> list[dict[str, str]]:
    """`[{code, message}]` na ordem fixa da tabela, sem repetição."""
    wanted = set(codes)
    return [{"code": code, "message": NOTICE_MESSAGES[code]} for code in NOTICE_ORDER if code in wanted]


@dataclass
class _State:
    text: str = ""
    round_text: str = ""
    calls: list[ToolCall] = field(default_factory=list)
    usage: list[dict[str, Any]] = field(default_factory=list)
    costs: list[Any] = field(default_factory=list)
    notices: set[str] = field(default_factory=set)
    rounds: int = 0
    finish_reason: str | None = None
    provider_finish_reason: str | None = None


class GenerationCycle:
    """Uma resposta do assistente: roda o ciclo, grava a mensagem final e entrega os eventos por `emit`."""

    def __init__(
        self,
        services: Any,
        conversation: Conversation,
        assistant_message_id: int,
        question: str,
        history: Sequence[Any],
        provider: Any,
        model: str,
        *,
        settings: CycleSettings | None = None,
    ) -> None:
        self._services = services
        self._conversation = conversation
        self._message_id = assistant_message_id
        self._question = question
        self._history = history
        self._provider = provider
        self._model = model
        self._settings = settings or CycleSettings()
        self._generation: Any | None = None
        self._cancelled = False
        self._state = _State()

    # -- cancelamento ---------------------------------------------------------------------------------------

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    async def cancel(self) -> None:
        """Pede o fim da geração: cancela a chamada em curso ao provedor (idempotente) e nenhuma outra começa."""
        self._cancelled = True
        generation = self._generation
        if generation is not None:
            await generation.cancel()

    # -- ciclo ----------------------------------------------------------------------------------------------

    async def run(self, emit: Callable[[CycleEvent], Awaitable[None]]) -> ChatMessage:
        """Executa o ciclo e devolve a mensagem final gravada (também entregue como `FinalEvent`)."""
        try:
            message = await self._run(emit)
        except asyncio.CancelledError:
            await asyncio.shield(self._finish("interrupted", REASON_CANCELLED, MESSAGE_CANCELLED, unavailable=True))
            raise
        except Exception as exc:  # noqa: BLE001 — a resposta nunca fica em `generating`
            logger.warning("A geração falhou por erro interno (%s).", type(exc).__name__)
            message = await self._finish("error", REASON_INTERNAL_ERROR, MESSAGE_INTERNAL_ERROR)
        await emit(FinalEvent(message))
        return message

    async def _run(self, emit: Callable[[CycleEvent], Awaitable[None]]) -> ChatMessage:
        state = self._state
        store = await self._services.get_store()
        pairs = prompt.history_pairs(self._history)
        offered = tools.tools_for_mode(self._conversation.mode)
        current: list[Message] = [Message("user", (TextPart(self._question),))]
        while True:
            if self._cancelled:
                return await self._finish("interrupted", REASON_CANCELLED, MESSAGE_CANCELLED, unavailable=True)
            build = prompt.build_request(
                pairs, current, tools=offered, max_request_chars=self._settings.max_request_chars,
                max_tokens=self._settings.max_tokens,
            )
            if build.trimmed:
                state.notices.add("history_trimmed")
            if not build.fits:  # nem sem histórico o pedido cabe: nada é enviado (FR-030)
                error = llm_errors.LLMError("request_too_large")
                return await self._finish("error", error.code, error.message)
            final = await self._call_provider(build.request, emit)
            state.finish_reason, state.provider_finish_reason = final.finish_reason, final.provider_finish_reason
            state.usage.append(_usage_dict(final.usage))
            state.costs.append(final.cost)
            if final.finish_reason == "cancelled":
                return await self._finish("interrupted", REASON_CANCELLED, MESSAGE_CANCELLED, unavailable=True)
            if final.finish_reason in ("context_exceeded", "error"):
                error = final.error or llm_errors.LLMError(
                    "context_exceeded" if final.finish_reason == "context_exceeded" else "provider_error")
                return await self._finish("error", error.code, error.message)
            if final.finish_reason == "tool_use":
                if not state.calls:  # `tool_use` sem nenhuma chamada: o modelo não pediu nada a executar
                    return await self._finish("incomplete", "tool_use", MESSAGE_INCOMPLETE)
                if state.rounds + 1 > self._settings.max_tool_rounds:  # as chamadas pedidas não são executadas
                    return await self._finish("incomplete", REASON_TOOL_ROUND_LIMIT, MESSAGE_TOOL_ROUND_LIMIT)
                state.rounds += 1
                outcomes = await dispatch.dispatch_round(
                    self._services, self._conversation, self._message_id, state.rounds, state.calls,
                    max_result_chars=self._settings.max_tool_result_chars,
                )
                for outcome in outcomes:
                    state.notices.update(outcome.notices)
                await emit(ToolRoundEvent(
                    self._message_id, state.rounds, tuple((o.call.name, o.outcome) for o in outcomes)))
                for outcome in outcomes:
                    if outcome.proposal is not None:
                        await emit(ProposalEvent(outcome.proposal))
                assistant_parts: list[Any] = [TextPart(state.round_text)] if state.round_text else []
                assistant_parts += [ToolCallPart(c.call_id, c.name, c.arguments) for c in state.calls]
                current.append(Message("assistant", tuple(assistant_parts)))
                current.append(Message("user", tuple(o.part() for o in outcomes)))
                state.calls, state.round_text = [], ""
                continue
            status, reason, explanation = _FINISH_TABLE.get(final.finish_reason, _FINISH_TABLE["other"])
            if status == "completed" and not state.text.strip():
                return await self._finish("incomplete", REASON_EMPTY_RESPONSE, MESSAGE_EMPTY_RESPONSE)
            return await self._finish(status, reason, explanation)
        raise AssertionError("inalcançável")  # pragma: no cover

    async def _call_provider(self, request: Any, emit: Callable[[CycleEvent], Awaitable[None]]) -> Final:
        state = self._state
        state.calls, state.round_text = [], ""
        generation = self._provider.stream(request, model=self._model)
        self._generation = generation
        final: Final | None = None
        try:
            if self._cancelled:  # cancelado entre a decisão de chamar e a abertura da geração
                await generation.cancel()
            async for event in generation:
                if isinstance(event, TextDelta):
                    if event.text:
                        state.text += event.text
                        state.round_text += event.text
                        await emit(TextEvent(self._message_id, event.text))
                elif isinstance(event, ToolCall):
                    state.calls.append(event)
                elif isinstance(event, Final):
                    final = event
        finally:
            self._generation = None
        if final is None:  # a camada de LLM sempre fecha o fluxo com `Final`; se não, é falha do provedor
            return Final("error", error=llm_errors.LLMError("interrupted"))
        return final

    # -- fechamento -----------------------------------------------------------------------------------------

    async def _finish(
        self, status: str, reason: str | None, explanation: str | None, *, unavailable: bool = False
    ) -> ChatMessage:
        """Conferência final (3.1 e 3.2), avisos, custo e gravação do estado final da mensagem."""
        state = self._state
        store = await self._services.get_store()
        annotations: dict[str, Any] | None = None
        if state.text.strip():
            passages = await store.list_passages(self._conversation.id)
            citations = verify.check_citations(state.text, passages)
            results = [
                verify.ToolResultRecord(item.name, item.outcome, item.result)
                for item in await store.list_tool_results(self._conversation.id, self._message_id)
            ]
            numbers = verify.check_numbers(state.text, verify.structured_base(results), verify.passage_texts(results))
            await store.record_citations(self._message_id, citations.to_inputs())
            annotations = {
                "numbers": [{"start": f.start, "end": f.end, "text": f.text, "status": f.status}
                            for f in numbers.findings],
                "rejected_citations": citations.rejected_citations,
                "unverified_numbers": numbers.unverified_numbers,
            }
            if citations.citations_rejected:
                state.notices.add("citations_rejected")
            if numbers.numbers_unverified:
                state.notices.add("numbers_unverified")
        if unavailable:  # cancelada: o custo da chamada interrompida não é conhecido (Decision 12)
            summary = cost.MessageCostSummary("unavailable", None)
        else:
            summary = cost.aggregate_message_cost(state.costs)
        return await store.finish_assistant_message(
            self._message_id,
            status=status,
            content=state.text,
            status_reason=reason,
            error_message=explanation if status != "completed" else None,
            provider=self._provider.provider_id.value,
            model=self._model,
            finish_reason=state.finish_reason,
            provider_finish_reason=state.provider_finish_reason,
            usage=state.usage or None,
            cost_status=summary.status,
            cost_amount_usd=summary.amount_usd,
            cost_calls=cost.calls_as_dicts(state.costs) or None,
            annotations=annotations,
            notices=notices_for(sorted(state.notices)),
            tool_rounds=state.rounds,
        )
