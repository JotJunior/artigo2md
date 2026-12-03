"""Tipos imutáveis da interface única de provedor (data-model; FR-001, FR-010, FR-011, FR-017).

Não há `temperature`, `top_p` nem `top_k` (research D2). Campo extra é recusado pela própria dataclass.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Literal, Union

from .errors import LLMError

DEFAULT_MAX_TOKENS = 4096
DEFAULT_OLLAMA_PORT = 11434  # porta padrão do Ollama (research S11); só a porta é configurável, nunca o host (D7)
TOOL_NAME_RE = re.compile(r"^[a-zA-Z0-9_-]{1,64}$")


class ProviderId(str, Enum):
    ANTHROPIC = "anthropic"
    OLLAMA = "ollama"

    @property
    def kind(self) -> str:
        return "remote" if self is ProviderId.ANTHROPIC else "local"


@dataclass(frozen=True)
class ModelCapabilities:
    model: str
    tools: Literal["supported", "unsupported", "unknown"]
    streaming: Literal["supported"] = "supported"

    def __post_init__(self) -> None:
        if self.tools not in ("supported", "unsupported", "unknown"):
            raise ValueError(f"valor inválido para tools: {self.tools!r}")


@dataclass(frozen=True)
class TextPart:
    text: str

    def __post_init__(self) -> None:
        if not isinstance(self.text, str):
            raise LLMError("non_text_content")


@dataclass(frozen=True)
class ToolCallPart:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolResultPart:
    call_id: str
    content: str
    is_error: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.content, str):
            raise LLMError("non_text_content")


ContentPart = Union[TextPart, ToolCallPart, ToolResultPart]


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: tuple[ContentPart, ...]

    def __post_init__(self) -> None:
        if self.role not in ("user", "assistant"):
            raise ValueError(f"papel inválido: {self.role!r}")
        content = self.content
        if isinstance(content, str):
            content = (TextPart(content),)
        content = tuple(content)
        if not content:
            raise ValueError("a mensagem precisa de ao menos uma parte de conteúdo")
        for part in content:
            if not isinstance(part, (TextPart, ToolCallPart, ToolResultPart)):
                raise LLMError("non_text_content")
            if isinstance(part, ToolCallPart) and self.role != "assistant":
                raise ValueError("ToolCallPart só é permitido em mensagem do assistente")
            if isinstance(part, ToolResultPart) and self.role != "user":
                raise ValueError("ToolResultPart só é permitido em mensagem do usuário")
        object.__setattr__(self, "content", content)


@dataclass(frozen=True)
class ToolDefinition:
    name: str
    description: str
    input_schema: dict[str, Any]

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not TOOL_NAME_RE.fullmatch(self.name):
            raise ValueError("nome de ferramenta inválido: use 1 a 64 caracteres de [a-zA-Z0-9_-]")
        if not isinstance(self.input_schema, dict) or self.input_schema.get("type") != "object":
            raise ValueError("input_schema precisa ser um JSON Schema de tipo objeto")


@dataclass(frozen=True)
class GenerationRequest:
    messages: tuple[Message, ...]
    system: str | None = None
    tools: tuple[ToolDefinition, ...] = ()
    max_tokens: int = DEFAULT_MAX_TOKENS
    stream: bool = True

    def __post_init__(self) -> None:
        messages = tuple(self.messages)
        if not messages:
            raise ValueError("o pedido precisa de ao menos uma mensagem")
        if any(not isinstance(m, Message) for m in messages):
            raise LLMError("non_text_content")
        if messages[-1].role != "user":
            raise ValueError("a última mensagem do pedido precisa ser do usuário")
        if self.system is not None and not isinstance(self.system, str):
            raise LLMError("non_text_content")
        if isinstance(self.max_tokens, bool) or not isinstance(self.max_tokens, int) or self.max_tokens < 1:
            raise ValueError("max_tokens precisa ser um inteiro positivo")
        object.__setattr__(self, "messages", messages)
        object.__setattr__(self, "tools", tuple(self.tools))

    def total_text_chars(self) -> int:
        """Total de caracteres de texto do pedido (insumo do teto de tamanho, SEC-04)."""
        total = len(self.system or "")
        for message in self.messages:
            for part in message.content:
                if isinstance(part, TextPart):
                    total += len(part.text)
                elif isinstance(part, ToolResultPart):
                    total += len(part.content)
                else:
                    total += len(part.name) + len(repr(part.arguments))
        for tool in self.tools:
            total += len(tool.name) + len(tool.description) + len(repr(tool.input_schema))
        return total


@dataclass(frozen=True)
class TokenUsage:
    completeness: Literal["complete", "partial", "absent"] = "absent"
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None
    cache_creation_5m_tokens: int | None = None
    cache_creation_1h_tokens: int | None = None
    service_tier: str | None = None
    speed: str | None = None
    inference_geo: str | None = None

    def __post_init__(self) -> None:
        if self.completeness not in ("complete", "partial", "absent"):
            raise ValueError(f"completeness inválido: {self.completeness!r}")


@dataclass(frozen=True)
class CostLine:
    category: Literal["input", "cache_write_5m", "cache_write_1h", "cache_read", "output"]
    tokens: int
    usd_per_mtok: str
    amount_usd: str


@dataclass(frozen=True)
class MessageCost:
    status: Literal["computed", "unknown", "unavailable", "local_zero"]
    amount_usd: str | None = None
    breakdown: tuple[CostLine, ...] = ()
    price_source_url: str | None = None
    price_recorded_on: str | None = None
    price_tier: str | None = None

    def __post_init__(self) -> None:
        if self.status not in ("computed", "unknown", "unavailable", "local_zero"):
            raise ValueError(f"status de custo inválido: {self.status!r}")
        object.__setattr__(self, "breakdown", tuple(self.breakdown))


FinishReason = Literal[
    "end_turn",
    "max_tokens",
    "stop_sequence",
    "pause_turn",
    "refusal",
    "tool_use",
    "context_exceeded",
    "cancelled",
    "error",
    "other",
]


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class Final:
    finish_reason: FinishReason
    provider_finish_reason: str | None = None
    usage: TokenUsage = field(default_factory=TokenUsage)
    cost: MessageCost = field(default_factory=lambda: MessageCost(status="unavailable"))
    error: LLMError | None = None


ResponseEvent = Union[TextDelta, ToolCall, Final]


@dataclass(frozen=True)
class GenerationResult:
    text: str
    tool_calls: tuple[ToolCall, ...]
    finish_reason: FinishReason
    provider_finish_reason: str | None
    usage: TokenUsage
    cost: MessageCost
    error: LLMError | None = None

    @classmethod
    def from_events(cls, events) -> "GenerationResult":
        """Monta o resultado a partir do fluxo único de eventos (equivalência dos modos, SC-003)."""
        text: list[str] = []
        calls: list[ToolCall] = []
        final: Final | None = None
        for event in events:
            if isinstance(event, TextDelta):
                text.append(event.text)
            elif isinstance(event, ToolCall):
                calls.append(event)
            elif isinstance(event, Final):
                final = event
        if final is None:
            raise LLMError("interrupted")
        return cls(
            text="".join(text),
            tool_calls=tuple(calls),
            finish_reason=final.finish_reason,
            provider_finish_reason=final.provider_finish_reason,
            usage=final.usage,
            cost=final.cost,
            error=final.error,
        )
