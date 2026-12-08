"""Conferência contra a API real da Anthropic (opt-in, tarefa 7.2.1; quickstart cenário 13; spec FR-026, SC-008).

Só roda com `ARTIGO2MD_ANTHROPIC=1` e a chave do operador em `ANTHROPIC_API_KEY`, lida do ambiente do teste e entregue
ao cofre em memória: nunca vai a arquivo, log nem argumento, e nenhuma saída do teste a contém. O único destino
permitido é `api.anthropic.com`; resolver qualquer outro nome faz o teste falhar. Cada teste imprime o `usage` real e
o custo calculado (rode com `-s`) para confrontar com os campos de `usage` da research D4 (tarefa 1.1).
Gasta poucos tokens do modelo padrão do assistente: quatro pedidos com `max_tokens` baixo.
"""

from __future__ import annotations

import asyncio
import os
import socket
from dataclasses import asdict, dataclass

import pytest

from artigo2md.llm.anthropic import API_HOST
from artigo2md.llm.credentials import CredentialVault, normalize_key
from artigo2md.llm.provider import LLMDeps, build_provider
from artigo2md.llm.types import (
    Final,
    GenerationRequest,
    Message,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolDefinition,
    ToolResultPart,
)
from artigo2md.store.models import DEFAULT_REMOTE_MODEL
from llm_support import FakeNotice

pytestmark = pytest.mark.skipif(
    not (os.environ.get("ARTIGO2MD_ANTHROPIC") and os.environ.get("ANTHROPIC_API_KEY")),
    reason="API real da Anthropic: defina ARTIGO2MD_ANTHROPIC=1 e ANTHROPIC_API_KEY (chave do operador)",
)

MAX_TOKENS = 64

PAGE_TOOL = ToolDefinition(
    name="count_pages",
    description="Devolve o número de páginas de um documento do acervo, pelo nome do arquivo.",
    input_schema={
        "type": "object",
        "properties": {"file_name": {"type": "string", "description": "Nome do arquivo PDF"}},
        "required": ["file_name"],
    },
)


@dataclass(frozen=True)
class _Settings:
    provider: str = "anthropic"
    remote_model: str = DEFAULT_REMOTE_MODEL
    local_model: str | None = None


@pytest.fixture
def api_key() -> str:
    return normalize_key(os.environ["ANTHROPIC_API_KEY"])


@pytest.fixture
def only_anthropic_host(monkeypatch):
    """Recusa a resolução de qualquer nome que não seja o destino fixo da Anthropic e registra os contatados."""
    real_getaddrinfo = socket.getaddrinfo
    resolved: list[str] = []

    def guarded(host, *args, **kwargs):
        name = host.decode("ascii", "replace") if isinstance(host, (bytes, bytearray)) else str(host)
        resolved.append(name)
        if name != API_HOST:
            raise AssertionError(f"destino fora do permitido no teste real: {name!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", guarded)
    return resolved


def _provider(key: str):
    vault = CredentialVault()
    vault.deliver(key)
    # O operador que roda este teste aceitou o aviso de envio à Anthropic; o leitor simula esse aceite.
    return build_provider(_Settings(), LLMDeps(vault=vault, notice_reader=FakeNotice()))


def _report(label: str, final, key: str) -> None:
    usage = asdict(final.usage)
    cost = asdict(final.cost)
    line = f"[anthropic-real] {label}: modelo={DEFAULT_REMOTE_MODEL} finish={final.finish_reason} " \
           f"provider_finish={final.provider_finish_reason} usage={usage} cost={cost}"
    assert key not in line
    print(line)


def _assert_usage(final) -> None:
    assert final.usage.completeness == "complete"
    assert isinstance(final.usage.input_tokens, int) and final.usage.input_tokens > 0
    assert isinstance(final.usage.output_tokens, int) and final.usage.output_tokens > 0


def _user(text: str) -> Message:
    return Message("user", (TextPart(text),))


def test_simple_request_without_streaming(api_key, only_anthropic_host):
    async def scenario():
        provider = _provider(api_key)
        try:
            return await provider.generate(
                GenerationRequest(messages=(_user("Responda só com a palavra: ok"),), max_tokens=MAX_TOKENS, stream=False),
                model=DEFAULT_REMOTE_MODEL,
            )
        finally:
            await provider.aclose()

    result = asyncio.run(scenario())
    assert result.error is None, result.error
    assert result.finish_reason == "end_turn"
    assert result.text.strip()
    assert api_key not in result.text
    _assert_usage(result)
    _report("pedido simples", result, api_key)
    assert set(only_anthropic_host) == {API_HOST}


def test_streaming_request(api_key, only_anthropic_host):
    async def scenario():
        provider = _provider(api_key)
        try:
            generation = provider.stream(
                GenerationRequest(messages=(_user("Conte de 1 a 5, separados por vírgula."),), max_tokens=MAX_TOKENS),
                model=DEFAULT_REMOTE_MODEL,
            )
            return [event async for event in generation]
        finally:
            await provider.aclose()

    events = asyncio.run(scenario())
    deltas = [e for e in events if isinstance(e, TextDelta)]
    finals = [e for e in events if isinstance(e, Final)]
    assert len(finals) == 1 and events[-1] is finals[0]
    final = finals[0]
    assert final.error is None, final.error
    assert final.finish_reason == "end_turn"
    assert deltas and "".join(d.text for d in deltas).strip()
    _assert_usage(final)
    print(f"[anthropic-real] streaming: {len(deltas)} pedaços de texto")
    _report("streaming", final, api_key)
    assert set(only_anthropic_host) == {API_HOST}


def test_tool_call_and_tool_result(api_key, only_anthropic_host):
    question = _user("Quantas páginas tem o arquivo relatorio.pdf? Use a ferramenta count_pages.")

    async def scenario():
        provider = _provider(api_key)
        try:
            first = [
                event
                async for event in provider.stream(
                    GenerationRequest(messages=(question,), tools=(PAGE_TOOL,), max_tokens=MAX_TOKENS * 2),
                    model=DEFAULT_REMOTE_MODEL,
                )
            ]
            calls = [e for e in first if isinstance(e, ToolCall)]
            if not calls:
                return first, calls, None
            call = calls[0]
            prior_text = "".join(e.text for e in first if isinstance(e, TextDelta))
            assistant_parts = ((TextPart(prior_text),) if prior_text.strip() else ()) + (
                ToolCallPart(call_id=call.call_id, name=call.name, arguments=call.arguments),
            )
            second = await provider.generate(
                GenerationRequest(
                    messages=(
                        question,
                        Message("assistant", assistant_parts),
                        Message("user", (ToolResultPart(call_id=call.call_id, content="12"),)),
                    ),
                    tools=(PAGE_TOOL,),
                    max_tokens=MAX_TOKENS,
                ),
                model=DEFAULT_REMOTE_MODEL,
            )
            return first, calls, second
        finally:
            await provider.aclose()

    first, calls, second = asyncio.run(scenario())
    first_final = first[-1]
    assert isinstance(first_final, Final)
    assert first_final.error is None, first_final.error
    assert first_final.finish_reason == "tool_use", f"o modelo não chamou a ferramenta: {first_final.finish_reason}"
    assert len(calls) == 1 and calls[0].name == PAGE_TOOL.name
    assert calls[0].arguments.get("file_name")
    _assert_usage(first_final)
    print(f"[anthropic-real] ferramenta: argumentos={calls[0].arguments}")
    _report("chamada de ferramenta", first_final, api_key)

    assert second is not None and second.error is None, second.error
    assert second.finish_reason == "end_turn"
    assert "12" in second.text
    _assert_usage(second)
    _report("resposta com o resultado da ferramenta", second, api_key)
    assert set(only_anthropic_host) == {API_HOST}
