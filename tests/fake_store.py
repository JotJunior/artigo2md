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
from decimal import Decimal
from typing import Any

from artigo2md.store import errors
from artigo2md.store.models import (
    ASSISTANT_PROVIDERS,
    CHAT_COST_STATUSES,
    CHAT_MODES,
    CHAT_TOOL_OUTCOMES,
    DEFAULT_ASSISTANT_PROVIDER,
    DEFAULT_CHAT_MODE,
    DEFAULT_REMOTE_MODEL,
    EMBEDDING_DIMENSION,
    EVENT_TYPES,
    FINAL_CHAT_MESSAGE_STATUSES,
    GATEWAY_ACCESS_METHODS,
    GATEWAY_ACCESS_OUTCOMES,
    GATEWAY_ACCESS_SOURCES,
    INDEX_DOCUMENT_STATES,
    INDEX_ORIGINS,
    INDEX_REMOVAL_OPERATIONS,
    INDEX_REQUEST_KINDS,
    MAX_PROPOSAL_REASON_CHARS,
    PROPOSAL_KINDS,
    REMOVAL_OPERATIONS,
    NOT_PROCESSED,
    REQUESTED_ENGINES,
    SOURCE_KINDS,
    SOURCE_MODES,
    AbsentSync,
    ActionProposal,
    ArchiveOutcome,
    AssistantSettings,
    Attempt,
    ChatCostTotals,
    ChatMessage,
    ChunkInput,
    Citation,
    CitationInput,
    Conversation,
    Document,
    DocumentStatus,
    EmbeddingModel,
    GatewayAccessRecord,
    GatewayToken,
    GatewayUsage,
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
    PassageInput,
    Project,
    ProposalConfirmation,
    ProjectDeletionAudit,
    QualityRecord,
    Result,
    ResultSummary,
    RetrievedPassage,
    Source,
    TextHit,
    ToolInvocation,
    VectorHit,
    VectorWriteOutcome,
    is_test_database_name,
)
from artigo2md.store.repository import (
    _OPERATIONS,
    _TRANSITIONS,
    API_RESTARTED_MESSAGE,
    INDEX_CANDIDATES,
    MAX_CHAT_PAGE,
    MAX_EVENTS_PAGE,
    MAX_GATEWAY_PAGE,
    MAX_INDEX_DOCUMENTS_PAGE,
    INDEX_SCOPE_NAME_NOT_TEST,
    INDEX_SCOPE_NOT_TEST,
    INDEX_SCOPE_UNREADABLE,
    MAX_UNPUBLISHED_PAGE,
    PAGE_MAP_STORE_FAILED_WARNING,
    REMOVAL_LABELS,
    _MODEL_ID,
    _candidate_limit,
    _chat_title,
    _cost_amount,
    _document_name,
    _from_json,
    _gateway_cost_cap,
    _gateway_expiry,
    _gateway_label,
    _gateway_origin,
    _gateway_token_hash,
    _json,
    _json_or_none,
    _optional_text,
    _page_limit,
    _page_offset,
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
            "conversation": 0, "chat_message": 0, "chat_passage": 0, "chat_citation": 0, "chat_tool_call": 0,
            "chat_proposal": 0, "gateway_token": 0, "gateway_access_record": 0,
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
        # Assistente do acervo (migração 0006). Citação = (id, message_id, ref, passage_id, status, start, end).
        self.conversations: dict[int, Conversation] = {}
        self.chat_messages: dict[int, ChatMessage] = {}
        self.chat_passages: dict[int, RetrievedPassage] = {}
        self.chat_citations: dict[int, tuple] = {}
        self.chat_tool_calls: dict[int, ToolInvocation] = {}
        self.chat_proposals: dict[int, ActionProposal] = {}
        # Gateway externo do chat (migração 0007): token (sem hash), hash à parte, conversa externa -> token, registros.
        self.gateway_tokens: dict[int, GatewayToken] = {}
        self.gateway_token_hashes: dict[int, bytes] = {}
        self.gateway_conversations: dict[int, int] = {}
        self.gateway_access: dict[int, GatewayAccessRecord] = {}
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
        # Cascata das conversas do projeto (migração 0006); as de escopo "todos" ficam, com os retratos dos trechos.
        scoped = {k for k, v in self._s.conversations.items() if v.project_id == pid}
        self._s.conversations = {k: v for k, v in self._s.conversations.items() if k not in scoped}
        self._drop_conversation_data(scoped)
        # Cascata do escopo dos tokens do gateway (migração 0007): o projeto excluído sai do escopo; o token fica.
        for token_id, token in list(self._s.gateway_tokens.items()):
            if pid in token.project_ids:
                self._s.gateway_tokens[token_id] = replace(
                    token, project_ids=tuple(i for i in token.project_ids if i != pid)
                )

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


    # -- Assistente do acervo (migração 0006, feature chat-engine) --

    def _conversation_view(self, conversation: Conversation) -> Conversation:
        project = self._s.projects.get(conversation.project_id) if conversation.project_id is not None else None
        return replace(
            conversation, project_name=None if project is None else project.name,
            gateway_token_id=self._s.gateway_conversations.get(conversation.id),
        )

    def _conversation(self, conversation_id: int) -> Conversation:
        conversation = self._s.conversations.get(conversation_id)
        if conversation is None:
            raise errors.ConversationNotFoundError("Conversa não encontrada.")
        return conversation

    def _touch_conversation(self, conversation_id: int) -> None:
        self._s.conversations[conversation_id] = replace(
            self._s.conversations[conversation_id], updated_at=self._s.now()
        )

    def _drop_conversation_data(self, conversation_ids: set[int]) -> None:
        """Cascata de `chat_conversations`: mensagens, trechos, citações, chamadas e propostas."""
        self._s.gateway_conversations = {
            k: v for k, v in self._s.gateway_conversations.items() if k not in conversation_ids
        }
        message_ids = {m.id for m in self._s.chat_messages.values() if m.conversation_id in conversation_ids}
        self._s.chat_messages = {k: v for k, v in self._s.chat_messages.items() if k not in message_ids}
        self._s.chat_passages = {
            k: v for k, v in self._s.chat_passages.items() if v.conversation_id not in conversation_ids
        }
        self._s.chat_citations = {k: v for k, v in self._s.chat_citations.items() if v[1] not in message_ids}
        self._s.chat_tool_calls = {k: v for k, v in self._s.chat_tool_calls.items() if v.message_id not in message_ids}
        self._s.chat_proposals = {
            k: v for k, v in self._s.chat_proposals.items() if v.conversation_id not in conversation_ids
        }

    async def create_conversation(
        self, project_id: int | None, title: str | None = None, mode: str = DEFAULT_CHAT_MODE
    ) -> Conversation:
        _choice(mode, CHAT_MODES, "mode")
        clean = _chat_title(title)
        if project_id is not None:
            project = self._s.projects.get(_id(project_id, "project_id"))
            if project is None:
                raise errors.ProjectNotFoundError("Projeto não encontrado.")
            if project.status == "archived":
                raise errors.ProjectArchivedError("O projeto está arquivado; desarquive para abrir uma conversa.")
        now = self._s.now()
        conversation = Conversation(
            id=self._s.next_id("conversation"), project_id=project_id, title=clean, mode=mode, created_at=now,
            updated_at=now,
        )
        self._s.conversations[conversation.id] = conversation
        return self._conversation_view(conversation)

    async def get_conversation(self, conversation_id: int) -> Conversation:
        return self._conversation_view(self._conversation(_id(conversation_id, "conversation_id")))

    async def list_conversations(
        self, project_id: int | None = None, include_all_scope: bool = False, limit: int = 100, offset: int = 0
    ) -> list[Conversation]:
        limit = _page_limit(limit, MAX_CHAT_PAGE)
        offset = _page_offset(offset)
        if project_id is not None:
            project_id = _id(project_id, "project_id")
        selected = [
            c for c in self._s.conversations.values()
            if project_id is None or c.project_id == project_id or (bool(include_all_scope) and c.project_id is None)
        ]
        selected.sort(key=lambda c: (c.updated_at, c.id), reverse=True)
        return [self._conversation_view(c) for c in selected[offset : offset + limit]]

    async def delete_conversation(self, conversation_id: int) -> None:
        conversation = self._conversation(_id(conversation_id, "conversation_id"))
        self._s.conversations.pop(conversation.id)
        self._drop_conversation_data({conversation.id})

    def _new_message(self, conversation_id: int, **fields: Any) -> ChatMessage:
        message = ChatMessage(
            id=self._s.next_id("chat_message"), conversation_id=conversation_id, created_at=self._s.now(),
            usage=None, cost_status=None, cost_amount_usd=None, cost_calls=None, annotations=None, notices=[],
            tool_rounds=0, status_reason=None, error_message=None, finish_reason=None,
            provider_finish_reason=None, provider=None, model=None, finished_at=None, **fields,
        )
        self._s.chat_messages[message.id] = message
        return message

    async def add_user_message(self, conversation_id: int, content: str) -> ChatMessage:
        conversation_id = _id(conversation_id, "conversation_id")
        text = _text(content, "content")
        if conversation_id not in self._s.conversations:
            self._s.next_id("chat_message")  # o INSERT que viola a chave estrangeira consome a sequência
            raise errors.ConversationNotFoundError("Conversa não encontrada.")
        message = self._new_message(conversation_id, role="user", content=text, status="completed")
        message = replace(message, finished_at=self._s.now())
        self._s.chat_messages[message.id] = message
        self._touch_conversation(conversation_id)
        return message

    async def start_assistant_message(
        self, conversation_id: int, provider: str | None = None, model: str | None = None
    ) -> ChatMessage:
        conversation_id = _id(conversation_id, "conversation_id")
        if provider is not None:
            _choice(provider, ASSISTANT_PROVIDERS, "provider")
        if model is not None and not _MODEL_ID.fullmatch(model):
            raise errors.StoreValidationError("O campo model precisa ter de 1 a 128 caracteres de [A-Za-z0-9._:-].")
        generating = any(
            m.conversation_id == conversation_id and m.status == "generating" for m in self._s.chat_messages.values()
        )
        if generating:
            self._s.next_id("chat_message")  # o INSERT recusado pelo índice único consome a sequência
            raise errors.GenerationActiveError("A conversa já tem uma resposta em geração.")
        if conversation_id not in self._s.conversations:
            self._s.next_id("chat_message")
            raise errors.ConversationNotFoundError("Conversa não encontrada.")
        message = self._new_message(
            conversation_id, role="assistant", content="", status="generating"
        )
        message = replace(message, provider=provider, model=model)
        self._s.chat_messages[message.id] = message
        self._touch_conversation(conversation_id)
        return message

    async def finish_assistant_message(
        self,
        message_id: int,
        *,
        status: str,
        content: str,
        status_reason: str | None = None,
        error_message: str | None = None,
        provider: str | None = None,
        model: str | None = None,
        finish_reason: str | None = None,
        provider_finish_reason: str | None = None,
        usage: Sequence[Any] | None = None,
        cost_status: str | None = None,
        cost_amount_usd: Any = None,
        cost_calls: Sequence[Any] | None = None,
        annotations: Any = None,
        notices: Sequence[Any] = (),
        tool_rounds: int = 0,
    ) -> ChatMessage:
        message_id = _id(message_id, "message_id")
        _choice(status, FINAL_CHAT_MESSAGE_STATUSES, "status")
        text = _text(content, "content", allow_empty=status != "completed")
        if provider is not None:
            _choice(provider, ASSISTANT_PROVIDERS, "provider")
        if model is not None and not _MODEL_ID.fullmatch(model):
            raise errors.StoreValidationError("O campo model precisa ter de 1 a 128 caracteres de [A-Za-z0-9._:-].")
        if cost_status is not None:
            _choice(cost_status, CHAT_COST_STATUSES, "cost_status")
        amount = _cost_amount(cost_amount_usd)
        if amount is not None and cost_status not in ("computed", "local_zero"):
            raise errors.StoreValidationError("O valor do custo só existe em computed e local_zero.")
        if not isinstance(tool_rounds, int) or isinstance(tool_rounds, bool) or tool_rounds < 0:
            raise errors.StoreValidationError("O campo tool_rounds precisa ser um inteiro maior ou igual a 0.")
        reason = _optional_text(status_reason, "status_reason")
        error_text = _optional_text(error_message, "error_message")
        finish = _optional_text(finish_reason, "finish_reason")
        provider_finish = _optional_text(provider_finish_reason, "provider_finish_reason")
        usage_json, calls_json, annotations_json = _json_or_none(usage), _json_or_none(cost_calls), _json_or_none(annotations)
        notices_json = _json(list(notices))
        message = self._s.chat_messages.get(message_id)
        if message is None or message.role != "assistant":
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        if message.status != "generating":
            raise errors.ChatMessageStateError("A resposta já está em estado final e não pode mais ser alterada.")
        message = replace(
            message, status=status, content=text, status_reason=reason, error_message=error_text,
            provider=message.provider if provider is None else provider, model=message.model if model is None else model,
            finish_reason=finish, provider_finish_reason=provider_finish,
            usage=_from_json(usage_json), cost_status=cost_status, cost_amount_usd=amount,
            cost_calls=_from_json(calls_json), annotations=_from_json(annotations_json),
            notices=_from_json(notices_json), tool_rounds=tool_rounds, finished_at=self._s.now(),
        )
        self._s.chat_messages[message.id] = message
        self._touch_conversation(message.conversation_id)
        return message

    async def get_message(self, message_id: int) -> ChatMessage:
        message = self._s.chat_messages.get(_id(message_id, "message_id"))
        if message is None:
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        return message

    async def interrupt_stale_generations(self, exclude_message_ids: Sequence[int] = ()) -> list[ChatMessage]:
        excluded = {_id(item, "exclude_message_ids") for item in exclude_message_ids}
        notice = _from_json(_json([{"code": "api_restarted", "message": API_RESTARTED_MESSAGE}]))
        stale = sorted(
            (m for m in self._s.chat_messages.values() if m.status == "generating" and m.id not in excluded),
            key=lambda m: m.id,
        )
        updated = []
        for message in stale:
            message = replace(
                message, status="interrupted", status_reason="api_restarted", cost_status="unavailable",
                cost_amount_usd=None, notices=[*message.notices, *notice], finished_at=self._s.now(),
            )
            self._s.chat_messages[message.id] = message
            updated.append(message)
        for conversation_id in sorted({m.conversation_id for m in updated}):
            self._touch_conversation(conversation_id)
        return updated

    def _passage_view(self, passage: RetrievedPassage) -> RetrievedPassage:
        if passage.document_id not in self._s.documents:
            state = "deleted"
        else:
            index_document = self._s.index_documents.get(passage.document_id)
            if index_document is not None and index_document.absent_at is not None:
                state = "absent"
            elif index_document is None or index_document.active_run_id != passage.run_id:
                state = "changed"
            else:
                state = "current"
        return replace(passage, document_state=state)

    def _citations_of(self, message_ids: Sequence[int]) -> dict[int, list[Citation]]:
        grouped: dict[int, list[Citation]] = {}
        rows = sorted(
            (c for c in self._s.chat_citations.values() if c[1] in set(message_ids)), key=lambda c: (c[1], c[5], c[0])
        )
        for citation_id, message_id, ref, passage_id, status, span_start, span_end in rows:
            passage = None if passage_id is None else self._passage_view(self._s.chat_passages[passage_id])
            grouped.setdefault(message_id, []).append(
                Citation(
                    id=citation_id, message_id=message_id, ref=ref, status=status, span_start=span_start,
                    span_end=span_end, passage=passage,
                )
            )
        return grouped

    async def list_messages(self, conversation_id: int, limit: int = 100, offset: int = 0) -> list[ChatMessage]:
        conversation_id = _id(conversation_id, "conversation_id")
        limit = _page_limit(limit, MAX_CHAT_PAGE)
        offset = _page_offset(offset)
        rows = sorted((m for m in self._s.chat_messages.values() if m.conversation_id == conversation_id),
                      key=lambda m: m.id)[offset : offset + limit]
        if not rows:
            self._conversation(conversation_id)
            return []
        citations = self._citations_of([m.id for m in rows])
        return [replace(m, citations=tuple(citations.get(m.id, ()))) for m in rows]

    async def record_passages(
        self, conversation_id: int, message_id: int, passages: Sequence[PassageInput]
    ) -> list[RetrievedPassage]:
        conversation_id = _id(conversation_id, "conversation_id")
        message_id = _id(message_id, "message_id")
        items = list(passages)
        for item in items:
            if not isinstance(item, PassageInput):
                raise errors.StoreValidationError("Os trechos a registrar precisam ser PassageInput.")
        self._conversation(conversation_id)
        message = self._s.chat_messages.get(message_id)
        if message is None or message.conversation_id != conversation_id:
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        wanted = list(dict.fromkeys(item.chunk_id for item in items))
        existing = {
            p.chunk_id: p.ref for p in self._s.chat_passages.values()
            if p.conversation_id == conversation_id and p.chunk_id in wanted
        }
        fresh = [chunk_id for chunk_id in wanted if chunk_id not in existing]
        if any(chunk_id not in self._s.chunks for chunk_id in fresh):
            raise errors.StoreValidationError("Algum trecho a registrar não existe no índice.")
        flags = {item.chunk_id: item for item in items}
        next_ref = max(
            (p.ref for p in self._s.chat_passages.values() if p.conversation_id == conversation_id), default=0
        ) + 1
        for chunk_id in fresh:
            chunk = self._s.chunks[chunk_id].chunk
            document = self._s.documents[chunk.document_id]
            passage = RetrievedPassage(
                id=self._s.next_id("chat_passage"), conversation_id=conversation_id, ref=next_ref, chunk_id=chunk_id,
                run_id=chunk.run_id, ordinal=chunk.ordinal, project_id=chunk.project_id,
                project_name=self._s.projects[chunk.project_id].name, document_id=chunk.document_id,
                document_name=_document_name(document.path), page_kind=chunk.page_kind, page_start=chunk.page_start,
                page_end=chunk.page_end, text=chunk.text, outdated=flags[chunk_id].outdated,
                document_absent=flags[chunk_id].document_absent, source_message_id=message_id,
                retrieved_at=self._s.now(),
            )
            self._s.chat_passages[passage.id] = passage
            existing[chunk_id] = next_ref
            next_ref += 1
        by_ref = {
            p.ref: self._passage_view(p) for p in self._s.chat_passages.values() if p.conversation_id == conversation_id
        }
        return [by_ref[existing[item.chunk_id]] for item in items]

    async def list_passages(
        self, conversation_id: int, refs: Sequence[int] | None = None
    ) -> list[RetrievedPassage]:
        conversation_id = _id(conversation_id, "conversation_id")
        wanted = None if refs is None else {_id(ref, "ref") for ref in refs}
        rows = [
            p for p in self._s.chat_passages.values()
            if p.conversation_id == conversation_id and (wanted is None or p.ref in wanted)
        ]
        return [self._passage_view(p) for p in sorted(rows, key=lambda p: p.ref)]

    async def get_passage_by_ref(self, conversation_id: int, ref: int) -> RetrievedPassage | None:
        if isinstance(ref, bool) or not isinstance(ref, int) or not 0 < ref < 2**31:
            return None
        conversation_id = _id(conversation_id, "conversation_id")
        for passage in self._s.chat_passages.values():
            if passage.conversation_id == conversation_id and passage.ref == ref:
                return self._passage_view(passage)
        return None

    async def get_neighbor_chunk(self, run_id: int, ordinal: int, direction: str) -> IndexChunk | None:
        _choice(direction, ("previous", "next"), "direction")
        target = _count(ordinal, "ordinal") + (1 if direction == "next" else -1)
        if target < 0:
            return None
        run_id = _id(run_id, "run_id")
        for stored in self._s.chunks.values():
            if stored.chunk.run_id == run_id and stored.chunk.ordinal == target:
                return stored.chunk
        return None

    async def record_tool_call(
        self,
        message_id: int,
        round: int,
        call_id: str,
        name: str,
        arguments: dict[str, Any],
        outcome: str,
        result: dict[str, Any] | None = None,
        truncated: bool = False,
    ) -> ToolInvocation:
        message_id = _id(message_id, "message_id")
        _count(round, "round", minimum=1)
        _choice(outcome, CHAT_TOOL_OUTCOMES, "outcome")
        if not isinstance(arguments, dict):
            raise errors.StoreValidationError("Os argumentos da chamada precisam ser um objeto.")
        if result is not None and not isinstance(result, dict):
            raise errors.StoreValidationError("O resultado da chamada precisa ser um objeto.")
        call = _text(call_id, "call_id")
        tool_name = _text(name, "name")
        arguments_json = _json(arguments)
        result_json = _json_or_none(result)
        if message_id not in self._s.chat_messages:
            self._s.next_id("chat_tool_call")
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        invocation = ToolInvocation(
            id=self._s.next_id("chat_tool_call"), message_id=message_id, round=round, call_id=call, name=tool_name,
            arguments=_from_json(arguments_json), outcome=outcome, result=_from_json(result_json),
            truncated=bool(truncated), created_at=self._s.now(),
        )
        self._s.chat_tool_calls[invocation.id] = invocation
        return invocation

    async def list_tool_results(
        self, conversation_id: int, message_id: int | None = None
    ) -> list[ToolInvocation]:
        conversation_id = _id(conversation_id, "conversation_id")
        if message_id is not None:
            message_id = _id(message_id, "message_id")
        rows = [
            t for t in self._s.chat_tool_calls.values()
            if self._s.chat_messages[t.message_id].conversation_id == conversation_id
            and (message_id is None or t.message_id == message_id) and t.result is not None
        ]
        return sorted(rows, key=lambda t: t.id)

    async def record_citations(self, message_id: int, citations: Sequence[CitationInput]) -> list[Citation]:
        message_id = _id(message_id, "message_id")
        items = list(citations)
        for item in items:
            if not isinstance(item, CitationInput):
                raise errors.StoreValidationError("As citações a gravar precisam ser CitationInput.")
        message = self._s.chat_messages.get(message_id)
        if message is None or message.role != "assistant":
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        passage_ids = sorted({item.passage_id for item in items if item.passage_id is not None})
        if passage_ids:
            found = sum(
                1 for pid in passage_ids
                if pid in self._s.chat_passages and self._s.chat_passages[pid].conversation_id == message.conversation_id
            )
            if found != len(passage_ids):
                raise errors.StoreValidationError("Alguma citação aponta para um trecho que não é desta conversa.")
        self._s.chat_citations = {k: v for k, v in self._s.chat_citations.items() if v[1] != message_id}
        for item in items:
            citation_id = self._s.next_id("chat_citation")
            self._s.chat_citations[citation_id] = (
                citation_id, message_id, item.ref, item.passage_id, item.status, item.span_start, item.span_end
            )
        return self._citations_of([message_id]).get(message_id, [])

    async def create_proposal(
        self,
        conversation_id: int,
        message_id: int,
        kind: str,
        document_id: int,
        document_name: str,
        project_id: int,
        reason: str,
        engine: str = "auto",
    ) -> ActionProposal:
        _choice(kind, PROPOSAL_KINDS, "kind")
        _choice(engine, REQUESTED_ENGINES, "engine")
        clean_reason = _text(reason, "reason").strip()
        if not 1 <= len(clean_reason) <= MAX_PROPOSAL_REASON_CHARS:
            raise errors.StoreValidationError(
                f"O campo reason precisa ter de 1 a {MAX_PROPOSAL_REASON_CHARS} caracteres."
            )
        conversation_id = _id(conversation_id, "conversation_id")
        message_id = _id(message_id, "message_id")
        document_id = _id(document_id, "document_id")
        name = _text(document_name, "document_name")
        project_id = _id(project_id, "project_id")
        message = self._s.chat_messages.get(message_id)
        if message is None or message.conversation_id != conversation_id or message.role != "assistant":
            raise errors.ChatMessageNotFoundError("Mensagem não encontrada.")
        proposal = ActionProposal(
            id=self._s.next_id("chat_proposal"), conversation_id=conversation_id, message_id=message_id, kind=kind,
            document_id=document_id, document_name=name, project_id=project_id, engine=engine, reason=clean_reason,
            status="pending", job_id=None, failure_code=None, failure_message=None, created_at=self._s.now(),
            decided_at=None,
        )
        self._s.chat_proposals[proposal.id] = proposal
        return proposal

    async def get_proposal(self, conversation_id: int, proposal_id: int) -> ActionProposal:
        proposal_id = _id(proposal_id, "proposal_id")
        conversation_id = _id(conversation_id, "conversation_id")
        proposal = self._s.chat_proposals.get(proposal_id)
        if proposal is None or proposal.conversation_id != conversation_id:
            raise errors.ProposalNotFoundError("Proposta não encontrada.")
        return proposal

    async def list_proposals(self, conversation_id: int, message_id: int | None = None) -> list[ActionProposal]:
        if message_id is not None:
            message_id = _id(message_id, "message_id")
        conversation_id = _id(conversation_id, "conversation_id")
        rows = [
            p for p in self._s.chat_proposals.values()
            if p.conversation_id == conversation_id and (message_id is None or p.message_id == message_id)
        ]
        return sorted(rows, key=lambda p: p.id)

    async def decline_proposal(self, conversation_id: int, proposal_id: int) -> ActionProposal:
        proposal_id = _id(proposal_id, "proposal_id")
        conversation_id = _id(conversation_id, "conversation_id")
        proposal = self._s.chat_proposals.get(proposal_id)
        if proposal is None or proposal.conversation_id != conversation_id:
            raise errors.ProposalNotFoundError("Proposta não encontrada.")
        if proposal.status == "declined":
            return proposal
        if proposal.status != "pending":
            raise errors.ProposalStateError("Uma proposta já confirmada ou que falhou não pode ser recusada.")
        proposal = replace(proposal, status="declined", decided_at=self._s.now())
        self._s.chat_proposals[proposal.id] = proposal
        return proposal

    async def confirm_proposal(self, conversation_id: int, proposal_id: int) -> ProposalConfirmation:
        proposal_id = _id(proposal_id, "proposal_id")
        conversation_id = _id(conversation_id, "conversation_id")
        proposal = self._s.chat_proposals.get(proposal_id)
        if proposal is None or proposal.conversation_id != conversation_id:
            raise errors.ProposalNotFoundError("Proposta não encontrada.")
        conversation = self._conversation(conversation_id)
        if conversation.mode != "full":
            raise errors.ProposalStateError("Uma conversa só de leitura não confirma propostas.")
        if proposal.status in ("declined", "failed"):
            raise errors.ProposalStateError("Uma proposta recusada ou que falhou não pode ser confirmada.")
        if proposal.status == "confirmed":
            return ProposalConfirmation(proposal, self._s.jobs.get(proposal.job_id) if proposal.job_id else None)
        document = self._s.documents.get(proposal.document_id)
        refusal: tuple[str, str] | None = None
        if document is None:
            refusal = "not_found", "O documento da proposta não existe mais; nada foi executado."
        elif conversation.project_id is not None and document.project_id != conversation.project_id:
            refusal = "out_of_scope", "O documento não pertence ao escopo desta conversa; nada foi executado."
        elif self._s.projects[document.project_id].status != "active":
            refusal = "project_archived", "O projeto do documento está arquivado; nada foi executado."
        job: Job | None = None
        if refusal is None:
            try:
                job = await self.create_job(document.id, proposal.engine)
            except errors.ActiveJobExistsError:
                refusal = (
                    "active_job_exists",
                    "O documento já tem um job pendente ou em andamento; nada foi executado.",
                )
        if refusal is not None:
            proposal = replace(
                proposal, status="failed", failure_code=refusal[0], failure_message=refusal[1],
                decided_at=self._s.now(),
            )
            self._s.chat_proposals[proposal.id] = proposal
            return ProposalConfirmation(proposal, None)
        proposal = replace(proposal, status="confirmed", job_id=job.id, decided_at=self._s.now())
        self._s.chat_proposals[proposal.id] = proposal
        return ProposalConfirmation(proposal, job, True, document.path)

    async def conversation_cost_totals(self, conversation_id: int) -> ChatCostTotals:
        conversation_id = _id(conversation_id, "conversation_id")
        self._conversation(conversation_id)
        messages = [
            m for m in self._s.chat_messages.values() if m.conversation_id == conversation_id and m.role == "assistant"
        ]

        def count(status: str) -> int:
            return sum(1 for m in messages if m.cost_status == status)

        return ChatCostTotals(
            computed_usd=sum(
                (m.cost_amount_usd for m in messages if m.cost_status == "computed" and m.cost_amount_usd is not None),
                Decimal(0),
            ),
            computed_messages=count("computed"), local_zero_messages=count("local_zero"),
            unknown_messages=count("unknown"), unavailable_messages=count("unavailable"),
        )


    # -- Gateway externo do chat (migração 0007, feature chat-gateway) --

    def _gateway_token(self, token_id: int) -> GatewayToken:
        token = self._s.gateway_tokens.get(token_id)
        if token is None:
            raise errors.GatewayTokenNotFoundError("Token não encontrado.")
        return token

    async def create_gateway_token(
        self, label: str, token_hash: bytes, cost_cap_usd: Any, expires_at: datetime, project_ids: Sequence[int]
    ) -> GatewayToken:
        clean = _gateway_label(label)
        digest = _gateway_token_hash(token_hash)
        cap = _gateway_cost_cap(cost_cap_usd)
        expiry = _gateway_expiry(expires_at)
        if isinstance(project_ids, (str, bytes)) or not isinstance(project_ids, Sequence):
            raise errors.GatewayScopeError("O escopo do token precisa ser uma lista de projetos.")
        scope = [_id(item, "project_ids") for item in project_ids]
        if not scope:
            raise errors.GatewayScopeError("O token precisa de pelo menos um projeto no escopo.")
        if len(set(scope)) != len(scope):
            raise errors.GatewayScopeError("O escopo do token não pode repetir projeto.")
        if any(item not in self._s.projects for item in scope):
            raise errors.ProjectNotFoundError("Projeto do escopo não encontrado.")
        if any(self._s.projects[item].status != "active" for item in scope):
            raise errors.ProjectArchivedError("Um projeto do escopo está arquivado.")
        if digest in self._s.gateway_token_hashes.values():
            self._s.next_id("gateway_token")
            raise errors.StoreDatabaseError("O banco recusou a gravação por duplicidade.")
        created = self._s.now()
        if expiry <= created:  # CHECK `expires_at > created_at`
            self._s.next_id("gateway_token")
            raise errors.StoreValidationError("Algum valor está fora do domínio aceito pelo banco.")
        token = GatewayToken(
            id=self._s.next_id("gateway_token"), label=clean, cost_cap_usd=cap, expires_at=expiry, created_at=created,
            project_ids=tuple(sorted(scope)),
        )
        self._s.gateway_tokens[token.id] = token
        self._s.gateway_token_hashes[token.id] = digest
        return token

    async def get_gateway_token(self, token_id: int) -> GatewayToken:
        return self._gateway_token(_id(token_id, "token_id"))

    async def find_gateway_token_by_hash(self, token_hash: bytes) -> GatewayToken | None:
        digest = _gateway_token_hash(token_hash)
        for token_id, stored in self._s.gateway_token_hashes.items():
            if stored == digest:
                return self._s.gateway_tokens[token_id]
        return None

    async def touch_gateway_token(self, token_id: int) -> None:
        token = self._gateway_token(_id(token_id, "token_id"))
        self._s.gateway_tokens[token.id] = replace(token, last_used_at=self._s.now())

    async def list_gateway_tokens(self, limit: int = 100, offset: int = 0) -> list[GatewayToken]:
        limit = _page_limit(limit, MAX_GATEWAY_PAGE)
        offset = _page_offset(offset)
        ordered = sorted(self._s.gateway_tokens.values(), key=lambda t: t.id, reverse=True)
        return ordered[offset : offset + limit]

    async def revoke_gateway_token(self, token_id: int) -> GatewayToken:
        token = self._gateway_token(_id(token_id, "token_id"))
        if token.revoked_at is None:
            token = replace(token, revoked_at=self._s.now())
            self._s.gateway_tokens[token.id] = token
        return token

    async def revoke_all_gateway_tokens(self) -> list[int]:
        now = self._s.now()
        revoked: list[int] = []
        for token in sorted(self._s.gateway_tokens.values(), key=lambda t: t.id):
            if token.revoked_at is None and token.expires_at > now:
                self._s.gateway_tokens[token.id] = replace(token, revoked_at=self._s.now())
                revoked.append(token.id)
        return revoked

    async def create_gateway_conversation(
        self, token_id: int, project_id: int, title: str | None = None
    ) -> Conversation:
        token = self._gateway_token(_id(token_id, "token_id"))
        project_id = _id(project_id, "project_id")
        if project_id not in token.project_ids:
            raise errors.GatewayScopeError("O projeto está fora do escopo do token.")
        conversation = await self.create_conversation(project_id, title, "read_only")
        self._s.gateway_conversations[conversation.id] = token.id
        return replace(conversation, gateway_token_id=token.id)

    async def get_gateway_conversation(self, token_id: int, conversation_id: int) -> Conversation:
        token_id = _id(token_id, "token_id")
        conversation_id = _id(conversation_id, "conversation_id")
        if self._s.gateway_conversations.get(conversation_id) != token_id:
            raise errors.ConversationNotFoundError("Conversa não encontrada.")
        return self._conversation_view(self._conversation(conversation_id))

    async def list_gateway_generations(self, token_id: int) -> list[tuple[int, int]]:
        token_id = _id(token_id, "token_id")
        mine = {c for c, t in self._s.gateway_conversations.items() if t == token_id}
        return sorted(
            ((m.conversation_id, m.id) for m in self._s.chat_messages.values()
             if m.conversation_id in mine and m.status == "generating"),
            key=lambda pair: pair[1],
        )

    async def list_gateway_usages(self, token_ids: Sequence[int]) -> dict[int, GatewayUsage]:
        ids = sorted({_id(item, "token_ids") for item in token_ids})
        usages: dict[int, GatewayUsage] = {}
        for token_id in ids:
            if token_id not in self._s.gateway_tokens:
                continue
            mine = {c for c, t in self._s.gateway_conversations.items() if t == token_id}
            messages = [m for m in self._s.chat_messages.values() if m.conversation_id in mine]
            assistant = [m for m in messages if m.role == "assistant"]
            usages[token_id] = GatewayUsage(
                computed_usd=sum(
                    (m.cost_amount_usd for m in assistant if m.cost_status == "computed" and m.cost_amount_usd is not None),
                    Decimal(0),
                ),
                unpriced_responses=sum(1 for m in assistant if m.cost_status in ("unknown", "unavailable")),
                local_zero_responses=sum(1 for m in assistant if m.cost_status == "local_zero"),
                active_generations=sum(1 for m in messages if m.status == "generating"),
            )
        return usages

    async def get_gateway_usage(self, token_id: int) -> GatewayUsage:
        token_id = _id(token_id, "token_id")
        usages = await self.list_gateway_usages([token_id])
        if token_id not in usages:
            raise errors.GatewayTokenNotFoundError("Token não encontrado.")
        return usages[token_id]

    async def record_gateway_access(
        self,
        *,
        method: str,
        route: str,
        status: int,
        outcome: str,
        source: str,
        token_id: int | None = None,
        origin: str | None = None,
        occurrences: int = 1,
        occurred_at: datetime | None = None,
        coalesce_window: timedelta | None = None,
        unattributed_cap: int | None = None,
    ) -> GatewayAccessRecord:
        _choice(method, GATEWAY_ACCESS_METHODS, "method")
        _choice(outcome, GATEWAY_ACCESS_OUTCOMES, "outcome")
        _choice(source, GATEWAY_ACCESS_SOURCES, "source")
        clean_route = _text(route, "route")
        if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599:
            raise errors.StoreValidationError("O status precisa ser um código HTTP de 100 a 599.")
        if isinstance(occurrences, bool) or not isinstance(occurrences, int) or not 1 <= occurrences < 2**31:
            raise errors.StoreValidationError("O campo occurrences precisa ser um inteiro maior ou igual a 1.")
        ip = _gateway_origin(origin)
        if occurred_at is not None and (not isinstance(occurred_at, datetime) or occurred_at.tzinfo is None):
            raise errors.StoreValidationError("O instante do registro precisa ter fuso horário.")
        if token_id is not None:
            token_id = _id(token_id, "token_id")
            if token_id not in self._s.gateway_tokens:
                self._s.next_id("gateway_access_record")  # o INSERT que viola a chave estrangeira consome a sequência
                raise errors.GatewayTokenNotFoundError("Token não encontrado.")
            record = GatewayAccessRecord(
                id=self._s.next_id("gateway_access_record"), occurred_at=occurred_at or self._s.now(), token_id=token_id,
                method=method, route=clean_route, status=status, outcome=outcome, origin=ip, occurrences=occurrences,
                source=source,
            )
            self._s.gateway_access[record.id] = record
            return record
        if isinstance(unattributed_cap, bool) or not isinstance(unattributed_cap, int) or unattributed_cap < 1:
            raise errors.StoreValidationError("O teto de registros sem token precisa ser um inteiro maior ou igual a 1.")
        if coalesce_window is not None and (not isinstance(coalesce_window, timedelta) or coalesce_window <= timedelta(0)):
            raise errors.StoreValidationError("A janela de coalescência precisa ser positiva.")
        record: GatewayAccessRecord | None = None
        if coalesce_window is not None:
            now = self._s.now()
            candidates = [
                r for r in self._s.gateway_access.values()
                if r.token_id is None and r.outcome == outcome and r.origin == ip and r.occurred_at >= now - coalesce_window
            ]
            if candidates:
                newest = max(candidates, key=lambda r: r.id)
                record = replace(newest, occurrences=newest.occurrences + occurrences)
                self._s.gateway_access[record.id] = record
        if record is None:
            record = GatewayAccessRecord(
                id=self._s.next_id("gateway_access_record"), occurred_at=occurred_at or self._s.now(), token_id=None,
                method=method, route=clean_route, status=status, outcome=outcome, origin=ip, occurrences=occurrences,
                source=source,
            )
            self._s.gateway_access[record.id] = record
        unattributed = sorted((r.id for r in self._s.gateway_access.values() if r.token_id is None), reverse=True)
        for old in unattributed[unattributed_cap:]:
            del self._s.gateway_access[old]
        return record

    async def list_gateway_access_records(
        self, token_id: int, limit: int = 100, offset: int = 0
    ) -> list[GatewayAccessRecord]:
        token_id = _id(token_id, "token_id")
        limit = _page_limit(limit, MAX_GATEWAY_PAGE)
        offset = _page_offset(offset)
        self._gateway_token(token_id)
        mine = sorted((r for r in self._s.gateway_access.values() if r.token_id == token_id), key=lambda r: r.id, reverse=True)
        return mine[offset : offset + limit]

    async def delete_gateway_access_records(self, token_id: int) -> int:
        token_id = _id(token_id, "token_id")
        self._gateway_token(token_id)
        doomed = [k for k, r in self._s.gateway_access.items() if r.token_id == token_id]
        for key in doomed:
            del self._s.gateway_access[key]
        return len(doomed)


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
