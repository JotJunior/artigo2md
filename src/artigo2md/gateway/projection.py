"""Projeção por lista de permissão do que a API devolve (research D9; contrato externo "Representações"; FR-003, FR-006;
SC-003).

Cada função monta o objeto do cliente CAMPO A CAMPO a partir do que a API devolveu: o que não está na lista nunca sai (nem
campo novo da chat-engine, nem `cost`, `provider`, `model`, `usage`, `proposals`, `gateway_token_id`, `project_id` e
`document_id` de trecho, caminho de arquivo ou Markdown completo). Nada é repassado em bloco e `mode` é fixado aqui
(`read_only`), nunca copiado. Tipo errado ou campo obrigatório ausente é `ProjectionError` (o chamador responde
`gateway_unavailable`); a mensagem cita só o NOME do campo, nunca o valor.

`content` e `passage.text` são texto de modelo/documento NÃO confiável: saem como estão, como dado (o cliente é quem não
os executa); aqui nunca são interpretados, e quebra de linha em `data:` de SSE é problema da serialização (`sse.py`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

READ_ONLY = "read_only"


class ProjectionError(ValueError):
    """Resposta da API fora do formato esperado. Cita só o nome do campo."""


def _get(data: Mapping[str, Any], name: str, kind: type | tuple[type, ...], *, nullable: bool = False) -> Any:
    if not isinstance(data, Mapping) or name not in data:
        raise ProjectionError(f"campo ausente: {name}")
    value = data[name]
    if value is None and nullable:
        return None
    if isinstance(value, bool) and kind is not bool and (kind is int or (isinstance(kind, tuple) and int in kind)):
        raise ProjectionError(f"tipo inválido: {name}")
    if not isinstance(value, kind):
        raise ProjectionError(f"tipo inválido: {name}")
    return value


def _list(data: Mapping[str, Any], name: str) -> list[Any]:
    return _get(data, name, list)


def project_conversation(data: Mapping[str, Any]) -> dict[str, Any]:
    """`Conversation` externa. Descartados: `cost`, `gateway_token_id` e o `mode` da API (aqui fixo em `read_only`)."""
    return {
        "id": _get(data, "id", int),
        "project_id": _get(data, "project_id", int),
        "project_name": _get(data, "project_name", str),
        "title": _get(data, "title", str, nullable=True),
        "mode": READ_ONLY,
        "created_at": _get(data, "created_at", str),
        "updated_at": _get(data, "updated_at", str),
        "generating": _get(data, "generating", bool),
    }


def project_passage(data: Mapping[str, Any]) -> dict[str, Any]:
    """Trecho reduzido: sem `project_id` nem `document_id`. Página desconhecida nunca leva número (FR-003)."""
    kind = _get(data, "page_kind", str)
    start = _get(data, "page_start", int, nullable=True)
    end = _get(data, "page_end", int, nullable=True)
    if kind == "unknown":
        start = end = None
    return {
        "ref": _get(data, "ref", int),
        "project_name": _get(data, "project_name", str),
        "document_name": _get(data, "document_name", str),
        "page_kind": kind,
        "page_start": start,
        "page_end": end,
        "text": _get(data, "text", str),
        "outdated": _get(data, "outdated", bool),
        "document_absent": _get(data, "document_absent", bool),
        "document_state": _get(data, "document_state", str),
    }


def project_annotations(data: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if data is None:
        return None
    citations = []
    for item in _list(data, "citations"):
        passage = _get(item, "passage", Mapping, nullable=True)
        citations.append({
            "ref": _get(item, "ref", int),
            "start": _get(item, "start", int),
            "end": _get(item, "end", int),
            "status": _get(item, "status", str),
            "passage": None if passage is None else project_passage(passage),
        })
    numbers = [
        {
            "start": _get(item, "start", int), "end": _get(item, "end", int), "text": _get(item, "text", str),
            "status": _get(item, "status", str),
        }
        for item in _list(data, "numbers")
    ]
    return {
        "citations": citations,
        "numbers": numbers,
        "rejected_citations": _get(data, "rejected_citations", int),
        "unverified_numbers": _get(data, "unverified_numbers", int),
    }


def project_message(data: Mapping[str, Any]) -> dict[str, Any]:
    """`Message` externa. Descartados: `provider`, `model`, `usage`, `cost`, `proposals` e qualquer campo desconhecido."""
    error = _get(data, "error", Mapping, nullable=True)
    return {
        "id": _get(data, "id", int),
        "conversation_id": _get(data, "conversation_id", int),
        "role": _get(data, "role", str),
        "content": _get(data, "content", str),
        "status": _get(data, "status", str),
        "status_reason": _get(data, "status_reason", str, nullable=True),
        "error": None if error is None else {"code": _get(error, "code", str), "message": _get(error, "message", str)},
        "annotations": project_annotations(_get(data, "annotations", Mapping, nullable=True)),
        "notices": [{"code": _get(item, "code", str), "message": _get(item, "message", str)} for item in _list(data, "notices")],
        "created_at": _get(data, "created_at", str),
        "finished_at": _get(data, "finished_at", str, nullable=True),
    }


def project_messages(data: Mapping[str, Any]) -> dict[str, Any]:
    return {"messages": [project_message(item) for item in _list(data, "messages")]}


# ── eventos do SSE ──────────────────────────────────────────────────────────────
@dataclass
class Discarded:
    """Eventos da API fora da lista (por exemplo `proposal_created`), descartados e CONTADOS sem conteúdo (FR-006)."""

    count: int = 0
    names: dict[str, int] = field(default_factory=dict)

    def add(self, name: str) -> None:
        self.count += 1
        key = name if name.isidentifier() and len(name) <= 40 else "?"  # nunca texto livre do evento
        self.names[key] = self.names.get(key, 0) + 1


def project_event(name: str, data: Mapping[str, Any], discarded: Discarded | None = None) -> tuple[str, dict[str, Any]] | None:
    """Evento do cliente a partir do da API, ou `None` quando o evento não está na lista (descartado e contado)."""
    if name == "message_started":
        return name, {
            "conversation_id": _get(data, "conversation_id", int), "user_message_id": _get(data, "user_message_id", int),
            "message_id": _get(data, "message_id", int),
        }
    if name == "text_delta":
        return name, {"message_id": _get(data, "message_id", int), "text": _get(data, "text", str)}
    if name == "tool_round":  # só o progresso: nada de nome de ferramenta nem argumento
        return name, {"message_id": _get(data, "message_id", int), "round": _get(data, "round", int)}
    if name == "message_final":
        return name, {"message": project_message(_get(data, "message", Mapping))}
    if discarded is not None:
        discarded.add(name)
    return None
