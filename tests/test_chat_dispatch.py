"""Despacho de chamadas de ferramenta (chat-engine, tarefa 5.3; FR-012, FR-031, SC-004).

Contador de execuções instrumentado: chamada recusada (nome, escopo de ferramentas, argumentos) NUNCA chega a
`run_*`. Sem banco nem rede (`FakeStore`).
"""
from __future__ import annotations

import json

import pytest
from test_chat_read_tools import World, conv, run

from artigo2md.api.chat import dispatch, tools
from artigo2md.llm.types import ToolCall


class Counter:
    def __init__(self, monkeypatch):
        self.calls: list[str] = []
        for name in ("run_search_passages", "run_get_collection_stats", "run_get_neighbor_passage",
                     "run_propose_action"):
            original = getattr(tools, name)

            def wrapper(*args, _name=name, _original=original, **kwargs):
                self.calls.append(_name)
                return _original(*args, **kwargs)

            monkeypatch.setattr(tools, name, wrapper)


@pytest.fixture()
def world():
    return World()


@pytest.fixture()
def counter(monkeypatch):
    return Counter(monkeypatch)


def call(name, arguments, call_id="c1"):
    return ToolCall(call_id=call_id, name=name, arguments=arguments)


def dispatch_round(world, conversation, message_id, calls, round_number=1, **options):
    return run(dispatch.dispatch_round(world.services, conversation, message_id, round_number, calls, **options))


def body(outcome):
    return json.loads(outcome.content)


# -- ordem: nome, escopo, argumentos, execução (5.3.1, 5.3.2) ----------------------------------------------


@pytest.mark.parametrize("name", ["delete_everything", "SEARCH_PASSAGES", "search-passages", "", "../x", "run_search_passages",
                                  "propose_action2"])
def test_unknown_tool_name_is_refused_without_executing(world, counter, name):
    conversation, message_id = conv(world, world.a.id)
    [outcome] = dispatch_round(world, conversation, message_id, [call(name, {"query": "x"})])
    assert outcome.outcome == "unknown_tool" and outcome.is_error
    assert body(outcome)["error"]["code"] == "unknown_tool" and counter.calls == []
    assert outcome.part().is_error is True and outcome.part().call_id == "c1"


def test_propose_action_is_not_allowed_in_a_read_only_conversation(world, counter):
    conversation, message_id = conv(world, world.a.id, "read_only")
    [outcome] = dispatch_round(world, conversation, message_id, [
        call("propose_action", {"kind": "reprocess", "document_id": world.contrato.id, "reason": "x"})])
    assert outcome.outcome == "not_allowed" and body(outcome)["error"]["code"] == "not_allowed"
    assert counter.calls == [] and run(world.store.list_proposals(conversation.id)) == []


INVALID = [
    ("search_passages", {"query": "x", "limit": "muitos"}),
    ("search_passages", {"query": "x", "limit": 0}),
    ("search_passages", {"query": "x", "limit": 21}),
    ("search_passages", {"query": ""}),
    ("search_passages", {"query": "   "}),
    ("search_passages", {"limit": 3}),
    ("search_passages", {"query": "x", "extra": 1}),
    ("search_passages", {"query": 123}),
    ("search_passages", {"query": "x", "project_id": "1"}),
    ("get_collection_stats", {"project_id": 0}),
    ("get_collection_stats", {"unknown": True}),
    ("get_neighbor_passage", {"ref": "1", "direction": "next"}),
    ("get_neighbor_passage", {"ref": 1, "direction": "sideways"}),
    ("get_neighbor_passage", {"ref": 1}),
    ("propose_action", {"kind": "delete", "document_id": 1, "reason": "x"}),
    ("propose_action", {"kind": "convert", "document_id": 1, "reason": "x", "engine": "gpt"}),
    ("propose_action", {"kind": "convert", "document_id": 1}),
    ("propose_action", {"kind": "convert", "document_id": True, "reason": "x"}),
]


def test_invalid_arguments_never_execute_across_a_batch_and_the_error_cites_only_field_names(world, counter):
    conversation, message_id = conv(world, world.a.id)
    for round_number, (name, arguments) in enumerate(INVALID * 6, start=1):  # > 100 chamadas, SC-004
        [outcome] = dispatch_round(world, conversation, message_id, [call(name, arguments)], round_number)
        assert outcome.outcome == "invalid_arguments" and outcome.is_error
        assert body(outcome)["error"]["code"] == "invalid_arguments"
    assert counter.calls == []
    assert run(world.store.list_proposals(conversation.id)) == [] and run(world.store.list_passages(conversation.id)) == []


def test_error_message_names_the_field_but_never_echoes_the_received_value(world, counter):
    conversation, message_id = conv(world, world.a.id)
    secret = "VALOR-SECRETO-DO-MODELO"
    [outcome] = dispatch_round(world, conversation, message_id, [
        call("search_passages", {"query": "x", "limit": secret, secret: 1})])
    message = body(outcome)["error"]["message"]
    assert "limit" in message and secret not in outcome.content and counter.calls == []


def test_model_corrects_the_arguments_in_the_next_round_and_the_call_then_executes(world, counter):
    conversation, message_id = conv(world, world.a.id)
    [bad] = dispatch_round(world, conversation, message_id, [call("search_passages", {"query": "CPF-2024", "limit": "x"})])
    assert bad.outcome == "invalid_arguments" and counter.calls == []
    [good] = dispatch_round(world, conversation, message_id,
                            [call("search_passages", {"query": "CPF-2024", "limit": 2}, "c2")], round_number=2)
    assert good.outcome == "ok" and not good.is_error and counter.calls == ["run_search_passages"]
    assert body(good)["passages"] and body(good)["content_notice"] == tools.CONTENT_NOTICE


def test_valid_calls_of_all_four_tools_execute_in_a_full_conversation(world, counter):
    conversation, message_id = conv(world, world.a.id)
    outcomes = dispatch_round(world, conversation, message_id, [
        call("search_passages", {"query": "CPF-2024"}, "a"),
        call("get_collection_stats", {}, "b"),
        call("get_neighbor_passage", {"ref": 1, "direction": "next"}, "c"),
        call("propose_action", {"kind": "reprocess", "document_id": world.contrato.id, "reason": "Motivo."}, "d"),
    ])
    assert [o.outcome for o in outcomes] == ["ok"] * 4 and not any(o.is_error for o in outcomes)
    assert outcomes[3].proposal is not None and outcomes[3].proposal.status == "pending"
    assert outcomes[0].proposal is None
    assert counter.calls == ["run_search_passages", "run_get_collection_stats", "run_get_neighbor_passage",
                             "run_propose_action"]


# -- limite de chamadas por rodada (5.3.3) -----------------------------------------------------------------


def test_calls_above_the_round_limit_are_skipped_with_call_limit(world, counter):
    conversation, message_id = conv(world, world.a.id)
    calls = [call("get_collection_stats", {}, f"c{i}") for i in range(dispatch.MAX_CALLS_PER_ROUND + 3)]
    outcomes = dispatch_round(world, conversation, message_id, calls)
    assert [o.outcome for o in outcomes] == ["ok"] * 8 + ["skipped_limit"] * 3
    assert all(body(o)["error"]["code"] == "call_limit" and o.is_error for o in outcomes[8:])
    assert len(counter.calls) == 8 and [o.call.call_id for o in outcomes] == [c.call_id for c in calls]


# -- gravação de cada chamada (5.3.4) ----------------------------------------------------------------------


def test_every_call_valid_or_not_is_recorded_with_its_outcome_and_the_arguments_as_received(world, counter):
    conversation, message_id = conv(world, world.a.id)
    calls = [call("get_collection_stats", {}, "ok"), call("nope", {"x": 1}, "unk"),
             call("search_passages", {"limit": "muitos"}, "bad")]
    outcomes = dispatch_round(world, conversation, message_id, calls, round_number=2)
    saved = run(world.store.list_tool_results(conversation.id, message_id))
    assert [(s.call_id, s.name, s.outcome, s.round) for s in saved] == [
        ("ok", "get_collection_stats", "ok", 2), ("unk", "nope", "unknown_tool", 2),
        ("bad", "search_passages", "invalid_arguments", 2)]
    assert saved[2].arguments == {"limit": "muitos"} and saved[1].arguments == {"x": 1}
    assert [s.result for s in saved] == [json.loads(o.content) for o in outcomes]
    assert [o.invocation.id for o in outcomes] == [s.id for s in saved]
    assert not any(s.truncated for s in saved)


# -- teto de resultado (5.3.3, FR-031) ---------------------------------------------------------------------


def full_search(world, conversation, message_id, cap=10**9):
    [outcome] = dispatch_round(world, conversation, message_id,
                               [call("search_passages", {"query": "contrato", "limit": 20})], max_result_chars=cap)
    return outcome


def test_search_result_above_the_cap_drops_whole_passages_from_the_end_and_records_only_what_was_sent(world):
    reference, reference_message = conv(world, world.a.id)
    everything = body(full_search(world, reference, reference_message))
    assert len(everything["passages"]) >= 3 and everything["truncated"] is False
    cap = len(dispatch.tools.serialize_result(everything)) - 1
    conversation, message_id = conv(world, world.a.id)
    outcome = full_search(world, conversation, message_id, cap)
    result = body(outcome)
    assert outcome.truncated and result["truncated"] is True and outcome.outcome == "ok"
    assert 0 <= len(result["passages"]) < len(everything["passages"]) and len(outcome.content) <= cap
    assert result["passages"] == everything["passages"][:len(result["passages"])]
    recorded = run(world.store.list_passages(conversation.id))
    assert [p.ref for p in recorded] == [p["ref"] for p in result["passages"]]  # o que não foi enviado não é recuperado
    assert dispatch.NOTICE_TOOL_RESULT_TRUNCATED in outcome.notices
    [saved] = run(world.store.list_tool_results(conversation.id, message_id))
    assert saved.truncated is True and saved.result == result


def test_search_result_within_the_cap_is_not_truncated_and_has_no_notice(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = full_search(world, conversation, message_id, 100_000)
    assert not outcome.truncated and body(outcome)["truncated"] is False
    assert dispatch.NOTICE_TOOL_RESULT_TRUNCATED not in outcome.notices


def test_cap_smaller_than_the_result_without_passages_gives_result_too_large_and_records_no_passage(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = full_search(world, conversation, message_id, 60)
    assert outcome.outcome == "failed" and outcome.is_error and outcome.truncated
    assert body(outcome)["error"]["code"] == "result_too_large"
    assert run(world.store.list_passages(conversation.id)) == []


def test_stats_result_above_the_cap_drops_whole_projects_from_the_end(world):
    conversation, message_id = conv(world, None)
    [full] = dispatch_round(world, conversation, message_id, [call("get_collection_stats", {})])
    projects = body(full)["projects"]
    assert len(projects) >= 2
    cap = len(full.content) - 1
    conversation, message_id = conv(world, None)
    [cut] = dispatch_round(world, conversation, message_id, [call("get_collection_stats", {})], max_result_chars=cap)
    result = body(cut)
    assert cut.truncated and result["truncated"] is True and len(cut.content) <= cap
    assert result["projects"] == projects[:len(result["projects"])] and len(result["projects"]) < len(projects)
    assert dispatch.NOTICE_TOOL_RESULT_TRUNCATED in cut.notices


def test_neighbor_that_does_not_fit_is_not_sent_and_not_recorded_as_retrieved(world):
    conversation, message_id = conv(world, world.a.id)
    dispatch_round(world, conversation, message_id, [call("search_passages", {"query": "contrato", "limit": 1})])
    before = run(world.store.list_passages(conversation.id))
    [outcome] = dispatch_round(world, conversation, message_id,
                               [call("get_neighbor_passage", {"ref": 1, "direction": "next"}, "n")],
                               round_number=2, max_result_chars=80)
    assert outcome.is_error and body(outcome)["error"]["code"] == "result_too_large" and outcome.truncated
    assert run(world.store.list_passages(conversation.id)) == before
