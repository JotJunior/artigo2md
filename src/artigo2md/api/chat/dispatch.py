"""Despacho das chamadas de ferramenta do modelo (chat-engine, tarefa 5.3; FR-012, FR-031, SC-004, SEC-06).

Ordem FIXA por chamada: nome, escopo de ferramentas da conversa, validação dos argumentos contra o modelo Pydantic
(o mesmo do `input_schema` anunciado), execução, teto de tamanho do resultado. Nada executa antes de a chamada passar
nas três primeiras verificações; chamada recusada vira resultado de erro devolvido ao modelo (`ToolResultPart` com
`is_error=True`) e o modelo pode corrigir na rodada seguinte. Cada chamada, válida ou não, vira `ToolInvocation`.

O que o modelo pede é dado não confiável: o nome não é usado para localizar código (só uma tabela fixa), os argumentos
só chegam à execução depois de validados e o limite de chamadas por rodada vale para o volume inteiro pedido, seja
qual for o conteúdo. O resultado vai ao modelo como JSON serializado (a fronteira dado/instrução é a do JSON, nunca
delimitador textual) e cada campo `text` de trecho é dado de documento (`content_notice`, FR-014).
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ...llm.types import ToolCall, ToolResultPart
from ...store.models import ActionProposal, Conversation, ToolInvocation
from . import tools

MAX_CALLS_PER_ROUND = 8  # research, Decision 13 [PROPOSTA — a validar na implementação]
DEFAULT_MAX_TOOL_RESULT_CHARS = 20_000  # `ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS` (tarefa 6.1)
NOTICE_TOOL_RESULT_TRUNCATED = "tool_result_truncated"

MESSAGE_UNKNOWN_TOOL = "A ferramenta pedida não existe."
MESSAGE_NOT_ALLOWED = "A ferramenta pedida não está disponível nesta conversa."
MESSAGE_CALL_LIMIT = f"Há mais de {MAX_CALLS_PER_ROUND} chamadas na mesma rodada; esta não foi executada."

_LIST_KEYS = ("passages", "projects")  # listas de que se cortam itens inteiros do fim para caber no teto


@dataclass(frozen=True)
class ToolOutcome:
    """Resultado do despacho de UMA chamada: o que vai ao modelo e o que o ciclo precisa saber dela."""

    call: ToolCall
    outcome: str  # `CHAT_TOOL_OUTCOMES`
    content: str  # JSON enviado ao modelo
    is_error: bool
    truncated: bool = False
    notices: tuple[str, ...] = ()
    proposal: ActionProposal | None = None
    invocation: ToolInvocation | None = None

    def part(self) -> ToolResultPart:
        return ToolResultPart(call_id=self.call.call_id, content=self.content, is_error=self.is_error)


def _storable(value: str, limit: int = 200) -> str:
    """Nome ou id pedido pelo modelo como o banco aceita (não vazio, sem NUL, curto): é conteúdo não confiável."""
    clean = value.replace("\x00", "").strip()[:limit]
    return clean or "(vazio)"


def _refusal(call: ToolCall, outcome: str, code: str, message: str) -> ToolOutcome:
    return ToolOutcome(call, outcome, tools.error_content(code, message), True)


def _fit_result(run: tools.ToolRun, max_chars: int) -> tuple[dict[str, Any], bool, bool]:
    """Resultado dentro do teto: remove itens inteiros do fim da lista (`passages` ou `projects`) até caber. Sem
    lista a cortar (ou nem vazia cabe), vira o erro `result_too_large`. Devolve `(resultado, cortado, grande_demais)`."""
    result = run.result
    if len(tools.serialize_result(result)) <= max_chars:
        return result, run.truncated, False
    for key in _LIST_KEYS:
        items = result.get(key)
        if isinstance(items, list) and items:
            trimmed = dict(result)
            while items and len(tools.serialize_result({**trimmed, key: items, "truncated": True})) > max_chars:
                items = items[:-1]
            candidate = {**trimmed, key: items, "truncated": True}
            if len(tools.serialize_result(candidate)) <= max_chars:
                return candidate, True, False
    return tools.error_result("result_too_large", tools.MESSAGE_RESULT_TOO_LARGE), True, True


async def _execute(
    services: Any, conversation: Conversation, message_id: int, name: str, parsed: Any, max_chars: int
) -> tools.ToolRun:
    if name == "search_passages":
        return await tools.run_search_passages(services, conversation, message_id, parsed, max_chars)
    if name == "get_collection_stats":
        return await tools.run_get_collection_stats(services, conversation, parsed)
    if name == "get_neighbor_passage":
        return await tools.run_get_neighbor_passage(services, conversation, message_id, parsed, max_chars)
    return await tools.run_propose_action(services, conversation, message_id, parsed)


async def dispatch_call(
    services: Any,
    conversation: Conversation,
    message_id: int,
    call: ToolCall,
    *,
    max_result_chars: int = DEFAULT_MAX_TOOL_RESULT_CHARS,
) -> ToolOutcome:
    """Valida e executa UMA chamada (sem gravar `ToolInvocation`; quem grava é `dispatch_round`)."""
    if call.name not in tools.TOOL_MODELS:
        return _refusal(call, "unknown_tool", "unknown_tool", MESSAGE_UNKNOWN_TOOL)
    if call.name not in tools.tool_names_for_mode(conversation.mode):
        return _refusal(call, "not_allowed", "not_allowed", MESSAGE_NOT_ALLOWED)
    try:
        parsed = tools.parse_arguments(call.name, call.arguments)
    except tools.InvalidArguments as exc:
        return _refusal(call, "invalid_arguments", "invalid_arguments", exc.message)
    run = await _execute(services, conversation, message_id, call.name, parsed, max_result_chars)
    result, truncated, too_large = _fit_result(run, max_result_chars)
    outcome = "failed" if too_large else run.outcome
    notices = run.notices + ((NOTICE_TOOL_RESULT_TRUNCATED,) if truncated else ())
    return ToolOutcome(
        call, outcome, tools.serialize_result(result), "error" in result, truncated, notices,
        run.proposal if outcome == "ok" else None,
    )


async def dispatch_round(
    services: Any,
    conversation: Conversation,
    message_id: int,
    round_number: int,
    calls: tuple[ToolCall, ...] | list[ToolCall],
    *,
    max_result_chars: int = DEFAULT_MAX_TOOL_RESULT_CHARS,
) -> list[ToolOutcome]:
    """Despacha as chamadas de uma rodada, em ordem. A partir da `MAX_CALLS_PER_ROUND`-ésima + 1 nada executa
    (`call_limit`, `skipped_limit`). Cada chamada é gravada como `ToolInvocation` com o `outcome` correto."""
    store = await services.get_store()
    outcomes: list[ToolOutcome] = []
    for index, call in enumerate(calls):
        if index >= MAX_CALLS_PER_ROUND:
            outcome = _refusal(call, "skipped_limit", "call_limit", MESSAGE_CALL_LIMIT)
        else:
            outcome = await dispatch_call(services, conversation, message_id, call, max_result_chars=max_result_chars)
        saved = await store.record_tool_call(
            message_id, round_number, _storable(call.call_id), _storable(call.name), call.arguments, outcome.outcome,
            json.loads(outcome.content), outcome.truncated,
        )
        outcomes.append(ToolOutcome(
            outcome.call, outcome.outcome, outcome.content, outcome.is_error, outcome.truncated, outcome.notices,
            outcome.proposal, saved,
        ))
    return outcomes
