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
from artigo2md.store.models import (
    ChunkInput,
    CitationInput,
    PageMapEntryRecord,
    PageMapRecord,
    PassageInput,
    QualityRecord,
)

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


async def scenario_chat(store, t: Transcript) -> None:
    """Conversas, mensagens, trechos, ferramentas, citações, propostas e custo (chat-engine, tarefas 2.3 e 2.4)."""
    from decimal import Decimal

    from index_support import MODEL_NAME, MODEL_REVISION, index_document

    model = await store.register_embedding_model(MODEL_NAME, MODEL_REVISION)
    project, source = await project_with_source(store, "Chat")
    archived = await store.create_project("Chat arquivado")
    await store.archive_project(archived.id)
    request = await store.create_index_request(project.id, "full_load", 2)
    doc0, job0 = await eligible_document(store, project.id, source.id, "/pdfs/a.pdf")
    doc1, job1 = await eligible_document(store, project.id, source.id, "/pdfs/b.pdf")
    swap0 = await index_document(store, request.id, doc0.id, job0.id, model.id, 3, prefix="a")
    swap1 = await index_document(store, request.id, doc1.id, job1.id, model.id, 2, prefix="b", nonce="nonce-de-teste-0002")
    chunks0 = [c.id for c in await store.list_index_chunks(swap0.run.id)]
    chunks1 = [c.id for c in await store.list_index_chunks(swap1.run.id)]

    # conversas
    scoped = await t.call("create scoped", store.create_conversation(project.id, "  Sobre redes  "))
    everywhere = await t.call("create all-scope default title", store.create_conversation(None))
    read_only = await t.call("create read_only", store.create_conversation(project.id, "Leitura", "read_only"))
    await t.call("create archived project", store.create_conversation(archived.id, "x"))
    await t.call("create missing project", store.create_conversation(MISSING, "x"))
    await t.call("create bad project id", store.create_conversation(0, "x"))
    await t.call("create empty title", store.create_conversation(project.id, "   "))
    await t.call("create long title", store.create_conversation(project.id, "x" * 201))
    await t.call("create nul title", store.create_conversation(project.id, "a\x00b"))
    await t.call("create bad mode", store.create_conversation(project.id, "t", "admin"))
    await t.call("get conversation", store.get_conversation(scoped.id))
    await t.call("get conversation missing", store.get_conversation(MISSING))
    await t.call("list all", store.list_conversations())
    await t.call("list project", store.list_conversations(project.id))
    await t.call("list project with all scope", store.list_conversations(project.id, include_all_scope=True))
    await t.call("list window", store.list_conversations(limit=1, offset=1))
    await t.call("list bad limit", store.list_conversations(limit=501))
    await t.call("list bad offset", store.list_conversations(offset=-1))

    # mensagens, índice parcial e estados finais
    await t.call("user message", store.add_user_message(scoped.id, "o que é uma rede neural?"))
    await t.call("user message empty", store.add_user_message(scoped.id, "  "))
    await t.call("user message missing conversation", store.add_user_message(MISSING, "oi"))
    first = await t.call("assistant start", store.start_assistant_message(scoped.id, "anthropic", "claude-haiku-5-5"))
    await t.call("assistant start twice", store.start_assistant_message(scoped.id))
    await t.call("assistant start bad provider", store.start_assistant_message(everywhere.id, "openai"))
    await t.call("assistant start bad model", store.start_assistant_message(everywhere.id, "modelo com espaço"))
    await t.call("assistant start missing conversation", store.start_assistant_message(MISSING))
    await t.call("messages while generating", store.list_messages(scoped.id))

    # trechos, vizinho, ferramentas e citações
    user = (await store.list_messages(scoped.id))[0]
    passages = await t.call(
        "record passages",
        store.record_passages(scoped.id, user.id, [PassageInput(chunks0[0]), PassageInput(chunks1[1], outdated=True)]),
    )
    await t.call("record passages reuse ref", store.record_passages(
        scoped.id, user.id, [PassageInput(chunks1[1]), PassageInput(chunks0[2]), PassageInput(chunks0[0])]))
    await t.call("record passages missing chunk", store.record_passages(scoped.id, user.id, [PassageInput(MISSING)]))
    await t.call("record passages bad message", store.record_passages(scoped.id, MISSING, [PassageInput(chunks0[0])]))
    await t.call("record passages bad conversation", store.record_passages(MISSING, user.id, [PassageInput(chunks0[0])]))
    await t.call("record passages bad item", store.record_passages(scoped.id, user.id, [chunks0[0]]))
    await t.call("list passages", store.list_passages(scoped.id))
    await t.call("list passages by ref", store.list_passages(scoped.id, [1, 3]))
    await t.call("passage by ref", store.get_passage_by_ref(scoped.id, 2))
    await t.call("passage by ref missing", store.get_passage_by_ref(scoped.id, 99))
    await t.call("passage by ref zero", store.get_passage_by_ref(scoped.id, 0))
    await t.call("neighbor next", store.get_neighbor_chunk(swap0.run.id, 0, "next"))
    await t.call("neighbor previous", store.get_neighbor_chunk(swap0.run.id, 1, "previous"))
    await t.call("neighbor before first", store.get_neighbor_chunk(swap0.run.id, 0, "previous"))
    await t.call("neighbor after last", store.get_neighbor_chunk(swap0.run.id, 2, "next"))
    await t.call("neighbor bad direction", store.get_neighbor_chunk(swap0.run.id, 0, "around"))
    await t.call("neighbor missing run", store.get_neighbor_chunk(MISSING, 0, "next"))
    await t.call("tool ok", store.record_tool_call(
        first.id, 1, "call-1", "get_collection_stats", {}, "ok", {"index": {"counts": {"indexed": 2}}}))
    await t.call("tool invalid arguments", store.record_tool_call(
        first.id, 1, "call-2", "search_passages", {"limit": "muitos"}, "invalid_arguments", {"error": "x"}))
    await t.call("tool unknown without result", store.record_tool_call(
        first.id, 2, "call-3", "delete_everything", {"x": "a\x00b"}, "unknown_tool"))
    await t.call("tool bad round", store.record_tool_call(first.id, 0, "c", "n", {}, "ok"))
    await t.call("tool bad outcome", store.record_tool_call(first.id, 1, "c", "n", {}, "fine"))
    await t.call("tool bad arguments", store.record_tool_call(first.id, 1, "c", "n", [1], "ok"))
    await t.call("tool missing message", store.record_tool_call(MISSING, 1, "c", "n", {}, "ok"))
    await t.call("tool results", store.list_tool_results(scoped.id))
    await t.call("tool results of message", store.list_tool_results(scoped.id, first.id))
    await t.call("tool results other conversation", store.list_tool_results(everywhere.id))
    saved = await t.call("citations", store.record_citations(first.id, [
        CitationInput(1, passages[0].id, "verified", 10, 17), CitationInput(9, None, "unverified", 30, 37)]))
    await t.call("citations again", store.record_citations(first.id, [CitationInput(2, passages[1].id, "verified", 4, 11)]))
    await t.call("citations foreign passage", store.record_citations(first.id, [CitationInput(1, MISSING, "verified", 0, 5)]))
    await t.call("citations missing message", store.record_citations(MISSING, []))
    await t.call("citations bad item", store.record_citations(first.id, ["x"]))
    assert saved is not None

    # fim da resposta, estados finais imutáveis e custo
    await t.call("finish", store.finish_assistant_message(
        first.id, status="incomplete", content="Resposta [ref:2] parcial", status_reason="max_tokens",
        finish_reason="max_tokens", usage=[{"completeness": "complete", "input_tokens": 5, "output_tokens": 7}],
        cost_status="computed", cost_amount_usd=Decimal("0.0012"), cost_calls=[{"status": "computed"}],
        annotations={"citations": [], "numbers": []}, notices=[{"code": "history_trimmed", "message": "m"}],
        tool_rounds=2))
    await t.call("finish again", store.finish_assistant_message(first.id, status="completed", content="outra"))
    await t.call("finish missing", store.finish_assistant_message(MISSING, status="completed", content="x"))
    await t.call("finish user message", store.finish_assistant_message(user.id, status="completed", content="x"))
    await t.call("finish bad status", store.finish_assistant_message(first.id, status="generating", content="x"))
    second = await t.call("assistant start after final", store.start_assistant_message(scoped.id, "ollama", "llama3.2:3b"))
    await t.call("finish completed empty", store.finish_assistant_message(second.id, status="completed", content=""))
    await t.call("finish cost without status", store.finish_assistant_message(
        second.id, status="completed", content="r", cost_amount_usd=1))
    await t.call("finish bad amount", store.finish_assistant_message(
        second.id, status="completed", content="r", cost_status="computed", cost_amount_usd="abc"))
    await t.call("finish negative amount", store.finish_assistant_message(
        second.id, status="completed", content="r", cost_status="computed", cost_amount_usd="-1"))
    await t.call("finish local zero", store.finish_assistant_message(
        second.id, status="completed", content="r", cost_status="local_zero", cost_amount_usd=0))
    third = await store.start_assistant_message(scoped.id)
    await t.call("finish unknown cost", store.finish_assistant_message(
        third.id, status="error", content="", status_reason="provider_error", error_message="falha",
        cost_status="unknown"))
    fourth = await store.start_assistant_message(scoped.id)
    await t.call("finish unavailable cost", store.finish_assistant_message(
        fourth.id, status="interrupted", content="par", cost_status="unavailable"))
    await t.call("messages", store.list_messages(scoped.id))
    await t.call("messages window", store.list_messages(scoped.id, limit=2, offset=1))
    await t.call("messages beyond the end", store.list_messages(scoped.id, offset=50))
    await t.call("messages missing conversation", store.list_messages(MISSING))
    await t.call("message", store.get_message(first.id))
    await t.call("message missing", store.get_message(MISSING))
    await t.call("cost totals", store.conversation_cost_totals(scoped.id))
    await t.call("cost totals empty", store.conversation_cost_totals(read_only.id))
    await t.call("cost totals missing", store.conversation_cost_totals(MISSING))

    # propostas
    await store.add_user_message(read_only.id, "converta tudo")
    ro_answer = await store.start_assistant_message(read_only.id)
    proposal = await t.call("proposal", store.create_proposal(
        read_only.id, ro_answer.id, "convert", doc0.id, "a.pdf", project.id, "  converter  ", "docling"))
    await t.call("proposal reprocess default engine", store.create_proposal(
        read_only.id, ro_answer.id, "reprocess", doc1.id, "b.pdf", project.id, "melhorar"))
    await t.call("proposal bad kind", store.create_proposal(read_only.id, ro_answer.id, "delete", doc0.id, "a", project.id, "r"))
    await t.call("proposal bad engine", store.create_proposal(
        read_only.id, ro_answer.id, "convert", doc0.id, "a", project.id, "r", "gpt"))
    await t.call("proposal long reason", store.create_proposal(
        read_only.id, ro_answer.id, "convert", doc0.id, "a", project.id, "x" * 501))
    await t.call("proposal message of another conversation", store.create_proposal(
        scoped.id, ro_answer.id, "convert", doc0.id, "a", project.id, "r"))
    await t.call("proposal missing message", store.create_proposal(
        read_only.id, MISSING, "convert", doc0.id, "a", project.id, "r"))
    await t.call("get proposal", store.get_proposal(read_only.id, proposal.id))
    await t.call("get proposal other conversation", store.get_proposal(scoped.id, proposal.id))
    await t.call("decline", store.decline_proposal(read_only.id, proposal.id))
    await t.call("decline again", store.decline_proposal(read_only.id, proposal.id))
    await t.call("decline missing", store.decline_proposal(read_only.id, MISSING))
    await t.call("list proposals", store.list_proposals(read_only.id))
    await t.call("list proposals of message", store.list_proposals(read_only.id, ro_answer.id))
    await t.call("list proposals empty", store.list_proposals(scoped.id))

    # recuperação de geração órfã
    live_conv = await store.create_conversation(None, "viva")
    dead_conv = await store.create_conversation(None, "órfã")
    live = await store.start_assistant_message(live_conv.id)
    await store.start_assistant_message(dead_conv.id)
    await t.call("interrupt stale", store.interrupt_stale_generations([live.id]))
    await t.call("interrupt stale again", store.interrupt_stale_generations([live.id]))
    await t.call("interrupt bad id", store.interrupt_stale_generations([0]))
    await t.call("start after recovery", store.start_assistant_message(dead_conv.id))

    # projeto excluído: conversas do escopo somem, as de "todos" ficam
    e_user = await store.add_user_message(everywhere.id, "pergunta")
    await store.record_passages(everywhere.id, e_user.id, [PassageInput(chunks0[1])])
    await t.call("delete project", store.delete_project(project.id))
    await t.call("scoped gone", store.get_conversation(scoped.id))
    await t.call("all-scope kept", store.get_conversation(everywhere.id))
    await t.call("passage state deleted", store.list_passages(everywhere.id))
    await t.call("scoped messages gone", store.list_messages(scoped.id))
    await t.call("delete conversation", store.delete_conversation(everywhere.id))
    await t.call("delete conversation again", store.delete_conversation(everywhere.id))
    await t.call("passages gone", store.list_passages(everywhere.id))


async def scenario_confirm_proposal(store, t: Transcript) -> None:
    """`confirm_proposal` (chat-engine, tarefa 4.2): transações, idempotência, revalidação e recusas."""
    project, source = await project_with_source(store, "Confirmação A")
    other, other_source = await project_with_source(store, "Confirmação B")
    closing, closing_source = await project_with_source(store, "Confirmação C")
    plain, _ = await store.add_document(project.id, source.id, "/pdfs/a.pdf")
    second, _ = await store.add_document(project.id, source.id, "/pdfs/b.pdf")
    third, _ = await store.add_document(project.id, source.id, "/pdfs/c.pdf")
    foreign, _ = await store.add_document(other.id, other_source.id, "/pdfs/f.pdf")
    late, _ = await store.add_document(closing.id, closing_source.id, "/pdfs/z.pdf")

    scoped = await store.create_conversation(project.id, "do projeto")
    read_only = await store.create_conversation(project.id, "só leitura", "read_only")
    everywhere = await store.create_conversation(None, "todos")
    for conversation in (scoped, read_only, everywhere):
        await store.add_user_message(conversation.id, "pergunta")
    answer = await store.start_assistant_message(scoped.id)
    ro_answer = await store.start_assistant_message(read_only.id)
    all_answer = await store.start_assistant_message(everywhere.id)

    async def propose(conversation, message, document, kind="convert", engine="auto", project_id=None):
        return await store.create_proposal(
            conversation.id, message.id, kind, document.id if document else MISSING, "doc.pdf",
            project_id or (document.project_id if document else project.id), "motivo", engine)

    # sucesso, repetição idempotente e recusas de estado
    ok = await propose(scoped, answer, plain, engine="docling")
    await t.call("confirm", store.confirm_proposal(scoped.id, ok.id))
    await t.call("confirm again", store.confirm_proposal(scoped.id, ok.id))
    await t.call("decline confirmed", store.decline_proposal(scoped.id, ok.id))
    await t.call("get confirmed", store.get_proposal(scoped.id, ok.id))
    await t.call("jobs after confirm", store.list_documents(project.id))

    # documento com job ativo: a proposta vai a `failed` sem criar outro job
    busy = await propose(scoped, answer, plain)
    await t.call("confirm busy", store.confirm_proposal(scoped.id, busy.id))
    await t.call("confirm failed", store.confirm_proposal(scoped.id, busy.id))
    await t.call("decline failed", store.decline_proposal(scoped.id, busy.id))

    # recusada, outra conversa, inexistente e conversa só de leitura
    declined = await propose(scoped, answer, second)
    await store.decline_proposal(scoped.id, declined.id)
    await t.call("confirm declined", store.confirm_proposal(scoped.id, declined.id))
    await t.call("confirm other conversation", store.confirm_proposal(everywhere.id, declined.id))
    await t.call("confirm missing", store.confirm_proposal(scoped.id, MISSING))
    await t.call("confirm bad id", store.confirm_proposal(scoped.id, 0))
    blocked = await propose(read_only, ro_answer, second)
    await t.call("confirm read only", store.confirm_proposal(read_only.id, blocked.id))
    await t.call("still pending after read only", store.get_proposal(read_only.id, blocked.id))

    # revalidação: documento removido, fora do escopo e projeto arquivado
    foreign_proposal = await propose(scoped, answer, foreign)
    await t.call("confirm out of scope", store.confirm_proposal(scoped.id, foreign_proposal.id))
    ghost = await propose(scoped, answer, None, kind="reprocess", engine="markitdown")
    await t.call("confirm missing document", store.confirm_proposal(scoped.id, ghost.id))
    archived_proposal = await propose(everywhere, all_answer, late)
    await store.archive_project(closing.id)
    await t.call("confirm archived project", store.confirm_proposal(everywhere.id, archived_proposal.id))

    # escopo "todos": projeto ativo confirma
    anywhere = await propose(everywhere, all_answer, third, kind="reprocess", engine="mineru")
    await t.call("confirm all scope", store.confirm_proposal(everywhere.id, anywhere.id))
    await t.call("list proposals", store.list_proposals(scoped.id))
    await t.call("list proposals all scope", store.list_proposals(everywhere.id))


async def scenario_gateway(store, t: Transcript) -> None:
    """Tokens, escopo, conversas externas, uso derivado e registros de acesso (chat-gateway, tarefas 2.3 e 2.4)."""
    from datetime import timedelta, timezone
    from decimal import Decimal

    soon = datetime.now(timezone.utc) + timedelta(days=1)
    hash_a, hash_b, hash_c = b"\x01" * 32, b"\x02" * 32, b"\x03" * 32
    p1 = await store.create_project("Gateway 1")
    p2 = await store.create_project("Gateway 2")
    p3 = await store.create_project("Gateway 3")
    archived = await store.create_project("Gateway arquivado")
    await store.archive_project(archived.id)

    # emissão: validações, escopo e unicidade do hash
    await t.call("issue empty scope", store.create_gateway_token("A", hash_a, "5", soon, []))
    await t.call("issue repeated scope", store.create_gateway_token("A", hash_a, "5", soon, [p1.id, p1.id]))
    await t.call("issue scope not a list", store.create_gateway_token("A", hash_a, "5", soon, "12"))
    await t.call("issue bad project id", store.create_gateway_token("A", hash_a, "5", soon, [0]))
    await t.call("issue missing project", store.create_gateway_token("A", hash_a, "5", soon, [p1.id, MISSING]))
    await t.call("issue archived project", store.create_gateway_token("A", hash_a, "5", soon, [p1.id, archived.id]))
    await t.call("issue empty label", store.create_gateway_token("   ", hash_a, "5", soon, [p1.id]))
    await t.call("issue long label", store.create_gateway_token("x" * 201, hash_a, "5", soon, [p1.id]))
    await t.call("issue nul label", store.create_gateway_token("a\x00b", hash_a, "5", soon, [p1.id]))
    await t.call("issue short hash", store.create_gateway_token("A", b"\x01" * 31, "5", soon, [p1.id]))
    await t.call("issue text hash", store.create_gateway_token("A", "abc", "5", soon, [p1.id]))
    await t.call("issue zero cap", store.create_gateway_token("A", hash_a, "0", soon, [p1.id]))
    await t.call("issue negative cap", store.create_gateway_token("A", hash_a, "-1", soon, [p1.id]))
    await t.call("issue nan cap", store.create_gateway_token("A", hash_a, "NaN", soon, [p1.id]))
    await t.call("issue float cap", store.create_gateway_token("A", hash_a, 1.5, soon, [p1.id]))
    await t.call("issue past expiry", store.create_gateway_token("A", hash_a, "5", datetime(2020, 1, 1, tzinfo=timezone.utc), [p1.id]))
    await t.call("issue naive expiry", store.create_gateway_token("A", hash_a, "5", datetime(2099, 1, 1), [p1.id]))
    a = await t.call("issue a", store.create_gateway_token("  Cliente A  ", hash_a, "5.25", soon, [p2.id, p1.id]))
    await t.call("issue duplicate hash", store.create_gateway_token("A2", hash_a, "1", soon, [p1.id]))
    b = await t.call("issue b", store.create_gateway_token("Cliente B", hash_b, Decimal("0.000001"), soon, [p3.id]))
    await t.call("get a", store.get_gateway_token(a.id))
    await t.call("get missing", store.get_gateway_token(MISSING))
    await t.call("find a", store.find_gateway_token_by_hash(hash_a))
    await t.call("find unknown", store.find_gateway_token_by_hash(hash_c))
    await t.call("find bad hash", store.find_gateway_token_by_hash(b"curto"))
    await t.call("list tokens", store.list_gateway_tokens())
    await t.call("list tokens window", store.list_gateway_tokens(limit=1, offset=1))
    await t.call("list tokens bad limit", store.list_gateway_tokens(limit=501))
    await t.call("list tokens bad offset", store.list_gateway_tokens(offset=-1))
    await t.call("touch a", store.touch_gateway_token(a.id))
    await t.call("touch missing", store.touch_gateway_token(MISSING))
    await t.call("get a after touch", store.get_gateway_token(a.id))

    # conversas externas: só do escopo do token, sempre read_only, isoladas por token
    c1 = await t.call("conversation p1", store.create_gateway_conversation(a.id, p1.id, "  Externa  "))
    await t.call("conversation default title", store.create_gateway_conversation(a.id, p2.id))
    await t.call("conversation out of scope", store.create_gateway_conversation(a.id, p3.id))
    await t.call("conversation missing project", store.create_gateway_conversation(a.id, MISSING))
    await t.call("conversation missing token", store.create_gateway_conversation(MISSING, p1.id))
    await t.call("conversation bad title", store.create_gateway_conversation(a.id, p1.id, "x" * 201))
    own = await t.call("conversation of b", store.create_gateway_conversation(b.id, p3.id, "Do B"))
    app_conv = await t.call("app conversation", store.create_conversation(p1.id, "Do app"))
    await t.call("get own", store.get_gateway_conversation(a.id, c1.id))
    await t.call("get of another token", store.get_gateway_conversation(a.id, own.id))
    await t.call("get of the app", store.get_gateway_conversation(a.id, app_conv.id))
    await t.call("get missing conversation", store.get_gateway_conversation(a.id, MISSING))
    await t.call("app get shows the token", store.get_conversation(c1.id))
    await t.call("app get of app conversation", store.get_conversation(app_conv.id))
    await t.call("app list marks external", store.list_conversations(limit=10))

    # uso derivado: soma só `computed`; unknown/unavailable contam como sem custo; local_zero à parte
    async def answer(conversation_id, status, **cost):
        message = await store.start_assistant_message(conversation_id)
        await store.finish_assistant_message(message.id, status="completed", content="r", **({"cost_status": status} | cost))
        return message

    await t.call("usage empty", store.get_gateway_usage(a.id))
    await store.add_user_message(c1.id, "pergunta")
    first = await answer(c1.id, "computed", cost_amount_usd="0.5")
    await answer(c1.id, "computed", cost_amount_usd="0.25")
    await answer(c1.id, "unknown")
    await answer(c1.id, "unavailable")
    await answer(c1.id, "local_zero", cost_amount_usd=0)
    await answer(own.id, "computed", cost_amount_usd="9")
    await answer(app_conv.id, "computed", cost_amount_usd="7")  # conversa do app nunca entra no uso do token
    pending = await store.start_assistant_message(c1.id)
    await t.call("usage a", store.get_gateway_usage(a.id))
    await t.call("usage b", store.get_gateway_usage(b.id))
    await t.call("usage missing", store.get_gateway_usage(MISSING))
    await t.call("usages", store.list_gateway_usages([b.id, a.id, MISSING, a.id]))
    await t.call("usages none", store.list_gateway_usages([]))
    await t.call("generations a", store.list_gateway_generations(a.id))
    await store.finish_assistant_message(pending.id, status="interrupted", content="", cost_status="unavailable")
    await t.call("generations a after finish", store.list_gateway_generations(a.id))
    await t.call("usage a after finish", store.get_gateway_usage(a.id))
    await t.call("delete conversation of a", store.delete_conversation(c1.id))
    await t.call("usage a after delete", store.get_gateway_usage(a.id))
    await t.call("get deleted", store.get_gateway_conversation(a.id, c1.id))
    assert first.id > 0

    # registros de acesso
    await t.call("access of a", store.record_gateway_access(
        method="POST", route="/v1/conversations/{conversation_id}/messages", status=200, outcome="accepted",
        source="api", token_id=a.id, origin="203.0.113.7"))
    await t.call("access of a, invalid origin", store.record_gateway_access(
        method="GET", route="/v1/conversations/{conversation_id}", status=404, outcome="not_found", source="api",
        token_id=a.id, origin="isto não é ip"))
    await t.call("access of a, ipv6", store.record_gateway_access(
        method="OPTIONS", route="unmatched", status=403, outcome="origin_not_allowed", source="gateway",
        token_id=a.id, origin="::1"))
    await t.call("access of missing token", store.record_gateway_access(
        method="GET", route="x", status=200, outcome="accepted", source="api", token_id=MISSING))
    await t.call("access bad method", store.record_gateway_access(method="TRACE", route="x", status=200, outcome="accepted", source="api", token_id=a.id))
    await t.call("access bad outcome", store.record_gateway_access(method="GET", route="x", status=200, outcome="ok", source="api", token_id=a.id))
    await t.call("access bad source", store.record_gateway_access(method="GET", route="x", status=200, outcome="accepted", source="app", token_id=a.id))
    await t.call("access bad status", store.record_gateway_access(method="GET", route="x", status=99, outcome="accepted", source="api", token_id=a.id))
    await t.call("access bad occurrences", store.record_gateway_access(method="GET", route="x", status=200, outcome="accepted", source="api", token_id=a.id, occurrences=0))
    await t.call("access empty route", store.record_gateway_access(method="GET", route=" ", status=200, outcome="accepted", source="api", token_id=a.id))
    await t.call("access without cap", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway"))
    await t.call("access bad window", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway",
        unattributed_cap=3, coalesce_window=timedelta(0)))
    window = timedelta(seconds=60)
    for index in range(2):  # mesma origem e mesmo outcome na janela: uma linha só, occurrences soma
        await t.call(f"access unattributed {index}", store.record_gateway_access(
            method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway",
            origin="198.51.100.1", coalesce_window=window, unattributed_cap=3))
    await t.call("access unattributed aggregate", store.record_gateway_access(
        method="POST", route="unmatched", status=429, outcome="origin_blocked", source="gateway",
        origin="198.51.100.1", occurrences=40, coalesce_window=window, unattributed_cap=3))
    await t.call("access unattributed other origin", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway",
        origin="198.51.100.2", coalesce_window=window, unattributed_cap=3))
    await t.call("access unattributed no origin", store.record_gateway_access(
        method="GET", route="unmatched", status=401, outcome="token_invalid", source="gateway",
        coalesce_window=window, unattributed_cap=3))
    await t.call("access unattributed over the cap", store.record_gateway_access(
        method="GET", route="unmatched", status=401, outcome="token_invalid", source="gateway",
        origin="198.51.100.3", coalesce_window=window, unattributed_cap=3))
    await t.call("access unattributed no window", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway",
        origin="198.51.100.2", unattributed_cap=3))
    await t.call("list records of a", store.list_gateway_access_records(a.id))
    await t.call("list records window", store.list_gateway_access_records(a.id, limit=1, offset=1))
    await t.call("list records of b", store.list_gateway_access_records(b.id))
    await t.call("list records missing", store.list_gateway_access_records(MISSING))
    await t.call("list records bad limit", store.list_gateway_access_records(a.id, limit=0))
    # `occurred_at` informado (lote relatado pelo gateway): vale o instante dado; sem fuso é recusado
    stamp = datetime(2026, 1, 2, 3, 4, 5, tzinfo=timezone.utc)
    await t.call("record with occurred_at", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway", origin="203.0.113.5",
        occurred_at=stamp))
    await t.call("record naive occurred_at", store.record_gateway_access(
        method="GET", route="unmatched", status=404, outcome="route_not_found", source="gateway",
        occurred_at=datetime(2026, 1, 2, 3, 4, 5)))
    await t.call("delete records of a", store.delete_gateway_access_records(a.id))
    await t.call("delete records of a again", store.delete_gateway_access_records(a.id))
    await t.call("delete records missing", store.delete_gateway_access_records(MISSING))
    await t.call("token a kept after deleting records", store.get_gateway_token(a.id))

    # revogação: idempotente, nunca volta a nulo; revoga-todos só pega os ativos
    first_revoke = await t.call("revoke a", store.revoke_gateway_token(a.id))
    again = await t.call("revoke a again", store.revoke_gateway_token(a.id))
    assert first_revoke.revoked_at == again.revoked_at
    await t.call("revoke missing", store.revoke_gateway_token(MISSING))
    c = await t.call("issue c", store.create_gateway_token("Cliente C", hash_c, "1", soon, [p1.id]))
    await t.call("revoke all", store.revoke_all_gateway_tokens())
    await t.call("revoke all again", store.revoke_all_gateway_tokens())
    await t.call("list after revoke all", store.list_gateway_tokens())
    await t.call("find revoked", store.find_gateway_token_by_hash(hash_c))
    assert c.id > b.id

    # projeto excluído sai do escopo (cascata), o token fica; a conversa externa vai junto
    await t.call("delete project of b", store.delete_project(p3.id))
    await t.call("b after project delete", store.get_gateway_token(b.id))
    await t.call("b conversation gone", store.get_gateway_conversation(b.id, own.id))
    await t.call("usage b after project delete", store.get_gateway_usage(b.id))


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
    scenario_chat,
    scenario_confirm_proposal,
    scenario_gateway,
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
