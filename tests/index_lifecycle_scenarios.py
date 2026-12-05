"""Cenários do ciclo de vida do acervo no nível do store (document-index, FASE 11: tarefas 11.1.4, 11.2.3 e 11.3.3),
escritos UMA vez e rodados contra o `FakeStore` (tests/test_index_lifecycle_store.py, sem Docker) e contra o Postgres
real (tests/test_index_lifecycle_integration.py, `ARTIGO2MD_DB_TESTS=1`), de modo que o fake e o SQL respondam igual.

Cada cenário recebe `store`. Vetores e textos são dados de teste (`index_support`), nunca saída de modelo.
"""
from __future__ import annotations

import asyncio

from index_support import basis, eligible_document, index_document, project_with_source

from artigo2md.store.models import EMBEDDING_DIMENSION

QUERY = "redes"  # presente em todo trecho de `make_chunks`


async def model_named(store, name: str, revision: str = "rev-0001"):
    return await store.register_embedding_model(name, revision, EMBEDDING_DIMENSION)


async def reprocess(store, document_id: int, page_map=None):
    """Nova conversão do documento: o resultado vigente passa a ser o do job novo. Devolve o job."""
    from index_support import PAGE_MAP_PRESENT, QUALITY

    job = await store.create_job(document_id, "auto")
    await store.start_job(job.id)
    await store.complete_job(job.id, f"/saida/{document_id}-novo.md", "docling", QUALITY, "ok",
                             page_map=page_map or PAGE_MAP_PRESENT)
    return job


async def state_of(store, project_id: int, model_id: int, document_id: int) -> str:
    return {s.document_id: s.state for s in await store.list_index_documents(project_id, model_id)}[document_id]


# ── 11.1.4: reprocessar → outdated; trechos antigos pesquisáveis até a troca; reindexar → indexed ────────────────
async def reprocess_marks_outdated_keeps_old_chunks_searchable_then_swaps(store):
    project, source = await project_with_source(store, "Reprocessar")
    model = await model_named(store, "modelo-de-teste")
    request = await store.create_index_request(project.id, "full_load", 2)
    target, job1 = await eligible_document(store, project.id, source.id, "/pdfs/alvo.pdf")
    other, other_job = await eligible_document(store, project.id, source.id, "/pdfs/outro.pdf")
    await index_document(store, request.id, target.id, job1.id, model.id, 3, prefix="antigo", nonce="nonce-lc-0001")
    await index_document(store, request.id, other.id, other_job.id, model.id, 2, prefix="vizinho", nonce="nonce-lc-0002")
    assert await state_of(store, project.id, model.id, target.id) == "indexed"

    job2 = await reprocess(store, target.id)
    assert await state_of(store, project.id, model.id, target.id) == "outdated"  # derivado: nenhum contador gravado
    states = await store.list_index_documents(project.id, model.id)
    stale = {s.document_id: s.stale_active for s in states}
    assert stale == {target.id: True, other.id: False}
    old_hits = await store.search_index_text(project.id, QUERY, model.id, 50)
    mine = [h for h in old_hits if h.chunk.document_id == target.id]
    assert len(mine) == 3 and {h.job_id for h in mine} == {job1.id}  # antigos seguem pesquisáveis, do job antigo
    old_run_ids = {h.chunk.run_id for h in mine}

    # reindexação em curso: o documento fica `in_progress`, mas a run ativa segue velha e os trechos seguem na busca
    request2 = await store.create_index_request(project.id, "document", 1)
    run = await store.open_index_run(request2.id, target.id, job2.id, model.id, "nonce-lc-0003",
                                     chunk_count=5, batch_count=1)
    assert await state_of(store, project.id, model.id, target.id) == "in_progress"
    during = {s.document_id: s for s in await store.list_index_documents(project.id, model.id)}[target.id]
    assert during.stale_active is True and during.active_run_id in old_run_ids
    still = [h for h in await store.search_index_text(project.id, QUERY, model.id, 50)
             if h.chunk.document_id == target.id]
    assert {h.chunk.run_id for h in still} == old_run_ids and len(still) == 3
    await store.cancel_index_run(run.id)  # recomeça limpo: a run parcial some, o ponteiro não muda
    assert {h.chunk.run_id for h in await store.search_index_text(project.id, QUERY, model.id, 50)
            if h.chunk.document_id == target.id} == old_run_ids

    swap = await index_document(store, request2.id, target.id, job2.id, model.id, 5, prefix="novo",
                                nonce="nonce-lc-0004")
    assert swap.replaced_run_id in old_run_ids and swap.removed_chunks == 3
    assert await state_of(store, project.id, model.id, target.id) == "indexed"
    after = [h for h in await store.search_index_text(project.id, QUERY, model.id, 50)
             if h.chunk.document_id == target.id]
    assert len(after) == 5 and {h.job_id for h in after} == {job2.id}
    assert all(h.chunk.run_id not in old_run_ids for h in after)
    # o vizinho não foi tocado pela troca do alvo (a substituição de um documento não mexe nos demais, FR-032)
    neighbor = [h for h in await store.search_index_text(project.id, QUERY, model.id, 50)
                if h.chunk.document_id == other.id]
    assert len(neighbor) == 2
    return project


async def concurrent_reader_never_sees_half_old_half_new(store):
    project, source = await project_with_source(store, "Concorrente")
    model = await model_named(store, "modelo-de-teste")
    request = await store.create_index_request(project.id, "full_load", 1)
    document, job1 = await eligible_document(store, project.id, source.id, "/pdfs/doc.pdf")
    old = await index_document(store, request.id, document.id, job1.id, model.id, 3, prefix="antigo",
                               nonce="nonce-lc-0101")
    job2 = await reprocess(store, document.id)
    request2 = await store.create_index_request(project.id, "document", 1)
    new_count = 40
    stop = asyncio.Event()
    seen: list[tuple[frozenset[int], int]] = []

    async def reader():
        while True:
            hits = await store.search_index_text(project.id, QUERY, model.id, 50)
            seen.append((frozenset(h.chunk.run_id for h in hits), len(hits)))
            vectors = await store.search_index_vector(project.id, basis(0), model.id, 50)
            seen.append((frozenset(h.chunk.run_id for h in vectors), len(vectors)))
            if stop.is_set():
                return
            await asyncio.sleep(0)

    async def swapper():
        try:
            return await index_document(store, request2.id, document.id, job2.id, model.id, new_count,
                                        prefix="novo", nonce="nonce-lc-0102")
        finally:
            stop.set()

    results = await asyncio.gather(reader(), reader(), swapper())
    swap = results[-1]
    new_run = swap.run.id
    assert len(seen) >= 4
    for runs, count in seen:
        assert len(runs) == 1, f"leitura viu mais de uma run: {sorted(runs)}"  # nunca metade antiga e metade nova
        assert (runs == {old.run.id} and count == 3) or (runs == {new_run} and count == new_count), (runs, count)
    assert any(runs == {old.run.id} for runs, _ in seen) and any(runs == {new_run} for runs, _ in seen)


# ── 11.2.3: dois modelos nunca se misturam; troca de modelo marca `outdated` sem remover nada ────────────────────
async def two_models_never_mix_and_a_model_swap_marks_everything_outdated_without_removing(store):
    project, source = await project_with_source(store, "Dois modelos")
    model_a = await model_named(store, "modelo-a-de-teste", "rev-0001")
    model_b = await model_named(store, "modelo-b-de-teste", "rev-0002")
    assert model_a.id != model_b.id
    request = await store.create_index_request(project.id, "full_load", 3)
    docs = []
    for number, (model, count) in enumerate(((model_a, 3), (model_a, 2), (model_b, 2))):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/m{number}.pdf")
        swap = await index_document(store, request.id, document.id, job.id, model.id, count,
                                    prefix=f"m{number}", nonce=f"nonce-lc-02{number:02d}")
        docs.append((document, swap.run.id, model))
    runs_a = {run for _, run, model in docs if model.id == model_a.id}
    runs_b = {run for _, run, model in docs if model.id == model_b.id}

    # a consulta de um modelo só enxerga trechos do próprio modelo (texto e vetor), nunca os do outro
    for model, runs in ((model_a, runs_a), (model_b, runs_b)):
        text_hits = await store.search_index_text(project.id, QUERY, model.id, 50)
        vector_hits = await store.search_index_vector(project.id, basis(0), model.id, 50)
        assert text_hits and {h.chunk.run_id for h in text_hits} == runs
        assert vector_hits and {h.chunk.run_id for h in vector_hits} <= runs
        assert {h.chunk.embedding_model_id for h in text_hits + vector_hits} == {model.id}

    # modelo vigente = A: só o documento de B está desatualizado; trocar para B inverte, sem remover trecho algum
    chunks_before = {run: len(await store.list_index_chunks(run)) for run in runs_a | runs_b}
    as_a = {s.document_id: s.state for s in await store.list_index_documents(project.id, model_a.id)}
    assert [as_a[d.id] for d, _, _ in docs] == ["indexed", "indexed", "outdated"]
    as_b = {s.document_id: s.state for s in await store.list_index_documents(project.id, model_b.id)}
    assert [as_b[d.id] for d, _, _ in docs] == ["outdated", "outdated", "indexed"]
    status_b = await store.get_index_status(project.id, model_b.id)
    assert (status_b.indexed, status_b.outdated) == (1, 2)
    assert status_b.eligible == status_b.indexed + status_b.failed + status_b.pending + status_b.in_progress + status_b.outdated
    assert {run: len(await store.list_index_chunks(run)) for run in runs_a | runs_b} == chunks_before
    # os trechos do modelo antigo seguem pesquisáveis pelo modelo antigo (nada foi removido pela troca)
    assert {h.chunk.run_id for h in await store.search_index_text(project.id, QUERY, model_a.id, 50)} == runs_a


# ── 11.3: documento excluído some da busca; runs abertas listadas por projeto ─────────────────────────────────────
async def deleted_document_disappears_from_search_and_neighbors_stay(store):
    """Não há rota que exclua documento (plan.md §Riscos): a exclusão do índice de um documento é a operação do store
    (`delete_documents_index`), que a camada de cima só chama pela trava (`removal_guard.remove_absent_documents`)."""
    project, source = await project_with_source(store, "Exclusão")
    model = await model_named(store, "modelo-de-teste")
    request = await store.create_index_request(project.id, "full_load", 3)
    documents = []
    for number, count in enumerate((3, 2, 4)):
        document, job = await eligible_document(store, project.id, source.id, f"/pdfs/e{number}.pdf")
        await index_document(store, request.id, document.id, job.id, model.id, count, prefix=f"e{number}",
                             nonce=f"nonce-lc-03{number:02d}")
        documents.append(document)
    gone, *kept = documents
    outcome = await store.delete_documents_index(project.id, [gone.id])
    assert (outcome.documents, outcome.chunks) == (1, 3)
    for hits in (await store.search_index_text(project.id, QUERY, model.id, 50),
                 await store.search_index_vector(project.id, basis(0), model.id, 50)):
        assert gone.id not in {h.chunk.document_id for h in hits}
        assert {h.chunk.document_id for h in hits} == {d.id for d in kept}
    text = await store.search_index_text(project.id, QUERY, model.id, 50)
    assert len(text) == 2 + 4  # os vizinhos seguem inteiros
    assert await state_of(store, project.id, model.id, gone.id) == "pending"
    assert [await state_of(store, project.id, model.id, d.id) for d in kept] == ["indexed", "indexed"]


async def open_runs_can_be_listed_per_project(store):
    first, source_a = await project_with_source(store, "Abertas A")
    second, source_b = await project_with_source(store, "Abertas B")
    model = await model_named(store, "modelo-de-teste")
    runs = {}
    for project, source in ((first, source_a), (second, source_b)):
        request = await store.create_index_request(project.id, "full_load", 1)
        document, job = await eligible_document(store, project.id, source.id, "/pdfs/aberta.pdf")
        runs[project.id] = await store.open_index_run(request.id, document.id, job.id, model.id,
                                                      f"nonce-lc-04{project.id:02d}", chunk_count=0, batch_count=1)
    assert [r.id for r in await store.list_open_index_runs(first.id)] == [runs[first.id].id]
    assert [r.id for r in await store.list_open_index_runs(second.id)] == [runs[second.id].id]
    assert {r.id for r in await store.list_open_index_runs()} == {r.id for r in runs.values()}
    await store.cancel_index_run(runs[first.id].id)
    assert await store.list_open_index_runs(first.id) == []


SCENARIOS = (
    reprocess_marks_outdated_keeps_old_chunks_searchable_then_swaps,
    concurrent_reader_never_sees_half_old_half_new,
    two_models_never_mix_and_a_model_swap_marks_everything_outdated_without_removing,
    deleted_document_disappears_from_search_and_neighbors_stay,
    open_runs_can_be_listed_per_project,
)
