"""Tipos e erros da camada de LLM (tarefa 2.2)."""

from __future__ import annotations

import dataclasses
import pickle

import pytest

from artigo2md.llm.errors import CODES, MESSAGES, LLMError
from artigo2md.llm.types import (
    Final,
    GenerationRequest,
    GenerationResult,
    Message,
    TextDelta,
    TextPart,
    ToolCall,
    ToolCallPart,
    ToolDefinition,
    ToolResultPart,
    TokenUsage,
)


def user(text: str = "oi") -> Message:
    return Message("user", (TextPart(text),))


def test_quatorze_codigos_em_portugues():
    assert len(CODES) == 17
    assert set(CODES) >= {"key_rejected", "context_exceeded", "request_too_large", "non_text_content"}
    for code, msg in MESSAGES.items():
        assert msg and msg[0].isupper() and msg.endswith(".")


def test_pedido_valido_e_imutavel():
    req = GenerationRequest(messages=[user()], system="seja breve")
    assert req.max_tokens == 4096
    with pytest.raises(dataclasses.FrozenInstanceError):
        req.max_tokens = 1  # type: ignore[misc]
    assert isinstance(req.messages, tuple)


@pytest.mark.parametrize("campo", ["temperature", "top_p", "top_k"])
def test_sem_parametros_de_amostragem(campo):
    assert campo not in {f.name for f in dataclasses.fields(GenerationRequest)}
    with pytest.raises(TypeError):
        GenerationRequest(messages=[user()], **{campo: 0.5})


def test_campo_extra_recusado():
    with pytest.raises(TypeError):
        GenerationRequest(messages=[user()], extra=1)  # type: ignore[call-arg]


def test_pedido_sem_mensagem_ou_sem_usuario_no_fim():
    with pytest.raises(ValueError):
        GenerationRequest(messages=[])
    with pytest.raises(ValueError):
        GenerationRequest(messages=[Message("assistant", (TextPart("x"),))])
    with pytest.raises(ValueError):
        GenerationRequest(messages=[user()], max_tokens=0)


def test_papel_invalido():
    with pytest.raises(ValueError):
        Message("system", (TextPart("x"),))  # type: ignore[arg-type]


def test_conteudo_nao_textual_recusado():
    with pytest.raises(LLMError) as exc:
        Message("user", (b"\x89PNG",))  # type: ignore[arg-type]
    assert exc.value.code == "non_text_content"
    with pytest.raises(LLMError) as exc:
        TextPart(b"bytes")  # type: ignore[arg-type]
    assert exc.value.code == "non_text_content"
    with pytest.raises(LLMError):
        ToolResultPart("c1", {"a": 1})  # type: ignore[arg-type]


def test_partes_de_ferramenta_so_no_papel_certo():
    with pytest.raises(ValueError):
        Message("user", (ToolCallPart("c1", "buscar", {}),))
    with pytest.raises(ValueError):
        Message("assistant", (ToolResultPart("c1", "ok"),))
    Message("assistant", (ToolCallPart("c1", "buscar", {"q": "x"}),))
    Message("user", (ToolResultPart("c1", "ok"),))


@pytest.mark.parametrize("nome", ["", "a b", "x" * 65, "ação", "a.b"])
def test_nome_de_ferramenta_invalido(nome):
    with pytest.raises(ValueError):
        ToolDefinition(nome, "d", {"type": "object"})


def test_ferramenta_valida_e_schema_objeto():
    ToolDefinition("search_chunks-1", "d", {"type": "object", "properties": {}})
    with pytest.raises(ValueError):
        ToolDefinition("t", "d", {"type": "array"})
    with pytest.raises(ValueError):
        ToolDefinition("t", "d", [])  # type: ignore[arg-type]


def test_total_de_texto_conta_sistema_mensagens_e_ferramentas():
    tool = ToolDefinition("t", "desc", {"type": "object"})
    req = GenerationRequest(messages=[user("abcd")], system="xy", tools=[tool])
    assert req.total_text_chars() >= 6 + len("t") + len("desc")


def test_invalid_tool_call_nao_vaza_texto_bruto():
    err = LLMError("invalid_tool_call", raw_for_diagnostics='{"segredo": "sk-ant-123"')
    assert "sk-ant" not in str(err) and "sk-ant" not in repr(err)
    assert err.raw_for_diagnostics.startswith('{"segredo"')
    assert "sk-ant" not in repr(pickle.loads(pickle.dumps(err)).__dict__)


def test_retry_after_so_em_rate_limited():
    assert LLMError("rate_limited", retry_after_s=7).retry_after_s == 7
    assert LLMError("timeout", retry_after_s=7).retry_after_s is None
    with pytest.raises(ValueError):
        LLMError("inexistente")


def test_resultado_equivale_ao_fluxo():
    final = Final(finish_reason="end_turn", usage=TokenUsage(completeness="complete", input_tokens=3, output_tokens=2))
    res = GenerationResult.from_events([TextDelta("ol"), TextDelta("á"), ToolCall("c1", "t", {}), final])
    assert res.text == "olá"
    assert len(res.tool_calls) == 1
    assert res.usage.output_tokens == 2 and res.cost.status == "unavailable"
    with pytest.raises(LLMError):
        GenerationResult.from_events([TextDelta("x")])
