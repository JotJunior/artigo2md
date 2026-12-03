"""Apoio dos testes da camada de LLM: dependências simuladas e atalhos de pedido."""

from __future__ import annotations

import asyncio
from decimal import Decimal

from artigo2md.llm._base import Limits
from artigo2md.llm.credentials import CredentialVault
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.provider import LLMDeps
from artigo2md.llm.types import Final, GenerationRequest, Message, TextDelta, TextPart, ToolCall

KEY = "sk-ant-api03-TESTE-0123456789abcdefghij-ZZZZ"


class FakeNotice:
    def __init__(self, versions=(NOTICE_VERSION,), exc: Exception | None = None):
        self.versions, self.exc, self.calls = list(versions), exc, 0

    async def accepted_versions(self):
        self.calls += 1
        if self.exc:
            raise self.exc
        return self.versions


def make_vault(key: str | None = KEY) -> CredentialVault:
    vault = CredentialVault()
    if key is not None:
        vault.deliver(key)
    return vault


def make_deps(
    server, *, key: str | None = KEY, notice=None, limits: Limits | None = None, client=None, **extra
) -> LLMDeps:
    return LLMDeps(
        vault=make_vault(key),
        notice_reader=notice if notice is not None else FakeNotice(),
        client=client if client is not None else server.client(),
        limits=limits or Limits(),
        **extra,
    )


def request(text: str = "Olá", **kw) -> GenerationRequest:
    return GenerationRequest(messages=(Message("user", (TextPart(text),)),), **kw)


async def collect(generation) -> list:
    return [event async for event in generation]


def split(events):
    text = "".join(e.text for e in events if isinstance(e, TextDelta))
    calls = [e for e in events if isinstance(e, ToolCall)]
    finals = [e for e in events if isinstance(e, Final)]
    return text, calls, finals


def dec(value: str | None) -> Decimal:
    return Decimal(value or "0")


def run(coro):
    return asyncio.run(coro)
