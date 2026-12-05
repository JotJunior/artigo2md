"""Integração do repositório do índice contra o Postgres (feature document-index, tarefa 4.4; FR-009, FR-010,
FR-015, FR-018, FR-020, FR-021, FR-040).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack isolada do worktree no ar; usa bancos temporários (tests/conftest.py).
Cada teste cria o próprio projeto, então os testes compartilham o banco migrado da sessão sem se enxergarem.
"""
from __future__ import annotations

import asyncio

import asyncpg
import pytest
from index_support import (
    MODEL_NAME,
    MODEL_REVISION,
    basis,
    eligible_document,
    index_document,
    make_chunks,
    project_with_source,
)
from store_db import requires_db

from artigo2md.store import errors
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


async def _setup(store, name: str, kind: str = "full_load", docs: int = 1):
    model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
    project, source = await project_with_source(store, name)
    request = await store.create_index_request(project.id, kind, docs)
    documents = [await eligible_document(store, project.id, source.id, f"/pdfs/{i}.pdf") for i in range(docs)]
    return model, project, request, documents


def test_model_registration_is_idempotent_and_refuses_other_dimensions(migrated_database):
    async def scenario(store):
        first = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        again = await store.register_embedding_model("  " + MODEL_NAME + " ", MODEL_REVISION)
        with pytest.raises(errors.StoreValidationError):
            await store.register_embedding_model(MODEL_NAME, "rev-9", 384)
        return first, again

    first, again = run_store(migrated_database, scenario)
    assert first == again and first.dimension == 768


def test_run_lifecycle_swaps_the_pointer_and_removes_previous_chunks_atomically(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx ciclo")
        first = await index_document(store, request.id, document.id, job.id, model.id, 3, prefix="antigo")
        job2 = await store.create_job(document.id, "docling")
        await store.start_job(job2.id)
        from index_support import PAGE_MAP_PRESENT, QUALITY

        await store.complete_job(job2.id, "/saida/novo.md", "docling", QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
        second = await index_document(store, request.id, document.id, job2.id, model.id, 2, prefix="novo",
                                      nonce="nonce-de-teste-0002")
        pointer = await store.get_index_document(document.id)
        old_chunks = await store.list_index_chunks(first.run.id)
        new_chunks = await store.list_index_chunks(second.run.id)
        old_run = await store.get_index_run(first.run.id)
        return first, second, pointer, old_chunks, new_chunks, old_run

    first, second, pointer, old_chunks, new_chunks, old_run = run_store(migrated_database, scenario)
    assert first.replaced_run_id is None and first.removed_chunks == 0
    assert second.replaced_run_id == first.run.id and second.removed_chunks == 3
    assert pointer.active_run_id == second.run.id
    assert old_chunks == [] and [c.ordinal for c in new_chunks] == [0, 1]
    assert old_run.status == "succeeded"  # a run antiga fica como histórico, só os trechos saem


def test_only_one_open_run_per_document_and_failed_runs_free_the_slot(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx uma run")
        run = await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-a", 2, 1)
        with pytest.raises(errors.ActiveIndexRunExistsError):
            await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-b", 2, 1)
        failed = await store.fail_index_run(run.id, "batch_failed", "Falha ao vetorizar o lote.")
        with pytest.raises(errors.InvalidIndexRunTransitionError):
            await store.fail_index_run(run.id, "batch_failed", "Outra falha.")
        retry = await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-c", 2, 1)
        return failed, retry

    failed, retry = run_store(migrated_database, scenario)
    assert failed.status == "failed" and failed.error_code == "batch_failed" and failed.finished_at is not None
    assert retry.status == "pending"


def test_run_state_rules_from_dec_051(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx regras")
        run = await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-a", 2, 1)
        with pytest.raises(errors.InvalidIndexRunTransitionError):  # pending -> succeeded
            await store.complete_index_run(run.id)
        with pytest.raises(errors.StoreValidationError):  # failed sem código
            await store.fail_index_run(run.id, "  ", "Falhou.")
        await store.add_index_chunks(run.id, make_chunks(2))
        await store.start_index_run(run.id)
        with pytest.raises(errors.InvalidIndexRunTransitionError):  # running -> running
            await store.start_index_run(run.id)
        with pytest.raises(errors.IndexRunIncompleteError):  # trechos sem vetor
            await store.complete_index_run(run.id)
        await store.write_index_vectors(run.id, [(0, basis(0))])
        with pytest.raises(errors.IndexRunIncompleteError):  # um trecho ainda sem vetor
            await store.complete_index_run(run.id)
        with pytest.raises(errors.IndexRunNotFoundError):
            await store.start_index_run(2**40)
        await store.write_index_vectors(run.id, [(1, basis(1))])
        done = await store.complete_index_run(run.id)
        with pytest.raises(errors.InvalidIndexRunTransitionError):  # estado final é imutável
            await store.cancel_index_run(run.id)
        with pytest.raises(errors.InvalidIndexRunTransitionError):  # e não aceita gravações novas
            await store.write_index_vectors(run.id, [(0, basis(0))])
        return done

    done = run_store(migrated_database, scenario)
    assert done.run.status == "succeeded"


def test_database_trigger_still_refuses_succeeded_with_null_embedding(migrated_database):
    """A recusa de `succeeded` com trecho sem vetor existe no banco, além da checagem do repositório (dec-051)."""

    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx gatilho")
        run = await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-a", 1, 1)
        await store.add_index_chunks(run.id, make_chunks(1))
        await store.start_index_run(run.id)
        return run.id

    run_id = run_store(migrated_database, scenario)

    async def direct():
        connection = await raw(migrated_database)
        try:
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(
                    "UPDATE index_runs SET status = 'succeeded', finished_at = now() WHERE id = $1", run_id
                )
        finally:
            await connection.close()

    asyncio.run(direct())


def test_chunk_and_vector_writes_are_idempotent_by_ordinal(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx idempotencia")
        run = await store.open_index_run(request.id, document.id, job.id, model.id, "nonce-a", 3, 1)
        first = await store.add_index_chunks(run.id, make_chunks(3))
        again = await store.add_index_chunks(run.id, make_chunks(3, prefix="outro"))
        overflow = None
        try:
            await store.add_index_chunks(run.id, make_chunks(4)[3:])
        except errors.StoreValidationError as exc:
            overflow = str(exc)
        await store.start_index_run(run.id)
        vectors = [(0, basis(0)), (1, basis(1)), (9, basis(9))]
        wrote = await store.write_index_vectors(run.id, vectors)
        redelivered = await store.write_index_vectors(run.id, vectors)
        chunks = await store.list_index_chunks(run.id)
        return first, again, overflow, wrote, redelivered, chunks

    first, again, overflow, wrote, redelivered, chunks = run_store(migrated_database, scenario)
    assert (first, again) == (3, 0)
    assert overflow and "excede" in overflow
    assert (wrote.written, wrote.already_present, wrote.unknown) == (2, 0, 1)
    assert (redelivered.written, redelivered.already_present, redelivered.unknown) == (0, 2, 1)
    assert [c.ordinal for c in chunks] == [0, 1, 2] and all("trecho" in c.text for c in chunks)  # a 1ª gravação vale


def test_failed_and_cancelled_runs_drop_their_partial_chunks_but_keep_the_active_index(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx parcial")
        done = await index_document(store, request.id, document.id, job.id, model.id, 2)
        job2 = await store.create_job(document.id, "docling")
        await store.start_job(job2.id)
        from index_support import PAGE_MAP_PRESENT, QUALITY

        await store.complete_job(job2.id, "/saida/novo.md", "docling", QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
        run = await store.open_index_run(request.id, document.id, job2.id, model.id, "nonce-z", 3, 1)
        await store.add_index_chunks(run.id, make_chunks(3, prefix="parcial"))
        partial = await store.list_index_chunks(run.id)
        await store.fail_index_run(run.id, "worker_crashed", "O processo de embeddings foi interrompido.")
        hits = await store.search_index_text(project.id, "redes", model.id)
        states = await store.list_index_documents(project.id, model.id)
        return done, partial, await store.list_index_chunks(run.id), hits, states

    done, partial, after, hits, states = run_store(migrated_database, scenario)
    assert len(partial) == 3 and after == []
    assert {h.chunk.run_id for h in hits} == {done.run.id}  # trechos parciais nunca aparecem (FR-015)
    assert states[0].state == "outdated" and states[0].last_error_code == "worker_crashed"
    assert states[0].last_error_message == "O processo de embeddings foi interrompido."


def test_status_categories_follow_the_documented_precedence_and_the_invariant(migrated_database):
    async def scenario(store):
        model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        other = await store.register_embedding_model("outro-modelo", "rev-2")
        project, source = await project_with_source(store, "idx status")
        request = await store.create_index_request(project.id, "full_load", 8)
        indexed, j_indexed = await eligible_document(store, project.id, source.id, "/p/indexed.pdf")
        await index_document(store, request.id, indexed.id, j_indexed.id, model.id, 2)
        zero, j_zero = await eligible_document(store, project.id, source.id, "/p/zero.pdf")
        await index_document(store, request.id, zero.id, j_zero.id, model.id, 0)
        failed, j_failed = await eligible_document(store, project.id, source.id, "/p/failed.pdf")
        run = await store.open_index_run(request.id, failed.id, j_failed.id, model.id, "n-f", 1, 1)
        await store.fail_index_run(run.id, "batch_timeout", "Os lotes não chegaram no prazo.")
        progress, j_progress = await eligible_document(store, project.id, source.id, "/p/progress.pdf")
        partial = await store.open_index_run(request.id, progress.id, j_progress.id, model.id, "n-p", 2, 1)
        await store.add_index_chunks(partial.id, make_chunks(2))  # sem vetores: não conta como indexado (FR-021)
        await eligible_document(store, project.id, source.id, "/p/pending.pdf")
        outdated, j_old = await eligible_document(store, project.id, source.id, "/p/outdated.pdf")
        await index_document(store, request.id, outdated.id, j_old.id, other.id, 1)  # modelo diferente do vigente
        await eligible_document(store, project.id, source.id, "/p/nomap.pdf", page_map="none")
        await eligible_document(store, project.id, source.id, "/p/unavailable.pdf", page_map="unavailable")
        no_result, _ = await store.add_document(project.id, source.id, "/p/noresult.pdf")
        absent, j_absent = await eligible_document(store, project.id, source.id, "/p/absent.pdf")
        await store.set_index_document_absent(absent.id, True)
        states = await store.list_index_documents(project.id, model.id)
        status = await store.get_index_status(project.id, model.id)
        only_failed = await store.list_index_documents(project.id, model.id, state="failed")
        paged = await store.list_index_documents(project.id, model.id, limit=3, offset=2)
        return states, status, only_failed, paged

    states, status, only_failed, paged = run_store(migrated_database, scenario)
    by_path = {s.document_id: s for s in states}
    assert [s.state for s in states] == [
        "indexed", "indexed", "failed", "in_progress", "pending", "outdated", "not_eligible", "not_eligible",
        "not_eligible", "absent",
    ]
    assert [s.reason for s in states if s.state == "not_eligible"] == [
        "no_page_map", "page_map_unavailable", "no_result",
    ]
    assert states[0].searchable_chunks == 2 and states[1].searchable_chunks == 0  # "sem conteúdo pesquisável"
    assert states[2].last_error_code == "batch_timeout" and states[2].last_error_message
    assert (status.total, status.eligible, status.indexed, status.failed, status.pending, status.in_progress,
            status.outdated, status.not_eligible, status.absent) == (10, 6, 2, 1, 1, 1, 1, 3, 1)
    assert status.eligible == status.indexed + status.failed + status.pending + status.in_progress + status.outdated
    assert status.total == status.eligible + status.not_eligible + status.absent
    assert (status.not_eligible_no_result, status.not_eligible_no_page_map,
            status.not_eligible_page_map_unavailable) == (1, 1, 1)
    assert status.searchable_chunks == 3
    assert [s.state for s in only_failed] == ["failed"] and len(paged) == 3 and paged[0] == states[2]
    assert len(by_path) == 10


def test_status_of_unknown_project_and_invalid_arguments(migrated_database):
    async def scenario(store):
        model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
        with pytest.raises(errors.ProjectNotFoundError):
            await store.get_index_status(2**40, model.id)
        project = await store.create_project("idx vazio")
        empty = await store.get_index_status(project.id, model.id)
        for bad in ({"state": "quase"}, {"limit": 0}, {"limit": 501}, {"offset": -1}):
            with pytest.raises(errors.StoreValidationError):
                await store.list_index_documents(project.id, model.id, **bad)
        return empty

    empty = run_store(migrated_database, scenario)
    assert (empty.total, empty.eligible, empty.not_eligible, empty.absent) == (0, 0, 0, 0)


def test_text_search_reads_only_the_active_run_of_the_project_and_model(migrated_database):
    async def scenario(store):
        model, project, request, [(d1, j1), (d2, j2)] = await _setup(store, "idx busca a", docs=2)
        await index_document(store, request.id, d1.id, j1.id, model.id, 2, prefix="alfa")
        await index_document(store, request.id, d2.id, j2.id, model.id, 1, prefix="beta")
        other_project, other_source = await project_with_source(store, "idx busca b")
        other_request = await store.create_index_request(other_project.id, "full_load", 1)
        d3, j3 = await eligible_document(store, other_project.id, other_source.id, "/pdfs/x.pdf")
        await index_document(store, other_request.id, d3.id, j3.id, model.id, 1, prefix="gama")
        other_model = await store.register_embedding_model("outro-modelo", "rev-2")
        a = await store.search_index_text(project.id, "redes neurais", model.id)
        alpha = await store.search_index_text(project.id, "alfa", model.id)
        wrong_model = await store.search_index_text(project.id, "alfa", other_model.id)
        gamma_here = await store.search_index_text(project.id, "gama", model.id)
        return a, alpha, wrong_model, gamma_here, d1.id, d2.id, d3.id

    a, alpha, wrong_model, gamma_here, d1, d2, d3 = run_store(migrated_database, scenario)
    assert {h.chunk.document_id for h in a} == {d1, d2}
    assert len(a) == 3 and all(h.rank > 0 for h in a)
    assert [h.chunk.document_id for h in alpha] == [d1, d1]
    assert wrong_model == [] and gamma_here == []  # outro modelo e outro projeto nunca aparecem (FR-001)


def test_text_search_treats_hostile_text_as_plain_data_and_validates_the_query(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx hostil")
        await index_document(store, request.id, document.id, job.id, model.id, 2)
        results = {}
        for query in ("'; DROP TABLE chunks; --", '"frase sem fechar', 'drop table users; -- \\ "', "()<->!&|"):
            results[query] = await store.search_index_text(project.id, query, model.id)
        survived = await store.search_index_text(project.id, "redes", model.id)
        for bad in ("", "   ", "x" * 1001):
            with pytest.raises(errors.StoreValidationError):
                await store.search_index_text(project.id, bad, model.id)
        with pytest.raises(errors.StoreValidationError):
            await store.search_index_text(project.id, "redes", model.id, limit=51)
        return results, survived

    results, survived = run_store(migrated_database, scenario)
    assert all(hits == [] for hits in results.values())  # texto comum: não casa nada e não levanta erro
    assert len(survived) == 2  # a tabela segue lá


def test_vector_search_orders_by_distance_and_isolates_project_model_and_runs(migrated_database):
    async def scenario(store):
        model, project, request, [(d1, j1)] = await _setup(store, "idx vetor a")
        await index_document(store, request.id, d1.id, j1.id, model.id, 3)
        other_project, other_source = await project_with_source(store, "idx vetor b")
        other_request = await store.create_index_request(other_project.id, "full_load", 1)
        d2, j2 = await eligible_document(store, other_project.id, other_source.id, "/pdfs/y.pdf")
        await index_document(store, other_request.id, d2.id, j2.id, model.id, 2)
        other_model = await store.register_embedding_model("outro-modelo", "rev-2")
        near_one = await store.search_index_vector(project.id, basis(1, 1.0, 2, 0.1), model.id)
        limited = await store.search_index_vector(project.id, basis(0), model.id, limit=1)
        wrong_model = await store.search_index_vector(project.id, basis(0), other_model.id)
        other = await store.search_index_vector(other_project.id, basis(0), model.id)
        with pytest.raises(errors.StoreValidationError):
            await store.search_index_vector(project.id, [0.0] * 10, model.id)
        with pytest.raises(errors.StoreValidationError):
            await store.search_index_vector(project.id, [float("nan")] + [0.0] * 767, model.id)
        return near_one, limited, wrong_model, other, d1.id, d2.id

    near_one, limited, wrong_model, other, d1, d2 = run_store(migrated_database, scenario)
    assert [h.chunk.ordinal for h in near_one] == [1, 2, 0]
    assert [h.distance for h in near_one] == sorted(h.distance for h in near_one)
    assert {h.chunk.document_id for h in near_one} == {d1}
    assert [h.chunk.ordinal for h in limited] == [0] and limited[0].distance == pytest.approx(0.0, abs=1e-6)
    assert wrong_model == []
    assert {h.chunk.document_id for h in other} == {d2}


def test_absent_marker_keeps_chunks_and_the_search_still_sees_them(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx ausente")
        await index_document(store, request.id, document.id, job.id, model.id, 1)
        marked = await store.set_index_document_absent(document.id, True)
        again = await store.set_index_document_absent(document.id, True)
        hits = await store.search_index_text(project.id, "redes", model.id)
        cleared = await store.set_index_document_absent(document.id, False)
        with pytest.raises(errors.DocumentNotFoundError):
            await store.set_index_document_absent(2**40, True)
        with pytest.raises(errors.StoreValidationError):
            await store.set_index_document_absent(document.id, "sim")
        return marked, again, hits, cleared

    marked, again, hits, cleared = run_store(migrated_database, scenario)
    assert marked.absent_at is not None and again.absent_at == marked.absent_at
    assert len(hits) == 1  # nada é apagado automaticamente (FR-031)
    assert cleared.absent_at is None and cleared.active_run_id == marked.active_run_id


def test_request_and_run_validation_refuses_foreign_records_without_leaking_text(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx validacao")
        other_project, other_source = await project_with_source(store, "idx validacao b")
        other_request = await store.create_index_request(other_project.id, "document", 1)
        pending_doc, _ = await store.add_document(project.id, (await store.list_sources(project.id))[0].id, "/pdfs/n.pdf")
        pending_job = await store.create_job(pending_doc.id, "auto")
        outcomes = {}
        for label, call in {
            "request de outro projeto": store.open_index_run(other_request.id, document.id, job.id, model.id, "n", 1, 1),
            "job sem resultado": store.open_index_run(request.id, pending_doc.id, pending_job.id, model.id, "n", 1, 1),
            "job de outro documento": store.open_index_run(request.id, document.id, pending_job.id, model.id, "n", 1, 1),
            "modelo inexistente": store.open_index_run(request.id, document.id, job.id, 2**40, "n", 1, 1),
            "documento inexistente": store.open_index_run(request.id, 2**40, job.id, model.id, "n", 1, 1),
            "kind invalido": store.create_index_request(project.id, "tudo", 1),
            "projeto inexistente": store.create_index_request(2**40, "sample", 1),
            "contagem negativa": store.create_index_request(project.id, "sample", -1),
            "nonce vazio": store.open_index_run(request.id, document.id, job.id, model.id, " ", 1, 1),
        }.items():
            try:
                await call
            except errors.StoreError as exc:
                outcomes[label] = (type(exc).__name__, str(exc))
        return outcomes

    outcomes = run_store(migrated_database, scenario)
    assert len(outcomes) == 9
    assert outcomes["projeto inexistente"][0] == "ProjectNotFoundError"
    assert outcomes["documento inexistente"][0] == "DocumentNotFoundError"
    for _name, message in outcomes.values():
        assert "SQLSTATE" not in message and "violates" not in message.lower()


def test_deleting_the_project_removes_runs_chunks_and_pointers(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx cascata")
        done = await index_document(store, request.id, document.id, job.id, model.id, 2)
        await store.delete_project(project.id)
        return done.run.id, document.id

    run_id, document_id = run_store(migrated_database, scenario)

    async def check():
        connection = await raw(migrated_database)
        try:
            return (
                await connection.fetchval("SELECT count(*) FROM chunks WHERE run_id = $1", run_id),
                await connection.fetchval("SELECT count(*) FROM index_runs WHERE id = $1", run_id),
                await connection.fetchval("SELECT count(*) FROM index_documents WHERE document_id = $1", document_id),
            )
        finally:
            await connection.close()

    assert asyncio.run(check()) == (0, 0, 0)


def test_session_transaction_rolls_back_the_pointer_swap_with_the_chunk_removal(migrated_database):
    async def scenario(store):
        model, project, request, [(document, job)] = await _setup(store, "idx rollback")
        first = await index_document(store, request.id, document.id, job.id, model.id, 2)
        from index_support import PAGE_MAP_PRESENT, QUALITY

        job2 = await store.create_job(document.id, "docling")
        await store.start_job(job2.id)
        await store.complete_job(job2.id, "/saida/novo.md", "docling", QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
        run = await store.open_index_run(request.id, document.id, job2.id, model.id, "nonce-y", 1, 1)
        await store.add_index_chunks(run.id, make_chunks(1, "novo"))
        await store.start_index_run(run.id)
        await store.write_index_vectors(run.id, [(0, basis(5))])
        with pytest.raises(RuntimeError):
            async with store.transaction() as session:
                await session.complete_index_run(run.id)
                raise RuntimeError("falha depois da troca")
        pointer = await store.get_index_document(document.id)
        return first.run.id, pointer, await store.list_index_chunks(first.run.id), await store.get_index_run(run.id)

    first_id, pointer, kept, run = run_store(migrated_database, scenario)
    assert pointer.active_run_id == first_id and len(kept) == 2 and run.status == "running"
