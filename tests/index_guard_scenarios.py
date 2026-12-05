"""Cenários da persistência da trava contra remoção em massa (document-index, tarefa 10.1), escritos UMA vez e rodados
contra o `FakeStore` (tests/test_index_guard_store.py, sem Docker) e contra o Postgres real
(tests/test_index_guard_integration.py, `ARTIGO2MD_DB_TESTS=1`), de modo que o fake e o SQL respondam igual.

Cada cenário recebe `store` e `wait` (`await wait()` deixa passar tempo suficiente para um `ttl`/janela de 30 ms vencer:
dorme no banco real e avança o relógio no fake). Os valores de token são dados de teste, nunca segredos reais.
"""
from __future__ import annotations

import asyncio
import hashlib
from datetime import timedelta

import pytest
from index_support import index_document, project_with_source

from artigo2md.store import errors
from artigo2md.store.models import EMBEDDING_DIMENSION

TTL = timedelta(minutes=10)
SHORT = timedelta(milliseconds=30)
WINDOW = timedelta(hours=24)


def sha(text: str) -> bytes:
    return hashlib.sha256(text.encode("ascii")).digest()


async def seed(store, name: str = "Acervo", sizes: tuple[int, ...] = (2, 3, 1)):
    """Projeto com um documento indexado por tamanho em `sizes` (trechos). Devolve (projeto, fonte, modelo, docs)."""
    project, source = await project_with_source(store, name)
    model = await store.register_embedding_model("modelo-de-teste", "rev-0001", EMBEDDING_DIMENSION)
    request = await store.create_index_request(project.id, "full_load", len(sizes))
    from index_support import eligible_document

    documents = []
    for number, size in enumerate(sizes):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/doc{number}.pdf")
        await index_document(store, request.id, document.id, job.id, model.id, size,
                             nonce=f"nonce-de-teste-{name[:3]}{number:04d}")
        documents.append(document)
    return project, source, model, documents


async def event_types(store, project_id: int) -> list[str]:
    return [e.event_type for e in await store.list_events(project_id, limit=500)]


async def scope_counts_active_pointers_and_isolates_projects(store, wait):
    project, _, _, docs = await seed(store)
    other, *_ = await seed(store, "Outro")
    assert (await store.lock_index_removal_scope(project.id)).documents == 3
    scope = await store.lock_index_removal_scope(project.id)
    assert (scope.documents, scope.chunks) == (3, 6)
    # documento ausente continua com ponteiro: conta (os trechos seguem no índice, FR-031)
    await store.set_index_document_absent(docs[0].id, True)
    assert (await store.lock_index_removal_scope(project.id)).documents == 3
    with pytest.raises(errors.ProjectNotFoundError):
        await store.lock_index_removal_scope(999_999)
    empty, _ = await project_with_source(store, "Vazio")
    scope = await store.lock_index_removal_scope(empty.id)
    assert (scope.documents, scope.chunks) == (0, 0)
    assert (await store.lock_index_removal_scope(other.id)).documents == 3


async def issue_keeps_one_live_token_per_project_and_operation(store, wait):
    project, *_ = await seed(store)
    other, *_ = await seed(store, "Outro")
    first = await store.issue_index_removal_confirmation(project.id, "delete_index", sha("a"), 3, 6, TTL)
    assert first.token_sha256 == sha("a") and first.used_at is None and first.expires_at > first.created_at
    assert "token_sha256" not in repr(first) and sha("a").hex() not in repr(first)
    # outra operação e outro projeto convivem; a mesma (projeto, operação) invalida a anterior ainda não usada
    await store.issue_index_removal_confirmation(project.id, "rebuild_index", sha("b"), 3, 6, TTL)
    await store.issue_index_removal_confirmation(other.id, "delete_index", sha("c"), 3, 6, TTL)
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("d"), 3, 6, TTL)
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("a"), 3, 6)
    live, _ = await store.get_live_index_removal_confirmation(project.id, "delete_index")
    assert live.token_sha256 == sha("d")
    assert await store.consume_index_removal_confirmation(project.id, "rebuild_index", sha("b"), 3, 6)
    assert await store.consume_index_removal_confirmation(other.id, "delete_index", sha("c"), 3, 6)
    assert await store.get_live_index_removal_confirmation(project.id, "delete_project") is None
    with pytest.raises(errors.StoreValidationError):
        await store.issue_index_removal_confirmation(project.id, "document_reprocess", sha("e"), 1, 1, TTL)
    with pytest.raises(errors.StoreValidationError):
        await store.issue_index_removal_confirmation(project.id, "delete_index", b"curto", 1, 1, TTL)
    with pytest.raises(errors.ProjectNotFoundError):
        await store.issue_index_removal_confirmation(999_999, "delete_index", sha("f"), 1, 1, TTL)


async def issue_drops_expired_rows_of_any_operation(store, wait):
    project, *_ = await seed(store)
    await store.issue_index_removal_confirmation(project.id, "delete_project", sha("x"), 3, 6, SHORT)
    await wait()
    assert await store.consume_index_removal_confirmation(project.id, "delete_project", sha("x"), 3, 6) is False
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("y"), 3, 6, TTL)  # apaga a vencida
    live, _ = await store.get_live_index_removal_confirmation(project.id, "delete_index")
    assert live.token_sha256 == sha("y")
    assert await store.get_live_index_removal_confirmation(project.id, "delete_project") is None


async def consume_is_single_use_and_bound_to_project_operation_and_counts(store, wait):
    project, *_ = await seed(store)
    other, *_ = await seed(store, "Outro")
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("t"), 3, 6, TTL)
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("outro"), 3, 6)
    assert not await store.consume_index_removal_confirmation(project.id, "rebuild_index", sha("t"), 3, 6)  # operação
    assert not await store.consume_index_removal_confirmation(other.id, "delete_index", sha("t"), 3, 6)  # projeto
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("t"), 4, 6)  # contagem
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("t"), 3, 7)  # contagem
    assert await store.consume_index_removal_confirmation(project.id, "delete_index", sha("t"), 3, 6)
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("t"), 3, 6)  # reuso
    assert await store.get_live_index_removal_confirmation(project.id, "delete_index") is None  # usada não é viva


async def consume_refuses_an_expired_confirmation(store, wait):
    project, *_ = await seed(store)
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("v"), 3, 6, SHORT)
    await wait()
    assert not await store.consume_index_removal_confirmation(project.id, "delete_index", sha("v"), 3, 6)
    live = await store.get_live_index_removal_confirmation(project.id, "delete_index")
    assert live is not None and live[0].expires_at <= live[1]  # vencida mas ainda "não usada": o serviço a reconhece


async def two_simultaneous_requests_with_the_same_token_consume_it_once(store, wait):
    project, *_ = await seed(store)
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("s"), 3, 6, TTL)
    results = await asyncio.gather(*[
        store.consume_index_removal_confirmation(project.id, "delete_index", sha("s"), 3, 6) for _ in range(6)
    ])
    assert results.count(True) == 1 and results.count(False) == 5


async def a_rolled_back_transaction_gives_the_consumption_back(store, wait):
    project, *_ = await seed(store)
    await store.issue_index_removal_confirmation(project.id, "delete_index", sha("r"), 3, 6, TTL)

    class Boom(Exception):
        pass

    with pytest.raises(Boom):
        async with store.transaction() as tx:
            assert await tx.consume_index_removal_confirmation(project.id, "delete_index", sha("r"), 3, 6)
            await tx.delete_project_index(project.id)
            raise Boom
    assert (await store.lock_index_removal_scope(project.id)).documents == 3  # nada foi apagado
    assert await store.consume_index_removal_confirmation(project.id, "delete_index", sha("r"), 3, 6)


async def window_sum_counts_effective_removals_and_ignores_reprocess(store, wait):
    project, *_ = await seed(store)
    other, *_ = await seed(store, "Outro")
    assert await store.sum_index_removals_in_window(project.id, WINDOW) == 0
    await store.record_index_removal(project.id, "delete_documents", 2, 5, "api")
    await store.record_index_removal(project.id, "delete_documents", 1, 1, "auto")
    await store.record_index_removal(project.id, "document_reprocess", 9, 90, "auto")  # nunca entra (FR-032)
    await store.record_index_removal(other.id, "delete_documents", 4, 4, "api")
    assert await store.sum_index_removals_in_window(project.id, WINDOW) == 3
    assert await store.sum_index_removals_in_window(other.id, WINDOW) == 4
    await wait()
    assert await store.sum_index_removals_in_window(project.id, SHORT) == 0  # fora da janela curta
    with pytest.raises(errors.StoreValidationError):
        await store.sum_index_removals_in_window(project.id, timedelta(0))
    with pytest.raises(errors.StoreValidationError):
        await store.record_index_removal(project.id, "delete_index", 1, 1, "cli")  # origem fora do domínio
    with pytest.raises(errors.StoreValidationError):
        await store.record_index_removal(project.id, "ninguem", 1, 1, "api")


async def refusal_and_removal_are_recorded_append_only_without_secrets(store, wait):
    project, *_ = await seed(store)
    await store.record_index_removal_refusal(project.id, "delete_index", 3, 6)
    await store.record_index_removal(project.id, "delete_index", 3, 6, "api")
    events = [e for e in await store.list_events(project.id, limit=500)
              if e.event_type in ("index_removal_refused", "index_removed")]
    assert [e.event_type for e in events] == ["index_removal_refused", "index_removed"]
    refused, removed = events
    assert "3 documentos e 6 trechos" in refused.message and "3 documentos e 6 trechos" in removed.message
    assert refused.document_id is None and removed.job_id is None
    with pytest.raises(errors.StoreValidationError):
        await store.record_index_removal_refusal(project.id, "document_reprocess", 1, 1)


async def project_deletion_audit_survives_the_project_and_holds_only_numbers(store, wait):
    project, *_ = await seed(store)
    other, *_ = await seed(store, "Outro")
    async with store.transaction() as tx:
        audit = await tx.record_project_deletion_audit(project.id, 3, 6, "api")
        await tx.delete_project(project.id)
    assert (audit.project_id, audit.documents_count, audit.chunks_count, audit.origin) == (project.id, 3, 6, "api")
    rows = await store.list_project_deletion_audit(project.id)
    assert [(r.documents_count, r.chunks_count, r.origin) for r in rows] == [(3, 6, "api")]
    assert set(vars(rows[0])) == {"id", "project_id", "documents_count", "chunks_count", "origin", "removed_at"}
    assert await store.list_project_deletion_audit(other.id) == []
    with pytest.raises(errors.ProjectNotFoundError):
        await store.get_project(project.id)
    with pytest.raises(errors.StoreValidationError):
        await store.record_project_deletion_audit(other.id, 1, 1, "cli")


async def the_audit_row_is_rolled_back_with_a_failed_deletion(store, wait):
    project, *_ = await seed(store)

    class Boom(Exception):
        pass

    with pytest.raises(Boom):
        async with store.transaction() as tx:
            await tx.record_project_deletion_audit(project.id, 3, 6, "api")
            await tx.delete_project(project.id)
            raise Boom
    assert await store.list_project_deletion_audit(project.id) == []
    assert (await store.get_project(project.id)).id == project.id


async def delete_project_index_clears_only_the_index_of_that_project(store, wait):
    project, source, model, docs = await seed(store)
    other, *_ = await seed(store, "Outro")
    await store.update_index_settings(project.id, auto_index=False)
    request = await store.create_index_request(project.id, "sample", 1)
    await store.update_index_settings(project.id, set_sample=True, sample_request_id=request.id)
    await store.set_index_document_absent(docs[2].id, True)
    outcome = await store.delete_project_index(project.id)
    assert (outcome.documents, outcome.chunks) == (3, 6) and outcome.runs == 3 and outcome.requests == 2
    scope = await store.lock_index_removal_scope(project.id)
    assert (scope.documents, scope.chunks) == (0, 0)
    assert len(await store.list_documents(project.id)) == 3  # documentos ficam
    settings = await store.get_index_settings(project.id)
    assert settings.auto_index is False and settings.sample_request_id is None  # configuração fica, amostra some
    states = {s.document_id: s.state for s in await store.list_index_documents(project.id, model.id)}
    assert states[docs[2].id] == "absent" and states[docs[0].id] == "pending"  # a marca `absent` fica
    other_scope = await store.lock_index_removal_scope(other.id)
    assert (other_scope.documents, other_scope.chunks) == (3, 6)  # o outro projeto não foi tocado
    assert await store.delete_project_index(project.id) == type(outcome)(documents=0, chunks=0, runs=0, requests=0)


async def shrinking_list_marks_absent_without_touching_the_index(store, wait):  # 10.6.1 e 10.6.4
    project, source, model, docs = await seed(store, "Acervo", (2, 3, 1, 1))
    other, other_source, *_ = await seed(store, "Outro", (1, 1))
    before = await store.lock_index_removal_scope(project.id)
    # a pasta ficou com um só arquivo (doc0): os outros três somem da lista
    sync = await store.mark_absent_documents(project.id, source.id, ["/pdfs/doc0.pdf"])
    assert sync.marked == tuple(d.id for d in docs[1:]) and sync.cleared == ()
    assert await store.lock_index_removal_scope(project.id) == before  # nenhum trecho foi removido
    states = {s.document_id: s.state for s in await store.list_index_documents(project.id, model.id)}
    assert states[docs[0].id] == "indexed" and {states[d.id] for d in docs[1:]} == {"absent"}
    # repetir a mesma lista não marca de novo; o outro projeto e a outra fonte não são tocados
    assert (await store.mark_absent_documents(project.id, source.id, ["/pdfs/doc0.pdf"])).marked == ()
    assert (await store.lock_index_removal_scope(other.id)).documents == 2
    # lista vazia (pasta vazia ou inacessível) marca todos, ainda sem apagar nada
    everything = await store.mark_absent_documents(project.id, source.id, [])
    assert everything.marked == (docs[0].id,)
    assert await store.lock_index_removal_scope(project.id) == before
    # os que voltam à lista são desmarcados
    back = await store.mark_absent_documents(project.id, source.id, [d.path for d in docs])
    assert back.marked == () and back.cleared == tuple(d.id for d in docs)
    states = {s.document_id: s.state for s in await store.list_index_documents(project.id, model.id)}
    assert set(states.values()) == {"indexed"}
    with pytest.raises(errors.StoreValidationError):
        await store.mark_absent_documents(project.id, other_source.id, [])  # fonte de outro projeto
    with pytest.raises(errors.StoreValidationError):
        await store.mark_absent_documents(project.id, source.id, "/pdfs/doc0.pdf")


async def definitive_removal_of_absent_documents_goes_through_the_guard(store, wait):  # 10.6.2 e 10.6.4
    from artigo2md.api import removal_guard

    project, source, model, docs = await seed(store, "Acervo", (1,) * 20)
    paths = [d.path for d in docs]

    async def attempt(presented=None):
        async with store.transaction() as tx:
            return await removal_guard.remove_absent_documents(
                tx, project.id, presented or removal_guard.PresentedConfirmation()
            )

    assert (await attempt()).documents == 0  # nada ausente: nada a fazer
    # 6 de 20 somem da lista (30% > 20%): a remoção definitiva é recusada sem confirmação e nada é apagado
    await store.mark_absent_documents(project.id, source.id, paths[6:])
    refused = await attempt()
    assert refused.refusal is not None and refused.refusal.code == "index_removal_confirmation_required"
    data = refused.refusal.extra["confirmation"]
    assert (data["operation"], data["documents"], data["chunks"]) == ("delete_documents", 6, 6)
    assert (await store.lock_index_removal_scope(project.id)).documents == 20
    assert "index_removal_refused" in await event_types(store, project.id)
    # confirmação válida remove só o índice dos ausentes e registra a remoção na janela
    presented = removal_guard.PresentedConfirmation(data["token"], data["documents"], data["chunks"])
    done = await attempt(presented)
    assert done.refusal is None and (done.documents, done.chunks) == (6, 6)
    assert (await store.lock_index_removal_scope(project.id)).documents == 14
    assert await store.sum_index_removals_in_window(project.id, WINDOW) == 6
    assert len(await store.list_documents(project.id)) == 20  # os documentos ficam
    assert (await attempt(presented)).documents == 0  # sem ausente com trechos, o reuso nem chega à trava
    # um só ausente de 14 + 6 removidos na janela (base 20): 7/20 = 35% -> a soma da janela exige confirmação
    await store.mark_absent_documents(project.id, source.id, paths[7:])
    again = await attempt()
    assert again.refusal is not None and again.refusal.extra["confirmation"]["documents"] == 1


SCENARIOS = [
    scope_counts_active_pointers_and_isolates_projects,
    issue_keeps_one_live_token_per_project_and_operation,
    issue_drops_expired_rows_of_any_operation,
    consume_is_single_use_and_bound_to_project_operation_and_counts,
    consume_refuses_an_expired_confirmation,
    two_simultaneous_requests_with_the_same_token_consume_it_once,
    a_rolled_back_transaction_gives_the_consumption_back,
    window_sum_counts_effective_removals_and_ignores_reprocess,
    refusal_and_removal_are_recorded_append_only_without_secrets,
    project_deletion_audit_survives_the_project_and_holds_only_numbers,
    the_audit_row_is_rolled_back_with_a_failed_deletion,
    delete_project_index_clears_only_the_index_of_that_project,
    shrinking_list_marks_absent_without_touching_the_index,
    definitive_removal_of_absent_documents_goes_through_the_guard,
]
