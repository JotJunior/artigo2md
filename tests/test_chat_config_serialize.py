"""Configuração, códigos de erro novos e forma serializada das conversas (chat-engine, tarefa 6.1; FR-007, FR-016, FR-020).

Sem banco nem rede. A forma serializada confere NOMES e TIPOS de `contracts/chat-http.md`, sem campo fora do contrato.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from fake_store import FakeStore
from test_chat_read_tools import World, run

from artigo2md.api import errors
from artigo2md.api.chat import cost, cycle, serialize
from artigo2md.api.chat.engine import ChatEngine
from artigo2md.api.deps import Services
from artigo2md.api.errors import ERRORS, translate_store_error
from artigo2md.api.settings import ApiSettings, ChatConfig
from artigo2md.store import errors as store_errors
from artigo2md.store.models import CitationInput

CONTRACT = Path(__file__).resolve().parents[1] / "docs/specs/chat-engine/contracts/chat-http.md"


def settings(env):
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


# -- 6.1.1 configuração -----------------------------------------------------------------------------------------


def test_defaults_when_the_variables_are_absent():
    assert settings({}).chat == ChatConfig(max_tool_rounds=5, max_tool_result_chars=20_000)


@pytest.mark.parametrize("rounds,chars", [("1", "1000"), ("10", "100000"), (" 7 ", "50000")])
def test_valid_values_are_used(rounds, chars):
    config = settings({"ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS": rounds, "ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS": chars}).chat
    assert (config.max_tool_rounds, config.max_tool_result_chars) == (int(rounds), int(chars))


@pytest.mark.parametrize("var,value", [
    ("ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS", "0"), ("ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS", "11"),
    ("ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS", "muitas-SEGREDO"), ("ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS", "2.5"),
    ("ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS", "999"), ("ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS", "100001"),
    ("ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS", "-5"), ("ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS", "lixo-SEGREDO"),
])
def test_invalid_values_fall_back_to_the_default_with_a_warning_that_cites_only_the_variable(var, value):
    loaded = settings({var: value})
    assert loaded.chat == ChatConfig()
    warning = [w for w in loaded.warnings if var in w]
    assert len(warning) == 1 and "Vale o padrão" in warning[0] and "SEGREDO" not in warning[0]


def test_services_builds_the_engine_lazily_from_the_configuration():
    config = settings({"ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS": "3", "ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS": "4000",
                       "ARTIGO2MD_LLM_MAX_REQUEST_CHARS": "123456"})
    services = Services(config, store=FakeStore())
    assert services._chat is None
    engine = services.chat
    assert isinstance(engine, ChatEngine) and services.chat is engine
    assert engine._settings == cycle.CycleSettings(max_tool_rounds=3, max_tool_result_chars=4000,
                                                   max_request_chars=123456, max_tokens=4096)
    run(services.close())  # sem geração ativa: encerra sem erro


# -- 6.1.2 erros -------------------------------------------------------------------------------------------------


def contract_codes():
    text = CONTRACT.read_text(encoding="utf-8")
    section = text.split("## Códigos de erro novos", 1)[1].split("Códigos existentes reutilizados", 1)[0]
    return {code: (int(status), message) for status, code, message in
            re.findall(r"^\| (\d{3}) \| `([a-z_]+)` \| \"(.+?)\"", section, re.M)}


def test_new_codes_equal_the_contract_table():
    documented = contract_codes()
    assert set(documented) == set(errors.CHAT_ERROR_CODES) == {"conversation_busy", "assistant_unavailable"}
    for code, (status, message) in documented.items():
        assert ERRORS[code].status == status
        assert ERRORS[code].message.startswith(message.split(" (")[0].rstrip(".")[:30])
    assert ERRORS["conversation_busy"].status == 409 and ERRORS["assistant_unavailable"].status == 503


def test_generation_active_translates_to_conversation_busy_without_the_store_text():
    translated = translate_store_error(store_errors.GenerationActiveError("texto interno do store"))
    assert translated.code == "conversation_busy" and "texto interno" not in translated.message


def test_proposal_state_and_project_archived_translate_to_the_contract_codes():
    assert translate_store_error(store_errors.ProposalStateError("x")).code == "invalid_transition"
    assert translate_store_error(store_errors.ProjectArchivedError("O projeto está arquivado.")).code == "project_archived"
    assert translate_store_error(store_errors.ConversationNotFoundError("x")).code == "not_found"


# -- 6.1.3 serialização ------------------------------------------------------------------------------------------

# `gateway_token_id`: emenda aditiva do chat-gateway (chat-http.md, "Conversation"; `null` = conversa do próprio app).
CONVERSATION_KEYS = {"id", "project_id", "project_name", "title", "mode", "gateway_token_id", "created_at", "updated_at",
                     "generating", "cost"}
MESSAGE_KEYS = {"id", "conversation_id", "role", "content", "status", "status_reason", "error", "provider", "model",
                "usage", "cost", "annotations", "notices", "proposals", "created_at", "finished_at"}
ANNOTATION_KEYS = {"citations", "numbers", "rejected_citations", "unverified_numbers"}
CITATION_KEYS = {"ref", "start", "end", "status", "passage"}
PASSAGE_KEYS = {"ref", "project_id", "project_name", "document_id", "document_name", "page_kind", "page_start",
                "page_end", "text", "outdated", "document_absent", "document_state"}
PROPOSAL_KEYS = {"id", "conversation_id", "message_id", "kind", "document_id", "document_name", "project_id", "engine",
                 "reason", "status", "failure", "job", "created_at", "decided_at"}
JOB_KEYS = {"id", "project_id", "document_id", "requested_engine", "status", "requested_at", "started_at",
            "finished_at", "error_summary"}


@pytest.fixture()
def world():
    return World()


def totals(world, conversation):
    return cost.totals_from_store(run(world.store.conversation_cost_totals(conversation.id)))


def test_conversation_shape_and_cost_totals(world):
    conversation = run(world.store.create_conversation(world.a.id, "Título", "read_only"))
    data = serialize.conversation_to_json(conversation, generating=True, cost=totals(world, conversation))
    assert set(data) == CONVERSATION_KEYS and data["generating"] is True
    assert (data["project_id"], data["project_name"], data["mode"], data["title"]) == (world.a.id, "Acervo A", "read_only", "Título")
    assert data["cost"] == {"computed_usd": "0", "computed_messages": 0, "local_zero_messages": 0,
                            "unknown_messages": 0, "unavailable_messages": 0}
    everything = run(world.store.create_conversation(None, "Todos"))
    assert serialize.conversation_to_json(everything, generating=False, cost=totals(world, everything))["project_name"] is None
    json.dumps(data)


def test_user_message_has_null_assistant_fields(world):
    conversation = run(world.store.create_conversation(world.a.id, "t"))
    message = run(world.store.add_user_message(conversation.id, "pergunta"))
    data = serialize.message_to_json(message)
    assert set(data) == MESSAGE_KEYS and data["role"] == "user"
    assert all(data[key] is None for key in ("provider", "model", "usage", "cost", "annotations", "error"))
    assert data["proposals"] == [] and data["notices"] == []


def test_generating_message_has_empty_usage_and_null_cost_and_annotations(world):
    conversation = run(world.store.create_conversation(world.a.id, "t"))
    run(world.store.add_user_message(conversation.id, "p"))
    started = run(world.store.start_assistant_message(conversation.id, "anthropic", "modelo"))
    data = serialize.message_to_json(started)
    assert (data["status"], data["usage"], data["cost"], data["annotations"], data["error"]) == ("generating", [], None, None, None)
    assert data["provider"] == "anthropic" and data["finished_at"] is None


def finished_answer(world):
    """Resposta concluída com citação verificada, citação inventada, número e proposta; devolve (conversa, mensagem)."""
    conversation = run(world.store.create_conversation(world.a.id, "t"))
    run(world.store.add_user_message(conversation.id, "p"))
    started = run(world.store.start_assistant_message(conversation.id, "ollama", "modelo"))
    from artigo2md.api.chat import tools
    from artigo2md.store.models import PassageInput

    found = tools.parse_arguments("search_passages", {"query": "CPF-2024", "limit": 1})
    run(tools.run_search_passages(world.services, conversation, started.id, found))
    passage = run(world.store.list_passages(conversation.id))[0]
    run(world.store.record_citations(started.id, [
        CitationInput(passage.ref, passage.id, "verified", 0, 7), CitationInput(77, None, "unverified", 8, 15)]))
    proposal = run(world.store.create_proposal(conversation.id, started.id, "reprocess", world.contrato.id,
                                               "contrato.pdf", world.a.id, "Motivo.", "docling"))
    message = run(world.store.finish_assistant_message(
        started.id, status="completed", content="[ref:1] [ref:77] 42", provider="ollama", model="modelo",
        finish_reason="end_turn", usage=[{"completeness": "complete", "input_tokens": 3, "output_tokens": 2}],
        cost_status="local_zero", cost_amount_usd="0",
        cost_calls=[{"status": "local_zero", "amount_usd": "0", "breakdown": [], "price_source_url": None,
                     "price_recorded_on": None, "price_tier": None}],
        annotations={"numbers": [{"start": 16, "end": 18, "text": "42", "status": "unverified"}],
                     "rejected_citations": 1, "unverified_numbers": 1},
        notices=cycle.notices_for(["citations_rejected", "numbers_unverified"]), tool_rounds=1))
    final = [m for m in run(world.store.list_messages(conversation.id)) if m.id == message.id][0]
    return conversation, final, proposal


def test_completed_answer_shape_citations_numbers_cost_and_notices(world):
    conversation, message, proposal = finished_answer(world)
    data = serialize.message_to_json(message, [(proposal, None)])
    assert set(data) == MESSAGE_KEYS and (data["status"], data["error"]) == ("completed", None)
    assert data["cost"] == {"status": "local_zero", "amount_usd": "0", "calls": message.cost_calls}
    assert data["usage"] == [{"completeness": "complete", "input_tokens": 3, "output_tokens": 2}]
    annotations = data["annotations"]
    assert set(annotations) == ANNOTATION_KEYS and annotations["rejected_citations"] == 1
    assert annotations["numbers"] == [{"start": 16, "end": 18, "text": "42", "status": "unverified"}]
    verified, invented = annotations["citations"]
    assert set(verified) == CITATION_KEYS and set(verified["passage"]) == PASSAGE_KEYS
    assert verified["status"] == "verified" and verified["passage"]["document_state"] == "current"
    assert (invented["status"], invented["passage"], invented["ref"]) == ("unverified", None, 77)
    assert [n["code"] for n in data["notices"]] == ["citations_rejected", "numbers_unverified"]
    assert [set(p) for p in data["proposals"]] == [PROPOSAL_KEYS]
    json.dumps(data)


def test_proposal_shape_with_job_and_with_failure(world):
    conversation, message, proposal = finished_answer(world)
    pending = serialize.proposal_to_json(proposal)
    assert set(pending) == PROPOSAL_KEYS and pending["failure"] is None and pending["job"] is None
    assert pending["status"] == "pending" and pending["engine"] == "docling" and pending["decided_at"] is None
    failed = proposal.__class__(**{**proposal.__dict__, "status": "failed", "failure_code": "not_found",
                                   "failure_message": "O documento não existe mais."})
    assert serialize.proposal_to_json(failed)["failure"] == {"code": "not_found", "message": "O documento não existe mais."}


def test_incomplete_answer_carries_error_with_the_reason_but_interrupted_does_not(world):
    conversation = run(world.store.create_conversation(world.a.id, "t"))
    run(world.store.add_user_message(conversation.id, "p"))
    first = run(world.store.start_assistant_message(conversation.id))
    incomplete = run(world.store.finish_assistant_message(
        first.id, status="incomplete", content="parcial", status_reason="tool_round_limit",
        error_message=cycle.MESSAGE_TOOL_ROUND_LIMIT, cost_status="unavailable"))
    data = serialize.message_to_json(incomplete)
    assert data["error"] == {"code": "tool_round_limit", "message": cycle.MESSAGE_TOOL_ROUND_LIMIT}
    run(world.store.add_user_message(conversation.id, "p2"))
    second = run(world.store.start_assistant_message(conversation.id))
    interrupted = run(world.store.finish_assistant_message(
        second.id, status="interrupted", content="", status_reason="cancelled", error_message=cycle.MESSAGE_CANCELLED,
        cost_status="unavailable"))
    assert serialize.message_to_json(interrupted)["error"] is None
    failed = run(world.store.finish_assistant_message(
        (run(world.store.add_user_message(conversation.id, "p3")), run(world.store.start_assistant_message(conversation.id)))[1].id,
        status="error", content="", status_reason="rate_limited", error_message="Limite atingido.", cost_status="unavailable"))
    assert serialize.message_to_json(failed)["error"] == {"code": "rate_limited", "message": "Limite atingido."}


def test_serializer_exposes_exactly_the_top_level_fields_of_the_contract_blocks():
    text = CONTRACT.read_text(encoding="utf-8")
    for name, keys in (("Message", MESSAGE_KEYS), ("Conversation", CONVERSATION_KEYS), ("ActionProposal", PROPOSAL_KEYS)):
        block = text.split(f"### `{name}`", 1)[1].split("```json", 1)[1].split("```", 1)[0]
        assert set(re.findall(r'^  "([a-z_]+)":', block, re.M)) == keys, name
