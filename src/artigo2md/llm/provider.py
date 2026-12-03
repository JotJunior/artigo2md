"""Interface única de provedor e fábrica (contracts/llm-interface.md; FR-005, FR-011, FR-025; plan SEC-02, SEC-08).

A camada nunca repete pedido nem troca de provedor sozinha (FR-009, FR-025): um erro devolve `Final(error=...)` ou
`LLMError` e a decisão é do consumidor. Os destinos são fixos nos adaptadores; a fábrica não aceita endereço.
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import AsyncIterator, Protocol

import httpx

from ._base import Limits, new_client, validate_model_id
from .credentials import CredentialVault
from .notice import NoticeReader
from .pricing import PriceTable, safe_load_price_table
from .types import (
    DEFAULT_OLLAMA_PORT,
    GenerationRequest,
    GenerationResult,
    ModelCapabilities,
    ProviderId,
    ResponseEvent,
)



class Generation(Protocol):
    """Uma geração em curso. `cancel` é idempotente; o último evento passa a ser `Final(cancelled)`."""

    def __aiter__(self) -> AsyncIterator[ResponseEvent]: ...

    async def cancel(self) -> None: ...


class LLMProvider(Protocol):
    """Interface única consumida pela `chat-engine` (Anthropic, Ollama e o provedor simulado).

    `capabilities` é assíncrono porque o Ollama consulta `/api/show` (o contrato inicial o previa síncrono).
    `generate` levanta `LLMError` quando a geração termina em erro; `stream` entrega o erro em `Final(error=...)`.
    """

    provider_id: ProviderId

    async def capabilities(self, model: str) -> ModelCapabilities: ...

    async def generate(self, request: GenerationRequest, *, model: str) -> GenerationResult: ...

    def stream(self, request: GenerationRequest, *, model: str) -> Generation: ...


class AssistantSettingsLike(Protocol):
    """Forma mínima da escolha persistida (`AssistantSettings`, data-model): provedor e modelos."""

    provider: str
    remote_model: str
    local_model: str | None


@dataclass(frozen=True)
class LLMDeps:
    """Dependências injetáveis da fábrica (nos testes entram o `MockTransport` e um aceite simulado)."""

    vault: CredentialVault
    notice_reader: NoticeReader | None
    prices: PriceTable = field(default_factory=safe_load_price_table)
    client: httpx.AsyncClient | None = None
    limits: Limits = field(default_factory=Limits)
    owns_client: bool = False
    ollama_port: int = DEFAULT_OLLAMA_PORT  # só a porta; o host é fixo (research D7). Validada pelo adaptador


def build_provider(settings: AssistantSettingsLike, deps: LLMDeps) -> LLMProvider:
    """Cria o provedor escolhido. Valida o modelo da escolha antes de qualquer cliente (SEC-08).

    Sem `deps.client`, cria o cliente padrão (`trust_env=False`, `follow_redirects=False`, TLS verificado); quem o
    cria é dono dele e o fecha em `aclose()`.
    """
    try:
        provider_id = ProviderId(getattr(settings.provider, "value", settings.provider))
    except ValueError as exc:
        raise ValueError("provedor desconhecido na configuração do assistente") from exc
    if provider_id is ProviderId.ANTHROPIC:
        validate_model_id(settings.remote_model)
    else:
        if settings.local_model is None:
            raise ValueError("modelo local não escolhido")
        validate_model_id(settings.local_model)
    if deps.client is None:
        deps = replace(deps, client=new_client(deps.limits), owns_client=True)
    # Importação tardia: cada adaptador só é carregado quando o provedor é pedido.
    if provider_id is ProviderId.ANTHROPIC:
        from .anthropic import AnthropicProvider

        return AnthropicProvider(deps)
    from .ollama import OllamaProvider

    return OllamaProvider(deps)
