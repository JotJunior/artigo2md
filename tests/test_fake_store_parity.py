"""Paridade entre `tests/fake_store.FakeStore` e o `Store` real (tarefa 4.3.3, FR-034).

Cada cenário roda contra o fake (sempre) e contra o Postgres temporário (só com `ARTIGO2MD_DB_TESTS=1`) e produz
uma transcrição: o valor devolvido (instantes trocados por um marcador) ou a exceção (classe e mensagem) de cada
passo. As duas transcrições precisam ser idênticas. Os cenários só comparam o que o contrato do repositório
promete; instantes exatos e ids absolutos não entram (cada banco temporário começa com ids a partir de 1).
"""
from __future__ import annotations

import asyncio
import dataclasses
from datetime import datetime

import pytest
import store_db
from fake_store import FakeStore
from index_support import (
    PAGE_MAP_PRESENT,
    basis,
    eligible_document,
    make_chunks,
    project_with_source,
)
from index_support import QUALITY as INDEX_QUALITY

from artigo2md.store import errors
from artigo2md.store.models import ChunkInput, PageMapEntryRecord, PageMapRecord, QualityRecord

QUALITY = QualityRecord(82.5, True, 2, 2, 1500.0, ("aviso", "outro"))
MISSING = 2**40


def _norm(value):
    if isinstance(value, datetime):
        return "<instante>"
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _norm(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, (list, tuple)):
        return [_norm(item) for item in value]
    return value


class Transcript:
    """Registra o resultado normalizado, ou a exceção, de cada chamada."""

    def __init__(self) -> None:
        self.steps: list = []

    async def call(self, label: str, awaitable):
        try:
            value = await awaitable
        except errors.StoreError as exc:
            self.steps.append((label, "raises", type(exc).__name__, str(exc)))
            return None
        except BaseException as exc:  # noqa: BLE001 - erro inesperado entra na transcrição para a comparação falhar
            self.steps.append((label, "unexpected", type(exc).__name__, str(exc)))
            return None
        self.steps.append((label, "ok", _norm(value)))
        return value


# --- Cenários ----------------------------------------------------------------------------------------------


async def scenario_projects(store, t: Transcript) -> None:
    a = await t.call("create a", store.create_project("  Revisão A  "))
    await t.call("create dup case", store.create_project("revisão a"))
    await t.call("create empty", store.create_project("   "))
    await t.call("create nul", store.create_project("a\x00b"))
    b = await t.call("create b", store.create_project("Revisão B"))
    await t.call("get a", store.get_project(a.id))
    await t.call("get missing", store.get_project(MISSING))
    await t.call("get bad id", store.get_project(0))
    await t.call("rename to taken", store.rename_project(b.id, " REVISÃO A "))
    await t.call("rename same key", store.rename_project(a.id, "REVISÃO a"))
    await t.call("rename trimmed", store.rename_project(b.id, "  Revisão C  "))
    await t.call("rename empty", store.rename_project(b.id, "  "))
    await t.call("rename missing", store.rename_project(MISSING, "X"))
    await t.call("archive a", store.archive_project(a.id))
    await t.call("archive a again", store.archive_project(a.id))
    await t.call("rename archived", store.rename_project(a.id, "Revisão C"))  # arquivado não colide
    await t.call("list active", store.list_projects())
    await t.call("list all", store.list_projects(include_archived=True))
    await t.call("unarchive a (name taken by b)", store.unarchive_project(a.id))
    await t.call("rename archived free", store.rename_project(a.id, "Revisão Livre"))
    await t.call("unarchive a", store.unarchive_project(a.id))
    await t.call("unarchive a again", store.unarchive_project(a.id))
    await t.call("events a", store.list_events(project_id=a.id))
    await t.call("delete a", store.delete_project(a.id))
    await t.call("delete a again", store.delete_project(a.id))
    await t.call("events a gone", store.list_events(project_id=a.id))


async def scenario_sources_and_documents(store, t: Transcript) -> None:
    p = await t.call("project", store.create_project("Fontes"))
    other = await t.call("other project", store.create_project("Outro"))
    await t.call("list sources empty", store.list_sources(p.id))
    await t.call("list sources missing project", store.list_sources(MISSING))
    s1 = await t.call("source folder", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    s2 = await t.call("source file", store.add_source(p.id, "file", "copied", "/data/x.pdf"))
    foreign = await t.call("source of other", store.add_source(other.id, "folder", "in_place", "/o"))
    await t.call("source bad kind", store.add_source(p.id, "zip", "in_place", "/x"))
    await t.call("source bad mode", store.add_source(p.id, "folder", "link", "/x"))
    await t.call("source empty path", store.add_source(p.id, "folder", "in_place", ""))
    await t.call("source missing project", store.add_source(MISSING, "folder", "in_place", "/x"))
    await t.call("get source", store.get_source(s1.id))
    await t.call("get source missing", store.get_source(MISSING))
    await t.call("list sources", store.list_sources(p.id))
    d1, _ = await t.call("document", store.add_document(p.id, s1.id, "/pdfs/a.pdf"))
    await t.call("document again", store.add_document(p.id, s2.id, "/pdfs/a.pdf"))
    await t.call("document foreign source", store.add_document(p.id, foreign.id, "/pdfs/b.pdf"))
    await t.call("document missing project", store.add_document(MISSING, s1.id, "/pdfs/c.pdf"))
    await t.call("document missing source", store.add_document(p.id, MISSING, "/pdfs/c.pdf"))
    await t.call("get document", store.get_document(d1.id))
    await t.call("get document missing", store.get_document(MISSING))
    await t.call("list documents", store.list_documents(p.id))
    await t.call("list documents empty", store.list_documents(other.id))
    await t.call("list documents missing project", store.list_documents(MISSING))
    await t.call("events", store.list_events(project_id=p.id))
    await t.call("document events", store.list_events(document_id=d1.id))
    await t.call("delete cascades sources", store.delete_project(p.id))
    await t.call("get source after delete", store.get_source(s1.id))
    await t.call("get document after delete", store.get_document(d1.id))


async def scenario_jobs(store, t: Transcript) -> None:
    p = await t.call("project", store.create_project("Jobs"))
    s = await t.call("source", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    d1, _ = await t.call("doc 1", store.add_document(p.id, s.id, "/pdfs/1.pdf"))
    d2, _ = await t.call("doc 2", store.add_document(p.id, s.id, "/pdfs/2.pdf"))
    d3, _ = await t.call("doc 3", store.add_document(p.id, s.id, "/pdfs/3.pdf"))
    await t.call("job bad engine", store.create_job(d1.id, "gpt"))
    await t.call("job missing document", store.create_job(MISSING, "auto"))
    j1 = await t.call("job 1", store.create_job(d1.id, "auto"))
    await t.call("job 1 dup", store.create_job(d1.id, "docling"))
    await t.call("get job", store.get_job(j1.id))
    await t.call("get job missing", store.get_job(MISSING))
    await t.call("attempt on pending", store.record_attempt(j1.id, "docling", 1.0, error="x"))
    await t.call("complete pending", store.complete_job(j1.id, "/o.md", "docling", QUALITY, "ok"))
    await t.call("start 1", store.start_job(j1.id))
    await t.call("start 1 again", store.start_job(j1.id))
    await t.call("attempt without quality or error", store.record_attempt(j1.id, "docling", 1.0))
    await t.call("attempt negative", store.record_attempt(j1.id, "docling", -1.0, error="x"))
    await t.call("attempt error", store.record_attempt(j1.id, "docling", 1.5, error="falhou"))
    await t.call("attempt quality", store.record_attempt(j1.id, "pymupdf", 0.5, quality=QUALITY))
    await t.call("attempts", store.list_attempts(j1.id))
    await t.call("result before", store.get_result(j1.id))
    await t.call("complete bad quality", store.complete_job(j1.id, "/o.md", "docling", None, "ok"))
    await t.call("complete 1", store.complete_job(j1.id, "/o.md", "pymupdf", QUALITY, "Concluído."))
    await t.call("complete 1 again", store.complete_job(j1.id, "/o.md", "pymupdf", QUALITY, "Concluído."))
    await t.call("cancel final", store.cancel_job(j1.id, "tarde"))
    await t.call("result", store.get_result(j1.id))
    await t.call("result missing job", store.get_result(MISSING))
    await t.call("attempts missing job", store.list_attempts(MISSING))
    # pending -> failed (migração 0002) e running -> failed
    j2 = await t.call("job 2", store.create_job(d2.id, "auto"))
    await t.call("fail pending", store.fail_job(j2.id, "publicação não confirmada", "Falhou."))
    await t.call("fail again", store.fail_job(j2.id, "outra", "Falhou."))
    await t.call("fail empty summary", store.fail_job(j2.id, " ", "Falhou."))
    await t.call("start failed", store.start_job(j2.id))
    j3 = await t.call("job 3", store.create_job(d2.id, "mineru"))  # documento livre de novo
    await t.call("start 3", store.start_job(j3.id))
    await t.call("fail running", store.fail_job(j3.id, "motor caiu", "Falhou."))
    j4 = await t.call("job 4", store.create_job(d3.id, "markitdown"))
    await t.call("cancel pending", store.cancel_job(j4.id, "Cancelado."))
    await t.call("documents", store.list_documents(p.id))
    await t.call("job ids", store.list_project_job_ids(p.id))
    await t.call("job ids missing project", store.list_project_job_ids(MISSING))
    empty = await t.call("empty project", store.create_project("Vazio"))
    await t.call("job ids empty", store.list_project_job_ids(empty.id))
    await t.call("events", store.list_events(project_id=p.id, limit=500))
    await t.call("events page", store.list_events(project_id=p.id, limit=3, offset=2))
    await t.call("events document", store.list_events(document_id=d1.id))
    await t.call("events bad filter", store.list_events())
    await t.call("events bad limit", store.list_events(project_id=p.id, limit=0))
    await t.call("events bad offset", store.list_events(project_id=p.id, offset=-1))


async def scenario_archive_and_delete_cancel_open_jobs(store, t: Transcript) -> None:
    p = await t.call("project", store.create_project("Em andamento"))
    s = await t.call("source", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    docs = []
    for n in range(3):
        d, _ = await t.call(f"doc {n}", store.add_document(p.id, s.id, f"/pdfs/{n}.pdf"))
        docs.append(d)
    jobs = [await t.call(f"job {n}", store.create_job(d.id, "auto")) for n, d in enumerate(docs)]
    await t.call("start 1", store.start_job(jobs[1].id))
    await t.call("cancel 2 pending", store.cancel_job(jobs[2].id, "Cancelado antes."))
    await t.call("open jobs", store.list_open_jobs(p.id))
    await t.call("open jobs missing project", store.list_open_jobs(MISSING))
    await t.call("archive", store.archive_project(p.id))
    await t.call("open jobs after archive", store.list_open_jobs(p.id))
    await t.call("jobs after archive", store.list_project_job_ids(p.id))
    await t.call("job 0", store.get_job(jobs[0].id))
    await t.call("job 1", store.get_job(jobs[1].id))
    await t.call("events", store.list_events(project_id=p.id, limit=500))
    await t.call("delete", store.delete_project(p.id))
    await t.call("job after delete", store.get_job(jobs[0].id))


async def scenario_publication(store, t: Transcript) -> None:
    p = await t.call("project", store.create_project("Publicação"))
    s = await t.call("source", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    docs = [(await t.call(f"doc {n}", store.add_document(p.id, s.id, f"/pdfs/{n}.pdf")))[0] for n in range(4)]
    jobs = [await t.call(f"job {n}", store.create_job(d.id, "auto")) for n, d in enumerate(docs)]
    await t.call("unpublished all", store.list_unpublished_jobs())
    await t.call("unpublished limit 2", store.list_unpublished_jobs(limit=2))
    await t.call("unpublished bad limit", store.list_unpublished_jobs(limit=0))
    await t.call("unpublished bad limit type", store.list_unpublished_jobs(limit=True))
    await t.call("mark 0", store.mark_job_published(jobs[0].id))
    first = await store.get_job(jobs[0].id)
    await t.call("mark 0 again", store.mark_job_published(jobs[0].id))
    again = await store.get_job(jobs[0].id)
    t.steps.append(("idempotent published_at", first.published_at == again.published_at))
    await t.call("mark missing", store.mark_job_published(MISSING))
    await t.call("unpublished after mark", store.list_unpublished_jobs())
    await t.call("start 1 (still unpublished)", store.start_job(jobs[1].id))
    await t.call("unpublished skips running", store.list_unpublished_jobs())
    await t.call("mark running", store.mark_job_published(jobs[1].id))
    await t.call("cancel 2", store.cancel_job(jobs[2].id, "Cancelado."))
    await t.call("mark cancelled is a no-op", store.mark_job_published(jobs[2].id))
    await t.call("unpublished skips cancelled", store.list_unpublished_jobs())
    await t.call("fail 3 pending", store.fail_job(jobs[3].id, "não publicado", "Falhou."))
    await t.call("unpublished skips failed", store.list_unpublished_jobs())


async def scenario_events_and_validation(store, t: Transcript) -> None:
    p = await t.call("project", store.create_project("Eventos"))
    q = await t.call("other", store.create_project("Eventos 2"))
    s = await t.call("source", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    d, _ = await t.call("doc", store.add_document(p.id, s.id, "/pdfs/a.pdf"))
    j = await t.call("job", store.create_job(d.id, "auto"))
    await t.call("event renamed", store.add_event(p.id, "project_renamed", "Renomeado."))
    await t.call("event with doc and job", store.add_event(p.id, "attempt_started", "Início", d.id, j.id))
    await t.call("event bad type", store.add_event(p.id, "inventado", "x"))
    await t.call("event empty message", store.add_event(p.id, "job_started", " "))
    await t.call("event missing project", store.add_event(MISSING, "job_started", "x"))
    await t.call("event foreign document", store.add_event(q.id, "job_started", "x", d.id))
    await t.call("event foreign job", store.add_event(q.id, "job_started", "x", None, j.id))
    await t.call("events", store.list_events(project_id=p.id, limit=500))
    await t.call("bool id", store.get_project(True))
    await t.call("str id", store.get_job("1"))


async def scenario_transaction(store, t: Transcript) -> None:
    keep = await t.call("keep", store.create_project("Mantido"))
    try:
        async with store.transaction() as session:
            await session.create_project("Desfeito")
            await session.rename_project(keep.id, "Renomeado na transação")
            raise RuntimeError("falha no meio da transação")
    except RuntimeError as exc:
        t.steps.append(("tx raised", str(exc)))
    await t.call("list after rollback", store.list_projects())
    await t.call("events after rollback", store.list_events(project_id=keep.id))
    async with store.transaction() as session:
        created = await session.create_project("Confirmado")
        await session.rename_project(created.id, "Confirmado 2")
    await t.call("list after commit", store.list_projects())
    try:
        async with store.transaction() as session:
            await session.create_project("Mantido")  # colide: recusa vira exceção da camada
    except errors.ProjectNameTakenError as exc:
        t.steps.append(("tx name taken", str(exc)))


async def scenario_page_maps(store, t: Transcript) -> None:
    """Mapa de páginas no resultado (page-provenance): sem mapa, `present`, `unavailable` e recusa do banco."""
    p = await t.call("project", store.create_project("Mapas"))
    s = await t.call("source", store.add_source(p.id, "folder", "in_place", "/pdfs"))
    docs = [(await t.call(f"doc {i}", store.add_document(p.id, s.id, f"/pdfs/{i}.pdf")))[0] for i in range(1, 6)]
    entries = (
        PageMapEntryRecord(26, 121, (1,), "content", "engine"),
        PageMapEntryRecord(147, 147, (2,), "empty_page", "fallback"),
        PageMapEntryRecord(173, 263, (3, 4), "content", "engine"),
        PageMapEntryRecord(290, 300, (), "content", "unknown"),
    )
    present = PageMapRecord("present", 5, entries, (5,), ("aviso do mapa",))
    cases = [
        ("none", None),
        ("present", present),
        ("unavailable", PageMapRecord("unavailable", 3, warnings=("O mapa excedeu os limites.",))),
        ("db refuses", PageMapRecord("present", 3, entries[:1], (0,), ())),  # CHECK `0 < ALL (unlocated_pages)`
    ]
    for (label, page_map), doc in zip(cases, docs):
        job = await t.call(f"job {label}", store.create_job(doc.id, "auto"))
        await t.call(f"start {label}", store.start_job(job.id))
        await t.call(f"complete {label}", store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", page_map))
        await t.call(f"result {label}", store.get_result(job.id))
    job = await t.call("job bad", store.create_job(docs[4].id, "auto"))
    await t.call("start bad", store.start_job(job.id))
    await t.call("complete bad type", store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", {"status": "present"}))
    await t.call("complete bad status", store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", PageMapRecord("x")))
    await t.call("complete bad count", store.complete_job(job.id, "/o.md", "pymupdf", QUALITY, "ok", PageMapRecord("present", 0)))
    await t.call("result still none", store.get_result(job.id))


async def scenario_assistant(store, t: Transcript) -> None:
    await t.call("settings default", store.get_assistant_settings())
    await t.call("notices empty", store.list_notice_acceptances())
    await t.call("save bad provider", store.save_assistant_settings("openai", "modelo"))
    await t.call("save empty remote", store.save_assistant_settings("anthropic", "  "))
    await t.call("save nul local", store.save_assistant_settings("ollama", "modelo", "a\x00b"))
    await t.call("save empty local", store.save_assistant_settings("ollama", "modelo", "  "))
    await t.call("save anthropic", store.save_assistant_settings("anthropic", " claude-haiku-4-5 "))
    await t.call("save ollama", store.save_assistant_settings("ollama", "claude-haiku-5-5", "llama3.1"))
    await t.call("settings after", store.get_assistant_settings())
    await t.call("save back", store.save_assistant_settings("anthropic", "claude-haiku-5-5", None))
    await t.call("settings back", store.get_assistant_settings())
    await t.call("accept zero", store.accept_notice(0))
    await t.call("accept bool", store.accept_notice(True))
    await t.call("accept text", store.accept_notice("1"))
    await t.call("accept 1", store.accept_notice(1))
    await t.call("accept 1 again", store.accept_notice(1))
    await t.call("accept 2", store.accept_notice(2))
    await t.call("notices", store.list_notice_acceptances())
    try:
        async with store.transaction() as session:
            await session.accept_notice(3)
            await session.save_assistant_settings("ollama", "x", "y")
            raise RuntimeError("falha no meio da transação")
    except RuntimeError as exc:
        t.steps.append(("tx raised", str(exc)))
    await t.call("notices after rollback", store.list_notice_acceptances())
    await t.call("settings after rollback", store.get_assistant_settings())


# --- Índice de busca (feature document-index, tarefa 4.5): fake x banco -----------------------------------------


async def _text_hits(store, project_id, query, model_id, limit=50):
    """Candidatos da busca textual como `(documento, ordinal)` ordenados: o `ts_rank_cd` do banco e a contagem do
    fake não são comparáveis, mas o CONJUNTO de trechos que casa é."""
    hits = await store.search_index_text(project_id, query, model_id, limit)
    return sorted((h.chunk.document_id, h.chunk.ordinal, h.job_id) for h in hits)


async def _vector_hits(store, project_id, vector, model_id, limit=50):
    """Candidatos da busca vetorial em ordem de distância, com a distância arredondada (float32 x float64)."""
    hits = await store.search_index_vector(project_id, vector, model_id, limit)
    return [(h.chunk.document_id, h.chunk.ordinal, h.job_id, round(h.distance, 4)) for h in hits]


async def _finish_run(store, t, label, run_id, count, vectors_from=0):
    await t.call(f"{label} start", store.start_index_run(run_id))
    await t.call(
        f"{label} vectors", store.write_index_vectors(run_id, [(i, basis(i + vectors_from)) for i in range(count)])
    )
    return await t.call(f"{label} complete", store.complete_index_run(run_id))


async def scenario_index_runs_and_swap(store, t: Transcript) -> None:
    model = await t.call("model", store.register_embedding_model("modelo-a", "rev-1"))
    await t.call("model again", store.register_embedding_model("  modelo-a ", "rev-1"))
    other_model = await t.call("model b", store.register_embedding_model("modelo-b", "rev-2"))
    await t.call("model dimension", store.register_embedding_model("modelo-c", "rev-3", 384))
    await t.call("model empty name", store.register_embedding_model("  ", "rev"))
    project, source = await project_with_source(store, "Índice")
    other_project, other_source = await project_with_source(store, "Outro índice")
    await t.call("request missing project", store.create_index_request(MISSING, "sample", 1))
    await t.call("request bad kind", store.create_index_request(project.id, "tudo", 1))
    await t.call("request negative count", store.create_index_request(project.id, "sample", -1))
    request = await t.call("request", store.create_index_request(project.id, "full_load", 3))
    foreign_request = await t.call("foreign request", store.create_index_request(other_project.id, "document", 1))
    d1, j1 = await eligible_document(store, project.id, source.id, "/pdfs/1.pdf")
    d2, j2 = await eligible_document(store, project.id, source.id, "/pdfs/2.pdf")
    d3, _ = await store.add_document(project.id, source.id, "/pdfs/3.pdf")
    pending_job = await store.create_job(d3.id, "auto")
    # Recusas de abertura (cada uma com a própria mensagem).
    await t.call("open foreign request", store.open_index_run(foreign_request.id, d1.id, j1.id, model.id, "n"))
    await t.call("open job without result", store.open_index_run(request.id, d3.id, pending_job.id, model.id, "n"))
    await t.call("open job of other document", store.open_index_run(request.id, d1.id, j2.id, model.id, "n"))
    await t.call("open missing model", store.open_index_run(request.id, d1.id, j1.id, MISSING, "n"))
    await t.call("open missing document", store.open_index_run(request.id, MISSING, j1.id, model.id, "n"))
    await t.call("open blank nonce", store.open_index_run(request.id, d1.id, j1.id, model.id, " "))
    await t.call("open negative count", store.open_index_run(request.id, d1.id, j1.id, model.id, "n", -1))
    run = await t.call("open", store.open_index_run(request.id, d1.id, j1.id, model.id, "nonce-1", 3, 1))
    await t.call("open again", store.open_index_run(request.id, d1.id, j1.id, model.id, "nonce-2", 3, 1))
    await t.call("open run of document", store.get_open_index_run(d1.id))
    await t.call("open run none", store.get_open_index_run(d2.id))
    await t.call("list open runs", store.list_open_index_runs())
    await t.call("open run missing document", store.get_open_index_run(MISSING))
    await t.call("document result", store.get_document_result(d1.id))
    await t.call("document result none", store.get_document_result(d3.id))
    await t.call("document result missing", store.get_document_result(MISSING))
    await t.call("get run", store.get_index_run(run.id))
    await t.call("get run missing", store.get_index_run(MISSING))
    await t.call("get document before", store.get_index_document(d1.id))
    await t.call("get document missing", store.get_index_document(MISSING))
    # Trechos: idempotência por ordinal, estouro do total previsto e entrada inválida.
    await t.call("chunks", store.add_index_chunks(run.id, make_chunks(3, "alfa")))
    await t.call("chunks again", store.add_index_chunks(run.id, make_chunks(3, "outro")))
    await t.call("chunks overflow", store.add_index_chunks(run.id, [ChunkInput(3, "unknown", None, None, 0, 4, "x", "x")]))
    await t.call("chunks empty", store.add_index_chunks(run.id, []))
    await t.call("chunks wrong type", store.add_index_chunks(run.id, [object()]))
    await t.call("chunks missing run", store.add_index_chunks(MISSING, make_chunks(1)))
    await t.call("list chunks", store.list_index_chunks(run.id))
    await t.call("list chunks missing run", store.list_index_chunks(MISSING))
    # Vetores: lote parcial, ordinal desconhecido, reentrega, repetição no lote e dimensão errada.
    await t.call("complete before start", store.complete_index_run(run.id))
    await t.call("vectors partial", store.write_index_vectors(run.id, [(0, basis(0)), (9, basis(9))]))
    await t.call("vectors redelivered", store.write_index_vectors(run.id, [(0, basis(7)), (1, basis(1))]))
    await t.call("vectors duplicate in batch", store.write_index_vectors(run.id, [(2, basis(2)), (2, basis(2))]))
    await t.call("vectors wrong size", store.write_index_vectors(run.id, [(2, [0.0] * 5)]))
    await t.call("vectors empty", store.write_index_vectors(run.id, []))
    await t.call("vectors missing run", store.write_index_vectors(MISSING, [(0, basis(0))]))
    await t.call("start", store.start_index_run(run.id))
    await t.call("start again", store.start_index_run(run.id))
    await t.call("start missing", store.start_index_run(MISSING))
    await t.call("complete incomplete", store.complete_index_run(run.id))
    await t.call("vectors last", store.write_index_vectors(run.id, [(2, basis(2))]))
    await t.call("status while running", store.get_index_status(project.id, model.id))
    await t.call("complete", store.complete_index_run(run.id))
    await t.call("complete again", store.complete_index_run(run.id))
    await t.call("vectors after final", store.write_index_vectors(run.id, [(0, basis(0))]))
    await t.call("chunks after final", store.add_index_chunks(run.id, make_chunks(1)))
    await t.call("cancel final", store.cancel_index_run(run.id))
    await t.call("fail final", store.fail_index_run(run.id, "x", "y"))
    await t.call("document pointer", store.get_index_document(d1.id))
    await t.call("status", store.get_index_status(project.id, model.id))
    await t.call("status other model", store.get_index_status(project.id, other_model.id))
    # Busca: só a run ativa, o projeto e o modelo vigentes.
    await t.call("text", _text_hits(store, project.id, "alfa", model.id))
    await t.call("text two terms", _text_hits(store, project.id, "alfa redes", model.id))
    await t.call("text phrase", _text_hits(store, project.id, '"redes neurais"', model.id))
    await t.call("text phrase reversed", _text_hits(store, project.id, '"neurais redes"', model.id))
    await t.call("text hostile", _text_hits(store, project.id, "'; DROP TABLE chunks; --", model.id))
    await t.call("text other model", _text_hits(store, project.id, "alfa", other_model.id))
    await t.call("text other project", _text_hits(store, other_project.id, "alfa", model.id))
    await t.call("text empty", _text_hits(store, project.id, "   ", model.id))
    await t.call("text long", _text_hits(store, project.id, "x" * 1001, model.id))
    await t.call("text limit", _text_hits(store, project.id, "alfa", model.id, 51))
    await t.call("text missing project", _text_hits(store, MISSING, "alfa", model.id))
    await t.call("vector", _vector_hits(store, project.id, basis(1, 1.0, 2, 0.2), model.id))
    await t.call("vector limit 1", _vector_hits(store, project.id, basis(0), model.id, 1))
    await t.call("vector other model", _vector_hits(store, project.id, basis(0), other_model.id))
    await t.call("vector other project", _vector_hits(store, other_project.id, basis(0), model.id))
    await t.call("vector wrong size", _vector_hits(store, project.id, [0.0] * 3, model.id))
    await t.call("vector missing project", _vector_hits(store, MISSING, basis(0), model.id))
    # Reindexação: resultado novo → desatualizado → troca atômica pelo ponteiro.
    job_new = await store.create_job(d1.id, "docling")
    await store.start_job(job_new.id)
    await store.complete_job(job_new.id, "/saida/novo.md", "docling", INDEX_QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
    await t.call("status outdated", store.get_index_status(project.id, model.id))
    await t.call("text outdated still searchable", _text_hits(store, project.id, "alfa", model.id))
    run2 = await t.call("open reindex", store.open_index_run(request.id, d1.id, job_new.id, model.id, "nonce-3", 2, 1))
    await t.call("chunks reindex", store.add_index_chunks(run2.id, make_chunks(2, "beta")))
    await t.call("status while reindexing", store.list_index_documents(project.id, model.id))
    await t.call("text during reindex", _text_hits(store, project.id, "beta", model.id))
    await _finish_run(store, t, "reindex", run2.id, 2, vectors_from=10)
    await t.call("old chunks gone", store.list_index_chunks(run.id))
    await t.call("text after swap", _text_hits(store, project.id, "alfa", model.id))
    await t.call("text new", _text_hits(store, project.id, "beta", model.id))
    await t.call("vector after swap", _vector_hits(store, project.id, basis(10), model.id))
    await t.call("pointer after swap", store.get_index_document(d1.id))
    # Falha e cancelamento descartam os trechos parciais e não tocam o ponteiro.
    run3 = await t.call("open d2", store.open_index_run(request.id, d2.id, j2.id, model.id, "nonce-4", 2, 1))
    await t.call("chunks d2", store.add_index_chunks(run3.id, make_chunks(2, "gama")))
    await t.call("fail blank code", store.fail_index_run(run3.id, " ", "Falhou."))
    await t.call("fail", store.fail_index_run(run3.id, " batch_failed ", "Falha ao vetorizar o lote."))
    await t.call("fail again", store.fail_index_run(run3.id, "batch_failed", "Outra."))
    await t.call("chunks after fail", store.list_index_chunks(run3.id))
    await t.call("states after fail", store.list_index_documents(project.id, model.id))
    run4 = await t.call("open d2 retry", store.open_index_run(request.id, d2.id, j2.id, model.id, "nonce-5", 1, 1))
    await t.call("cancel", store.cancel_index_run(run4.id))
    await t.call("cancel again", store.cancel_index_run(run4.id))
    await t.call("cancel missing", store.cancel_index_run(MISSING))
    await t.call("states after cancel", store.list_index_documents(project.id, model.id))
    # Ausente: nada é apagado; a marca é reversível e idempotente.
    await t.call("absent", store.set_index_document_absent(d1.id, True))
    await t.call("absent again", store.set_index_document_absent(d1.id, True))
    await t.call("absent bad flag", store.set_index_document_absent(d1.id, "sim"))
    await t.call("absent missing", store.set_index_document_absent(MISSING, True))
    await t.call("absent still searchable", _text_hits(store, project.id, "beta", model.id))
    await t.call("states with absent", store.list_index_documents(project.id, model.id))
    await t.call("status with absent", store.get_index_status(project.id, model.id))
    await t.call("present again", store.set_index_document_absent(d1.id, False))
    await t.call("absent on never indexed", store.set_index_document_absent(d2.id, True))
    # Paginação e filtro por categoria.
    await t.call("filter indexed", store.list_index_documents(project.id, model.id, state="indexed"))
    await t.call("filter bad state", store.list_index_documents(project.id, model.id, state="quase"))
    await t.call("page", store.list_index_documents(project.id, model.id, limit=1, offset=1))
    await t.call("page beyond", store.list_index_documents(project.id, model.id, limit=1, offset=10))
    await t.call("page bad limit", store.list_index_documents(project.id, model.id, limit=501))
    await t.call("states missing project", store.list_index_documents(MISSING, model.id))
    # A transação desfaz a troca do ponteiro junto com a remoção dos trechos.
    job_third = await store.create_job(d1.id, "pymupdf")
    await store.start_job(job_third.id)
    await store.complete_job(job_third.id, "/saida/terceiro.md", "pymupdf", INDEX_QUALITY, "ok", page_map=PAGE_MAP_PRESENT)
    run5 = await t.call("open third", store.open_index_run(request.id, d1.id, job_third.id, model.id, "nonce-6", 1, 1))
    await t.call("chunks third", store.add_index_chunks(run5.id, make_chunks(1, "delta")))
    await t.call("start third", store.start_index_run(run5.id))
    await t.call("vectors third", store.write_index_vectors(run5.id, [(0, basis(30))]))
    try:
        async with store.transaction() as session:
            await session.complete_index_run(run5.id)
            raise RuntimeError("falha depois da troca")
    except RuntimeError as exc:
        t.steps.append(("tx raised", str(exc)))
    await t.call("pointer after rollback", store.get_index_document(d1.id))
    await t.call("run after rollback", store.get_index_run(run5.id))
    await t.call("text after rollback", _text_hits(store, project.id, "beta", model.id))
    await t.call("delete project", store.delete_project(project.id))
    await t.call("run after delete", store.get_index_run(run.id))
    await t.call("text after delete", _text_hits(store, project.id, "beta", model.id))
    await t.call("other project intact", store.get_index_status(other_project.id, model.id))


async def scenario_index_categories(store, t: Transcript) -> None:
    model = await store.register_embedding_model("modelo-a", "rev-1")
    other_model = await store.register_embedding_model("modelo-b", "rev-2")
    project, source = await project_with_source(store, "Categorias")
    request = await store.create_index_request(project.id, "full_load", 9)
    indexed, j_indexed = await eligible_document(store, project.id, source.id, "/p/indexed.pdf")
    zero, j_zero = await eligible_document(store, project.id, source.id, "/p/zero.pdf")
    failed, j_failed = await eligible_document(store, project.id, source.id, "/p/failed.pdf")
    progress, j_progress = await eligible_document(store, project.id, source.id, "/p/progress.pdf")
    await eligible_document(store, project.id, source.id, "/p/pending.pdf")
    outdated, j_outdated = await eligible_document(store, project.id, source.id, "/p/outdated.pdf")
    await eligible_document(store, project.id, source.id, "/p/nomap.pdf", page_map="none")
    await eligible_document(store, project.id, source.id, "/p/unavailable.pdf", page_map="unavailable")
    await store.add_document(project.id, source.id, "/p/noresult.pdf")
    absent, _ = await eligible_document(store, project.id, source.id, "/p/absent.pdf")
    for doc, job, count in ((indexed, j_indexed, 2), (zero, j_zero, 0)):
        run = await store.open_index_run(request.id, doc.id, job.id, model.id, f"n-{doc.id}", count, 1)
        if count:
            await store.add_index_chunks(run.id, make_chunks(count))
        await store.start_index_run(run.id)
        if count:
            await store.write_index_vectors(run.id, [(i, basis(i)) for i in range(count)])
        await store.complete_index_run(run.id)
    run = await store.open_index_run(request.id, failed.id, j_failed.id, model.id, "n-f", 1, 1)
    await store.fail_index_run(run.id, "batch_timeout", "Os lotes não chegaram no prazo.")
    partial = await store.open_index_run(request.id, progress.id, j_progress.id, model.id, "n-p", 2, 1)
    await store.add_index_chunks(partial.id, make_chunks(2))  # sem vetor: não conta como indexado (FR-021)
    old = await store.open_index_run(request.id, outdated.id, j_outdated.id, other_model.id, "n-o", 1, 1)
    await store.add_index_chunks(old.id, make_chunks(1))
    await store.start_index_run(old.id)
    await store.write_index_vectors(old.id, [(0, basis(0))])
    await store.complete_index_run(old.id)
    await store.set_index_document_absent(absent.id, True)
    await t.call("states", store.list_index_documents(project.id, model.id))
    await t.call("status", store.get_index_status(project.id, model.id))
    await t.call("status other model", store.get_index_status(project.id, other_model.id))
    await t.call("empty project", store.get_index_status((await store.create_project("Vazio")).id, model.id))


async def scenario_index_settings_and_requests(store, t: Transcript) -> None:
    """Configuração por projeto e ciclo de vida do pedido (tarefa 8.5): padrões, upsert parcial, pedido em curso
    com progresso e fechamento automático quando a última run chega a estado final."""
    model = await store.register_embedding_model("modelo-a", "rev-1")
    project, source = await project_with_source(store, "Pedidos")
    other, _ = await project_with_source(store, "Outro")
    await t.call("settings default", store.get_index_settings(project.id))
    await t.call("settings missing project", store.get_index_settings(MISSING))
    await t.call("current none", store.get_current_index_request(project.id))
    await t.call("current missing project", store.get_current_index_request(MISSING))
    await t.call("auto off", store.update_index_settings(project.id, auto_index=False))
    await t.call("auto bad type", store.update_index_settings(project.id, auto_index="sim"))
    await t.call("settings missing project write", store.update_index_settings(MISSING, auto_index=True))
    foreign = await store.create_index_request(other.id, "sample", 1)
    await t.call("sample of another project", store.update_index_settings(project.id, set_sample=True,
                                                                          sample_request_id=foreign.id))
    request = await t.call("request", store.create_index_request(project.id, "sample", 2))
    await t.call("point sample", store.update_index_settings(project.id, set_sample=True,
                                                             sample_request_id=request.id))
    first = await t.call("confirm full load", store.update_index_settings(project.id, confirm_full_load=True))
    again = await t.call("confirm twice keeps the first instant",
                         store.update_index_settings(project.id, confirm_full_load=True))
    await t.call("same instant", _same(first.full_load_confirmed_at, again.full_load_confirmed_at))
    await t.call("auto on keeps the rest", store.update_index_settings(project.id, auto_index=True))
    await t.call("clear sample", store.update_index_settings(project.id, set_sample=True, sample_request_id=None))
    a, ja = await eligible_document(store, project.id, source.id, "/p/a.pdf")
    b, jb = await eligible_document(store, project.id, source.id, "/p/b.pdf")
    await t.call("current open", store.get_current_index_request(project.id))
    await t.call("finish early (no runs yet)", store.finish_index_request(request.id))
    run_a = await store.open_index_run(request.id, a.id, ja.id, model.id, "n-a", 1, 1)
    await t.call("finish with an open run", store.finish_index_request(request.id))
    await store.add_index_chunks(run_a.id, make_chunks(1))
    await store.start_index_run(run_a.id)
    await store.write_index_vectors(run_a.id, [(0, basis(0))])
    await store.complete_index_run(run_a.id)
    await t.call("progress 1 of 2", store.get_current_index_request(project.id))
    run_b = await store.open_index_run(request.id, b.id, jb.id, model.id, "n-b", 1, 1)
    await store.fail_index_run(run_b.id, "batch_timeout", "Os lotes não chegaram no prazo.")
    await t.call("closed by the last final run", store.get_current_index_request(project.id))
    await t.call("finish is idempotent", store.finish_index_request(request.id))
    await t.call("finish missing request", store.finish_index_request(MISSING))
    empty = await store.create_index_request(project.id, "retry", 0)
    await t.call("zero-document request finishes", store.finish_index_request(empty.id))


async def _same(left, right):
    return left == right


SCENARIOS = [
    scenario_projects,
    scenario_sources_and_documents,
    scenario_jobs,
    scenario_archive_and_delete_cancel_open_jobs,
    scenario_publication,
    scenario_events_and_validation,
    scenario_transaction,
    scenario_page_maps,
    scenario_assistant,
    scenario_index_runs_and_swap,
    scenario_index_categories,
    scenario_index_settings_and_requests,
]


def _ids(scenarios):
    return [s.__name__.removeprefix("scenario_") for s in scenarios]


def _transcript_of_fake(scenario) -> list:
    async def main():
        transcript = Transcript()
        async with FakeStore() as store:
            await scenario(store, transcript)
        return transcript.steps

    return asyncio.run(main())


@pytest.mark.parametrize("scenario", SCENARIOS, ids=_ids(SCENARIOS))
def test_fake_store_scenarios_have_no_unexpected_errors(scenario):
    steps = _transcript_of_fake(scenario)
    assert steps
    assert not [step for step in steps if "unexpected" in step], steps


@pytest.mark.skipif(not store_db.db_tests_enabled(), reason=store_db.SKIP_REASON)
@pytest.mark.parametrize("scenario", SCENARIOS, ids=_ids(SCENARIOS))
def test_fake_store_matches_the_real_store(scenario, empty_database):
    """Mesmos cenários contra o Postgres temporário (ids reiniciam em 1): transcrições idênticas."""
    from artigo2md.store import apply_migrations
    from artigo2md.store.repository import Store

    asyncio.run(apply_migrations(empty_database))

    async def main():
        transcript = Transcript()
        async with await Store.open(empty_database) as store:
            await scenario(store, transcript)
        return transcript.steps

    real = asyncio.run(main())
    fake = _transcript_of_fake(scenario)
    assert len(real) == len(fake)
    for index, (expected, got) in enumerate(zip(real, fake, strict=True)):
        assert got == expected, f"passo {index} ({expected[0]}): fake {got!r} != real {expected!r}"


# --- Comportamento próprio do fake ---------------------------------------------------------------------------


def test_closed_fake_store_refuses_transactions_like_the_real_one():
    async def main():
        store = FakeStore()
        await store.close()
        await store.close()
        with pytest.raises(errors.DatabaseUnavailableError):
            await store.list_projects()

    asyncio.run(main())


def test_fake_store_exposes_every_public_operation_and_injects_failures():
    from artigo2md.store.repository import _OPERATIONS

    async def main():
        store = FakeStore()
        for name in _OPERATIONS:
            assert callable(getattr(store, name))
        store.inject_failure("create_project", errors.DatabaseUnavailableError("banco fora"), times=1)
        with pytest.raises(errors.DatabaseUnavailableError):
            await store.create_project("X")
        assert (await store.create_project("X")).name == "X"  # a falha injetada vale uma vez
        with pytest.raises(ValueError):
            store.inject_failure("nao_existe", RuntimeError())

    asyncio.run(main())


def test_fake_text_search_approximates_websearch_to_tsquery_for_the_documented_cases():
    """O fake não tem `ts_rank_cd`; só casa como `websearch_to_tsquery('simple')` nos casos que os cenários usam."""
    from fake_store import _text_rank

    text = "a rede neural profunda aprende; iso-27001 e a sigla xyz"
    assert _text_rank(text, "rede neural") > 0 and _text_rank(text, "neural rede") > 0  # AND, sem ordem
    assert _text_rank(text, '"rede neural"') > 0 and _text_rank(text, '"neural rede"') == 0  # frase = ordem
    assert _text_rank(text, "iso-27001") > 0 and _text_rank(text, "xyz") > 0  # hífen e sigla
    assert _text_rank(text, "rede -profunda") == 0 and _text_rank(text, "rede -inexistente") > 0
    assert _text_rank(text, "REDE") > 0  # sem diferença de caixa
    for no_match in ("", "   ", "()<->!&|", '"frase sem fechar', "'; DROP TABLE users; --", "inexistente"):
        assert _text_rank(text, no_match) == 0


def test_fake_index_writes_are_rolled_back_with_the_transaction():
    from index_support import eligible_document, make_chunks, project_with_source

    async def main():
        async with FakeStore() as store:
            model = await store.register_embedding_model("m", "r")
            project, source = await project_with_source(store, "Rollback")
            request = await store.create_index_request(project.id, "sample", 1)
            document, job = await eligible_document(store, project.id, source.id, "/p/a.pdf")
            run = await store.open_index_run(request.id, document.id, job.id, model.id, "n", 1, 1)
            with pytest.raises(RuntimeError):
                async with store.transaction() as session:
                    await session.add_index_chunks(run.id, make_chunks(1))
                    raise RuntimeError("falha")
            return await store.list_index_chunks(run.id)

    assert asyncio.run(main()) == []
