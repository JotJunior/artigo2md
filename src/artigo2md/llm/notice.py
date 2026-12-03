"""Aviso da Exceção A (constitution, princípio I): versão, conteúdo mínimo e leitor de aceite (FR-005, FR-006).

O texto final do aviso é aprovado na feature `desktop-chat`; esta feature define só o conteúdo mínimo e o mecanismo
de versão. Mudar `NOTICE_VERSION` exige novo aceite de todas as instalações. O aceite é único por instalação e vale
somente para a Exceção A (LLM remoto); o acesso externo (Exceção B) terá aviso e aceite próprios na `chat-gateway`.
"""

from __future__ import annotations

import logging
from typing import Awaitable, Callable, Protocol

log = logging.getLogger("artigo2md.llm")

NOTICE_VERSION = 1

# Conteúdo mínimo do aviso (o que sai e o que não sai da máquina), em português. Fonte: constitution, Exceção A.
NOTICE_SENDS: tuple[str, ...] = (
    "a pergunta que você digitou",
    "o histórico da conversa",
    "os trechos dos documentos recuperados do índice local para responder",
)
NOTICE_STAYS: tuple[str, ...] = (
    "o arquivo original dos documentos",
    "o Markdown completo de qualquer documento",
)


def notice_minimum_content() -> dict[str, object]:
    """Conteúdo mínimo e versão, no formato consumido pela `desktop-chat` e pela API."""
    return {"version": NOTICE_VERSION, "sends": list(NOTICE_SENDS), "stays": list(NOTICE_STAYS)}


class NoticeReader(Protocol):
    """Interface injetável: devolve as versões do aviso já aceitas. Qualquer erro de leitura propaga."""

    async def accepted_versions(self) -> list[int]: ...


async def is_notice_accepted(reader: NoticeReader | None, version: int = NOTICE_VERSION) -> bool:
    """Fail-closed: só `True` quando existe aceite da versão atual; erro, ausência ou lixo é "não aceito"."""
    if reader is None:
        return False
    try:
        versions = await reader.accepted_versions()
    except Exception as exc:  # noqa: BLE001 - qualquer falha de leitura é "não aceito" (FR-006)
        log.warning("leitura do aceite do aviso falhou (%s); tratado como não aceito", type(exc).__name__)
        return False
    if not isinstance(versions, (list, tuple, set, frozenset)):
        return False
    return any(isinstance(v, int) and not isinstance(v, bool) and v == version for v in versions)


NoticeCheck = Callable[[], Awaitable[bool]]
