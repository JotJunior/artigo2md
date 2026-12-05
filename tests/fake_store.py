"""Repositório falso em memória com a mesma interface pública de `artigo2md.store.Store` (tarefa 4.3, FR-034).

Serve aos testes da API sem Docker nem Postgres. Reproduz as exceções, as transições de job, a unicidade de nome
entre projetos ativos, um job ativo por documento, os eventos de histórico e a atomicidade de `transaction()`
(um erro desfaz tudo o que a transação gravou). A validação de entrada reaproveita as funções do repositório
real (`_text`, `_id`, `_choice`, `name_key`), de modo que mensagens e recusas coincidem; o teste de paridade
(`tests/test_fake_store_parity.py`) roda os mesmos cenários contra este fake e, com `ARTIGO2MD_DB_TESTS=1`,
contra o banco real.

As sequências de id não são desfeitas por rollback nem por INSERT recusado (como as do Postgres), então os ids
coincidem com os do banco real em cenários com recusas. Não acessa disco, rede nem relógio externo: o relógio interno avança 1 µs por leitura, o que dá a ordem estável
de `(occurred_at, id)` que o banco real garante com `clock_timestamp()`.
"""
from __future__ import annotations

import contextlib
import math
import re
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any

from artigo2md.store import errors
from artigo2md.store.models import (
    ASSISTANT_PROVIDERS,
    DEFAULT_ASSISTANT_PROVIDER,
    DEFAULT_REMOTE_MODEL,
    EMBEDDING_DIMENSION,
    EVENT_TYPES,
    INDEX_DOCUMENT_STATES,
    INDEX_ORIGINS,
    INDEX_REMOVAL_OPERATIONS,
    INDEX_REQUEST_KINDS,
    REMOVAL_OPERATIONS,
    NOT_PROCESSED,
    REQUESTED_ENGINES,
    SOURCE_KINDS,
    SOURCE_MODES,
    AbsentSync,
    ArchiveOutcome,
    AssistantSettings,
    Attempt,
    ChunkInput,
    Document,
    DocumentStatus,
    EmbeddingModel,
    HistoryEvent,
    IndexChunk,
    IndexClearOutcome,
    IndexDocument,
    IndexDocumentState,
    IndexRemoval,
    IndexRemovalConfirmation,
    IndexRemovalOutcome,
    IndexRemovalScope,
    IndexRequest,
    IndexRequestMeasures,
    IndexRequestProgress,
    IndexSampleFact,
    IndexRun,
    IndexScope,
    IndexSettings,
    IndexStatus,
    IndexSwap,
    Job,
    PageMapRecord,
    NoticeAcceptance,
    Project,
    ProjectDeletionAudit,
    QualityRecord,
    Result,
    ResultSummary,
    Source,
    TextHit,
    VectorHit,
    VectorWriteOutcome,
    is_test_database_name,
)
from artigo2md.store.repository import (
    _OPERATIONS,
    _TRANSITIONS,
    INDEX_CANDIDATES,
    MAX_EVENTS_PAGE,
    MAX_INDEX_DOCUMENTS_PAGE,
    INDEX_SCOPE_NAME_NOT_TEST,
    INDEX_SCOPE_NOT_TEST,
    INDEX_SCOPE_UNREADABLE,
    MAX_UNPUBLISHED_PAGE,
    PAGE_MAP_STORE_FAILED_WARNING,
    REMOVAL_LABELS,
    _candidate_limit,
    _search_document_ids,
    _statement_timeout,
    _check_page_map_record,
    _choice,
    _count,
    _id,
    _index_query,
    _removal_args,
    _text,
    _version,
    index_status_from_states,
    name_key,
    vector_text,
)

_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class _StoredChunk:
    """Trecho gravado com o texto normalizado e o vetor (`None` até o lote chegar)."""

    chunk: IndexChunk
    search_text: str
    embedding: tuple[float, ...] | None


def _words(text: str) -> list[str]:
    """Palavras minúsculas (letras e dígitos): hífens e pontuação separam, como as partes de `iso-27001`."""
    return re.findall(r"[^\W_]+", text.casefold())


def _contains_phrase(words: list[str], phrase: list[str]) -> bool:
    size = len(phrase)
    return size > 0 and any(words[i : i + size] == phrase for i in range(len(words) - size + 1))


def _text_rank(search_text: str, query: str) -> float:
    """Aproximação de `websearch_to_tsquery('simple')`: AND de termos, `"frases"` e `-termo`. `0.0` = não casa.

    O valor devolvido é só a contagem de ocorrências dos termos (o banco usa `ts_rank_cd`): serve de desempate
    estável, não de comparação com a relevância real.
    """
    words = _words(search_text)
    wanted: list[list[str]] = []
    excluded: list[list[str]] = []
    for quoted, negated, bare in re.findall(r'"([^"]*)"|(-)?([^\s"]+)', query):
        parts = _words(quoted if quoted else bare)
        if not parts:
            continue
        (excluded if negated and not quoted else wanted).append(parts)
    if not wanted or any(_contains_phrase(words, phrase) for phrase in excluded):
        return 0.0
    if not all(_contains_phrase(words, phrase) for phrase in wanted):
        return 0.0
    return float(sum(words[i : i + len(p)] == p for p in wanted for i in range(len(words) - len(p) + 1)))


def _cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Distância de cosseno (`1 - cos`); vetor nulo dá `nan`, como o operador `<=>` do pgvector."""
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    if norm == 0.0:
        return math.nan
    return 1.0 - sum(x * y for x, y in zip(a, b, strict=True)) / norm


class _State:
    """Tabelas em memória; `snapshot()` desta classe é o ponto de retorno da transação."""

    def __init__(self) -> None:
        self.clock = 0
        self.ids = {
            "project": 0, "source": 0, "document": 0, "job": 0, "attempt": 0, "event": 0, "notice": 0,
            "embedding_model": 0, "index_request": 0, "index_run": 0, "chunk": 0,
            "removal_confirmation": 0, "index_removal": 0, "deletion_audit": 0,
        }
        self.projects: dict[int, Project] = {}
        self.name_keys: dict[int, str] = {}
        self.sources: dict[int, Source] = {}
        self.documents: dict[int, Document] = {}
        self.jobs: dict[int, Job] = {}
        self.attempts: dict[int, Attempt] = {}
        self.results: dict[int, Result] = {}
        self.fail_page_map_write = False  # teste: simula o banco recusando a gravação do mapa
        self.events: list[HistoryEvent] = []
        self.assistant_settings: AssistantSettings | None = None
        self.notice_acceptances: dict[int, NoticeAcceptance] = {}
        self.embedding_models: dict[int, EmbeddingModel] = {}
        self.index_requests: dict[int, IndexRequest] = {}
        self.index_settings: dict[int, IndexSettings] = {}
        self.index_runs: dict[int, IndexRun] = {}
        self.chunks: dict[int, _StoredChunk] = {}
        self.index_documents: dict[int, IndexDocument] = {}
        self.removal_confirmations: dict[int, IndexRemovalConfirmation] = {}
        self.index_removals: dict[int, IndexRemoval] = {}
        self.deletion_audit: list[ProjectDeletionAudit] = []  # sem FK: sobrevive à exclusão do projeto
        # Marca do índice (FR-033): `None` = linha ausente; qualquer valor fora de ('real', 'test') = ilegível.
        self.database_name = "artigo2md_test_0000000000000000"
        self.index_scope: str | None = "real"
        self.index_scope_marked_at = _EPOCH

    def snapshot(self) -> "_State":
        """Ponto de retorno da transação: copia só os contêineres (os registros são `frozen`, logo imutáveis), o que
        mantém a transação O(contêineres) e não O(registros) — necessário para lotes de milhares de documentos."""
        copy_ = _State.__new__(_State)
        for name, value in vars(self).items():
            setattr(copy_, name, value.copy() if isinstance(value, (dict, list)) else value)
        return copy_

    def now(self) -> datetime:
        self.clock += 1
        return _EPOCH + timedelta(microseconds=self.clock)

    def next_id(self, table: str) -> int:
        self.ids[table] += 1
        return self.ids[table]


class FakeStoreSession:
    """Mesmas operações de `StoreSession`, sobre o estado em memória."""

    def __init__(self, state: _State) -> None:
        self._s = state

    # -- Eventos --

    def _emit(
        self, project_id: int, event_type: str, message: str, *, document_id: int | None = None,
        job_id: int | None = None,
    ) -> HistoryEvent:
        event = HistoryEvent(
            id=self._s.next_id("event"), project_id=project_id, document_id=document_id, job_id=job_id,
            event_type=event_type, occurred_at=self._s.now(), message=message,
        )
        self._s.events.append(event)
        return event

    # -- Projetos --

    def _active_key_owner(self, key: str, *, except_id: int | None = None) -> int | None:
        for project_id, project in self._s.projects.items():
            if project.status == "active" and project_id != except_id and self._s.name_keys[project_id] == key:
                return project_id
        return None

    def _project(self, project_id: int) -> Project:
        project = self._s.projects.get(project_id)
        if project is None:
            raise errors.ProjectNotFoundError("Projeto não encontrado.")
        return project

    async def create_project(self, name: str) -> Project:
        clean = _text(name, "name").strip()
        key = name_key(clean)
        if self._active_key_owner(key) is not None:
            self._s.next_id("project")  # INSERT ... ON CONFLICT DO NOTHING consome o valor da sequência
            raise errors.ProjectNameTakenError("Já existe um projeto ativo com esse nome.")
        now = self._s.now()
        project = Project(
            id=self._s.next_id("project"), name=clean, status="active", created_at=now, updated_at=now
        )
        self._s.projects[project.id] = project
        self._s.name_keys[project.id] = key
        self._emit(project.id, "project_created", "Projeto criado.")
        return project

    async def get_project(self, project_id: int) -> Project:
        return self._project(_id(project_id, "project_id"))

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        projects = [p for p in self._s.projects.values() if include_archived or p.status == "active"]
        return sorted(projects, key=lambda p: (p.created_at, p.id))

    def _cancel_open_jobs(self, project_id: int) -> list[tuple[int, int]]:
        cancelled = []
        for job in list(self._s.jobs.values()):
            if job.project_id == project_id and job.status in ("pending", "running"):
                self._s.jobs[job.id] = replace(job, status="cancelled", finished_at=self._s.now())
                cancelled.append((job.id, job.document_id))
        return sorted(cancelled)

    async def archive_project(self, project_id: int) -> ArchiveOutcome:
        project = self._project(_id(project_id, "project_id"))
        if project.status == "archived":
            raise errors.StoreValidationError("O projeto já está arquivado.")
        project = replace(project, status="archived", updated_at=self._s.now())
        self._s.projects[project.id] = project
        cancelled = self._cancel_open_jobs(project.id)
        for job_id, document_id in cancelled:
            self._emit(
                project.id, "job_cancelled", "Job cancelado porque o projeto foi arquivado.",
                document_id=document_id, job_id=job_id,
            )
        self._emit(project.id, "project_archived", "Projeto arquivado.")
        return ArchiveOutcome(project=project, cancelled_job_ids=tuple(j for j, _ in cancelled))

    async def unarchive_project(self, project_id: int) -> Project:
        project = self._project(_id(project_id, "project_id"))
        if project.status == "active":
            raise errors.StoreValidationError("O projeto já está ativo.")
        if self._active_key_owner(self._s.name_keys[project.id]) is not None:
            raise errors.ProjectNameTakenError("Já existe um projeto ativo com esse nome.")
        project = replace(project, status="active", updated_at=self._s.now())
        self._s.projects[project.id] = project
        self._emit(project.id, "project_unarchived", "Projeto desarquivado.")
        return project

    async def rename_project(self, project_id: int, name: str) -> Project:
        project_id = _id(project_id, "project_id")
        clean = _text(name, "name").strip()
        project = self._project(project_id)
        key = name_key(clean)
        if project.status == "active" and self._active_key_owner(key, except_id=project_id) is not None:
            raise errors.ProjectNameTakenError("Já existe um projeto ativo com esse nome.")
        project = replace(project, name=clean, updated_at=self._s.now())
        self._s.projects[project_id] = project
        self._s.name_keys[project_id] = key
        self._emit(project_id, "project_renamed", "Projeto renomeado.")
        return project

    async def delete_project(self, project_id: int) -> None:
        project = self._project(_id(project_id, "project_id"))
        self._cancel_open_jobs(project.id)
        pid = project.id
        self._s.projects.pop(pid)
        self._s.name_keys.pop(pid)
        job_ids = {j.id for j in self._s.jobs.values() if j.project_id == pid}
        self._s.sources = {k: v for k, v in self._s.sources.items() if v.project_id != pid}
        self._s.documents = {k: v for k, v in self._s.documents.items() if v.project_id != pid}
        self._s.jobs = {k: v for k, v in self._s.jobs.items() if v.project_id != pid}
        self._s.attempts = {k: v for k, v in self._s.attempts.items() if v.job_id not in job_ids}
        self._s.results = {k: v for k, v in self._s.results.items() if k not in job_ids}
        self._s.events = [e for e in self._s.events if e.project_id != pid]
        # Cascata do índice (migração 0005): pedidos, runs, trechos e estado dos documentos do projeto.
        self._s.index_requests = {k: v for k, v in self._s.index_requests.items() if v.project_id != pid}
        self._s.index_settings.pop(pid, None)
        self._s.index_runs = {k: v for k, v in self._s.index_runs.items() if v.project_id != pid}
        self._s.chunks = {k: v for k, v in self._s.chunks.items() if v.chunk.project_id != pid}
        self._s.index_documents = {k: v for k, v in self._s.index_documents.items() if v.project_id != pid}
        self._s.removal_confirmations = {
            k: v for k, v in self._s.removal_confirmations.items() if v.project_id != pid
        }
        self._s.index_removals = {k: v for k, v in self._s.index_removals.items() if v.project_id != pid}

    # -- Fontes e documentos --

    async def add_source(self, project_id: int, kind: str, mode: str, path: str) -> Source:
        project_id = _id(project_id, "project_id")
        _choice(kind, SOURCE_KINDS, "kind")
        _choice(mode, SOURCE_MODES, "mode")
        _text(path, "path")
        if project_id not in self._s.projects:
            self._s.next_id("source")  # o INSERT que viola a chave estrangeira também consome a sequência
        self._project(project_id)
        source = Source(
            id=self._s.next_id("source"), project_id=project_id, kind=kind, mode=mode, path=path,
            created_at=self._s.now(),
        )
        self._s.sources[source.id] = source
        self._emit(project_id, "source_added", "Fonte adicionada.")
        return source

    async def get_source(self, source_id: int) -> Source:
        source = self._s.sources.get(_id(source_id, "source_id"))
        if source is None:
            raise errors.StoreNotFoundError("Fonte não encontrada.")
        return source

    async def list_sources(self, project_id: int) -> list[Source]:
        project_id = _id(project_id, "project_id")
        self._project(project_id)
        return sorted((s for s in self._s.sources.values() if s.project_id == project_id), key=lambda s: s.id)

    async def add_document(self, project_id: int, source_id: int, path: str) -> tuple[Document, bool]:
        project_id = _id(project_id, "project_id")
        source_id = _id(source_id, "source_id")
        _text(path, "path")
        source = self._s.sources.get(source_id)
        if source is None or source.project_id != project_id:
            self._project(project_id)
            raise errors.StoreValidationError("A fonte informada não existe ou não pertence a este projeto.")
        for existing in self._s.documents.values():
            if existing.project_id == project_id and existing.path == path:
                self._s.next_id("document")  # ON CONFLICT DO NOTHING consome o valor da sequência
                return existing, False
        document = Document(
            id=self._s.next_id("document"), project_id=project_id, source_id=source_id, path=path,
            created_at=self._s.now(),
        )
        self._s.documents[document.id] = document
        self._emit(project_id, "document_added", "Documento adicionado.", document_id=document.id)
        return document, True

    async def get_document(self, document_id: int) -> Document:
        document = self._s.documents.get(_id(document_id, "document_id"))
        if document is None:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        return document

    async def list_documents(self, project_id: int) -> list[DocumentStatus]:
        project_id = _id(project_id, "project_id")
        documents = sorted((d for d in self._s.documents.values() if d.project_id == project_id), key=lambda d: d.id)
        if not documents:
            self._project(project_id)
            return []
        statuses = []
        for document in documents:
            jobs = sorted(
                (j for j in self._s.jobs.values() if j.document_id == document.id),
                key=lambda j: (j.requested_at, j.id), reverse=True,
            )
            latest = jobs[0] if jobs else None
            summary = None
            for job in jobs:
                if job.status == "succeeded" and job.id in self._s.results:
                    result = self._s.results[job.id]
                    summary = ResultSummary(
                        job_id=job.id, markdown_path=result.markdown_path, engine=result.engine,
                        score=result.quality.score, accepted=result.quality.accepted, created_at=result.created_at,
                    )
                    break
            statuses.append(
                DocumentStatus(
                    document_id=document.id, project_id=document.project_id, source_id=document.source_id,
                    path=document.path, status=latest.status if latest else NOT_PROCESSED,
                    latest_job_id=latest.id if latest else None,
                    latest_job_requested_at=latest.requested_at if latest else None, last_result=summary,
                )
            )
        return statuses

    # -- Jobs --

    async def create_job(self, document_id: int, requested_engine: str) -> Job:
        document_id = _id(document_id, "document_id")
        _choice(requested_engine, REQUESTED_ENGINES, "requested_engine")
        document = self._s.documents.get(document_id)
        if document is None:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        if any(
            j.document_id == document_id and j.status in ("pending", "running") for j in self._s.jobs.values()
        ):
            self._s.next_id("job")  # ON CONFLICT DO NOTHING consome o valor da sequência
            raise errors.ActiveJobExistsError("O documento já tem um job pendente ou em andamento.")
        job = Job(
            id=self._s.next_id("job"), project_id=document.project_id, document_id=document_id,
            requested_engine=requested_engine, status="pending", requested_at=self._s.now(), started_at=None,
            finished_at=None, error_summary=None, published_at=None,
        )
        self._s.jobs[job.id] = job
        self._emit(job.project_id, "job_created", "Job criado.", document_id=job.document_id, job_id=job.id)
        return job

    def _transition(self, job_id: int, new_status: str, error_summary: str | None = None) -> Job:
        job_id = _id(job_id, "job_id")
        allowed, _assignments = _TRANSITIONS[new_status]
        job = self._s.jobs.get(job_id)
        if job is None:
            raise errors.JobNotFoundError("Job não encontrado.")
        if job.status not in allowed:
            raise errors.InvalidJobTransitionError(
                f"Transição de estado recusada: o job está '{job.status}' e não pode passar para '{new_status}'."
            )
        now = self._s.now()
        fields: dict[str, Any] = {"status": new_status}
        if new_status == "running":
            fields["started_at"] = now
        else:
            fields["finished_at"] = now
        if new_status == "failed":
            fields["error_summary"] = error_summary
        job = replace(job, **fields)
        self._s.jobs[job_id] = job
        return job

    async def get_job(self, job_id: int) -> Job:
        job = self._s.jobs.get(_id(job_id, "job_id"))
        if job is None:
            raise errors.JobNotFoundError("Job não encontrado.")
        return job

    async def list_project_job_ids(self, project_id: int) -> list[int]:
        project_id = _id(project_id, "project_id")
        ids = sorted(j.id for j in self._s.jobs.values() if j.project_id == project_id)
        if not ids:
            self._project(project_id)
        return ids

    async def list_open_jobs(self, project_id: int) -> list[Job]:
        project_id = _id(project_id, "project_id")
        self._project(project_id)
        return sorted(
            (j for j in self._s.jobs.values() if j.project_id == project_id and j.status in ("pending", "running")),
            key=lambda j: j.id,
        )

    async def mark_job_published(self, job_id: int) -> Job:
        job_id = _id(job_id, "job_id")
        job = self._s.jobs.get(job_id)
        if job is None:
            raise errors.JobNotFoundError("Job não encontrado.")
        if job.published_at is None and job.status in ("pending", "running"):
            job = replace(job, published_at=self._s.now())
            self._s.jobs[job_id] = job
        return job

    async def list_unpublished_jobs(self, limit: int = 1000) -> list[Job]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_UNPUBLISHED_PAGE:
            raise errors.StoreValidationError(f"O limite precisa estar entre 1 e {MAX_UNPUBLISHED_PAGE}.")
        jobs = [j for j in self._s.jobs.values() if j.status == "pending" and j.published_at is None]
        return sorted(jobs, key=lambda j: j.id)[:limit]

    async def start_job(self, job_id: int) -> Job:
        job = self._transition(job_id, "running")
        self._emit(job.project_id, "job_started", "Job iniciado.", document_id=job.document_id, job_id=job.id)
        return job

    async def record_attempt(
        self, job_id: int, engine: str, seconds: float, quality: QualityRecord | None = None,
        error: str | None = None,
    ) -> Attempt:
        job_id = _id(job_id, "job_id")
        _text(engine, "engine")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
            raise errors.StoreValidationError("A duração (seconds) da tentativa não pode ser negativa.")
        if quality is not None and not isinstance(quality, QualityRecord):
            raise errors.StoreValidationError("A qualidade da tentativa precisa ser um QualityRecord.")
        if error is not None:
            _text(error, "error", allow_empty=True)
        if quality is None and (error is None or error.strip() == ""):
            raise errors.StoreValidationError("Uma tentativa precisa ter qualidade ou erro.")
        job = self._s.jobs.get(job_id)
        if job is None:
            raise errors.JobNotFoundError("Job não encontrado.")
        if job.status != "running":
            raise errors.InvalidJobTransitionError("Só um job em andamento aceita tentativas.")
        position = 1 + max((a.position for a in self._s.attempts.values() if a.job_id == job_id), default=0)
        attempt = Attempt(
            id=self._s.next_id("attempt"), job_id=job_id, position=position, engine=engine,
            seconds=float(seconds), quality=quality, error=error, created_at=self._s.now(),
        )
        self._s.attempts[attempt.id] = attempt
        self._emit(
            job.project_id, "attempt_recorded", f"Tentativa {position} registrada.",
            document_id=job.document_id, job_id=job_id,
        )
        return attempt

    async def complete_job(
        self, job_id: int, markdown_path: str, engine: str, quality: QualityRecord, message: str,
        page_map: PageMapRecord | None = None,
    ) -> tuple[Job, Result, HistoryEvent]:
        _text(markdown_path, "markdown_path")
        _text(engine, "engine")
        _text(message, "message")
        if not isinstance(quality, QualityRecord):
            raise errors.StoreValidationError("A qualidade do resultado precisa ser um QualityRecord.")
        if page_map is not None:
            _check_page_map_record(page_map)
        job = self._transition(job_id, "succeeded")
        status = None if page_map is None else page_map.status
        warnings = () if page_map is None else tuple(page_map.warnings)
        stored = None
        if page_map is not None and page_map.status == "present":
            # Mesmas recusas do banco (`job_page_maps`): CHECK `0 < ALL (unlocated_pages)`; falha injetável por teste.
            if self._s.fail_page_map_write or any(p <= 0 for p in page_map.unlocated_pages):
                status = "unavailable"
                warnings = (*warnings, PAGE_MAP_STORE_FAILED_WARNING)
            else:
                stored = page_map
        result = Result(
            job_id=job.id, markdown_path=markdown_path, engine=engine, quality=quality, created_at=self._s.now(),
            page_map_status=status, page_map_warnings=warnings, page_map=stored,
        )
        self._s.results[job.id] = result
        event = self._emit(job.project_id, "job_succeeded", message, document_id=job.document_id, job_id=job.id)
        return job, result, event

    async def fail_job(self, job_id: int, error_summary: str, message: str) -> tuple[Job, HistoryEvent]:
        _text(error_summary, "error_summary")
        _text(message, "message")
        job = self._transition(job_id, "failed", error_summary)
        event = self._emit(job.project_id, "job_failed", message, document_id=job.document_id, job_id=job.id)
        return job, event

    async def cancel_job(self, job_id: int, message: str) -> tuple[Job, HistoryEvent]:
        _text(message, "message")
        job = self._transition(job_id, "cancelled")
        event = self._emit(job.project_id, "job_cancelled", message, document_id=job.document_id, job_id=job.id)
        return job, event

    async def get_result(self, job_id: int) -> Result | None:
        job_id = _id(job_id, "job_id")
        if job_id not in self._s.jobs:
            raise errors.JobNotFoundError("Job não encontrado.")
        return self._s.results.get(job_id)

    async def get_document_result(self, document_id: int) -> Result | None:
        document_id = _id(document_id, "document_id")
        if document_id not in self._s.documents:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        done = [
            job for job in self._s.jobs.values()
            if job.document_id == document_id and job.status == "succeeded" and job.id in self._s.results
        ]
        if not done:
            return None
        latest = max(done, key=lambda job: (job.requested_at, job.id))
        return self._s.results[latest.id]

    async def list_attempts(self, job_id: int) -> list[Attempt]:
        job_id = _id(job_id, "job_id")
        if job_id not in self._s.jobs:
            raise errors.JobNotFoundError("Job não encontrado.")
        return sorted((a for a in self._s.attempts.values() if a.job_id == job_id), key=lambda a: a.position)

    # -- Histórico --

    async def add_event(
        self, project_id: int, event_type: str, message: str, document_id: int | None = None,
        job_id: int | None = None,
    ) -> HistoryEvent:
        project_id = _id(project_id, "project_id")
        _choice(event_type, EVENT_TYPES, "event_type")
        _text(message, "message")
        if document_id is not None:
            document_id = _id(document_id, "document_id")
        if job_id is not None:
            job_id = _id(job_id, "job_id")
        self._project(project_id)
        if document_id is not None:
            document = self._s.documents.get(document_id)
            if document is None or document.project_id != project_id:
                raise errors.StoreValidationError("O documento informado não existe ou não pertence a este projeto.")
        if job_id is not None:
            job = self._s.jobs.get(job_id)
            if job is None or job.project_id != project_id:
                raise errors.StoreValidationError("O job informado não existe ou não pertence a este projeto.")
            if document_id is not None and job.document_id != document_id:
                raise errors.StoreValidationError("O job informado não pertence ao documento informado.")
        return self._emit(project_id, event_type, message, document_id=document_id, job_id=job_id)

    async def list_events(
        self, project_id: int | None = None, document_id: int | None = None, limit: int = 100, offset: int = 0
    ) -> list[HistoryEvent]:
        if (project_id is None) == (document_id is None):
            raise errors.StoreValidationError("Informe exatamente um filtro: project_id ou document_id.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_EVENTS_PAGE:
            raise errors.StoreValidationError(f"O limite precisa estar entre 1 e {MAX_EVENTS_PAGE}.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise errors.StoreValidationError("O deslocamento (offset) não pode ser negativo.")
        if project_id is not None:
            wanted = _id(project_id, "project_id")
            events = [e for e in self._s.events if e.project_id == wanted]
        else:
            wanted = _id(document_id, "document_id")
            events = [e for e in self._s.events if e.document_id == wanted]
        events.sort(key=lambda e: (e.occurred_at, e.id))
        return events[offset : offset + limit]

    # -- Assistente (migração 0004) --

    async def get_assistant_settings(self) -> AssistantSettings:
        if self._s.assistant_settings is None:
            return AssistantSettings(DEFAULT_ASSISTANT_PROVIDER, DEFAULT_REMOTE_MODEL, None, None)
        return self._s.assistant_settings

    async def save_assistant_settings(
        self, provider: str, remote_model: str, local_model: str | None = None
    ) -> AssistantSettings:
        _choice(provider, ASSISTANT_PROVIDERS, "provider")
        remote = _text(remote_model, "remote_model").strip()
        local = None if local_model is None else _text(local_model, "local_model").strip()
        self._s.assistant_settings = AssistantSettings(provider, remote, local, self._s.now())
        return self._s.assistant_settings

    async def list_notice_acceptances(self) -> list[NoticeAcceptance]:
        return [self._s.notice_acceptances[v] for v in sorted(self._s.notice_acceptances)]

    async def accept_notice(self, notice_version: int) -> NoticeAcceptance:
        version = _version(notice_version)
        new_id = self._s.next_id("notice")  # INSERT ... ON CONFLICT DO NOTHING consome o valor da sequência
        existing = self._s.notice_acceptances.get(version)
        if existing is not None:
            return existing
        acceptance = NoticeAcceptance(new_id, version, self._s.now())
        self._s.notice_acceptances[version] = acceptance
        return acceptance

    # -- Índice de busca (migração 0005, feature document-index, tarefa 4.5) --
    #
    # Mesma semântica do repositório real: troca atômica do ponteiro, idempotência por `ordinal`, categorias e
    # contagens do estado gravado. A busca é uma APROXIMAÇÃO em memória: texto = termos, frases entre aspas e `-termo`
    # sobre palavras minúsculas (sem `ts_rank_cd`); vetor = distância de cosseno exata em float de 64 bits (o
    # pgvector guarda float de 32 bits). Os cenários de paridade só comparam o que as duas implementações garantem.

    async def get_open_index_run(self, document_id: int) -> IndexRun | None:
        document_id = _id(document_id, "document_id")
        for run in self._s.index_runs.values():
            if run.document_id == document_id and run.status in ("pending", "running"):
                return run
        if document_id not in self._s.documents:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        return None

    async def list_open_index_runs(self, project_id: int | None = None) -> list[IndexRun]:
        only = None if project_id is None else _id(project_id, "project_id")
        return sorted(
            (r for r in self._s.index_runs.values()
             if r.status in ("pending", "running") and (only is None or r.project_id == only)),
            key=lambda r: r.id,
        )

    def _index_run(self, run_id: int) -> IndexRun:
        run = self._s.index_runs.get(run_id)
        if run is None:
            raise errors.IndexRunNotFoundError("Execução de indexação não encontrada.")
        return run

    def _index_run_for_write(self, run_id: int) -> IndexRun:
        run = self._index_run(run_id)
        if run.status not in ("pending", "running"):
            raise errors.InvalidIndexRunTransitionError(
                f"A execução de indexação está '{run.status}' e não aceita novas gravações."
            )
        return run

    def _index_run_refusal(self, run_id: int, new_status: str) -> errors.StoreError:
        run = self._s.index_runs.get(run_id)
        if run is None:
            return errors.IndexRunNotFoundError("Execução de indexação não encontrada.")
        return errors.InvalidIndexRunTransitionError(
            f"Transição de estado recusada: a execução está '{run.status}' e não pode passar para '{new_status}'."
        )

    def _drop_run_chunks(self, run_id: int) -> int:
        doomed = [cid for cid, item in self._s.chunks.items() if item.chunk.run_id == run_id]
        for cid in doomed:
            del self._s.chunks[cid]
        return len(doomed)

    # -- Marca do índice: real ou de teste (FR-033) --

    def _read_index_scope(self) -> IndexScope:
        if self._s.index_scope not in ("real", "test"):
            raise errors.IndexScopeError(INDEX_SCOPE_UNREADABLE)
        return IndexScope(scope=self._s.index_scope, marked_at=self._s.index_scope_marked_at)

    async def get_index_scope(self) -> IndexScope:
        return self._read_index_scope()

    async def mark_index_scope_test(self) -> IndexScope:
        if not is_test_database_name(self._s.database_name):
            raise errors.IndexScopeRefusedError(INDEX_SCOPE_NAME_NOT_TEST)
        if self._s.index_scope is None:
            raise errors.IndexScopeError(INDEX_SCOPE_UNREADABLE)
        self._s.index_scope = "test"
        self._s.index_scope_marked_at = self._s.now()
        return self._read_index_scope()

    async def clear_test_index(self) -> IndexClearOutcome:
        scope = self._read_index_scope()
        name_ok = is_test_database_name(self._s.database_name)
        if scope.scope != "test":
            raise errors.IndexScopeRefusedError(INDEX_SCOPE_NOT_TEST)
        if not name_ok:
            raise errors.IndexScopeRefusedError(INDEX_SCOPE_NAME_NOT_TEST.replace("alterado", "apagado"))
        outcome = IndexClearOutcome(
            chunks=len(self._s.chunks), runs=len(self._s.index_runs), documents=len(self._s.index_documents),
            requests=len(self._s.index_requests),
        )
        self._s.chunks = {}
        self._s.index_runs = {}
        self._s.index_documents = {}
        self._s.index_requests = {}
        self._s.index_settings = {}
        self._s.removal_confirmations = {}
        self._s.index_removals = {}
        return outcome

    async def register_embedding_model(
        self, name: str, revision: str, dimension: int = EMBEDDING_DIMENSION
    ) -> EmbeddingModel:
        clean_name = _text(name, "name").strip()
        clean_revision = _text(revision, "revision").strip()
        if isinstance(dimension, bool) or dimension != EMBEDDING_DIMENSION:
            raise errors.StoreValidationError(
                f"A dimensão do modelo precisa ser {EMBEDDING_DIMENSION}; outra dimensão exige migração nova."
            )
        new_id = self._s.next_id("embedding_model")  # INSERT ... ON CONFLICT DO NOTHING consome a sequência
        for existing in self._s.embedding_models.values():
            if existing.name == clean_name and existing.revision == clean_revision:
                return existing
        model = EmbeddingModel(new_id, clean_name, clean_revision, dimension, self._s.now())
        self._s.embedding_models[new_id] = model
        return model

    async def create_index_request(self, project_id: int, kind: str, document_count: int) -> IndexRequest:
        project_id = _id(project_id, "project_id")
        _choice(kind, INDEX_REQUEST_KINDS, "kind")
        count = _count(document_count, "document_count")
        new_id = self._s.next_id("index_request")  # o INSERT que viola a chave estrangeira também consome
        self._project(project_id)
        request = IndexRequest(new_id, project_id, kind, count, self._s.now(), None)
        self._s.index_requests[new_id] = request
        return request

    async def open_index_run(
        self, request_id: int, document_id: int, job_id: int, embedding_model_id: int, run_nonce: str,
        chunk_count: int = 0, batch_count: int = 0,
    ) -> IndexRun:
        request_id = _id(request_id, "request_id")
        document_id = _id(document_id, "document_id")
        job_id = _id(job_id, "job_id")
        embedding_model_id = _id(embedding_model_id, "embedding_model_id")
        nonce = _text(run_nonce, "run_nonce")
        chunks = _count(chunk_count, "chunk_count")
        batches = _count(batch_count, "batch_count")
        document = self._s.documents.get(document_id)
        if document is None:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        request = self._s.index_requests.get(request_id)
        if request is None or request.project_id != document.project_id:
            raise errors.StoreValidationError("O pedido de indexação não existe ou não pertence a este projeto.")
        job = self._s.jobs.get(job_id)
        if job is None or job.document_id != document_id or job.status != "succeeded" or job_id not in self._s.results:
            raise errors.StoreValidationError("O job informado não é um resultado concluído deste documento.")
        if embedding_model_id not in self._s.embedding_models:
            raise errors.StoreValidationError("O modelo de embeddings informado não está registrado.")
        new_id = self._s.next_id("index_run")  # ON CONFLICT DO NOTHING consome o valor da sequência
        if any(r.document_id == document_id and r.status in ("pending", "running") for r in self._s.index_runs.values()):
            raise errors.ActiveIndexRunExistsError("O documento já tem uma indexação pendente ou em andamento.")
        run = IndexRun(
            id=new_id, project_id=document.project_id, document_id=document_id, request_id=request_id,
            job_id=job_id, embedding_model_id=embedding_model_id, status="pending", batch_count=batches,
            chunk_count=chunks, attempts=0, error_code=None, error_message=None, requested_at=self._s.now(),
            started_at=None, finished_at=None, run_nonce=nonce,
        )
        self._s.index_runs[new_id] = run
        return run

    async def get_index_run(self, run_id: int) -> IndexRun:
        return self._index_run(_id(run_id, "run_id"))

    async def add_index_chunks(self, run_id: int, chunks: Sequence[ChunkInput]) -> int:
        run_id = _id(run_id, "run_id")
        if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence) or len(chunks) == 0:
            raise errors.StoreValidationError("Informe ao menos um trecho para gravar.")
        if not all(isinstance(chunk, ChunkInput) for chunk in chunks):
            raise errors.StoreValidationError("Os trechos precisam ser ChunkInput.")
        run = self._index_run_for_write(run_id)
        if any(chunk.ordinal >= run.chunk_count for chunk in chunks):
            raise errors.StoreValidationError("O ordinal de um trecho excede o total previsto da execução.")
        inserted = 0
        for chunk in chunks:
            new_id = self._s.next_id("chunk")  # cada linha candidata consome a sequência, mesmo em conflito
            if any(c.chunk.run_id == run_id and c.chunk.ordinal == chunk.ordinal for c in self._s.chunks.values()):
                continue
            record = IndexChunk(
                id=new_id, run_id=run_id, project_id=run.project_id, document_id=run.document_id,
                embedding_model_id=run.embedding_model_id, ordinal=chunk.ordinal, page_kind=chunk.page_kind,
                page_start=chunk.page_start, page_end=chunk.page_end, char_start=chunk.char_start,
                char_end=chunk.char_end, text=chunk.text,
            )
            self._s.chunks[new_id] = _StoredChunk(record, chunk.search_text, None)
            inserted += 1
        return inserted

    async def write_index_vectors(
        self, run_id: int, vectors: Sequence[tuple[int, Sequence[float]]]
    ) -> VectorWriteOutcome:
        run_id = _id(run_id, "run_id")
        if isinstance(vectors, (str, bytes)) or not isinstance(vectors, Sequence) or len(vectors) == 0:
            raise errors.StoreValidationError("Informe ao menos um vetor para gravar.")
        ordinals: list[int] = []
        values: list[tuple[float, ...]] = []
        for item in vectors:
            if not isinstance(item, tuple) or len(item) != 2:
                raise errors.StoreValidationError("Cada vetor precisa ser um par (ordinal, valores).")
            ordinals.append(_count(item[0], "ordinal"))
            vector_text(item[1], "do trecho")  # mesma validação do texto enviado ao banco
            values.append(tuple(float(v) for v in item[1]))
        if len(set(ordinals)) != len(ordinals):
            raise errors.StoreValidationError("O lote tem ordinais repetidos.")
        self._index_run_for_write(run_id)
        by_ordinal = {c.chunk.ordinal: cid for cid, c in self._s.chunks.items() if c.chunk.run_id == run_id}
        written = unknown = 0
        for ordinal, vector in zip(ordinals, values, strict=True):
            chunk_id = by_ordinal.get(ordinal)
            if chunk_id is None:
                unknown += 1
            elif self._s.chunks[chunk_id].embedding is None:
                self._s.chunks[chunk_id] = replace(self._s.chunks[chunk_id], embedding=vector)
                written += 1
        return VectorWriteOutcome(written=written, already_present=len(ordinals) - written - unknown, unknown=unknown)

    async def start_index_run(self, run_id: int) -> IndexRun:
        run_id = _id(run_id, "run_id")
        run = self._s.index_runs.get(run_id)
        if run is None or run.status != "pending":
            raise self._index_run_refusal(run_id, "running")
        run = replace(run, status="running", started_at=self._s.now())
        self._s.index_runs[run_id] = run
        return run

    async def fail_index_run(self, run_id: int, error_code: str, error_message: str) -> IndexRun:
        run_id = _id(run_id, "run_id")
        code = _text(error_code, "error_code").strip()
        message = _text(error_message, "error_message")
        run = self._s.index_runs.get(run_id)
        if run is None or run.status not in ("pending", "running"):
            raise self._index_run_refusal(run_id, "failed")
        run = replace(run, status="failed", finished_at=self._s.now(), error_code=code, error_message=message)
        self._s.index_runs[run_id] = run
        self._drop_run_chunks(run_id)
        self._close_request_if_done(run.request_id)
        return run

    async def cancel_index_run(self, run_id: int) -> IndexRun:
        run_id = _id(run_id, "run_id")
        run = self._s.index_runs.get(run_id)
        if run is None or run.status not in ("pending", "running"):
            raise self._index_run_refusal(run_id, "cancelled")
        run = replace(run, status="cancelled", finished_at=self._s.now())
        self._s.index_runs[run_id] = run
        self._drop_run_chunks(run_id)
        self._close_request_if_done(run.request_id)
        return run

    async def complete_index_run(self, run_id: int) -> IndexSwap:
        run_id = _id(run_id, "run_id")
        run = self._index_run(run_id)
        if run.status != "running":
            raise errors.InvalidIndexRunTransitionError(
                f"Transição de estado recusada: a execução está '{run.status}' e não pode passar para 'succeeded'."
            )
        stored = [c for c in self._s.chunks.values() if c.chunk.run_id == run_id]
        if len(stored) != run.chunk_count or any(c.embedding is None for c in stored):
            raise errors.IndexRunIncompleteError("A indexação ainda tem trechos sem gravar ou sem vetor.")
        pointer = self._s.index_documents.get(run.document_id)
        previous = None if pointer is None else pointer.active_run_id
        run = replace(run, status="succeeded", finished_at=self._s.now())
        self._s.index_runs[run_id] = run
        self._s.index_documents[run.document_id] = IndexDocument(
            document_id=run.document_id, project_id=run.project_id, active_run_id=run_id,
            absent_at=None if pointer is None else pointer.absent_at, updated_at=self._s.now(),
        )
        removed = 0
        if previous is not None and previous != run_id:
            removed = self._drop_run_chunks(previous)
        self._close_request_if_done(run.request_id)
        return IndexSwap(run=run, replaced_run_id=previous, removed_chunks=removed)

    async def set_index_document_absent(self, document_id: int, absent: bool) -> IndexDocument:
        document_id = _id(document_id, "document_id")
        if not isinstance(absent, bool):
            raise errors.StoreValidationError("O campo absent precisa ser verdadeiro ou falso.")
        document = self._s.documents.get(document_id)
        if document is None:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        existing = self._s.index_documents.get(document_id)
        now = self._s.now()
        absent_at = (now if existing is None or existing.absent_at is None else existing.absent_at) if absent else None
        state = IndexDocument(
            document_id=document_id, project_id=document.project_id,
            active_run_id=None if existing is None else existing.active_run_id, absent_at=absent_at, updated_at=now,
        )
        self._s.index_documents[document_id] = state
        return state

    async def get_index_document(self, document_id: int) -> IndexDocument | None:
        document_id = _id(document_id, "document_id")
        state = self._s.index_documents.get(document_id)
        if state is None and document_id not in self._s.documents:
            raise errors.DocumentNotFoundError("Documento não encontrado.")
        return state

    async def list_index_chunks(self, run_id: int) -> list[IndexChunk]:
        run_id = _id(run_id, "run_id")
        chunks = sorted((c.chunk for c in self._s.chunks.values() if c.chunk.run_id == run_id), key=lambda c: c.ordinal)
        if not chunks:
            self._index_run(run_id)
        return chunks

    def _current_result(self, document_id: int) -> tuple[int, str | None] | None:
        jobs = sorted(
            (j for j in self._s.jobs.values()
             if j.document_id == document_id and j.status == "succeeded" and j.id in self._s.results),
            key=lambda j: (j.requested_at, j.id), reverse=True,
        )
        if not jobs:
            return None
        return jobs[0].id, self._s.results[jobs[0].id].page_map_status

    def _classify(self, document: Document, model_id: int) -> IndexDocumentState:
        pointer = self._s.index_documents.get(document.id)
        active_id = None if pointer is None else pointer.active_run_id
        active = None if active_id is None else self._s.index_runs[active_id]
        runs = sorted((r for r in self._s.index_runs.values() if r.document_id == document.id), key=lambda r: r.id)
        last = runs[-1] if runs else None
        current = self._current_result(document.id)
        reason = None
        if pointer is not None and pointer.absent_at is not None:
            state = "absent"
        elif current is None or current[1] is None or current[1] == "unavailable":
            state = "not_eligible"
            reason = "no_result" if current is None else "no_page_map" if current[1] is None else "page_map_unavailable"
        elif any(r.status in ("pending", "running") for r in runs):
            state = "in_progress"
        elif active_id is None and last is not None and last.status == "failed":
            state = "failed"
        elif active is not None and (active.job_id != current[0] or active.embedding_model_id != model_id):
            state = "outdated"
        elif active is not None:
            state = "indexed"
        else:
            state = "pending"
        return IndexDocumentState(
            document_id=document.id, project_id=document.project_id, state=state, reason=reason,
            active_run_id=active_id,
            searchable_chunks=sum(1 for c in self._s.chunks.values() if active_id and c.chunk.run_id == active_id),
            last_run_id=None if last is None else last.id, last_run_status=None if last is None else last.status,
            last_error_code=None if last is None else last.error_code,
            last_error_message=None if last is None else last.error_message,
            last_finished_at=None if last is None else last.finished_at,
            last_attempts=0 if last is None else last.attempts,
            path=document.path, active_job_id=None if active is None else active.job_id,
            stale_active=active is not None and current is not None
            and (active.job_id != current[0] or active.embedding_model_id != model_id),
        )

    async def list_index_documents(
        self, project_id: int, embedding_model_id: int, state: str | None = None, limit: int | None = None,
        offset: int = 0,
    ) -> list[IndexDocumentState]:
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        if state is not None:
            _choice(state, INDEX_DOCUMENT_STATES, "state")
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_INDEX_DOCUMENTS_PAGE
        ):
            raise errors.StoreValidationError(f"O limite precisa estar entre 1 e {MAX_INDEX_DOCUMENTS_PAGE}.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise errors.StoreValidationError("O deslocamento (offset) não pode ser negativo.")
        documents = sorted((d for d in self._s.documents.values() if d.project_id == project_id), key=lambda d: d.id)
        states = [self._classify(d, model_id) for d in documents]
        selected = [s for s in states if state is None or s.state == state][offset:]
        if limit is not None:
            selected = selected[:limit]
        if not selected:
            self._project(project_id)
        return selected

    def _close_request_if_done(self, request_id: int) -> bool:
        request = self._s.index_requests.get(request_id)
        if request is None or request.finished_at is not None:
            return False
        runs = [r for r in self._s.index_runs.values() if r.request_id == request_id]
        if any(r.status in ("pending", "running") for r in runs) or len(runs) < request.document_count:
            return False
        self._s.index_requests[request_id] = replace(request, finished_at=self._s.now())
        return True

    async def finish_index_request(self, request_id: int, expected_runs: int | None = None) -> IndexRequest:
        request_id = _id(request_id, "request_id")
        if request_id not in self._s.index_requests:
            raise errors.StoreValidationError("O pedido de indexação não existe.")
        if expected_runs is not None:
            expected = _count(expected_runs, "expected_runs")
            request = self._s.index_requests[request_id]
            if request.finished_at is None and expected < request.document_count:
                self._s.index_requests[request_id] = replace(request, document_count=expected)
        self._close_request_if_done(request_id)
        return self._s.index_requests[request_id]

    async def get_index_request(self, request_id: int) -> IndexRequest | None:
        return self._s.index_requests.get(_id(request_id, "request_id"))

    async def get_latest_index_request(self, project_id: int, kind: str) -> IndexRequest | None:
        project_id = _id(project_id, "project_id")
        _choice(kind, INDEX_REQUEST_KINDS, "kind")
        found = [r for r in self._s.index_requests.values() if r.project_id == project_id and r.kind == kind]
        if not found:
            self._project(project_id)
            return None
        return max(found, key=lambda r: r.id)

    async def list_index_request_document_ids(self, request_id: int) -> list[int]:
        request_id = _id(request_id, "request_id")
        return sorted({r.document_id for r in self._s.index_runs.values() if r.request_id == request_id})

    async def list_index_sample_facts(self, project_id: int) -> list[IndexSampleFact]:
        project_id = _id(project_id, "project_id")
        facts = []
        for document in sorted((d for d in self._s.documents.values() if d.project_id == project_id),
                               key=lambda d: d.id):
            current = self._current_result(document.id)
            result = None if current is None else self._s.results[current[0]]
            if result is None or result.page_map is None:
                continue
            ends = [entry.end for entry in result.page_map.entries]
            facts.append(IndexSampleFact(document.id, result.engine, max(ends, default=0)))
        if not facts:
            self._project(project_id)
        return facts

    async def get_index_request_measures(self, request_id: int) -> IndexRequestMeasures:
        request_id = _id(request_id, "request_id")
        if request_id not in self._s.index_requests:
            raise errors.StoreValidationError("O pedido de indexação não existe.")
        runs = [r for r in self._s.index_runs.values() if r.request_id == request_id]
        seconds = sum(
            (r.finished_at - r.started_at).total_seconds() for r in runs if r.started_at and r.finished_at
        )
        done = {r.id for r in runs if r.status == "succeeded"}
        stored = [c for c in self._s.chunks.values() if c.chunk.run_id in done]
        # Aproximação do `pg_column_size`: texto + texto de busca + vetor de 768 floats (o valor exato é do banco).
        size = sum(len(c.chunk.text.encode()) + len(c.search_text.encode()) + EMBEDDING_DIMENSION * 4 for c in stored)
        return IndexRequestMeasures(
            request_id=request_id, runs=len(runs), succeeded=len(done),
            failed=sum(1 for r in runs if r.status == "failed"), seconds=seconds, chunks=len(stored), bytes=size,
        )

    async def get_current_index_request(self, project_id: int) -> IndexRequestProgress | None:
        project_id = _id(project_id, "project_id")
        open_requests = [
            r for r in self._s.index_requests.values() if r.project_id == project_id and r.finished_at is None
        ]
        if not open_requests:
            self._project(project_id)
            return None
        request = max(open_requests, key=lambda r: r.id)
        done = sum(
            1 for r in self._s.index_runs.values()
            if r.request_id == request.id and r.status in ("succeeded", "failed", "cancelled")
        )
        return IndexRequestProgress(request=request, done=done)

    async def get_index_settings(self, project_id: int) -> IndexSettings:
        project_id = _id(project_id, "project_id")
        stored = self._s.index_settings.get(project_id)
        if stored is None:
            self._project(project_id)
            return IndexSettings(project_id=project_id)
        return stored

    async def update_index_settings(
        self, project_id: int, *, auto_index: bool | None = None, set_sample: bool = False,
        sample_request_id: int | None = None, confirm_full_load: bool = False,
    ) -> IndexSettings:
        project_id = _id(project_id, "project_id")
        if auto_index is not None and not isinstance(auto_index, bool):
            raise errors.StoreValidationError("O campo auto_index precisa ser verdadeiro ou falso.")
        if not isinstance(set_sample, bool) or not isinstance(confirm_full_load, bool):
            raise errors.StoreValidationError("Os indicadores de gravação precisam ser verdadeiro ou falso.")
        if set_sample and sample_request_id is not None:
            sample_request_id = _id(sample_request_id, "sample_request_id")
            request = self._s.index_requests.get(sample_request_id)
            if request is None or request.project_id != project_id:
                raise errors.StoreValidationError("O pedido de amostra não existe ou não pertence a este projeto.")
        self._project(project_id)
        current = self._s.index_settings.get(project_id) or IndexSettings(project_id=project_id)
        now = self._s.now()
        updated = IndexSettings(
            project_id=project_id,
            auto_index=current.auto_index if auto_index is None else auto_index,
            sample_request_id=sample_request_id if set_sample else current.sample_request_id,
            full_load_confirmed_at=(current.full_load_confirmed_at or now) if confirm_full_load
            else current.full_load_confirmed_at,
            updated_at=now,
        )
        self._s.index_settings[project_id] = updated
        return updated

    async def get_index_status(self, project_id: int, embedding_model_id: int) -> IndexStatus:
        states = await self.list_index_documents(project_id, embedding_model_id)
        return index_status_from_states(project_id, states)

    def _active_chunks(self, project_id: int, model_id: int) -> list[_StoredChunk]:
        active = {p.active_run_id for p in self._s.index_documents.values() if p.active_run_id is not None}
        return [
            c for c in self._s.chunks.values()
            if c.chunk.run_id in active and c.chunk.project_id == project_id and c.chunk.embedding_model_id == model_id
        ]

    # -- Trava contra remoção em massa (mesma interface de `StoreSession`) --

    def _active_pointers(self, project_id: int) -> list[IndexDocument]:
        return [d for d in self._s.index_documents.values()
                if d.project_id == project_id and d.active_run_id is not None]

    async def lock_index_removal_scope(self, project_id: int) -> IndexRemovalScope:
        project_id = _id(project_id, "project_id")
        self._project(project_id)
        pointers = self._active_pointers(project_id)
        active_runs = {d.active_run_id for d in pointers}
        chunks = sum(1 for c in self._s.chunks.values() if c.chunk.run_id in active_runs)
        return IndexRemovalScope(documents=len(pointers), chunks=chunks)

    async def sum_index_removals_in_window(self, project_id: int, window: timedelta) -> int:
        project_id = _id(project_id, "project_id")
        if not isinstance(window, timedelta) or window <= timedelta(0):
            raise errors.StoreValidationError("A janela precisa ser uma duração positiva.")
        start = self._s.now() - window
        return sum(
            r.documents_count for r in self._s.index_removals.values()
            if r.project_id == project_id and r.operation != "document_reprocess" and r.removed_at > start
        )

    async def issue_index_removal_confirmation(
        self, project_id: int, operation: str, token_sha256: bytes, documents: int, chunks: int, ttl: timedelta
    ) -> IndexRemovalConfirmation:
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        if not isinstance(token_sha256, (bytes, bytearray)) or len(token_sha256) != 32:
            raise errors.StoreValidationError("O hash do token precisa ter 32 bytes.")
        if not isinstance(ttl, timedelta) or ttl <= timedelta(0):
            raise errors.StoreValidationError("A validade precisa ser uma duração positiva.")
        now = self._s.now()
        self._s.removal_confirmations = {
            k: v for k, v in self._s.removal_confirmations.items()
            if v.expires_at > now and not (v.project_id == project_id and v.operation == operation and v.used_at is None)
        }
        self._s.next_id("removal_confirmation")  # a sequência anda mesmo se o projeto não existir (como no banco)
        self._project(project_id)
        if any(v.token_sha256 == bytes(token_sha256) for v in self._s.removal_confirmations.values()):
            raise errors.StoreDatabaseError("Falha ao acessar o banco de dados.")  # UNIQUE (token_sha256)
        confirmation = IndexRemovalConfirmation(
            id=self._s.ids["removal_confirmation"], project_id=project_id, operation=operation,
            documents_count=documents, chunks_count=chunks, created_at=now, expires_at=now + ttl,
            token_sha256=bytes(token_sha256),
        )
        self._s.removal_confirmations[confirmation.id] = confirmation
        return confirmation

    async def get_live_index_removal_confirmation(
        self, project_id: int, operation: str
    ) -> tuple[IndexRemovalConfirmation, datetime] | None:
        project_id = _id(project_id, "project_id")
        operation = _choice(operation, REMOVAL_OPERATIONS, "operation")
        for item in self._s.removal_confirmations.values():
            if item.project_id == project_id and item.operation == operation and item.used_at is None:
                return item, self._s.now()
        return None

    async def consume_index_removal_confirmation(
        self, project_id: int, operation: str, token_sha256: bytes, documents: int, chunks: int
    ) -> bool:
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        if not isinstance(token_sha256, (bytes, bytearray)):
            raise errors.StoreValidationError("O hash do token precisa ser binário.")
        now = self._s.now()
        for key, item in self._s.removal_confirmations.items():
            if (item.token_sha256 == bytes(token_sha256) and item.used_at is None and item.expires_at > now
                    and item.project_id == project_id and item.operation == operation
                    and item.documents_count == documents and item.chunks_count == chunks):
                self._s.removal_confirmations[key] = replace(item, used_at=now)
                return True
        return False

    async def record_index_removal(
        self, project_id: int, operation: str, documents: int, chunks: int, origin: str
    ) -> IndexRemoval:
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks, reprocess=True)
        _choice(origin, INDEX_ORIGINS, "origin")
        self._project(project_id)
        removal = IndexRemoval(
            id=self._s.next_id("index_removal"), project_id=project_id, operation=operation,
            documents_count=documents, chunks_count=chunks, origin=origin, removed_at=self._s.now(),
        )
        self._s.index_removals[removal.id] = removal
        self._emit(
            project_id, "index_removed",
            f"Remoção do índice efetivada ({REMOVAL_LABELS[operation]}): {documents} documentos e {chunks} trechos.",
        )
        return removal

    async def record_index_removal_refusal(
        self, project_id: int, operation: str, documents: int, chunks: int
    ) -> HistoryEvent:
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        self._project(project_id)
        return self._emit(
            project_id, "index_removal_refused",
            f"Remoção recusada sem confirmação ({REMOVAL_LABELS[operation]}): "
            f"removeria {documents} documentos e {chunks} trechos.",
        )

    async def record_project_deletion_audit(
        self, project_id: int, documents: int, chunks: int, origin: str
    ) -> ProjectDeletionAudit:
        project_id = _id(project_id, "project_id")
        documents, chunks = _count(documents, "documents"), _count(chunks, "chunks")
        _choice(origin, INDEX_ORIGINS, "origin")
        audit = ProjectDeletionAudit(
            id=self._s.next_id("deletion_audit"), project_id=project_id, documents_count=documents,
            chunks_count=chunks, origin=origin, removed_at=self._s.now(),
        )
        self._s.deletion_audit.append(audit)
        return audit

    async def list_project_deletion_audit(self, project_id: int) -> list[ProjectDeletionAudit]:
        project_id = _id(project_id, "project_id")
        return [a for a in self._s.deletion_audit if a.project_id == project_id]

    async def mark_absent_documents(
        self, project_id: int, source_id: int, present_paths: Sequence[str]
    ) -> AbsentSync:
        project_id = _id(project_id, "project_id")
        source_id = _id(source_id, "source_id")
        if isinstance(present_paths, (str, bytes)) or not isinstance(present_paths, Sequence):
            raise errors.StoreValidationError("O campo present_paths precisa ser uma lista de caminhos.")
        paths = {_text(path, "present_paths") for path in present_paths}
        self._project(project_id)
        source = self._s.sources.get(source_id)
        if source is None or source.project_id != project_id:
            raise errors.StoreValidationError("A fonte informada não existe ou não pertence a este projeto.")
        marked, cleared = [], []
        for document in sorted(self._s.documents.values(), key=lambda d: d.id):
            if document.project_id != project_id or document.source_id != source_id:
                continue
            existing = self._s.index_documents.get(document.id)
            if document.path not in paths:
                if existing is None or existing.absent_at is None:
                    marked.append(document.id)
                    now = self._s.now()
                    self._s.index_documents[document.id] = IndexDocument(
                        document_id=document.id, project_id=project_id,
                        active_run_id=None if existing is None else existing.active_run_id, absent_at=now,
                        updated_at=now,
                    )
            elif existing is not None and existing.absent_at is not None:
                cleared.append(document.id)
                self._s.index_documents[document.id] = replace(existing, absent_at=None, updated_at=self._s.now())
        return AbsentSync(marked=tuple(marked), cleared=tuple(sorted(cleared)))

    async def list_absent_indexed_documents(self, project_id: int) -> list[tuple[int, int]]:
        project_id = _id(project_id, "project_id")
        self._project(project_id)
        result = []
        for item in sorted(self._s.index_documents.values(), key=lambda d: d.document_id):
            if item.project_id == project_id and item.absent_at is not None and item.active_run_id is not None:
                result.append((item.document_id, sum(
                    1 for c in self._s.chunks.values() if c.chunk.run_id == item.active_run_id
                )))
        return result

    async def delete_documents_index(self, project_id: int, document_ids: Sequence[int]) -> IndexRemovalOutcome:
        project_id = _id(project_id, "project_id")
        ids = {_id(value, "document_ids") for value in document_ids}
        self._project(project_id)
        pointed = sum(1 for d in self._active_pointers(project_id) if d.document_id in ids)
        now = self._s.now()
        kept = {}
        for key, item in self._s.index_documents.items():
            if item.project_id != project_id or item.document_id not in ids:
                kept[key] = item
            elif item.absent_at is not None:
                kept[key] = replace(item, active_run_id=None, updated_at=now)
        self._s.index_documents = kept
        before_chunks = len(self._s.chunks)
        self._s.chunks = {
            k: v for k, v in self._s.chunks.items()
            if not (v.chunk.project_id == project_id and v.chunk.document_id in ids)
        }
        before_runs = len(self._s.index_runs)
        self._s.index_runs = {
            k: v for k, v in self._s.index_runs.items() if not (v.project_id == project_id and v.document_id in ids)
        }
        return IndexRemovalOutcome(
            documents=pointed, chunks=before_chunks - len(self._s.chunks), runs=before_runs - len(self._s.index_runs),
            requests=0,
        )

    async def delete_project_index(self, project_id: int) -> IndexRemovalOutcome:
        project_id = _id(project_id, "project_id")
        self._project(project_id)
        pointed = len(self._active_pointers(project_id))
        now = self._s.now()
        kept = {}
        for key, item in self._s.index_documents.items():
            if item.project_id != project_id:
                kept[key] = item
            elif item.absent_at is not None:
                kept[key] = replace(item, active_run_id=None, updated_at=now)
        self._s.index_documents = kept
        before_chunks = len(self._s.chunks)
        self._s.chunks = {k: v for k, v in self._s.chunks.items() if v.chunk.project_id != project_id}
        before_runs = len(self._s.index_runs)
        self._s.index_runs = {k: v for k, v in self._s.index_runs.items() if v.project_id != project_id}
        settings = self._s.index_settings.get(project_id)
        if settings is not None:
            self._s.index_settings[project_id] = replace(settings, sample_request_id=None)
        before_requests = len(self._s.index_requests)
        self._s.index_requests = {k: v for k, v in self._s.index_requests.items() if v.project_id != project_id}
        return IndexRemovalOutcome(
            documents=pointed, chunks=before_chunks - len(self._s.chunks), runs=before_runs - len(self._s.index_runs),
            requests=before_requests - len(self._s.index_requests),
        )

    async def search_index_text(
        self, project_id: int, query: str, embedding_model_id: int, limit: int = INDEX_CANDIDATES,
        document_ids: Sequence[int] | None = None, statement_timeout_ms: int | None = None,
    ) -> list[TextHit]:
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        clean = _index_query(query)
        limit = _candidate_limit(limit)
        only = _search_document_ids(document_ids)
        _statement_timeout(statement_timeout_ms)
        hits = []
        for stored in self._active_chunks(project_id, model_id):
            if only is not None and stored.chunk.document_id not in only:
                continue
            rank = _text_rank(stored.search_text, clean)
            if rank > 0:
                run = self._s.index_runs[stored.chunk.run_id]
                hits.append(TextHit(chunk=stored.chunk, job_id=run.job_id, rank=rank))
        hits.sort(key=lambda h: (-h.rank, h.chunk.id))
        if not hits[:limit]:
            self._project(project_id)
        return hits[:limit]

    async def search_index_vector(
        self, project_id: int, query_vector: Sequence[float], embedding_model_id: int, limit: int = INDEX_CANDIDATES,
        document_ids: Sequence[int] | None = None, statement_timeout_ms: int | None = None,
    ) -> list[VectorHit]:
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        vector_text(query_vector, "da consulta")
        limit = _candidate_limit(limit)
        only = _search_document_ids(document_ids)
        _statement_timeout(statement_timeout_ms)
        query = tuple(float(v) for v in query_vector)
        hits = []
        for stored in self._active_chunks(project_id, model_id):
            if only is not None and stored.chunk.document_id not in only:
                continue
            if stored.embedding is not None:
                run = self._s.index_runs[stored.chunk.run_id]
                hits.append(VectorHit(chunk=stored.chunk, job_id=run.job_id, distance=_cosine(query, stored.embedding)))
        hits.sort(key=lambda h: (math.isnan(h.distance), h.distance, h.chunk.id))
        if not hits[:limit]:
            self._project(project_id)
        return hits[:limit]


class FakeStore:
    """Interface pública de `Store` sobre memória: operações avulsas, `transaction()`, `close()`."""

    def __init__(self, *, database_name: str | None = None, index_scope: str | None = "real") -> None:
        self._state = _State()
        if database_name is not None:
            self._state.database_name = database_name
        self._state.index_scope = index_scope
        self._closed = False
        self._failures: dict[str, list[BaseException]] = {}

    # -- ciclo de vida --

    async def close(self) -> None:
        self._closed = True

    async def __aenter__(self) -> "FakeStore":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    def inject_failure(self, operation: str, error: BaseException, times: int = 1) -> None:
        """Faz as próximas `times` chamadas de `operation` lançarem `error` (ex.: `DatabaseUnavailableError`)."""
        if operation not in _OPERATIONS:
            raise ValueError(f"operação desconhecida: {operation}")
        self._failures.setdefault(operation, []).extend([error] * times)

    @contextlib.asynccontextmanager
    async def transaction(self) -> AsyncIterator[FakeStoreSession]:
        if self._closed:
            raise errors.DatabaseUnavailableError("O Store está fechado; abra-o de novo com Store.open.")
        snapshot = self._state.snapshot()
        try:
            yield _FailingSession(FakeStoreSession(self._state), self._failures)
        except BaseException:
            # A transação inteira é desfeita, mas as sequências do Postgres não voltam atrás (há "buracos" nos ids).
            snapshot.ids = dict(self._state.ids)
            self._state = snapshot
            raise


class _FailingSession:
    """Envolve a sessão para aplicar as falhas injetadas antes de cada operação."""

    def __init__(self, session: FakeStoreSession, failures: dict[str, list[BaseException]]) -> None:
        self._session = session
        self._failures = failures

    def __getattr__(self, name: str) -> Any:
        target = getattr(self._session, name)
        if name not in _OPERATIONS:
            return target

        async def call(*args: Any, **kwargs: Any) -> Any:
            pending = self._failures.get(name)
            if pending:
                raise pending.pop(0)
            return await target(*args, **kwargs)

        return call


def _delegate(name: str) -> Any:
    async def method(self: FakeStore, *args: Any, **kwargs: Any) -> Any:
        async with self.transaction() as session:
            return await getattr(session, name)(*args, **kwargs)

    method.__name__ = name
    return method


for _name in _OPERATIONS:
    setattr(FakeStore, _name, _delegate(_name))
del _name
