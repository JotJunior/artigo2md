"""Migração `0006_chat.sql` e operações de conversa do repositório contra o Postgres (chat-engine, tarefas 2.1 a 2.4).

Só roda com `ARTIGO2MD_DB_TESTS=1` e o Postgres ISOLADO no ar (`ARTIGO2MD_STACK_ENV`); usa bancos temporários
(tests/conftest.py). Cada teste cria os próprios projetos.
"""
from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import asyncpg
import pytest
from index_support import (
    MODEL_NAME,
    MODEL_REVISION,
    eligible_document,
    index_document,
    project_with_source,
)
from store_db import requires_db

from artigo2md.store import errors, migrator
from artigo2md.store.models import CitationInput, PassageInput
from artigo2md.store.repository import Store

pytestmark = requires_db


def run_store(settings, scenario):
    async def main():
        async with await Store.open(settings) as store:
            return await scenario(store)

    return asyncio.run(main())


async def raw(settings):
    return await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
        password=settings.password, database=settings.database, timeout=10,
    )


def uniq(prefix: str = "chat") -> str:
    return f"{prefix} {uuid.uuid4().hex[:10]}"


async def indexed_project(store, docs: int = 1, chunks: int = 3):
    """Projeto com `docs` documentos indexados com `chunks` trechos cada. Devolve (projeto, [(documento, job, run_id)])."""
    model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
    project, source = await project_with_source(store, uniq("idx"))
    request = await store.create_index_request(project.id, "full_load", docs)
    out = []
    for i in range(docs):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/doc{i}.pdf")
        swap = await index_document(store, request.id, document.id, job.id, model.id, chunks, prefix=f"d{i}")
        out.append((document, job, swap.run.id))
    return project, out


async def chunk_ids(store, run_id):
    return [chunk.id for chunk in await store.list_index_chunks(run_id)]


# --- Migração (2.1.5) --------------------------------------------------------------------------------------


def test_migrations_apply_in_order_and_checksum_is_stable(empty_database):
    async def scenario():
        connection = await raw(empty_database)
        try:
            first = await migrator.apply_migrations_on(connection)
            second = await migrator.apply_migrations_on(connection)
            versions = [r["version"] for r in await connection.fetch("SELECT version FROM schema_migrations ORDER BY 1")]
            tables = {r["tablename"] for r in await connection.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'chat\\_%'")}
            return first, second, versions, tables
        finally:
            await connection.close()

    first, second, versions, tables = asyncio.run(scenario())
    expected = tuple(m.version for m in migrator.known_migrations())  # a lista cresce a cada feature (0007 = gateway)
    assert first.applied == expected and second.applied == ()
    assert versions == list(expected) and expected[:6] == (1, 2, 3, 4, 5, 6)
    assert tables == {
        "chat_conversations", "chat_messages", "chat_passages", "chat_citations", "chat_tool_calls", "chat_proposals",
    }


def test_checks_refuse_values_outside_the_lists(migrated_database):
    async def scenario():
        connection = await raw(migrated_database)
        try:
            conv = await connection.fetchval(
                "INSERT INTO chat_conversations (title, mode) VALUES ('t', 'full') RETURNING id")
            bad = [
                "INSERT INTO chat_conversations (title, mode) VALUES ('t', 'admin')",
                "INSERT INTO chat_conversations (title, mode) VALUES ('   ', 'full')",
                f"INSERT INTO chat_conversations (title, mode) VALUES ('{'x' * 201}', 'full')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status) VALUES ({conv}, 'system', 'a', 'completed')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status) VALUES ({conv}, 'user', 'a', 'generating')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status) VALUES ({conv}, 'user', '', 'completed')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status) VALUES ({conv}, 'assistant', '', 'completed')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status, provider) VALUES ({conv}, 'assistant', 'a', 'completed', 'openai')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status, cost_status) VALUES ({conv}, 'assistant', 'a', 'completed', 'free')",
                f"INSERT INTO chat_messages (conversation_id, role, content, status, cost_status, cost_amount_usd) VALUES ({conv}, 'assistant', 'a', 'completed', 'unknown', 1)",
                f"INSERT INTO chat_messages (conversation_id, role, content, status, cost_status, cost_amount_usd) VALUES ({conv}, 'assistant', 'a', 'completed', 'computed', -1)",
            ]
            refused = 0
            for sql in bad:
                try:
                    await connection.execute(sql)
                except asyncpg.CheckViolationError:
                    refused += 1
            ok = await connection.fetchval(
                f"INSERT INTO chat_messages (conversation_id, role, content, status, cost_status, cost_amount_usd) "
                f"VALUES ({conv}, 'assistant', 'a', 'completed', 'local_zero', 0) RETURNING id")
            return len(bad), refused, ok
        finally:
            await connection.close()

    total, refused, ok = asyncio.run(scenario())
    assert refused == total and ok


def test_partial_index_refuses_a_second_generating_message_per_conversation(migrated_database):
    async def scenario(store):
        a = await store.create_conversation(None, "a")
        b = await store.create_conversation(None, "b")
        first = await store.start_assistant_message(a.id, "anthropic", "claude-haiku-5-5")
        with pytest.raises(errors.GenerationActiveError):
            await store.start_assistant_message(a.id)
        other = await store.start_assistant_message(b.id)  # outra conversa não é afetada
        done = await store.finish_assistant_message(first.id, status="completed", content="ok")
        again = await store.start_assistant_message(a.id)  # depois do fim, pode abrir outra
        return done, other, again

    done, other, again = run_store(migrated_database, scenario)
    assert done.status == "completed" and other.status == "generating" and again.status == "generating"


def test_page_check_refuses_invented_pages_and_citation_check_ties_verified_to_passage(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "c")
        user = await store.add_user_message(conv.id, "pergunta")
        raw_conn = await raw(migrated_database)
        try:
            refused = 0
            for pages in ("'unknown', 3, 3", "'page', NULL, NULL", "'page', 2, 3", "'range', 3, 3", "'range', 0, 2"):
                try:
                    await raw_conn.execute(
                        "INSERT INTO chat_passages (conversation_id, ref, chunk_id, run_id, ordinal, project_id, "
                        "project_name, document_id, document_name, page_kind, page_start, page_end, text, outdated, "
                        "document_absent, source_message_id) VALUES "
                        f"({conv.id}, {refused + 1}, {refused + 1}, 1, 0, 1, 'p', 1, 'd', {pages}, 't', false, false, {user.id})")
                except asyncpg.CheckViolationError:
                    refused += 1
            assistant = await store.start_assistant_message(conv.id)
            bad_citations = 0
            for status, passage in (("verified", "NULL"), ("unverified", "1")):
                try:
                    await raw_conn.execute(
                        "INSERT INTO chat_citations (message_id, ref, passage_id, status, span_start, span_end) "
                        f"VALUES ({assistant.id}, 1, {passage}, '{status}', 0, 5)")
                except (asyncpg.CheckViolationError, asyncpg.ForeignKeyViolationError):
                    bad_citations += 1
            return refused, bad_citations
        finally:
            await raw_conn.close()

    refused, bad_citations = run_store(migrated_database, scenario)
    assert refused == 5 and bad_citations == 2


def test_project_deletion_removes_project_conversations_and_keeps_all_scope_ones(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        scoped = await store.create_conversation(project.id, "do projeto")
        everywhere = await store.create_conversation(None, "todos")
        await store.add_user_message(scoped.id, "oi")
        user = await store.add_user_message(everywhere.id, "pergunta")
        [passage] = await store.record_passages(everywhere.id, user.id, [PassageInput((await chunk_ids(store, run_id))[0])])
        await store.delete_project(project.id)
        with pytest.raises(errors.ConversationNotFoundError):
            await store.get_conversation(scoped.id)
        kept = await store.get_conversation(everywhere.id)
        retained = await store.get_passage_by_ref(everywhere.id, passage.ref)
        return kept, retained

    kept, retained = run_store(migrated_database, scenario)
    assert kept.project_id is None
    # O retrato sobrevive à exclusão do projeto e a citação indica `deleted` (data-model.md).
    assert retained is not None and retained.document_state == "deleted"


def test_proposal_trigger_requires_job_on_write_but_lets_the_job_delete_cascade_through(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "c")
        await store.add_user_message(conv.id, "q")
        assistant = await store.start_assistant_message(conv.id)
        proposal = await store.create_proposal(
            conv.id, assistant.id, "reprocess", document.id, "doc0.pdf", project.id, "melhorar a qualidade")
        connection = await raw(migrated_database)
        try:
            refused = False
            try:  # confirmar sem job: recusado na gravação
                await connection.execute("UPDATE chat_proposals SET status = 'confirmed' WHERE id = $1", proposal.id)
            except asyncpg.CheckViolationError:
                refused = True
            new_job = await store.create_job(document.id, "auto")
            await connection.execute(
                "UPDATE chat_proposals SET status = 'confirmed', job_id = $2 WHERE id = $1", proposal.id, new_job.id)
            # Excluir o documento remove o job (cascata) e deixa a proposta `confirmed` com job_id nulo: não pode travar.
            await connection.execute("DELETE FROM documents WHERE id = $1", document.id)
            row = await connection.fetchrow("SELECT status, job_id FROM chat_proposals WHERE id = $1", proposal.id)
            return refused, dict(row)
        finally:
            await connection.close()

    refused, row = run_store(migrated_database, scenario)
    assert refused and row == {"status": "confirmed", "job_id": None}


# --- Conversas e mensagens (2.3.4) ------------------------------------------------------------------------


def test_conversations_order_scope_validation_and_cascade(migrated_database):
    async def scenario(store):
        project, _ = await indexed_project(store)
        archived = await store.create_project(uniq("arq"))
        await store.archive_project(archived.id)
        a = await store.create_conversation(project.id, "  primeira  ")
        b = await store.create_conversation(None)
        c = await store.create_conversation(project.id, "terceira", "read_only")
        await store.add_user_message(a.id, "toca a primeira")  # `updated_at` da primeira passa a ser o mais recente
        listed = [conv.id for conv in await store.list_conversations(limit=500)]
        only_project = [conv.id for conv in await store.list_conversations(project.id)]
        with_all = [conv.id for conv in await store.list_conversations(project.id, include_all_scope=True)]
        with pytest.raises(errors.ProjectArchivedError):
            await store.create_conversation(archived.id, "x")
        with pytest.raises(errors.ProjectNotFoundError):
            await store.create_conversation(10**9, "x")
        for bad in ("", "   ", "x" * 201):
            with pytest.raises(errors.StoreValidationError):
                await store.create_conversation(project.id, bad)
        with pytest.raises(errors.StoreValidationError):
            await store.create_conversation(project.id, "t", "admin")
        got = await store.get_conversation(a.id)
        await store.delete_conversation(a.id)
        with pytest.raises(errors.ConversationNotFoundError):
            await store.delete_conversation(a.id)
        return a, b, c, listed, only_project, with_all, got

    a, b, c, listed, only_project, with_all, got = run_store(migrated_database, scenario)
    assert a.title == "primeira" and b.title == "Nova conversa" and b.project_id is None and c.mode == "read_only"
    assert got.project_name is not None and got.mode == "full"
    # O banco é compartilhado entre os testes da sessão: só as conversas deste teste entram na conferência de ordem.
    ours = [i for i in listed if i in (a.id, b.id, c.id)]
    assert ours == [a.id, c.id, b.id]  # `a` foi tocada por último; depois `c` (mais nova) e `b`
    assert only_project == [a.id, c.id]
    assert [i for i in with_all if i in (a.id, b.id, c.id)] == [a.id, c.id, b.id]


def test_messages_keep_order_and_final_states_never_change(migrated_database):
    async def scenario(store):
        conv = await store.create_conversation(None, "msgs")
        user = await store.add_user_message(conv.id, "pergunta")
        assistant = await store.start_assistant_message(conv.id, "ollama", "llama3.2:3b")
        during = await store.list_messages(conv.id)
        done = await store.finish_assistant_message(
            assistant.id, status="incomplete", content="parcial", status_reason="max_tokens",
            finish_reason="max_tokens", usage=[{"completeness": "complete", "input_tokens": 5, "output_tokens": 7}],
            cost_status="local_zero", cost_amount_usd=Decimal("0"), cost_calls=[{"status": "local_zero"}],
            annotations={"citations": [], "numbers": []}, notices=[{"code": "history_trimmed", "message": "m"}],
            tool_rounds=2)
        with pytest.raises(errors.ChatMessageStateError):
            await store.finish_assistant_message(assistant.id, status="completed", content="outra")
        with pytest.raises(errors.ChatMessageNotFoundError):
            await store.finish_assistant_message(10**9, status="completed", content="x")
        with pytest.raises(errors.ChatMessageNotFoundError):  # pergunta do usuário não é "resposta" finalizável
            await store.finish_assistant_message(user.id, status="completed", content="x")
        with pytest.raises(errors.StoreValidationError):
            await store.finish_assistant_message(assistant.id, status="generating", content="x")
        after = await store.list_messages(conv.id)
        window = await store.list_messages(conv.id, limit=1, offset=1)
        with pytest.raises(errors.ConversationNotFoundError):
            await store.list_messages(10**9)
        return user, during, done, after, window

    user, during, done, after, window = run_store(migrated_database, scenario)
    assert [m.role for m in during] == ["user", "assistant"] and during[1].status == "generating" and during[1].content == ""
    assert user.status == "completed" and user.finished_at is not None
    assert done.status == "incomplete" and done.tool_rounds == 2 and done.provider == "ollama" and done.model == "llama3.2:3b"
    assert done.cost_status == "local_zero" and done.cost_amount_usd == Decimal("0") and done.finished_at is not None
    assert done.usage == [{"completeness": "complete", "input_tokens": 5, "output_tokens": 7}]
    assert done.notices == [{"code": "history_trimmed", "message": "m"}] and done.annotations == {"citations": [], "numbers": []}
    assert [m.id for m in after] == sorted(m.id for m in after) and after[1].content == "parcial"
    assert [m.id for m in window] == [after[1].id]


def test_interrupt_stale_generations_excludes_the_registered_ones(migrated_database):
    async def scenario(store):
        live_conv = await store.create_conversation(None, "viva")
        dead_conv = await store.create_conversation(None, "orfa")
        live = await store.start_assistant_message(live_conv.id)
        dead = await store.start_assistant_message(dead_conv.id)
        interrupted = await store.interrupt_stale_generations([live.id])
        mine = [m for m in interrupted if m.id == dead.id]
        again = await store.interrupt_stale_generations([live.id])
        states = (await store.get_message(live.id)).status, (await store.get_message(dead.id)).status
        # Depois da recuperação a conversa aceita nova resposta.
        reopened = await store.start_assistant_message(dead_conv.id)
        return mine, again, states, reopened

    mine, again, states, reopened = run_store(migrated_database, scenario)
    assert len(mine) == 1 and mine[0].status == "interrupted" and mine[0].status_reason == "api_restarted"
    assert mine[0].cost_status == "unavailable" and mine[0].notices[0]["code"] == "api_restarted"
    assert [m.id for m in again if m.id == mine[0].id] == []
    assert states == ("generating", "interrupted") and reopened.status == "generating"


# --- Trechos, ferramentas, citações, propostas e custo (2.4.6) --------------------------------------------


def test_passages_reuse_ref_and_report_the_four_document_states(migrated_database):
    async def scenario(store):
        project, docs = await indexed_project(store, docs=3, chunks=3)
        conv = await store.create_conversation(None, "trechos")
        user = await store.add_user_message(conv.id, "q")
        ids = [await chunk_ids(store, run_id) for (_d, _j, run_id) in docs]
        first = await store.record_passages(
            conv.id, user.id, [PassageInput(ids[0][0]), PassageInput(ids[1][1], outdated=True), PassageInput(ids[2][0])])
        again = await store.record_passages(conv.id, user.id, [PassageInput(ids[1][1]), PassageInput(ids[0][2]), PassageInput(ids[0][0])])
        # `current` para todos; agora muda: reindexa o doc 0 (changed), marca o doc 1 ausente, apaga o doc 2.
        assert {p.document_state for p in first} == {"current"}
        (doc0, job0, _r0), (doc1, _j1, _r1), (doc2, _j2, _r2) = docs
        model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        request = await store.create_index_request(project.id, "document", 1)
        job_new = await store.create_job(doc0.id, "docling")
        await store.start_job(job_new.id)
        from index_support import QUALITY
        await store.complete_job(job_new.id, "/saida/novo.md", "docling", QUALITY, "ok")
        await index_document(store, request.id, doc0.id, job_new.id, model.id, 2, prefix="novo", nonce="nonce-de-teste-0002")
        await store.set_index_document_absent(doc1.id, True)
        raw_conn = await raw(migrated_database)
        try:
            await raw_conn.execute("DELETE FROM documents WHERE id = $1", doc2.id)
        finally:
            await raw_conn.close()
        states = {p.document_name: p.document_state for p in await store.list_passages(conv.id)}
        by_ref = await store.get_passage_by_ref(conv.id, first[0].ref)
        missing = await store.get_passage_by_ref(conv.id, 999)
        weird = [await store.get_passage_by_ref(conv.id, v) for v in (0, -3, 2**40)]
        with pytest.raises(errors.StoreValidationError):
            await store.record_passages(conv.id, user.id, [PassageInput(10**9)])
        return first, again, states, by_ref, missing, weird

    first, again, states, by_ref, missing, weird = run_store(migrated_database, scenario)
    assert [p.ref for p in first] == [1, 2, 3] and first[1].outdated is True and first[0].page_kind == "page"
    assert first[0].document_name == "doc0.pdf" and first[0].project_name
    assert [p.ref for p in again] == [2, 4, 1]  # o mesmo chunk reaproveita a `ref`; o novo recebe a seguinte
    assert states == {"doc0.pdf": "changed", "doc1.pdf": "absent", "doc2.pdf": "deleted"}
    assert by_ref is not None and by_ref.text.startswith("d0 0") and missing is None and weird == [None, None, None]


def test_neighbor_chunk_in_the_same_run_with_extremes_and_removed_run(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store, chunks=3)
        ids = await chunk_ids(store, run_id)
        chunks = await store.list_index_chunks(run_id)
        nxt = await store.get_neighbor_chunk(run_id, 0, "next")
        prev = await store.get_neighbor_chunk(run_id, 1, "previous")
        before_first = await store.get_neighbor_chunk(run_id, 0, "previous")
        after_last = await store.get_neighbor_chunk(run_id, 2, "next")
        with pytest.raises(errors.StoreValidationError):
            await store.get_neighbor_chunk(run_id, 0, "around")
        await store.delete_project_index(project.id)
        gone = await store.get_neighbor_chunk(run_id, 0, "next")
        return ids, chunks, nxt, prev, before_first, after_last, gone

    ids, chunks, nxt, prev, before_first, after_last, gone = run_store(migrated_database, scenario)
    assert nxt.id == ids[1] and nxt.ordinal == 1 and prev.id == ids[0]
    assert before_first is None and after_last is None and gone is None


def test_tool_calls_and_results_keep_name_outcome_and_strip_nul(migrated_database):
    async def scenario(store):
        conv = await store.create_conversation(None, "tools")
        await store.add_user_message(conv.id, "q")
        assistant = await store.start_assistant_message(conv.id)
        ok = await store.record_tool_call(
            assistant.id, 1, "call-1", "get_collection_stats", {}, "ok", {"index": {"counts": {"indexed": 4}}})
        bad = await store.record_tool_call(
            assistant.id, 1, "call-2", "search_passages", {"limit": "muitos"}, "invalid_arguments",
            {"error": {"code": "invalid_arguments"}})
        nul = await store.record_tool_call(
            assistant.id, 2, "call-3", "delete_everything", {"x": "a\x00b"}, "unknown_tool", None)
        results = await store.list_tool_results(conv.id)
        only = await store.list_tool_results(conv.id, assistant.id)
        for kwargs in (dict(round=0), dict(outcome="fine"), dict(arguments=["x"])):
            base = dict(message_id=assistant.id, round=1, call_id="c", name="n", arguments={}, outcome="ok")
            base.update(kwargs)
            with pytest.raises(errors.StoreValidationError):
                await store.record_tool_call(**base)
        return ok, bad, nul, results, only

    ok, bad, nul, results, only = run_store(migrated_database, scenario)
    assert [(r.name, r.outcome) for r in results] == [("get_collection_stats", "ok"), ("search_passages", "invalid_arguments")]
    assert results[0].result == {"index": {"counts": {"indexed": 4}}} and only == results
    assert nul.arguments == {"x": "ab"} and nul.result is None and bad.arguments == {"limit": "muitos"}


def test_citations_replace_idempotently_and_carry_the_passage_with_state(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "cit")
        other = await store.create_conversation(project.id, "outra")
        user = await store.add_user_message(conv.id, "q")
        other_user = await store.add_user_message(other.id, "q")
        ids = await chunk_ids(store, run_id)
        [passage] = await store.record_passages(conv.id, user.id, [PassageInput(ids[0])])
        [foreign] = await store.record_passages(other.id, other_user.id, [PassageInput(ids[0])])
        assistant = await store.start_assistant_message(conv.id)
        items = [
            CitationInput(1, passage.id, "verified", 10, 17),
            CitationInput(9, None, "unverified", 30, 37),
        ]
        saved = await store.record_citations(assistant.id, items)
        again = await store.record_citations(assistant.id, items)
        with pytest.raises(errors.StoreValidationError):  # trecho de outra conversa nunca é citado aqui
            await store.record_citations(assistant.id, [CitationInput(1, foreign.id, "verified", 0, 5)])
        await store.finish_assistant_message(assistant.id, status="completed", content="x" * 40)
        messages = await store.list_messages(conv.id)
        return saved, again, messages

    saved, again, messages = run_store(migrated_database, scenario)
    assert [(c.ref, c.status, c.span_start) for c in saved] == [(1, "verified", 10), (9, "unverified", 30)]
    assert saved[0].passage.document_state == "current" and saved[1].passage is None
    assert [c.id for c in again] != [c.id for c in saved] and [(c.ref, c.status) for c in again] == [(1, "verified"), (9, "unverified")]
    assistant_message = messages[-1]
    assert [c.status for c in assistant_message.citations] == ["verified", "unverified"]
    assert messages[0].citations == ()


def test_proposals_follow_the_state_machine_and_cascade_with_the_conversation(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "prop")
        other = await store.create_conversation(project.id, "outra")
        await store.add_user_message(conv.id, "q")
        assistant = await store.start_assistant_message(conv.id)
        proposal = await store.create_proposal(
            conv.id, assistant.id, "convert", document.id, "doc0.pdf", project.id, "  converter  ", "docling")
        second = await store.create_proposal(conv.id, assistant.id, "reprocess", document.id, "doc0.pdf", project.id, "r")
        with pytest.raises(errors.StoreValidationError):
            await store.create_proposal(conv.id, assistant.id, "delete", document.id, "d", project.id, "r")
        with pytest.raises(errors.StoreValidationError):
            await store.create_proposal(conv.id, assistant.id, "convert", document.id, "d", project.id, "x" * 501)
        with pytest.raises(errors.ChatMessageNotFoundError):  # a resposta é de outra conversa
            await store.create_proposal(other.id, assistant.id, "convert", document.id, "d", project.id, "r")
        declined = await store.decline_proposal(conv.id, proposal.id)
        declined_again = await store.decline_proposal(conv.id, proposal.id)  # idempotente
        # Forçar `confirmed` e `failed` por SQL (a confirmação transacional é a tarefa 4.2).
        job = await store.create_job(document.id, "auto")
        connection = await raw(migrated_database)
        try:
            await connection.execute("UPDATE chat_proposals SET status = 'confirmed', job_id = $2 WHERE id = $1", second.id, job.id)
        finally:
            await connection.close()
        with pytest.raises(errors.ProposalStateError):
            await store.decline_proposal(conv.id, second.id)
        with pytest.raises(errors.ProposalNotFoundError):
            await store.decline_proposal(other.id, proposal.id)  # proposta de outra conversa
        listed = await store.list_proposals(conv.id)
        of_message = await store.list_proposals(conv.id, assistant.id)
        fetched = await store.get_proposal(conv.id, proposal.id)
        await store.delete_conversation(conv.id)
        return proposal, declined, declined_again, listed, of_message, fetched, await store.list_proposals(conv.id)

    proposal, declined, declined_again, listed, of_message, fetched, after_delete = run_store(migrated_database, scenario)
    assert proposal.status == "pending" and proposal.engine == "docling" and proposal.reason == "converter"
    assert proposal.job_id is None and proposal.decided_at is None
    assert declined.status == "declined" and declined.decided_at is not None and declined_again == declined
    assert [p.id for p in listed] == [p.id for p in of_message] and [p.status for p in listed] == ["declined", "confirmed"]
    assert fetched.status == "declined" and after_delete == []


def test_simultaneous_confirmations_create_exactly_one_job_and_return_the_same_proposal(migrated_database):
    """Tarefa 4.2.6 (SC-003, FR-029): `FOR UPDATE` na proposta enfileira as confirmações; a segunda enxerga `confirmed`."""
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "confirma")
        await store.add_user_message(conv.id, "q")
        assistant = await store.start_assistant_message(conv.id)
        proposal = await store.create_proposal(
            conv.id, assistant.id, "reprocess", document.id, "doc0.pdf", project.id, "refazer", "docling")
        outcomes = await asyncio.gather(*(store.confirm_proposal(conv.id, proposal.id) for _ in range(4)))
        jobs = await store.list_open_jobs(project.id)
        again = await store.confirm_proposal(conv.id, proposal.id)
        return outcomes, jobs, again

    outcomes, jobs, again = run_store(migrated_database, scenario)
    assert [o.job_created for o in outcomes].count(True) == 1  # só uma criou o job (e publicaria a mensagem)
    assert len(jobs) == 1 and jobs[0].requested_engine == "docling" and jobs[0].status == "pending"
    assert {o.proposal.job_id for o in outcomes} == {jobs[0].id} and {o.job.id for o in outcomes} == {jobs[0].id}
    assert all(o.proposal.status == "confirmed" for o in outcomes)
    assert again.job_created is False and again.proposal == outcomes[0].proposal


def test_confirmation_failure_is_committed_with_the_proposal_failed_and_no_job(migrated_database):
    async def scenario(store):
        project, [(document, job, run_id)] = await indexed_project(store)
        conv = await store.create_conversation(project.id, "falha")
        await store.add_user_message(conv.id, "q")
        assistant = await store.start_assistant_message(conv.id)
        await store.create_job(document.id, "auto")  # job ativo do pedido manual
        proposal = await store.create_proposal(conv.id, assistant.id, "reprocess", document.id, "d", project.id, "r")
        outcome = await store.confirm_proposal(conv.id, proposal.id)
        return outcome, await store.get_proposal(conv.id, proposal.id), await store.list_open_jobs(project.id)

    outcome, stored, jobs = run_store(migrated_database, scenario)
    assert outcome.job is None and outcome.job_created is False
    assert stored.status == "failed" and stored.failure_code == "active_job_exists" and stored.job_id is None
    assert stored.failure_message and stored.decided_at is not None and len(jobs) == 1


def test_cost_totals_sum_only_computed_and_count_the_rest_apart(migrated_database):
    async def scenario(store):
        conv = await store.create_conversation(None, "custo")
        empty = await store.conversation_cost_totals(conv.id)
        await store.add_user_message(conv.id, "q")
        for status, amount in (
            ("computed", Decimal("0.0012")), ("computed", Decimal("0.0003")), ("local_zero", Decimal("0")),
            ("unknown", None), ("unavailable", None), (None, None),
        ):
            message = await store.start_assistant_message(conv.id)
            await store.finish_assistant_message(
                message.id, status="completed", content="r", cost_status=status, cost_amount_usd=amount)
        totals = await store.conversation_cost_totals(conv.id)
        with pytest.raises(errors.ConversationNotFoundError):
            await store.conversation_cost_totals(10**9)
        with pytest.raises(errors.StoreValidationError):
            message = await store.start_assistant_message(conv.id)
            await store.finish_assistant_message(message.id, status="completed", content="r", cost_status="unknown", cost_amount_usd=1)
        return empty, totals

    empty, totals = run_store(migrated_database, scenario)
    assert (empty.computed_usd, empty.computed_messages, empty.unknown_messages) == (Decimal("0"), 0, 0)
    assert totals.computed_usd == Decimal("0.0015") and totals.computed_messages == 2
    assert (totals.local_zero_messages, totals.unknown_messages, totals.unavailable_messages) == (1, 1, 1)
