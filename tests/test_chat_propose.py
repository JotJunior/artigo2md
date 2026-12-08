"""`propose_action` do assistente (chat-engine, tarefa 5.2; FR-021, FR-022, FR-026, US5).

Sem banco nem rede: `FakeStore` com paridade. A ferramenta só GRAVA a proposta `pending`: nenhum teste aqui vê job
criado antes da confirmação.
"""
from __future__ import annotations

import pytest
from test_chat_read_tools import World, conv, run

from artigo2md.api.chat import tools


@pytest.fixture()
def world():
    w = World()
    # documento sem resultado de conversão (candidato a `convert`)
    source = run(w.store.list_sources(w.a.id))[0]
    w.fresh, _ = run(w.store.add_document(w.a.id, source.id, "/pdfs/novo.pdf"))
    return w


def propose(world, conversation, message_id, **arguments):
    parsed = tools.parse_arguments("propose_action", arguments)
    return run(tools.run_propose_action(world.services, conversation, message_id, parsed))


def proposals(world, conversation):
    return run(world.store.list_proposals(conversation.id))


def test_convert_for_a_document_without_result_records_a_pending_proposal_and_creates_no_job(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = propose(world, conversation, message_id, kind="convert", document_id=world.fresh.id,
                      engine="docling", reason="O documento ainda não foi convertido.")
    assert outcome.outcome == "ok" and not outcome.is_error
    saved = proposals(world, conversation)
    assert len(saved) == 1 and outcome.proposal == saved[0]
    assert outcome.result == {"proposal_id": saved[0].id, "status": "pending", "note": tools.PROPOSAL_NOTE}
    assert (saved[0].kind, saved[0].document_id, saved[0].document_name, saved[0].project_id, saved[0].engine,
            saved[0].status, saved[0].job_id) == ("convert", world.fresh.id, "novo.pdf", world.a.id, "docling",
                                                  "pending", None)
    status = {d.document_id: d for d in run(world.store.list_documents(world.a.id))}
    assert status[world.fresh.id].latest_job_id is None  # nenhum job foi criado


def test_reprocess_for_a_document_with_result_is_accepted_with_the_default_engine(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = propose(world, conversation, message_id, kind="reprocess", document_id=world.contrato.id,
                      reason="O resultado está incompleto.")
    assert outcome.outcome == "ok" and outcome.proposal.engine == "auto" and outcome.proposal.kind == "reprocess"


@pytest.mark.parametrize("kind,use_fresh,code", [("convert", False, "proposal_rejected"),
                                                 ("reprocess", True, "proposal_rejected")])
def test_kind_rule_rejects_convert_with_result_and_reprocess_without_result(world, kind, use_fresh, code):
    conversation, message_id = conv(world, world.a.id)
    document = world.fresh if use_fresh else world.contrato
    outcome = propose(world, conversation, message_id, kind=kind, document_id=document.id, reason="Motivo.")
    assert outcome.is_error and outcome.outcome == "failed" and outcome.result["error"]["code"] == code
    assert proposals(world, conversation) == []


def test_missing_document_is_rejected_and_nothing_is_recorded(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = propose(world, conversation, message_id, kind="convert", document_id=999999, reason="Motivo.")
    assert outcome.result["error"]["code"] == "proposal_rejected" and outcome.proposal is None
    assert proposals(world, conversation) == []


def test_document_outside_a_project_conversation_scope_is_out_of_scope(world):
    conversation, message_id = conv(world, world.a.id)
    outcome = propose(world, conversation, message_id, kind="reprocess", document_id=world.alheio.id, reason="Motivo.")
    assert outcome.result["error"]["code"] == "out_of_scope" and outcome.outcome == "failed"
    assert proposals(world, conversation) == []


def test_all_projects_conversation_accepts_documents_of_any_active_project(world):
    conversation, message_id = conv(world, None)
    outcome = propose(world, conversation, message_id, kind="reprocess", document_id=world.alheio.id, reason="Motivo.")
    assert outcome.outcome == "ok" and outcome.proposal.project_id == world.b.id


def test_document_of_an_archived_project_is_rejected_in_both_scopes(world):
    everything, everything_message = conv(world, None)
    outcome = propose(world, everything, everything_message, kind="reprocess", document_id=world.antigo.id,
                      reason="Motivo.")
    assert outcome.result["error"]["code"] == "proposal_rejected" and proposals(world, everything) == []
    # conversa de um projeto que foi arquivado DEPOIS de criada (a rota não abre conversa em projeto arquivado)
    from index_support import eligible_document, project_with_source

    async def archived_project():
        project, source = await project_with_source(world.store, "Arquivado depois")
        document, _ = await eligible_document(world.store, project.id, source.id, "/pdfs/depois.pdf")
        conversation, message_id = await world.conversation(project.id)
        await world.store.archive_project(project.id)
        return document, conversation, message_id

    document, scoped, scoped_message = run(archived_project())
    outcome = propose(world, scoped, scoped_message, kind="reprocess", document_id=document.id, reason="Motivo.")
    assert outcome.result["error"]["code"] == "proposal_rejected" and proposals(world, scoped) == []


def test_fourth_proposal_in_the_same_answer_is_rejected_but_another_answer_starts_fresh(world):
    conversation, message_id = conv(world, world.a.id)
    for _ in range(tools.MAX_PROPOSALS_PER_ANSWER):
        assert propose(world, conversation, message_id, kind="reprocess", document_id=world.contrato.id,
                       reason="Motivo.").outcome == "ok"
    fourth = propose(world, conversation, message_id, kind="reprocess", document_id=world.contrato.id, reason="Motivo.")
    assert fourth.result["error"]["code"] == "proposal_rejected" and fourth.proposal is None
    assert len(proposals(world, conversation)) == 3
    run(world.store.finish_assistant_message(message_id, status="completed", content="texto"))
    run(world.store.add_user_message(conversation.id, "outra"))
    other = run(world.store.start_assistant_message(conversation.id))
    assert propose(world, conversation, other.id, kind="reprocess", document_id=world.contrato.id,
                   reason="Motivo.").outcome == "ok"


def test_read_only_conversation_never_records_a_proposal(world):
    conversation, message_id = conv(world, world.a.id, "read_only")
    outcome = propose(world, conversation, message_id, kind="reprocess", document_id=world.contrato.id, reason="Motivo.")
    assert outcome.result["error"]["code"] == "not_allowed" and proposals(world, conversation) == []


def test_error_messages_never_echo_the_reason_or_arguments(world):
    conversation, message_id = conv(world, world.a.id)
    secret = "SEGREDO-NO-MOTIVO"
    outcome = propose(world, conversation, message_id, kind="convert", document_id=world.contrato.id, reason=secret)
    assert secret not in str(outcome.result)
