"""Camada de repositório assíncrona sobre o Postgres da stack local (contracts/repository.md).

`Store` abre um pool e expõe as operações; `Store.transaction()` devolve uma `StoreSession` com as MESMAS
operações todas na mesma transação. Fora de `transaction()`, cada operação roda na sua transação curta.

Regras de segurança aplicadas aqui (FR-015, FR-016, SC-007):
- toda consulta usa parâmetros `$n`; nenhum valor do usuário é concatenado em SQL (os únicos fragmentos de SQL
  montados em código são constantes fixas de `_TRANSITIONS`);
- erros do driver são traduzidos para a hierarquia própria com `raise ... from None`; da exceção do driver só se
  leem `sqlstate` e `constraint_name`; `message`, `detail` e `hint` do servidor nunca entram na mensagem;
- nenhuma operação lê, grava ou apaga arquivos do disco (FR-002, FR-011).
"""
from __future__ import annotations

import asyncio
import contextlib
import dataclasses
import functools
import ipaddress
import json
import math
import re
import unicodedata
from collections.abc import AsyncIterator, Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

import asyncpg

from .config import DbSettings
from .errors import (
    ActiveIndexRunExistsError,
    ActiveJobExistsError,
    ChatMessageNotFoundError,
    ChatMessageStateError,
    ConversationNotFoundError,
    DatabaseUnavailableError,
    DocumentNotFoundError,
    GatewayScopeError,
    GatewayTokenNotFoundError,
    GenerationActiveError,
    IndexRunIncompleteError,
    IndexRunNotFoundError,
    IndexScopeError,
    IndexScopeRefusedError,
    InvalidIndexRunTransitionError,
    InvalidJobTransitionError,
    JobNotFoundError,
    ProjectArchivedError,
    ProjectNameTakenError,
    ProjectNotFoundError,
    ProposalNotFoundError,
    ProposalStateError,
    StoreDatabaseError,
    StoreError,
    StoreNotFoundError,
    StoreValidationError,
)
from .models import (
    ASSISTANT_PROVIDERS,
    CHAT_COST_STATUSES,
    CHAT_MODES,
    CHAT_TOOL_OUTCOMES,
    DEFAULT_ASSISTANT_PROVIDER,
    DEFAULT_CHAT_MODE,
    DEFAULT_CHAT_TITLE,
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
    INDEX_SCOPES,
    MAX_CHAT_TITLE_CHARS,
    MAX_GATEWAY_LABEL_CHARS,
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
    PAGE_MAP_STATUSES,
    PageMapEntryRecord,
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

# Aviso do mapa que o banco recusou (a gravação do mapa degrada; o resultado do job é mantido — FR-013).
INDEX_SCOPE_UNREADABLE = (
    "Recusado: a marca do índice (real ou de teste) está ausente ou ilegível; nada foi alterado."
)
INDEX_SCOPE_NOT_TEST = "Recusado: este banco não está marcado como índice de teste; nada foi apagado."
INDEX_SCOPE_NAME_NOT_TEST = "Recusado: o nome deste banco não é o de um banco de teste; nada foi alterado."

PAGE_MAP_STORE_FAILED_WARNING = "O mapa de páginas não pôde ser gravado no banco; o resultado foi mantido sem ele."

MAX_EVENTS_PAGE = 500
MAX_UNPUBLISHED_PAGE = 100_000

# Índice de busca (feature document-index): candidatos por parte da busca (research.md Decision 8, FR-018), tamanho
# máximo do texto da consulta (contracts/http-index.md §Busca) e página da listagem de documentos do índice.
INDEX_CANDIDATES = 50
MAX_INDEX_QUERY_CHARS = 1000
MAX_INDEX_DOCUMENTS_PAGE = 500

# Assistente do acervo (feature chat-engine): página de mensagens/conversas (contracts/chat-http.md: 1..500), aviso gravado
# nas respostas órfãs (Decision 15) e a regra do identificador de modelo (a mesma de `api/routes/assistant.py`).
MAX_CHAT_PAGE = 500
API_RESTARTED_MESSAGE = "A API foi reiniciada durante a geração; a resposta ficou incompleta."
_MODEL_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

_NAME_INDEX = "projects_active_name_key"
_ACTIVE_GENERATION_INDEX = "chat_messages_one_generating_per_conversation"
_ACTIVE_JOB_INDEX = "jobs_one_active_per_document"
_ACTIVE_INDEX_RUN_INDEX = "index_runs_one_active_per_document"

# Transições de job (FR-010): estado novo -> (estados de origem aceitos, fragmento SET fixo).
# Os fragmentos são constantes do código; nenhum valor do usuário entra neles.
_TRANSITIONS: dict[str, tuple[tuple[str, ...], str]] = {
    "running": (("pending",), "started_at = now()"),
    "succeeded": (("running",), "finished_at = now()"),
    # `pending -> failed` (migração 0002): job cuja publicação na fila não foi confirmada nunca chegou a um worker.
    "failed": (("pending", "running"), "finished_at = now(), error_summary = $3"),
    "cancelled": (("pending", "running"), "finished_at = now()"),
}


# --- Validação de entrada -------------------------------------------------------------------------------


def _text(value: Any, label: str, *, allow_empty: bool = False) -> str:
    """Texto válido para o banco: `str`, sem caractere nulo e codificável em UTF-8."""
    if not isinstance(value, str):
        raise StoreValidationError(f"O campo {label} precisa ser um texto.")
    if not allow_empty and value.strip() == "":
        raise StoreValidationError(f"O campo {label} não pode ficar vazio.")
    if "\x00" in value:
        raise StoreValidationError(f"O campo {label} não pode conter o caractere nulo.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise StoreValidationError(f"O campo {label} contém caracteres inválidos.") from None
    return value


def _id(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**63:
        raise StoreValidationError(f"O identificador {label} precisa ser um inteiro positivo.")
    return value


def _choice(value: Any, allowed: Sequence[str], label: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise StoreValidationError(f"O campo {label} precisa ser um destes valores: {', '.join(allowed)}.")
    return value


def name_key(name: str) -> str:
    """Chave de unicidade do nome (FR-001): NFC + `casefold` + NFC, independente da localidade do banco."""
    return unicodedata.normalize("NFC", unicodedata.normalize("NFC", name).casefold())


# --- Tradução de erros do driver ------------------------------------------------------------------------


def _translate(
    exc: BaseException, *, fk_error: StoreError | None = None, command_timeout: float | None = None
) -> StoreError | None:
    """Converte um erro do driver em erro da camada; `None` quando não é erro do driver (propaga o original).

    Lê só `sqlstate` e `constraint_name`; o texto do servidor nunca é copiado (FR-016).
    """
    if isinstance(exc, StoreError):
        return None
    if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
        waited = f"em {command_timeout:g} s" if command_timeout else "no prazo"
        return DatabaseUnavailableError(f"O banco não respondeu {waited}; tente de novo.")
    if isinstance(exc, asyncpg.PostgresError):
        sqlstate = getattr(exc, "sqlstate", None) or ""
        if isinstance(exc, asyncpg.UniqueViolationError):
            constraint = getattr(exc, "constraint_name", None)
            if constraint == _NAME_INDEX:
                return ProjectNameTakenError("Já existe um projeto ativo com esse nome.")
            if constraint == _ACTIVE_JOB_INDEX:
                return ActiveJobExistsError("O documento já tem um job pendente ou em andamento.")
            if constraint == _ACTIVE_INDEX_RUN_INDEX:
                return ActiveIndexRunExistsError("O documento já tem uma indexação pendente ou em andamento.")
            if constraint == _ACTIVE_GENERATION_INDEX:
                return GenerationActiveError("A conversa já tem uma resposta em geração.")
            return StoreDatabaseError("O banco recusou a gravação por duplicidade.")
        if isinstance(exc, asyncpg.ForeignKeyViolationError):
            return fk_error or StoreValidationError(
                "Algum registro citado não existe ou não pertence a este projeto."
            )
        if isinstance(exc, asyncpg.CheckViolationError):
            return StoreValidationError("Algum valor está fora do domínio aceito pelo banco.")
        if isinstance(exc, asyncpg.PostgresConnectionError) or sqlstate.startswith("08") or isinstance(
            exc,
            (asyncpg.CannotConnectNowError, asyncpg.AdminShutdownError, asyncpg.QueryCanceledError),
        ):
            return DatabaseUnavailableError("A conexão com o banco foi perdida ou recusada; tente de novo.")
        if isinstance(exc, asyncpg.DataError) or sqlstate.startswith("22"):
            return StoreValidationError("Algum valor informado não é aceito pelo banco.")
        code = sqlstate or "desconhecido"
        return StoreDatabaseError(f"O banco recusou o comando (SQLSTATE {code}).")
    if isinstance(exc, (asyncpg.InterfaceError, OSError)):
        return DatabaseUnavailableError("A conexão com o banco foi perdida ou recusada; tente de novo.")
    return None


# --- Mapeamento de linhas -------------------------------------------------------------------------------


def _row_to_project(row: Any) -> Project:
    return Project(
        id=row["id"], name=row["name"], status=row["status"], created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def _row_to_source(row: Any) -> Source:
    return Source(
        id=row["id"], project_id=row["project_id"], kind=row["kind"], mode=row["mode"], path=row["path"],
        created_at=row["created_at"],
    )


def _row_to_document(row: Any) -> Document:
    return Document(
        id=row["id"], project_id=row["project_id"], source_id=row["source_id"], path=row["path"],
        created_at=row["created_at"],
    )


def _row_to_job(row: Any) -> Job:
    return Job(
        id=row["id"], project_id=row["project_id"], document_id=row["document_id"],
        requested_engine=row["requested_engine"], status=row["status"], requested_at=row["requested_at"],
        started_at=row["started_at"], finished_at=row["finished_at"], error_summary=row["error_summary"],
        published_at=row["published_at"],
    )


def _quality_from_row(row: Any) -> QualityRecord:
    return QualityRecord(
        score=row["score"], accepted=row["accepted"], tables_found=row["tables_found"],
        tables_expected=row["tables_expected"], chars_per_page=row["chars_per_page"],
        issues=tuple(row["issues"]),
    )


def _row_to_attempt(row: Any) -> Attempt:
    return Attempt(
        id=row["id"], job_id=row["job_id"], position=row["position"], engine=row["engine"],
        seconds=row["seconds"], quality=_quality_from_row(row) if row["score"] is not None else None,
        error=row["error"], created_at=row["created_at"],
    )


def _row_to_page_map(row: Any) -> PageMapRecord | None:
    """Mapa `present` lido de `job_page_maps` (colunas `pm_*` do `LEFT JOIN`); `None` se não há linha."""
    if row["pm_page_count"] is None:
        return None
    entries = row["pm_entries"]
    if isinstance(entries, (str, bytes)):  # sem codec jsonb registrado, o asyncpg devolve texto
        entries = json.loads(entries)
    return PageMapRecord(
        status="present",
        page_count=row["pm_page_count"],
        entries=tuple(
            PageMapEntryRecord(
                start=e["start"], end=e["end"], pages=tuple(e["pages"]), kind=e["kind"], source=e["source"]
            )
            for e in entries
        ),
        unlocated_pages=tuple(row["pm_unlocated_pages"]),
        warnings=tuple(row["page_map_warnings"]),
        format_version=row["pm_format_version"],
    )


def _row_to_result(row: Any, page_map: PageMapRecord | None = None) -> Result:
    keys = row.keys()
    return Result(
        job_id=row["job_id"], markdown_path=row["markdown_path"], engine=row["engine"],
        quality=_quality_from_row(row), created_at=row["created_at"],
        page_map_status=row["page_map_status"] if "page_map_status" in keys else None,
        page_map_warnings=tuple(row["page_map_warnings"]) if "page_map_warnings" in keys else (),
        page_map=page_map,
    )


def _check_page_map_record(page_map: Any) -> PageMapRecord:
    """Validação de domínio do argumento (a validação estrutural do mapa é do contrato da fila, na API)."""
    if not isinstance(page_map, PageMapRecord):
        raise StoreValidationError("O mapa de páginas precisa ser um PageMapRecord.")
    _choice(page_map.status, PAGE_MAP_STATUSES, "page_map.status")
    for warning in page_map.warnings:
        _text(warning, "page_map.warnings", allow_empty=True)
    if page_map.status == "unavailable":
        return page_map
    if page_map.format_version != 1 or isinstance(page_map.page_count, bool) or not isinstance(
        page_map.page_count, int
    ) or not 0 < page_map.page_count < 2**31:
        raise StoreValidationError("O mapa de páginas tem versão ou total de páginas inválido.")
    for entry in page_map.entries:
        if not isinstance(entry, PageMapEntryRecord):
            raise StoreValidationError("As entradas do mapa de páginas precisam ser PageMapEntryRecord.")
    if any(isinstance(p, bool) or not isinstance(p, int) for p in page_map.unlocated_pages):
        raise StoreValidationError("As páginas não localizadas precisam ser inteiros.")
    return page_map


def _entries_json(page_map: PageMapRecord) -> str:
    return json.dumps(
        [
            {"start": e.start, "end": e.end, "pages": list(e.pages), "kind": e.kind, "source": e.source}
            for e in page_map.entries
        ],
        ensure_ascii=False, separators=(",", ":"),
    )


def _row_to_event(row: Any) -> HistoryEvent:
    return HistoryEvent(
        id=row["id"], project_id=row["project_id"], document_id=row["document_id"], job_id=row["job_id"],
        event_type=row["event_type"], occurred_at=row["occurred_at"], message=row["message"],
    )


def _row_to_assistant_settings(row: Any) -> AssistantSettings:
    return AssistantSettings(
        provider=row["provider"], remote_model=row["remote_model"], local_model=row["local_model"],
        updated_at=row["updated_at"],
    )


def _row_to_notice_acceptance(row: Any) -> NoticeAcceptance:
    return NoticeAcceptance(
        id=row["id"], notice_version=row["notice_version"], accepted_at=row["accepted_at"],
    )


def _row_to_embedding_model(row: Any) -> EmbeddingModel:
    return EmbeddingModel(
        id=row["id"], name=row["name"], revision=row["revision"], dimension=row["dimension"],
        created_at=row["created_at"],
    )


def _row_to_index_request(row: Any) -> IndexRequest:
    return IndexRequest(
        id=row["id"], project_id=row["project_id"], kind=row["kind"], document_count=row["document_count"],
        created_at=row["created_at"], finished_at=row["finished_at"],
    )


def _row_to_index_settings(row: Any) -> IndexSettings:
    return IndexSettings(
        project_id=row["project_id"], auto_index=row["auto_index"], sample_request_id=row["sample_request_id"],
        full_load_confirmed_at=row["full_load_confirmed_at"], updated_at=row["updated_at"],
    )


def _row_to_index_run(row: Any) -> IndexRun:
    return IndexRun(
        id=row["id"], project_id=row["project_id"], document_id=row["document_id"], request_id=row["request_id"],
        job_id=row["job_id"], embedding_model_id=row["embedding_model_id"], status=row["status"],
        batch_count=row["batch_count"], chunk_count=row["chunk_count"], attempts=row["attempts"],
        error_code=row["error_code"], error_message=row["error_message"], requested_at=row["requested_at"],
        started_at=row["started_at"], finished_at=row["finished_at"], run_nonce=row["run_nonce"],
    )


def _row_to_index_chunk(row: Any) -> IndexChunk:
    return IndexChunk(
        id=row["id"], run_id=row["run_id"], project_id=row["project_id"], document_id=row["document_id"],
        embedding_model_id=row["embedding_model_id"], ordinal=row["ordinal"], page_kind=row["page_kind"],
        page_start=row["page_start"], page_end=row["page_end"], char_start=row["char_start"],
        char_end=row["char_end"], text=row["text"],
    )


def _row_to_removal_confirmation(row: Any) -> IndexRemovalConfirmation:
    return IndexRemovalConfirmation(
        id=row["id"], project_id=row["project_id"], operation=row["operation"],
        documents_count=row["documents_count"], chunks_count=row["chunks_count"], created_at=row["created_at"],
        expires_at=row["expires_at"], used_at=row["used_at"], token_sha256=bytes(row["token_sha256"]),
    )


def _row_to_index_removal(row: Any) -> IndexRemoval:
    return IndexRemoval(
        id=row["id"], project_id=row["project_id"], operation=row["operation"],
        documents_count=row["documents_count"], chunks_count=row["chunks_count"], origin=row["origin"],
        removed_at=row["removed_at"],
    )


def _row_to_deletion_audit(row: Any) -> ProjectDeletionAudit:
    return ProjectDeletionAudit(
        id=row["id"], project_id=row["project_id"], documents_count=row["documents_count"],
        chunks_count=row["chunks_count"], origin=row["origin"], removed_at=row["removed_at"],
    )


# Mensagens fixas do histórico da trava (FR-030): só a operação e contagens inteiras; nunca nome, caminho, texto de
# trecho nem token (FR-040).
REMOVAL_LABELS = {
    "delete_index": "apagar o índice do projeto",
    "rebuild_index": "reindexar todo o índice do projeto",
    "delete_project": "excluir o projeto com índice",
    "delete_documents": "remover documentos do índice",
    "document_reprocess": "reprocessar um documento",
}


def _removal_args(operation: Any, documents: Any, chunks: Any, *, reprocess: bool = False) -> tuple[str, int, int]:
    allowed = INDEX_REMOVAL_OPERATIONS if reprocess else REMOVAL_OPERATIONS
    return _choice(operation, allowed, "operation"), _count(documents, "documents"), _count(chunks, "chunks")


def _row_count(tag: str) -> int:
    return int(tag.rsplit(" ", 1)[-1])


def _row_to_index_document(row: Any) -> IndexDocument:
    return IndexDocument(
        document_id=row["document_id"], project_id=row["project_id"], active_run_id=row["active_run_id"],
        absent_at=row["absent_at"], updated_at=row["updated_at"],
    )


def _row_to_index_document_state(row: Any) -> IndexDocumentState:
    return IndexDocumentState(
        document_id=row["document_id"], project_id=row["project_id"], state=row["state"], reason=row["reason"],
        active_run_id=row["active_run_id"], searchable_chunks=row["searchable_chunks"],
        last_run_id=row["last_run_id"], last_run_status=row["last_run_status"],
        last_error_code=row["last_error_code"], last_error_message=row["last_error_message"],
        last_finished_at=row["last_finished_at"], last_attempts=row["last_attempts"],
        path=row["path"], active_job_id=row["active_job_id"], stale_active=bool(row["stale_active"]),
    )


# --- Assistente do acervo (migração 0006): validação e mapeamento ---------------------------------------------


def _chat_title(title: Any) -> str:
    if title is None:
        return DEFAULT_CHAT_TITLE
    clean = _text(title, "title").strip()
    if not 1 <= len(clean) <= MAX_CHAT_TITLE_CHARS:
        raise StoreValidationError(f"O título precisa ter de 1 a {MAX_CHAT_TITLE_CHARS} caracteres.")
    return clean


def _page_limit(limit: Any, maximum: int) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= maximum:
        raise StoreValidationError(f"O limite precisa estar entre 1 e {maximum}.")
    return limit


def _page_offset(offset: Any) -> int:
    if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
        raise StoreValidationError("O deslocamento (offset) não pode ser negativo.")
    return offset


def _optional_text(value: Any, label: str) -> str | None:
    return None if value is None else _text(value, label, allow_empty=True)


def _strip_nul(value: Any) -> Any:
    """Remove o caractere nulo de todo texto de um valor JSON (o `jsonb` do Postgres não o aceita)."""
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_strip_nul(key): _strip_nul(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_strip_nul(item) for item in value]
    return value


def _json(value: Any) -> str:
    try:
        return json.dumps(_strip_nul(value), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError):
        raise StoreValidationError("Algum valor informado não pode ser gravado como JSON.") from None


def _json_or_none(value: Any) -> str | None:
    return None if value is None else _json(value)


def _from_json(value: Any) -> Any:
    """`jsonb` sem codec registrado chega como texto (mesma convenção de `_row_to_page_map`)."""
    return json.loads(value) if isinstance(value, (str, bytes)) else value


def _cost_amount(value: Any) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise StoreValidationError("O valor do custo precisa ser um decimal, inteiro ou texto numérico.")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise StoreValidationError("O valor do custo não é um número.") from None
    if not amount.is_finite() or amount < 0:
        raise StoreValidationError("O valor do custo precisa ser finito e não negativo.")
    return amount


# --- Gateway externo do chat (migração 0007, feature chat-gateway) -----------------------------------------

MAX_GATEWAY_PAGE = 500  # mesma página das demais listagens do assistente (`MAX_CHAT_PAGE`)
_TOKEN_HASH_BYTES = 32  # SHA-256 do valor do token; o valor nunca chega ao store

_GATEWAY_TOKEN_SELECT = (
    "SELECT t.id, t.label, t.cost_cap_usd, t.expires_at, t.created_at, t.revoked_at, t.last_used_at, "
    "COALESCE((SELECT array_agg(s.project_id ORDER BY s.project_id) FROM gateway_token_projects s "
    "WHERE s.token_id = t.id), '{}'::bigint[]) AS project_ids FROM gateway_tokens t "
)
_GATEWAY_TOKEN_BY_ID = _GATEWAY_TOKEN_SELECT + "WHERE t.id = $1"
_GATEWAY_TOKEN_BY_HASH = _GATEWAY_TOKEN_SELECT + "WHERE t.token_hash = $1"
_GATEWAY_TOKEN_PAGE = _GATEWAY_TOKEN_SELECT + "ORDER BY t.id DESC LIMIT $1 OFFSET $2"


def _row_to_gateway_token(row: Any) -> GatewayToken:
    return GatewayToken(
        id=row["id"], label=row["label"], cost_cap_usd=Decimal(row["cost_cap_usd"]), expires_at=row["expires_at"],
        created_at=row["created_at"], revoked_at=row["revoked_at"], last_used_at=row["last_used_at"],
        project_ids=tuple(row["project_ids"]),
    )


def _row_to_gateway_access_record(row: Any) -> GatewayAccessRecord:
    origin = row["origin"]
    return GatewayAccessRecord(
        id=row["id"], occurred_at=row["occurred_at"], token_id=row["token_id"], method=row["method"],
        route=row["route"], status=row["status"], outcome=row["outcome"],
        origin=None if origin is None else str(origin), occurrences=row["occurrences"], source=row["source"],
    )


def _gateway_label(label: Any) -> str:
    clean = _text(label, "label").strip()
    if not 1 <= len(clean) <= MAX_GATEWAY_LABEL_CHARS:
        raise StoreValidationError(f"O rótulo precisa ter de 1 a {MAX_GATEWAY_LABEL_CHARS} caracteres.")
    return clean


def _gateway_cost_cap(value: Any) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise StoreValidationError("O teto de custo precisa ser um decimal, inteiro ou texto numérico.")
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise StoreValidationError("O teto de custo não é um número.") from None
    if not amount.is_finite() or amount <= 0:
        raise StoreValidationError("O teto de custo precisa ser finito e maior que zero.")
    return amount


def _gateway_expiry(value: Any) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise StoreValidationError("A validade precisa ser uma data e hora com fuso.")
    if value <= datetime.now(timezone.utc):
        raise StoreValidationError("A validade precisa estar no futuro.")
    return value


def _gateway_token_hash(value: Any) -> bytes:
    if not isinstance(value, bytes) or len(value) != _TOKEN_HASH_BYTES:
        raise StoreValidationError(f"O hash do token precisa ter {_TOKEN_HASH_BYTES} bytes.")
    return value


def _gateway_origin(value: Any) -> str | None:
    """IP de origem normalizado; qualquer texto que não seja um IP vira `None` (nunca texto livre do cliente)."""
    if not isinstance(value, str):
        return None
    try:
        return str(ipaddress.ip_address(value.strip().split("%", 1)[0]))
    except ValueError:
        return None


def _document_name(path: str) -> str:
    """Último componente do caminho (mesma regra de `api/search_service.py`, contracts/http-index.md)."""
    return path.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]


# Trecho recuperado com o estado ATUAL do documento (calculado na leitura, nunca gravado): `deleted` (documento não
# existe mais), `absent` (`index_documents.absent_at`), `changed` (outra run ativa) ou `current` (data-model.md).
_PASSAGE_SELECT = (
    "SELECT p.*, CASE WHEN d.id IS NULL THEN 'deleted' WHEN idx.absent_at IS NOT NULL THEN 'absent' "
    "WHEN idx.active_run_id IS DISTINCT FROM p.run_id THEN 'changed' ELSE 'current' END AS document_state "
    "FROM chat_passages p LEFT JOIN documents d ON d.id = p.document_id "
    "LEFT JOIN index_documents idx ON idx.document_id = p.document_id"
)
_PASSAGES_LIST_SQL = (
    _PASSAGE_SELECT + " WHERE p.conversation_id = $1 AND ($2::int[] IS NULL OR p.ref = ANY($2::int[])) ORDER BY p.ref"
)
_PASSAGE_BY_REF_SQL = _PASSAGE_SELECT + " WHERE p.conversation_id = $1 AND p.ref = $2"
_CITATIONS_SQL = (
    "SELECT ci.id AS citation_id, ci.message_id, ci.ref AS citation_ref, ci.status AS citation_status, "
    "ci.span_start, ci.span_end, ps.* FROM chat_citations ci LEFT JOIN ("
    + _PASSAGE_SELECT
    + ") ps ON ps.id = ci.passage_id "
    "WHERE ci.message_id = ANY($1::bigint[]) ORDER BY ci.message_id, ci.span_start, ci.id"
)


def _row_to_conversation(row: Any) -> Conversation:
    return Conversation(
        id=row["id"], project_id=row["project_id"], title=row["title"], mode=row["mode"],
        created_at=row["created_at"], updated_at=row["updated_at"], project_name=row["project_name"],
        gateway_token_id=row["gateway_token_id"],
    )


def _row_to_chat_message(row: Any, citations: tuple[Citation, ...] = ()) -> ChatMessage:
    return ChatMessage(
        id=row["id"], conversation_id=row["conversation_id"], role=row["role"], content=row["content"],
        status=row["status"], status_reason=row["status_reason"], error_message=row["error_message"],
        provider=row["provider"], model=row["model"], finish_reason=row["finish_reason"],
        provider_finish_reason=row["provider_finish_reason"],
        usage=_from_json(row["usage"]), cost_status=row["cost_status"], cost_amount_usd=row["cost_amount_usd"],
        cost_calls=_from_json(row["cost_calls"]), annotations=_from_json(row["annotations"]),
        notices=_from_json(row["notices"]), tool_rounds=row["tool_rounds"], created_at=row["created_at"],
        finished_at=row["finished_at"], citations=citations,
    )


def _row_to_passage(row: Any) -> RetrievedPassage:
    return RetrievedPassage(
        id=row["id"], conversation_id=row["conversation_id"], ref=row["ref"], chunk_id=row["chunk_id"],
        run_id=row["run_id"], ordinal=row["ordinal"], project_id=row["project_id"],
        project_name=row["project_name"], document_id=row["document_id"], document_name=row["document_name"],
        page_kind=row["page_kind"], page_start=row["page_start"], page_end=row["page_end"], text=row["text"],
        outdated=row["outdated"], document_absent=row["document_absent"],
        source_message_id=row["source_message_id"], retrieved_at=row["retrieved_at"],
        document_state=row["document_state"],
    )


def _row_to_tool_invocation(row: Any) -> ToolInvocation:
    return ToolInvocation(
        id=row["id"], message_id=row["message_id"], round=row["round"], call_id=row["call_id"], name=row["name"],
        arguments=_from_json(row["arguments"]), outcome=row["outcome"], result=_from_json(row["result"]),
        truncated=row["truncated"], created_at=row["created_at"],
    )


def _row_to_proposal(row: Any) -> ActionProposal:
    return ActionProposal(
        id=row["id"], conversation_id=row["conversation_id"], message_id=row["message_id"], kind=row["kind"],
        document_id=row["document_id"], document_name=row["document_name"], project_id=row["project_id"],
        engine=row["engine"], reason=row["reason"], status=row["status"], job_id=row["job_id"],
        failure_code=row["failure_code"], failure_message=row["failure_message"], created_at=row["created_at"],
        decided_at=row["decided_at"],
    )


def _count(value: Any, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value < 2**31:
        raise StoreValidationError(f"O campo {label} precisa ser um inteiro maior ou igual a {minimum}.")
    return value


def vector_text(values: Any, label: str) -> str:
    """Vetor como texto `[x,y,...]` para o cast `::vector` (dec-028; sem o pacote Python `pgvector`).

    Recusa o que não for sequência de `EMBEDDING_DIMENSION` números finitos (NaN, infinito e booleanos incluídos).
    """
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        raise StoreValidationError(f"O vetor {label} precisa ser uma sequência de números.")
    if len(values) != EMBEDDING_DIMENSION:
        raise StoreValidationError(f"O vetor {label} precisa ter {EMBEDDING_DIMENSION} dimensões.")
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise StoreValidationError(f"O vetor {label} só aceita números finitos.")
    return "[" + ",".join(repr(float(value)) for value in values) + "]"


def index_status_from_states(project_id: int, states: Sequence[IndexDocumentState]) -> IndexStatus:
    """Soma as categorias já calculadas do estado gravado (compartilhada com o `FakeStore`, FR-020, FR-021)."""

    def count(name: str) -> int:
        return sum(1 for item in states if item.state == name)

    def reason(name: str) -> int:
        return sum(1 for item in states if item.state == "not_eligible" and item.reason == name)

    indexed, failed, pending = count("indexed"), count("failed"), count("pending")
    in_progress, outdated = count("in_progress"), count("outdated")
    eligible = indexed + failed + pending + in_progress + outdated
    not_eligible, absent = count("not_eligible"), count("absent")
    return IndexStatus(
        project_id=project_id, total=eligible + not_eligible + absent, eligible=eligible, indexed=indexed,
        failed=failed, pending=pending, in_progress=in_progress, outdated=outdated,
        not_eligible=not_eligible, absent=absent,
        not_eligible_no_result=reason("no_result"), not_eligible_no_page_map=reason("no_page_map"),
        not_eligible_page_map_unavailable=reason("page_map_unavailable"),
        searchable_chunks=sum(item.searchable_chunks for item in states),
    )


def _index_query(query: Any) -> str:
    """Texto da busca: 1 a `MAX_INDEX_QUERY_CHARS` caracteres depois de tirar os espaços das pontas (FR-018)."""
    clean = _text(query, "query").strip()
    if not 1 <= len(clean) <= MAX_INDEX_QUERY_CHARS:
        raise StoreValidationError(
            f"A consulta precisa ter entre 1 e {MAX_INDEX_QUERY_CHARS} caracteres."
        )
    return clean


MAX_SEARCH_DOCUMENT_IDS = 100  # teto do filtro `document_ids` da busca (contracts/http-index.md §POST search)
MAX_SEARCH_STATEMENT_TIMEOUT_MS = 60_000


def _search_document_ids(document_ids: Any) -> list[int] | None:
    """Filtro de documentos da busca: `None` = sem filtro; senão 1 a 100 inteiros positivos (sem repetição)."""
    if document_ids is None:
        return None
    if isinstance(document_ids, (str, bytes)) or not isinstance(document_ids, Sequence):
        raise StoreValidationError("O filtro de documentos precisa ser uma lista de identificadores.")
    ids = [_id(item, "document_id") for item in document_ids]
    if not 1 <= len(ids) <= MAX_SEARCH_DOCUMENT_IDS:
        raise StoreValidationError(f"O filtro de documentos aceita de 1 a {MAX_SEARCH_DOCUMENT_IDS} identificadores.")
    return sorted(set(ids))


def _statement_timeout(value: Any) -> int | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SEARCH_STATEMENT_TIMEOUT_MS:
        raise StoreValidationError(
            f"O prazo da consulta precisa estar entre 1 e {MAX_SEARCH_STATEMENT_TIMEOUT_MS} milissegundos."
        )
    return value


def _candidate_limit(limit: Any) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= INDEX_CANDIDATES:
        raise StoreValidationError(f"O limite de candidatos precisa estar entre 1 e {INDEX_CANDIDATES}.")
    return limit


def _version(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 0 < value < 2**31:
        raise StoreValidationError("A versão do aviso precisa ser um inteiro positivo.")
    return value


# --- Execução de SQL (ponto único) ----------------------------------------------------------------------


class _Executor:
    """Único ponto por onde o SQL do repositório passa: conta consultas e traduz erros do driver."""

    def __init__(self, connection: Any, store: "Store") -> None:
        self._connection = connection
        self._store = store

    async def _run(self, method: str, sql: str, args: tuple[Any, ...], fk_error: StoreError | None) -> Any:
        self._store._queries += 1
        try:
            return await getattr(self._connection, method)(sql, *args)
        except Exception as exc:
            translated = _translate(exc, fk_error=fk_error, command_timeout=self._store._command_timeout)
            if translated is None:
                raise
            raise translated from None

    @contextlib.asynccontextmanager
    async def savepoint(self) -> AsyncIterator[None]:
        """Ponto de salvamento dentro da transação aberta: um erro aqui dentro desfaz só o que ele gravou."""
        async with self._connection.transaction():
            yield

    async def fetch(self, sql: str, *args: Any, fk_error: StoreError | None = None) -> list[Any]:
        return await self._run("fetch", sql, args, fk_error)

    async def fetchrow(self, sql: str, *args: Any, fk_error: StoreError | None = None) -> Any:
        return await self._run("fetchrow", sql, args, fk_error)

    async def fetchval(self, sql: str, *args: Any, fk_error: StoreError | None = None) -> Any:
        return await self._run("fetchval", sql, args, fk_error)

    async def execute(self, sql: str, *args: Any, fk_error: StoreError | None = None) -> str:
        return await self._run("execute", sql, args, fk_error)


# --- Operações ------------------------------------------------------------------------------------------


class StoreSession:
    """Operações do repositório sobre uma conexão e uma transação já abertas por `Store`.

    Não é construída diretamente: use `Store.transaction()` ou chame as operações em `Store`.
    """

    def __init__(self, executor: _Executor) -> None:
        self._db = executor

    # -- Eventos (uso interno) --

    async def _emit(
        self, project_id: int, event_type: str, message: str, *, document_id: int | None = None,
        job_id: int | None = None,
    ) -> HistoryEvent:
        row = await self._db.fetchrow(
            "INSERT INTO history_events (project_id, document_id, job_id, event_type, message) "
            "VALUES ($1, $2, $3, $4, $5) RETURNING *",
            project_id, document_id, job_id, event_type, message,
        )
        return _row_to_event(row)

    # -- Projetos --

    async def create_project(self, name: str) -> Project:
        """Cria projeto ativo; o nome é gravado sem espaços nas pontas (FR-001)."""
        clean = _text(name, "name").strip()
        row = await self._db.fetchrow(
            "INSERT INTO projects (name, name_key) VALUES ($1, $2) "
            "ON CONFLICT (name_key) WHERE status = 'active' DO NOTHING RETURNING *",
            clean, name_key(clean),
        )
        if row is None:
            raise ProjectNameTakenError("Já existe um projeto ativo com esse nome.")
        project = _row_to_project(row)
        await self._emit(project.id, "project_created", "Projeto criado.")
        return project

    async def get_project(self, project_id: int) -> Project:
        row = await self._db.fetchrow("SELECT * FROM projects WHERE id = $1", _id(project_id, "project_id"))
        if row is None:
            raise ProjectNotFoundError("Projeto não encontrado.")
        return _row_to_project(row)

    async def list_projects(self, include_archived: bool = False) -> list[Project]:
        rows = await self._db.fetch(
            "SELECT * FROM projects WHERE ($1::boolean OR status = 'active') ORDER BY created_at, id",
            bool(include_archived),
        )
        return [_row_to_project(row) for row in rows]

    async def _lock_project(self, project_id: int) -> Any:
        row = await self._db.fetchrow("SELECT * FROM projects WHERE id = $1 FOR UPDATE", _id(project_id, "project_id"))
        if row is None:
            raise ProjectNotFoundError("Projeto não encontrado.")
        return row

    async def _require_project(self, project_id: int) -> None:
        """Só no caso de resultado vazio: distingue "sem registros" de "projeto inexistente"."""
        if await self._db.fetchval("SELECT 1 FROM projects WHERE id = $1", project_id) is None:
            raise ProjectNotFoundError("Projeto não encontrado.")

    async def _cancel_open_jobs(self, project_id: int) -> list[tuple[int, int]]:
        """Cancela jobs pendentes/em andamento do projeto; devolve `(job_id, document_id)` em ordem de id."""
        rows = await self._db.fetch(
            "UPDATE jobs SET status = 'cancelled', finished_at = now() "
            "WHERE project_id = $1 AND status IN ('pending', 'running') RETURNING id, document_id",
            project_id,
        )
        return sorted((row["id"], row["document_id"]) for row in rows)

    async def archive_project(self, project_id: int) -> ArchiveOutcome:
        """Arquiva, cancela os jobs não finais e grava um evento por job e um `project_archived` (FR-011)."""
        current = await self._lock_project(project_id)
        if current["status"] == "archived":
            raise StoreValidationError("O projeto já está arquivado.")
        row = await self._db.fetchrow(
            "UPDATE projects SET status = 'archived', updated_at = now() WHERE id = $1 RETURNING *", project_id
        )
        cancelled = await self._cancel_open_jobs(project_id)
        for job_id, document_id in cancelled:
            await self._emit(
                project_id, "job_cancelled", "Job cancelado porque o projeto foi arquivado.",
                document_id=document_id, job_id=job_id,
            )
        await self._emit(project_id, "project_archived", "Projeto arquivado.")
        return ArchiveOutcome(project=_row_to_project(row), cancelled_job_ids=tuple(j for j, _ in cancelled))

    async def unarchive_project(self, project_id: int) -> Project:
        """Reativa o projeto; recusa se outro projeto ativo já usa o nome (sem renomear nada)."""
        current = await self._lock_project(project_id)
        if current["status"] == "active":
            raise StoreValidationError("O projeto já está ativo.")
        row = await self._db.fetchrow(
            "UPDATE projects SET status = 'active', updated_at = now() WHERE id = $1 RETURNING *", project_id
        )
        await self._emit(project_id, "project_unarchived", "Projeto desarquivado.")
        return _row_to_project(row)

    async def rename_project(self, project_id: int, name: str) -> Project:
        """Renomeia o projeto (nome sem espaços nas pontas); emite `project_renamed` (FR-002).

        Mesmo `name_key` do próprio projeto só atualiza a grafia; chave em uso por OUTRO projeto ativo é
        recusada pelo índice `projects_active_name_key` (`ProjectNameTakenError`).
        """
        project_id = _id(project_id, "project_id")
        clean = _text(name, "name").strip()
        await self._lock_project(project_id)
        row = await self._db.fetchrow(
            "UPDATE projects SET name = $2, name_key = $3, updated_at = now() WHERE id = $1 RETURNING *",
            project_id, clean, name_key(clean),
        )
        await self._emit(project_id, "project_renamed", "Projeto renomeado.")
        return _row_to_project(row)

    async def delete_project(self, project_id: int) -> None:
        """Cancela jobs não finais e remove o projeto; a cascata remove o resto. Nenhum arquivo é tocado."""
        await self._lock_project(project_id)
        await self._cancel_open_jobs(project_id)
        await self._db.execute("DELETE FROM projects WHERE id = $1", project_id)

    # -- Fontes e documentos --

    async def add_source(self, project_id: int, kind: str, mode: str, path: str) -> Source:
        """Registra a fonte sem verificar o caminho no disco (FR-002)."""
        project_id = _id(project_id, "project_id")
        _choice(kind, SOURCE_KINDS, "kind")
        _choice(mode, SOURCE_MODES, "mode")
        _text(path, "path")
        row = await self._db.fetchrow(
            "INSERT INTO sources (project_id, kind, mode, path) VALUES ($1, $2, $3, $4) RETURNING *",
            project_id, kind, mode, path,
            fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        source = _row_to_source(row)
        await self._emit(project_id, "source_added", "Fonte adicionada.")
        return source

    async def get_source(self, source_id: int) -> Source:
        row = await self._db.fetchrow("SELECT * FROM sources WHERE id = $1", _id(source_id, "source_id"))
        if row is None:
            raise StoreNotFoundError("Fonte não encontrada.")
        return _row_to_source(row)

    async def list_sources(self, project_id: int) -> list[Source]:
        """Fontes do projeto por `id`; projeto inexistente é `ProjectNotFoundError`."""
        project_id = _id(project_id, "project_id")
        rows = await self._db.fetch("SELECT * FROM sources WHERE project_id = $1 ORDER BY id", project_id)
        if not rows:
            await self._require_project(project_id)
        return [_row_to_source(row) for row in rows]

    async def get_document(self, document_id: int) -> Document:
        row = await self._db.fetchrow("SELECT * FROM documents WHERE id = $1", _id(document_id, "document_id"))
        if row is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        return _row_to_document(row)

    async def add_document(self, project_id: int, source_id: int, path: str) -> tuple[Document, bool]:
        """Registra o documento; se o caminho já existe no projeto, devolve o existente (fonte original)."""
        project_id = _id(project_id, "project_id")
        source_id = _id(source_id, "source_id")
        _text(path, "path")
        owned = await self._db.fetchval(
            "SELECT 1 FROM sources WHERE id = $1 AND project_id = $2", source_id, project_id
        )
        if owned is None:
            exists = await self._db.fetchval("SELECT 1 FROM projects WHERE id = $1", project_id)
            if exists is None:
                raise ProjectNotFoundError("Projeto não encontrado.")
            raise StoreValidationError("A fonte informada não existe ou não pertence a este projeto.")
        row = await self._db.fetchrow(
            "INSERT INTO documents (project_id, source_id, path) VALUES ($1, $2, $3) "
            "ON CONFLICT (project_id, path) DO NOTHING RETURNING *",
            project_id, source_id, path,
        )
        if row is None:
            existing = await self._db.fetchrow(
                "SELECT * FROM documents WHERE project_id = $1 AND path = $2", project_id, path
            )
            return _row_to_document(existing), False
        document = _row_to_document(row)
        await self._emit(project_id, "document_added", "Documento adicionado.", document_id=document.id)
        return document, True

    async def list_documents(self, project_id: int) -> list[DocumentStatus]:
        """Documentos do projeto com status derivado e resumo do último resultado, em UMA consulta (FR-009)."""
        project_id = _id(project_id, "project_id")
        rows = await self._db.fetch(
            """
            SELECT d.id AS document_id, d.project_id, d.source_id, d.path,
                   lj.id AS latest_job_id, lj.status AS latest_status, lj.requested_at AS latest_requested_at,
                   lr.job_id AS result_job_id, lr.markdown_path AS result_markdown_path,
                   lr.engine AS result_engine, lr.score AS result_score, lr.accepted AS result_accepted,
                   lr.created_at AS result_created_at
              FROM documents d
              LEFT JOIN LATERAL (
                    SELECT j.id, j.status, j.requested_at FROM jobs j
                     WHERE j.document_id = d.id
                     ORDER BY j.requested_at DESC, j.id DESC LIMIT 1
              ) lj ON true
              LEFT JOIN LATERAL (
                    SELECT r.job_id, r.markdown_path, r.engine, r.score, r.accepted, r.created_at
                      FROM jobs j2 JOIN job_results r ON r.job_id = j2.id
                     WHERE j2.document_id = d.id AND j2.status = 'succeeded'
                     ORDER BY j2.requested_at DESC, j2.id DESC LIMIT 1
              ) lr ON true
             WHERE d.project_id = $1
             ORDER BY d.id
            """,
            project_id,
        )
        if not rows:
            # Só no caso vazio: distingue "projeto sem documentos" de "projeto inexistente".
            if await self._db.fetchval("SELECT 1 FROM projects WHERE id = $1", project_id) is None:
                raise ProjectNotFoundError("Projeto não encontrado.")
            return []
        statuses = []
        for row in rows:
            summary = None
            if row["result_job_id"] is not None:
                summary = ResultSummary(
                    job_id=row["result_job_id"], markdown_path=row["result_markdown_path"],
                    engine=row["result_engine"], score=row["result_score"], accepted=row["result_accepted"],
                    created_at=row["result_created_at"],
                )
            statuses.append(
                DocumentStatus(
                    document_id=row["document_id"], project_id=row["project_id"], source_id=row["source_id"],
                    path=row["path"], status=row["latest_status"] or NOT_PROCESSED,
                    latest_job_id=row["latest_job_id"], latest_job_requested_at=row["latest_requested_at"],
                    last_result=summary,
                )
            )
        return statuses

    # -- Jobs --

    async def create_job(self, document_id: int, requested_engine: str) -> Job:
        """Cria job `pending`; recusa se o documento já tem job pendente/em andamento (FR-004)."""
        document_id = _id(document_id, "document_id")
        _choice(requested_engine, REQUESTED_ENGINES, "requested_engine")
        document = await self._db.fetchrow("SELECT id, project_id FROM documents WHERE id = $1", document_id)
        if document is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        row = await self._db.fetchrow(
            "INSERT INTO jobs (project_id, document_id, requested_engine) VALUES ($1, $2, $3) "
            "ON CONFLICT (document_id) WHERE status IN ('pending', 'running') DO NOTHING RETURNING *",
            document["project_id"], document_id, requested_engine,
            fk_error=DocumentNotFoundError("Documento não encontrado."),
        )
        if row is None:
            raise ActiveJobExistsError("O documento já tem um job pendente ou em andamento.")
        job = _row_to_job(row)
        await self._emit(
            job.project_id, "job_created", "Job criado.", document_id=job.document_id, job_id=job.id
        )
        return job

    async def get_job(self, job_id: int) -> Job:
        row = await self._db.fetchrow("SELECT * FROM jobs WHERE id = $1", _id(job_id, "job_id"))
        if row is None:
            raise JobNotFoundError("Job não encontrado.")
        return _row_to_job(row)

    async def list_project_job_ids(self, project_id: int) -> list[int]:
        """Ids de todos os jobs do projeto, de qualquer estado, em ordem (limpeza de `<data_dir>/<job_id>/`)."""
        project_id = _id(project_id, "project_id")
        rows = await self._db.fetch("SELECT id FROM jobs WHERE project_id = $1 ORDER BY id", project_id)
        if not rows:
            await self._require_project(project_id)
        return [row["id"] for row in rows]

    async def list_open_jobs(self, project_id: int) -> list[Job]:
        """Jobs `pending|running` do projeto, em ordem de id; `ProjectNotFoundError` se o projeto não existe.

        Trava a linha do projeto (`FOR UPDATE`) até o fim da transação: lida antes de `archive_project`/
        `delete_project` na MESMA transação, a lista é exatamente o conjunto que essas operações cancelam, sem
        corrida com um worker concluindo um job (fluxo ao vivo `job_state cancelled`, `live-events.md`).
        """
        project_id = _id(project_id, "project_id")
        await self._lock_project(project_id)
        rows = await self._db.fetch(
            "SELECT * FROM jobs WHERE project_id = $1 AND status IN ('pending', 'running') ORDER BY id", project_id
        )
        return [_row_to_job(row) for row in rows]

    async def mark_job_published(self, job_id: int) -> Job:
        """Grava `published_at = now()` só se nulo (idempotente); devolve o job (FR-011).

        Job que já chegou a estado final antes da marcação (worker mais rápido que a API) é devolvido sem
        alteração: o gatilho do banco recusa qualquer UPDATE em job final, e só jobs `pending` são
        candidatos a republicação (`list_unpublished_jobs`).
        """
        job_id = _id(job_id, "job_id")
        row = await self._db.fetchrow(
            "UPDATE jobs SET published_at = now() "
            "WHERE id = $1 AND published_at IS NULL AND status IN ('pending', 'running') RETURNING *",
            job_id,
        )
        if row is not None:
            return _row_to_job(row)
        return await self.get_job(job_id)

    async def list_unpublished_jobs(self, limit: int = 1000) -> list[Job]:
        """Jobs `pending` sem `published_at`, por `id` (republicação na partida da API, FR-011)."""
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_UNPUBLISHED_PAGE:
            raise StoreValidationError(f"O limite precisa estar entre 1 e {MAX_UNPUBLISHED_PAGE}.")
        rows = await self._db.fetch(
            "SELECT * FROM jobs WHERE status = 'pending' AND published_at IS NULL ORDER BY id LIMIT $1", limit
        )
        return [_row_to_job(row) for row in rows]

    async def _transition(self, job_id: int, new_status: str, error_summary: str | None = None) -> Job:
        """Transição atômica `UPDATE ... WHERE status = ANY(...)`; zero linhas distingue inexistente de inválido."""
        job_id = _id(job_id, "job_id")
        allowed, assignments = _TRANSITIONS[new_status]
        params: list[Any] = [job_id, list(allowed)]
        if new_status == "failed":
            params.append(error_summary)
        row = await self._db.fetchrow(
            f"UPDATE jobs SET status = '{new_status}', {assignments} "  # fragmentos fixos de _TRANSITIONS
            "WHERE id = $1 AND status = ANY($2::text[]) RETURNING *",
            *params,
        )
        if row is not None:
            return _row_to_job(row)
        current = await self._db.fetchval("SELECT status FROM jobs WHERE id = $1", job_id)
        if current is None:
            raise JobNotFoundError("Job não encontrado.")
        raise InvalidJobTransitionError(
            f"Transição de estado recusada: o job está '{current}' e não pode passar para '{new_status}'."
        )

    async def start_job(self, job_id: int) -> Job:
        job = await self._transition(job_id, "running")
        await self._emit(job.project_id, "job_started", "Job iniciado.", document_id=job.document_id, job_id=job.id)
        return job

    async def record_attempt(
        self, job_id: int, engine: str, seconds: float, quality: QualityRecord | None = None,
        error: str | None = None,
    ) -> Attempt:
        """Registra uma tentativa de motor num job `running`, na ordem em que ocorreu (FR-005)."""
        job_id = _id(job_id, "job_id")
        _text(engine, "engine")
        if isinstance(seconds, bool) or not isinstance(seconds, (int, float)) or not math.isfinite(seconds) or seconds < 0:
            raise StoreValidationError("A duração (seconds) da tentativa não pode ser negativa.")
        if quality is not None and not isinstance(quality, QualityRecord):
            raise StoreValidationError("A qualidade da tentativa precisa ser um QualityRecord.")
        if error is not None:
            _text(error, "error", allow_empty=True)
        if quality is None and (error is None or error.strip() == ""):
            raise StoreValidationError("Uma tentativa precisa ter qualidade ou erro.")
        job = await self._db.fetchrow(
            "SELECT id, project_id, document_id, status FROM jobs WHERE id = $1 FOR UPDATE", job_id
        )
        if job is None:
            raise JobNotFoundError("Job não encontrado.")
        if job["status"] != "running":
            raise InvalidJobTransitionError("Só um job em andamento aceita tentativas.")
        position = await self._db.fetchval(
            "SELECT COALESCE(MAX(position), 0) + 1 FROM job_attempts WHERE job_id = $1", job_id
        )
        q = quality
        row = await self._db.fetchrow(
            "INSERT INTO job_attempts (job_id, position, engine, seconds, score, accepted, tables_found, "
            "tables_expected, chars_per_page, issues, error) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) RETURNING *",
            job_id, position, engine, float(seconds),
            None if q is None else q.score, None if q is None else q.accepted,
            None if q is None else q.tables_found, None if q is None else q.tables_expected,
            None if q is None else q.chars_per_page, None if q is None else list(q.issues),
            error,
        )
        attempt = _row_to_attempt(row)
        await self._emit(
            job["project_id"], "attempt_recorded", f"Tentativa {position} registrada.",
            document_id=job["document_id"], job_id=job_id,
        )
        return attempt

    async def complete_job(
        self, job_id: int, markdown_path: str, engine: str, quality: QualityRecord, message: str,
        page_map: PageMapRecord | None = None,
    ) -> tuple[Job, Result, HistoryEvent]:
        """`running -> succeeded` + resultado (+ mapa de páginas) + evento, numa única transação (FR-006, FR-014).

        `page_map=None` grava o resultado sem mapa (`page_map_status` nulo). `present` grava a linha de
        `job_page_maps` na mesma transação; se o banco recusar o mapa, o resultado do job é gravado mesmo
        assim, com `page_map_status = 'unavailable'` e um aviso (FR-013). `existe linha ⇔ present`."""
        _text(markdown_path, "markdown_path")
        _text(engine, "engine")
        _text(message, "message")
        if not isinstance(quality, QualityRecord):
            raise StoreValidationError("A qualidade do resultado precisa ser um QualityRecord.")
        if page_map is not None:
            _check_page_map_record(page_map)
        job = await self._transition(job_id, "succeeded")
        status = None if page_map is None else page_map.status
        warnings = [] if page_map is None else list(page_map.warnings)
        row = await self._db.fetchrow(
            "INSERT INTO job_results (job_id, markdown_path, engine, score, accepted, tables_found, "
            "tables_expected, chars_per_page, issues, page_map_status, page_map_warnings) "
            "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11) RETURNING *",
            job.id, markdown_path, engine, quality.score, quality.accepted, quality.tables_found,
            quality.tables_expected, quality.chars_per_page, list(quality.issues), status, warnings,
        )
        stored: PageMapRecord | None = None
        if page_map is not None and page_map.status == "present":
            try:
                async with self._db.savepoint():
                    await self._db.execute(
                        "INSERT INTO job_page_maps (job_id, format_version, page_count, entries, unlocated_pages) "
                        "VALUES ($1, $2, $3, $4::jsonb, $5)",
                        job.id, page_map.format_version, page_map.page_count, _entries_json(page_map),
                        list(page_map.unlocated_pages),
                    )
                stored = page_map
            except (StoreValidationError, StoreDatabaseError):
                warnings = [*warnings, PAGE_MAP_STORE_FAILED_WARNING]
                row = await self._db.fetchrow(
                    "UPDATE job_results SET page_map_status = 'unavailable', page_map_warnings = $2 "
                    "WHERE job_id = $1 RETURNING *",
                    job.id, warnings,
                )
        event = await self._emit(
            job.project_id, "job_succeeded", message, document_id=job.document_id, job_id=job.id
        )
        return job, _row_to_result(row, stored), event

    async def fail_job(self, job_id: int, error_summary: str, message: str) -> tuple[Job, HistoryEvent]:
        """`pending|running -> failed` sem resultado; as tentativas já gravadas permanecem (FR-006, FR-011)."""
        _text(error_summary, "error_summary")
        _text(message, "message")
        job = await self._transition(job_id, "failed", error_summary)
        event = await self._emit(
            job.project_id, "job_failed", message, document_id=job.document_id, job_id=job.id
        )
        return job, event

    async def cancel_job(self, job_id: int, message: str) -> tuple[Job, HistoryEvent]:
        """`pending|running -> cancelled`; job já final é recusado (FR-010)."""
        _text(message, "message")
        job = await self._transition(job_id, "cancelled")
        event = await self._emit(
            job.project_id, "job_cancelled", message, document_id=job.document_id, job_id=job.id
        )
        return job, event

    async def get_result(self, job_id: int) -> Result | None:
        """`None` = job existe e não tem resultado; `JobNotFoundError` = job inexistente."""
        job_id = _id(job_id, "job_id")
        row = await self._db.fetchrow(
            "SELECT j.id AS existing_job_id, r.job_id, r.markdown_path, r.engine, r.score, r.accepted, "
            "r.tables_found, r.tables_expected, r.chars_per_page, r.issues, r.created_at, "
            "r.page_map_status, r.page_map_warnings, "
            "pm.format_version AS pm_format_version, pm.page_count AS pm_page_count, pm.entries AS pm_entries, "
            "pm.unlocated_pages AS pm_unlocated_pages "
            "FROM jobs j LEFT JOIN job_results r ON r.job_id = j.id "
            "LEFT JOIN job_page_maps pm ON pm.job_id = r.job_id WHERE j.id = $1",
            job_id,
        )
        if row is None:
            raise JobNotFoundError("Job não encontrado.")
        if row["job_id"] is None:
            return None
        return _row_to_result(row, _row_to_page_map(row))

    async def get_document_result(self, document_id: int) -> Result | None:
        """Resultado VIGENTE do documento (o do job `succeeded` mais recente, com o mapa de páginas), ou `None` se o
        documento ainda não tem resultado; `DocumentNotFoundError` = documento inexistente. Mesma regra de
        `last_result` em `list_documents`, mas de um só documento (a indexação consulta um por vez)."""
        document_id = _id(document_id, "document_id")
        row = await self._db.fetchrow(
            "SELECT r.job_id, r.markdown_path, r.engine, r.score, r.accepted, "
            "r.tables_found, r.tables_expected, r.chars_per_page, r.issues, r.created_at, "
            "r.page_map_status, r.page_map_warnings, "
            "pm.format_version AS pm_format_version, pm.page_count AS pm_page_count, pm.entries AS pm_entries, "
            "pm.unlocated_pages AS pm_unlocated_pages "
            "FROM jobs j JOIN job_results r ON r.job_id = j.id "
            "LEFT JOIN job_page_maps pm ON pm.job_id = r.job_id "
            "WHERE j.document_id = $1 AND j.status = 'succeeded' "
            "ORDER BY j.requested_at DESC, j.id DESC LIMIT 1",
            document_id,
        )
        if row is not None:
            return _row_to_result(row, _row_to_page_map(row))
        if await self._db.fetchval("SELECT 1 FROM documents WHERE id = $1", document_id) is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        return None

    async def list_attempts(self, job_id: int) -> list[Attempt]:
        """Tentativas em ordem de `position`; lista vazia = job sem tentativas."""
        job_id = _id(job_id, "job_id")
        if await self._db.fetchval("SELECT 1 FROM jobs WHERE id = $1", job_id) is None:
            raise JobNotFoundError("Job não encontrado.")
        rows = await self._db.fetch("SELECT * FROM job_attempts WHERE job_id = $1 ORDER BY position", job_id)
        return [_row_to_attempt(row) for row in rows]

    # -- Histórico --

    async def add_event(
        self, project_id: int, event_type: str, message: str, document_id: int | None = None,
        job_id: int | None = None,
    ) -> HistoryEvent:
        """Acrescenta um evento; documento e job precisam ser do projeto (FR-008).

        A linha do projeto é travada com `FOR SHARE` para a verificação e o `INSERT` não correrem contra uma
        exclusão concorrente do projeto: a exclusão espera esta transação terminar.
        """
        project_id = _id(project_id, "project_id")
        _choice(event_type, EVENT_TYPES, "event_type")
        _text(message, "message")
        if document_id is not None:
            document_id = _id(document_id, "document_id")
        if job_id is not None:
            job_id = _id(job_id, "job_id")
        if await self._db.fetchval("SELECT 1 FROM projects WHERE id = $1 FOR SHARE", project_id) is None:
            raise ProjectNotFoundError("Projeto não encontrado.")
        if document_id is not None:
            found = await self._db.fetchval(
                "SELECT 1 FROM documents WHERE id = $1 AND project_id = $2", document_id, project_id
            )
            if found is None:
                raise StoreValidationError("O documento informado não existe ou não pertence a este projeto.")
        if job_id is not None:
            job = await self._db.fetchrow(
                "SELECT document_id FROM jobs WHERE id = $1 AND project_id = $2", job_id, project_id
            )
            if job is None:
                raise StoreValidationError("O job informado não existe ou não pertence a este projeto.")
            if document_id is not None and job["document_id"] != document_id:
                raise StoreValidationError("O job informado não pertence ao documento informado.")
        return await self._emit(
            project_id, event_type, message, document_id=document_id, job_id=job_id
        )

    async def list_events(
        self, project_id: int | None = None, document_id: int | None = None, limit: int = 100, offset: int = 0
    ) -> list[HistoryEvent]:
        """Linha do tempo ordenada por `(occurred_at, id)`; exige exatamente um filtro (FR-008)."""
        if (project_id is None) == (document_id is None):
            raise StoreValidationError("Informe exatamente um filtro: project_id ou document_id.")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_EVENTS_PAGE:
            raise StoreValidationError(f"O limite precisa estar entre 1 e {MAX_EVENTS_PAGE}.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise StoreValidationError("O deslocamento (offset) não pode ser negativo.")
        if project_id is not None:
            rows = await self._db.fetch(
                "SELECT * FROM history_events WHERE project_id = $1 ORDER BY occurred_at, id LIMIT $2 OFFSET $3",
                _id(project_id, "project_id"), limit, offset,
            )
        else:
            rows = await self._db.fetch(
                "SELECT * FROM history_events WHERE document_id = $1 ORDER BY occurred_at, id LIMIT $2 OFFSET $3",
                _id(document_id, "document_id"), limit, offset,
            )
        return [_row_to_event(row) for row in rows]

    # -- Assistente (migração 0004) --

    async def get_assistant_settings(self) -> AssistantSettings:
        """Configuração gravada; sem linha, o padrão (`anthropic`, `claude-haiku-5-5`) sem escolher nada (FR-025)."""
        row = await self._db.fetchrow("SELECT * FROM assistant_settings WHERE id = 1")
        if row is None:
            return AssistantSettings(DEFAULT_ASSISTANT_PROVIDER, DEFAULT_REMOTE_MODEL, None, None)
        return _row_to_assistant_settings(row)

    async def save_assistant_settings(
        self, provider: str, remote_model: str, local_model: str | None = None
    ) -> AssistantSettings:
        """Grava a linha única (upsert). Só o operador chama: nenhuma falha troca o provedor sozinha (FR-025)."""
        _choice(provider, ASSISTANT_PROVIDERS, "provider")
        remote = _text(remote_model, "remote_model").strip()
        local = None if local_model is None else _text(local_model, "local_model").strip()
        row = await self._db.fetchrow(
            "INSERT INTO assistant_settings (id, provider, remote_model, local_model) VALUES (1, $1, $2, $3) "
            "ON CONFLICT (id) DO UPDATE SET provider = EXCLUDED.provider, remote_model = EXCLUDED.remote_model, "
            "local_model = EXCLUDED.local_model, updated_at = now() RETURNING *",
            provider, remote, local,
        )
        return _row_to_assistant_settings(row)

    async def list_notice_acceptances(self) -> list[NoticeAcceptance]:
        """Aceites gravados, por versão crescente. Erros do banco propagam; quem lê decide "não aceito" (FR-006)."""
        rows = await self._db.fetch("SELECT * FROM assistant_notice_acceptances ORDER BY notice_version")
        return [_row_to_notice_acceptance(row) for row in rows]

    async def accept_notice(self, notice_version: int) -> NoticeAcceptance:
        """Registra o aceite da versão; repetir a mesma versão devolve o aceite original (idempotente)."""
        version = _version(notice_version)
        row = await self._db.fetchrow(
            "INSERT INTO assistant_notice_acceptances (notice_version) VALUES ($1) "
            "ON CONFLICT (notice_version) DO NOTHING RETURNING *",
            version,
        )
        if row is None:
            row = await self._db.fetchrow(
                "SELECT * FROM assistant_notice_acceptances WHERE notice_version = $1", version
            )
        return _row_to_notice_acceptance(row)

    # -- Índice de busca (migração 0005, feature document-index) --
    #
    # Regras (data-model.md, dec-050, dec-051): toda consulta é parametrizada; vetor como texto com cast `::vector`;
    # a busca só lê trechos da run apontada por `index_documents.active_run_id`; a troca do ponteiro e a remoção dos
    # trechos da run anterior acontecem na MESMA transação (FR-009); nenhum texto de trecho entra em erro (FR-040).

    # -- Marca do índice: real ou de teste (FR-033, data-model.md §IndexScope) --
    #
    # Duas checagens independentes protegem o índice real: a marca gravada NO banco (`index_scope`) e o nome do banco
    # (`current_database()`, perguntado ao servidor, nunca lido da configuração). Falha fechada: marca ausente,
    # ilegível ou ambígua recusa. Nenhuma mensagem cita o nome do banco.

    async def _read_index_scope(self, *, lock: bool = False) -> IndexScope:
        try:
            if lock:
                rows = await self._db.fetch("SELECT scope, marked_at FROM index_scope FOR SHARE")
            else:
                rows = await self._db.fetch("SELECT scope, marked_at FROM index_scope")
        except (StoreDatabaseError, DatabaseUnavailableError):
            raise
        except StoreError:
            raise IndexScopeError(INDEX_SCOPE_UNREADABLE) from None
        if len(rows) != 1 or rows[0]["scope"] not in INDEX_SCOPES:
            raise IndexScopeError(INDEX_SCOPE_UNREADABLE)
        return IndexScope(scope=rows[0]["scope"], marked_at=rows[0]["marked_at"])

    async def _current_database_name(self) -> str:
        name = await self._db.fetchval("SELECT current_database()")
        if not isinstance(name, str) or name == "":
            raise IndexScopeError(INDEX_SCOPE_UNREADABLE)
        return name

    async def get_index_scope(self) -> IndexScope:
        """Marca do banco (`real` ou `test`); ausente, ilegível ou ambígua é `IndexScopeError` (falha fechada)."""
        return await self._read_index_scope()

    async def mark_index_scope_test(self) -> IndexScope:
        """Preparo do banco de teste: grava `scope = 'test'` SÓ depois de conferir o prefixo `artigo2md_test_` do nome
        do banco (perguntado ao servidor). Nome fora do prefixo: recusa e nada é marcado."""
        if not is_test_database_name(await self._current_database_name()):
            raise IndexScopeRefusedError(INDEX_SCOPE_NAME_NOT_TEST)
        row = await self._db.fetchrow(
            "UPDATE index_scope SET scope = 'test', marked_at = now() WHERE singleton RETURNING scope, marked_at"
        )
        if row is None:  # marca ausente: não se cria uma, o preparo recusa
            raise IndexScopeError(INDEX_SCOPE_UNREADABLE)
        return IndexScope(scope=row["scope"], marked_at=row["marked_at"])

    async def clear_test_index(self) -> IndexClearOutcome:
        """Limpeza do índice usada nos testes. Só age quando `scope = 'test'` E o nome do banco começa por
        `artigo2md_test_` (duas checagens independentes, feitas ANTES de qualquer DELETE); caso contrário recusa
        com `IndexScopeRefusedError` e nada é apagado. Apaga só o índice (projetos e documentos ficam)."""
        scope = await self._read_index_scope(lock=True)  # trava a linha da marca até o fim da transação
        name_ok = is_test_database_name(await self._current_database_name())
        if scope.scope != "test":
            raise IndexScopeRefusedError(INDEX_SCOPE_NOT_TEST)
        if not name_ok:
            raise IndexScopeRefusedError(INDEX_SCOPE_NAME_NOT_TEST.replace("alterado", "apagado"))
        # Ordem das chaves estrangeiras; cada comando é constante (nenhum valor externo entra no SQL).
        deleted = [
            await self._db.execute("DELETE FROM project_index_settings"),
            await self._db.execute("DELETE FROM index_documents"),
            await self._db.execute("DELETE FROM chunks"),
            await self._db.execute("DELETE FROM index_runs"),
            await self._db.execute("DELETE FROM index_removal_confirmations"),
            await self._db.execute("DELETE FROM index_removals"),
            await self._db.execute("DELETE FROM index_requests"),
        ]
        counts = [int(tag.rsplit(" ", 1)[-1]) for tag in deleted]
        return IndexClearOutcome(
            chunks=counts[2], runs=counts[3], documents=counts[1], requests=counts[6],
        )

    async def register_embedding_model(
        self, name: str, revision: str, dimension: int = EMBEDDING_DIMENSION
    ) -> EmbeddingModel:
        """Registra o modelo (idempotente por `(name, revision)`); só a dimensão fixa da coluna é aceita."""
        clean_name = _text(name, "name").strip()
        clean_revision = _text(revision, "revision").strip()
        if isinstance(dimension, bool) or dimension != EMBEDDING_DIMENSION:
            raise StoreValidationError(
                f"A dimensão do modelo precisa ser {EMBEDDING_DIMENSION}; outra dimensão exige migração nova."
            )
        row = await self._db.fetchrow(
            "INSERT INTO embedding_models (name, revision, dimension) VALUES ($1, $2, $3) "
            "ON CONFLICT (name, revision) DO NOTHING RETURNING *",
            clean_name, clean_revision, dimension,
        )
        if row is None:
            row = await self._db.fetchrow(
                "SELECT * FROM embedding_models WHERE name = $1 AND revision = $2", clean_name, clean_revision
            )
        return _row_to_embedding_model(row)

    async def create_index_request(self, project_id: int, kind: str, document_count: int) -> IndexRequest:
        """Abre um pedido de indexar (`finished_at` nulo = em curso); projeto inexistente é `ProjectNotFoundError`."""
        project_id = _id(project_id, "project_id")
        _choice(kind, INDEX_REQUEST_KINDS, "kind")
        count = _count(document_count, "document_count")
        row = await self._db.fetchrow(
            "INSERT INTO index_requests (project_id, kind, document_count) VALUES ($1, $2, $3) RETURNING *",
            project_id, kind, count,
            fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        return _row_to_index_request(row)

    async def open_index_run(
        self, request_id: int, document_id: int, job_id: int, embedding_model_id: int, run_nonce: str,
        chunk_count: int = 0, batch_count: int = 0,
    ) -> IndexRun:
        """Abre a run `pending` do documento para o resultado `job_id`; uma run aberta por documento (FR-010).

        `chunk_count` e `batch_count` são os totais previstos, conhecidos antes de abrir (o fatiamento é lógica
        pura sobre o Markdown e o mapa de páginas). O job precisa ser um resultado `succeeded` do documento.
        """
        request_id = _id(request_id, "request_id")
        document_id = _id(document_id, "document_id")
        job_id = _id(job_id, "job_id")
        embedding_model_id = _id(embedding_model_id, "embedding_model_id")
        nonce = _text(run_nonce, "run_nonce")
        chunks = _count(chunk_count, "chunk_count")
        batches = _count(batch_count, "batch_count")
        document = await self._db.fetchrow("SELECT id, project_id FROM documents WHERE id = $1", document_id)
        if document is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        project_id = document["project_id"]
        if await self._db.fetchval(
            "SELECT 1 FROM index_requests WHERE id = $1 AND project_id = $2", request_id, project_id
        ) is None:
            raise StoreValidationError("O pedido de indexação não existe ou não pertence a este projeto.")
        if await self._db.fetchval(
            "SELECT 1 FROM jobs j JOIN job_results r ON r.job_id = j.id "
            "WHERE j.id = $1 AND j.document_id = $2 AND j.status = 'succeeded'",
            job_id, document_id,
        ) is None:
            raise StoreValidationError("O job informado não é um resultado concluído deste documento.")
        if await self._db.fetchval("SELECT 1 FROM embedding_models WHERE id = $1", embedding_model_id) is None:
            raise StoreValidationError("O modelo de embeddings informado não está registrado.")
        row = await self._db.fetchrow(
            "INSERT INTO index_runs (project_id, document_id, request_id, job_id, embedding_model_id, run_nonce, "
            "chunk_count, batch_count) VALUES ($1, $2, $3, $4, $5, $6, $7, $8) "
            "ON CONFLICT (document_id) WHERE status IN ('pending', 'running') DO NOTHING RETURNING *",
            project_id, document_id, request_id, job_id, embedding_model_id, nonce, chunks, batches,
        )
        if row is None:
            raise ActiveIndexRunExistsError("O documento já tem uma indexação pendente ou em andamento.")
        return _row_to_index_run(row)

    async def get_index_run(self, run_id: int) -> IndexRun:
        row = await self._db.fetchrow("SELECT * FROM index_runs WHERE id = $1", _id(run_id, "run_id"))
        if row is None:
            raise IndexRunNotFoundError("Execução de indexação não encontrada.")
        return _row_to_index_run(row)

    async def get_open_index_run(self, document_id: int) -> IndexRun | None:
        """Run `pending|running` do documento (no máximo uma, FR-010), ou `None`; `DocumentNotFoundError` se o
        documento não existe."""
        document_id = _id(document_id, "document_id")
        row = await self._db.fetchrow(
            "SELECT * FROM index_runs WHERE document_id = $1 AND status IN ('pending', 'running')", document_id
        )
        if row is not None:
            return _row_to_index_run(row)
        if await self._db.fetchval("SELECT 1 FROM documents WHERE id = $1", document_id) is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        return None

    async def list_open_index_runs(self, project_id: int | None = None) -> list[IndexRun]:
        """Runs `pending|running` por `id`: de todos os projetos (o prazo de lotes varre estas) ou, com `project_id`,
        só as do projeto (o arquivamento as cancela, FR-035)."""
        only = None if project_id is None else _id(project_id, "project_id")
        rows = await self._db.fetch(
            "SELECT * FROM index_runs WHERE status IN ('pending', 'running') "
            "AND ($1::bigint IS NULL OR project_id = $1) ORDER BY id",
            only,
        )
        return [_row_to_index_run(row) for row in rows]

    async def _index_run_for_write(self, run_id: int) -> Any:
        """Trava a run com `FOR SHARE` (gravações de lotes concorrentes não se bloqueiam; a conclusão, que usa
        `FOR UPDATE`, espera por elas) e exige estado `pending|running`."""
        row = await self._db.fetchrow("SELECT * FROM index_runs WHERE id = $1 FOR SHARE", run_id)
        if row is None:
            raise IndexRunNotFoundError("Execução de indexação não encontrada.")
        if row["status"] not in ("pending", "running"):
            raise InvalidIndexRunTransitionError(
                f"A execução de indexação está '{row['status']}' e não aceita novas gravações."
            )
        return row

    async def add_index_chunks(self, run_id: int, chunks: Sequence[ChunkInput]) -> int:
        """Grava trechos SEM vetor; devolve quantos entraram. Repetir um `ordinal` da run é no-op (FR-009)."""
        run_id = _id(run_id, "run_id")
        if isinstance(chunks, (str, bytes)) or not isinstance(chunks, Sequence) or len(chunks) == 0:
            raise StoreValidationError("Informe ao menos um trecho para gravar.")
        if not all(isinstance(chunk, ChunkInput) for chunk in chunks):
            raise StoreValidationError("Os trechos precisam ser ChunkInput.")
        run = await self._index_run_for_write(run_id)
        if any(chunk.ordinal >= run["chunk_count"] for chunk in chunks):
            raise StoreValidationError("O ordinal de um trecho excede o total previsto da execução.")
        rows = await self._db.fetch(
            "INSERT INTO chunks (run_id, project_id, document_id, embedding_model_id, ordinal, page_kind, "
            "page_start, page_end, char_start, char_end, text, search_text) "
            "SELECT $1, $2, $3, $4, t.ordinal, t.page_kind, t.page_start, t.page_end, t.char_start, t.char_end, "
            "t.text, t.search_text "
            "FROM unnest($5::int[], $6::text[], $7::int[], $8::int[], $9::int[], $10::int[], $11::text[], $12::text[]) "
            "AS t(ordinal, page_kind, page_start, page_end, char_start, char_end, text, search_text) "
            "ON CONFLICT (run_id, ordinal) DO NOTHING RETURNING id",
            run_id, run["project_id"], run["document_id"], run["embedding_model_id"],
            [c.ordinal for c in chunks], [c.page_kind for c in chunks], [c.page_start for c in chunks],
            [c.page_end for c in chunks], [c.char_start for c in chunks], [c.char_end for c in chunks],
            [c.text for c in chunks], [c.search_text for c in chunks],
        )
        return len(rows)

    async def write_index_vectors(
        self, run_id: int, vectors: Sequence[tuple[int, Sequence[float]]]
    ) -> VectorWriteOutcome:
        """Grava vetores por lote: `UPDATE ... WHERE run_id AND ordinal`; vetor já gravado é no-op (FR-009).

        Ordinal repetido no lote é recusado. O primeiro vetor gravado de um trecho vale; reentrega não o troca.
        """
        run_id = _id(run_id, "run_id")
        if isinstance(vectors, (str, bytes)) or not isinstance(vectors, Sequence) or len(vectors) == 0:
            raise StoreValidationError("Informe ao menos um vetor para gravar.")
        ordinals: list[int] = []
        texts: list[str] = []
        for item in vectors:
            if not isinstance(item, tuple) or len(item) != 2:
                raise StoreValidationError("Cada vetor precisa ser um par (ordinal, valores).")
            ordinals.append(_count(item[0], "ordinal"))
            texts.append(vector_text(item[1], "do trecho"))
        if len(set(ordinals)) != len(ordinals):
            raise StoreValidationError("O lote tem ordinais repetidos.")
        await self._index_run_for_write(run_id)
        row = await self._db.fetchrow(
            "WITH incoming AS ("
            "SELECT t.ordinal, t.embedding FROM unnest($2::int[], $3::text[]) AS t(ordinal, embedding)"
            "), updated AS ("
            "UPDATE chunks c SET embedding = i.embedding::vector FROM incoming i "
            "WHERE c.run_id = $1 AND c.ordinal = i.ordinal AND c.embedding IS NULL RETURNING c.ordinal"
            ") SELECT (SELECT count(*) FROM updated) AS written, "
            "(SELECT count(*) FROM incoming i WHERE NOT EXISTS "
            "(SELECT 1 FROM chunks c WHERE c.run_id = $1 AND c.ordinal = i.ordinal)) AS unknown",
            run_id, ordinals, texts,
        )
        written, unknown = int(row["written"]), int(row["unknown"])
        return VectorWriteOutcome(
            written=written, already_present=len(ordinals) - written - unknown, unknown=unknown
        )

    async def _index_run_refusal(self, run_id: int, new_status: str) -> StoreError:
        current = await self._db.fetchval("SELECT status FROM index_runs WHERE id = $1", run_id)
        if current is None:
            return IndexRunNotFoundError("Execução de indexação não encontrada.")
        return InvalidIndexRunTransitionError(
            f"Transição de estado recusada: a execução está '{current}' e não pode passar para '{new_status}'."
        )

    async def start_index_run(self, run_id: int) -> IndexRun:
        """`pending -> running` (a run começou a receber lotes)."""
        run_id = _id(run_id, "run_id")
        row = await self._db.fetchrow(
            "UPDATE index_runs SET status = 'running', started_at = now() "
            "WHERE id = $1 AND status = 'pending' RETURNING *",
            run_id,
        )
        if row is None:
            raise await self._index_run_refusal(run_id, "running")
        return _row_to_index_run(row)

    async def fail_index_run(self, run_id: int, error_code: str, error_message: str) -> IndexRun:
        """`pending|running -> failed` com o código estável e o motivo em português (FR-022); descarta os trechos
        parciais da run (o ponteiro do documento não é tocado: o que já estava indexado segue pesquisável)."""
        run_id = _id(run_id, "run_id")
        code = _text(error_code, "error_code").strip()
        message = _text(error_message, "error_message")
        row = await self._db.fetchrow(
            "UPDATE index_runs SET status = 'failed', finished_at = now(), error_code = $2, error_message = $3 "
            "WHERE id = $1 AND status IN ('pending', 'running') RETURNING *",
            run_id, code, message,
        )
        if row is None:
            raise await self._index_run_refusal(run_id, "failed")
        await self._db.execute("DELETE FROM chunks WHERE run_id = $1", run_id)
        await self._close_request_if_done(row["request_id"])
        return _row_to_index_run(row)

    async def cancel_index_run(self, run_id: int) -> IndexRun:
        """`pending|running -> cancelled` (projeto arquivado, documento excluído, nova run sob a trava)."""
        run_id = _id(run_id, "run_id")
        row = await self._db.fetchrow(
            "UPDATE index_runs SET status = 'cancelled', finished_at = now() "
            "WHERE id = $1 AND status IN ('pending', 'running') RETURNING *",
            run_id,
        )
        if row is None:
            raise await self._index_run_refusal(run_id, "cancelled")
        await self._db.execute("DELETE FROM chunks WHERE run_id = $1", run_id)
        await self._close_request_if_done(row["request_id"])
        return _row_to_index_run(row)

    async def complete_index_run(self, run_id: int) -> IndexSwap:
        """`running -> succeeded`, troca do ponteiro `active_run_id` e remoção dos trechos da run anterior, numa
        única transação (FR-009, FR-021): a busca nunca vê metade dos trechos antigos e metade dos novos.

        Recusa (`IndexRunIncompleteError`) se faltar trecho previsto ou se algum trecho estiver sem vetor.
        """
        run_id = _id(run_id, "run_id")
        run = await self._db.fetchrow("SELECT * FROM index_runs WHERE id = $1 FOR UPDATE", run_id)
        if run is None:
            raise IndexRunNotFoundError("Execução de indexação não encontrada.")
        if run["status"] != "running":
            raise InvalidIndexRunTransitionError(
                f"Transição de estado recusada: a execução está '{run['status']}' e não pode passar para 'succeeded'."
            )
        counts = await self._db.fetchrow(
            "SELECT count(*) AS total, count(embedding) AS embedded FROM chunks WHERE run_id = $1", run_id
        )
        if counts["total"] != run["chunk_count"] or counts["embedded"] != counts["total"]:
            raise IndexRunIncompleteError("A indexação ainda tem trechos sem gravar ou sem vetor.")
        await self._db.execute(
            "INSERT INTO index_documents (document_id, project_id) VALUES ($1, $2) "
            "ON CONFLICT (document_id) DO NOTHING",
            run["document_id"], run["project_id"],
        )
        previous = await self._db.fetchval(
            "SELECT active_run_id FROM index_documents WHERE document_id = $1 FOR UPDATE", run["document_id"]
        )
        done = await self._db.fetchrow(
            "UPDATE index_runs SET status = 'succeeded', finished_at = now() WHERE id = $1 RETURNING *", run_id
        )
        await self._db.execute(
            "UPDATE index_documents SET active_run_id = $2, updated_at = now() WHERE document_id = $1",
            run["document_id"], run_id,
        )
        removed = 0
        if previous is not None and previous != run_id:
            removed = len(await self._db.fetch("DELETE FROM chunks WHERE run_id = $1 RETURNING id", previous))
        await self._close_request_if_done(run["request_id"])
        return IndexSwap(run=_row_to_index_run(done), replaced_run_id=previous, removed_chunks=removed)

    async def set_index_document_absent(self, document_id: int, absent: bool) -> IndexDocument:
        """Marca (ou desmarca) o documento como ausente da lista da fonte (FR-031); nada é apagado."""
        document_id = _id(document_id, "document_id")
        if not isinstance(absent, bool):
            raise StoreValidationError("O campo absent precisa ser verdadeiro ou falso.")
        document = await self._db.fetchrow("SELECT id, project_id FROM documents WHERE id = $1", document_id)
        if document is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        row = await self._db.fetchrow(
            "INSERT INTO index_documents (document_id, project_id, absent_at) "
            "VALUES ($1, $2, CASE WHEN $3::boolean THEN now() END) "
            "ON CONFLICT (document_id) DO UPDATE SET "
            "absent_at = CASE WHEN $3::boolean THEN COALESCE(index_documents.absent_at, now()) END, "
            "updated_at = now() RETURNING *",
            document_id, document["project_id"], absent,
        )
        return _row_to_index_document(row)

    async def get_index_document(self, document_id: int) -> IndexDocument | None:
        """`None` = o documento existe e nunca teve estado de índice; `DocumentNotFoundError` = inexistente."""
        document_id = _id(document_id, "document_id")
        row = await self._db.fetchrow("SELECT * FROM index_documents WHERE document_id = $1", document_id)
        if row is not None:
            return _row_to_index_document(row)
        if await self._db.fetchval("SELECT 1 FROM documents WHERE id = $1", document_id) is None:
            raise DocumentNotFoundError("Documento não encontrado.")
        return None

    async def list_index_chunks(self, run_id: int) -> list[IndexChunk]:
        """Trechos da run por `ordinal` (sem vetor nem texto normalizado)."""
        run_id = _id(run_id, "run_id")
        rows = await self._db.fetch(
            "SELECT id, run_id, project_id, document_id, embedding_model_id, ordinal, page_kind, page_start, "
            "page_end, char_start, char_end, text FROM chunks WHERE run_id = $1 ORDER BY ordinal",
            run_id,
        )
        if not rows and await self._db.fetchval("SELECT 1 FROM index_runs WHERE id = $1", run_id) is None:
            raise IndexRunNotFoundError("Execução de indexação não encontrada.")
        return [_row_to_index_chunk(row) for row in rows]

    async def list_index_documents(
        self, project_id: int, embedding_model_id: int, state: str | None = None, limit: int | None = None,
        offset: int = 0,
    ) -> list[IndexDocumentState]:
        """Categoria de cada documento do projeto, calculada do estado gravado (FR-020, FR-021), por `document_id`.

        Precedência de data-model.md §Categoria: `absent`, `not_eligible`, `in_progress`, `failed`, `outdated`,
        `indexed`, `pending`. `failed` = última run `failed` e nenhum trecho ativo (`active_run_id` nulo); com ponteiro
        ativo o documento fica `outdated`/`indexed` e o erro da última run segue em `last_error_*`. `outdated` =
        resultado vigente ou modelo (`embedding_model_id`, o vigente) diferentes dos da run ativa.
        """
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        if state is not None:
            _choice(state, INDEX_DOCUMENT_STATES, "state")
        if limit is not None and (
            isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_INDEX_DOCUMENTS_PAGE
        ):
            raise StoreValidationError(f"O limite precisa estar entre 1 e {MAX_INDEX_DOCUMENTS_PAGE}.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise StoreValidationError("O deslocamento (offset) não pode ser negativo.")
        rows = await self._db.fetch(
            """
            WITH base AS (
                SELECT d.id AS document_id, d.project_id, d.path, x.absent_at, x.active_run_id,
                       cur.job_id AS current_job_id, cur.page_map_status,
                       act.job_id AS active_job_id, act.embedding_model_id AS active_model_id,
                       COALESCE(ch.searchable_chunks, 0) AS searchable_chunks,
                       EXISTS (SELECT 1 FROM index_runs o
                                WHERE o.document_id = d.id AND o.status IN ('pending', 'running')) AS has_open_run,
                       lr.id AS last_run_id, lr.status AS last_run_status, lr.error_code AS last_error_code,
                       lr.error_message AS last_error_message, lr.finished_at AS last_finished_at,
                       COALESCE(lr.attempts, 0) AS last_attempts
                  FROM documents d
                  LEFT JOIN index_documents x ON x.document_id = d.id
                  LEFT JOIN LATERAL (
                        SELECT j.id AS job_id, r.page_map_status
                          FROM jobs j JOIN job_results r ON r.job_id = j.id
                         WHERE j.document_id = d.id AND j.status = 'succeeded'
                         ORDER BY j.requested_at DESC, j.id DESC LIMIT 1
                  ) cur ON true
                  LEFT JOIN index_runs act ON act.id = x.active_run_id
                  LEFT JOIN LATERAL (
                        SELECT count(*) AS searchable_chunks FROM chunks c WHERE c.run_id = x.active_run_id
                  ) ch ON true
                  LEFT JOIN LATERAL (
                        SELECT l.id, l.status, l.error_code, l.error_message, l.finished_at, l.attempts
                          FROM index_runs l WHERE l.document_id = d.id ORDER BY l.id DESC LIMIT 1
                  ) lr ON true
                 WHERE d.project_id = $1
            ), classified AS (
                SELECT base.*,
                       CASE
                         WHEN absent_at IS NOT NULL THEN 'absent'
                         WHEN current_job_id IS NULL OR page_map_status IS NULL OR page_map_status = 'unavailable'
                              THEN 'not_eligible'
                         WHEN has_open_run THEN 'in_progress'
                         WHEN active_run_id IS NULL AND last_run_status = 'failed' THEN 'failed'
                         WHEN active_run_id IS NOT NULL
                              AND (active_job_id <> current_job_id OR active_model_id <> $2) THEN 'outdated'
                         WHEN active_run_id IS NOT NULL THEN 'indexed'
                         ELSE 'pending'
                       END AS state,
                       CASE
                         WHEN absent_at IS NOT NULL THEN NULL
                         WHEN current_job_id IS NULL THEN 'no_result'
                         WHEN page_map_status IS NULL THEN 'no_page_map'
                         WHEN page_map_status = 'unavailable' THEN 'page_map_unavailable'
                       END AS reason,
                       COALESCE(active_run_id IS NOT NULL
                                AND (active_job_id <> current_job_id OR active_model_id <> $2), false) AS stale_active
                  FROM base
            )
            SELECT * FROM classified WHERE ($3::text IS NULL OR state = $3)
             ORDER BY document_id LIMIT $4 OFFSET $5
            """,
            project_id, model_id, state, limit, offset,
        )
        if not rows:
            await self._require_project(project_id)
        return [_row_to_index_document_state(row) for row in rows]

    async def _close_request_if_done(self, request_id: int) -> bool:
        """Fecha o pedido (`finished_at = now()`) quando nenhuma run dele está aberta e todas as previstas já
        existem (`document_count`). Devolve `True` se fechou agora; pedido já fechado é no-op."""
        row = await self._db.fetchrow(
            "UPDATE index_requests r SET finished_at = now() "
            "WHERE r.id = $1 AND r.finished_at IS NULL "
            "AND NOT EXISTS (SELECT 1 FROM index_runs o WHERE o.request_id = r.id "
            "                AND o.status IN ('pending', 'running')) "
            "AND (SELECT count(*) FROM index_runs x WHERE x.request_id = r.id) >= r.document_count "
            "RETURNING r.id",
            request_id,
        )
        return row is not None

    async def finish_index_request(self, request_id: int, expected_runs: int | None = None) -> IndexRequest:
        """Fecha o pedido se já terminou (sem run aberta e com todas as runs previstas criadas); chamado por quem
        abre as runs, ao fim do laço (pedido de zero documentos, ou runs que já terminaram durante a abertura).

        `expected_runs`: quantas runs o pedido de fato criou. Se menor que o previsto (`document_count`), o total
        previsto é reduzido a esse valor (nunca aumentado) antes do fechamento: documento que deixou de ser apto no
        meio do laço não deixa o pedido preso em curso."""
        request_id = _id(request_id, "request_id")
        if expected_runs is not None:
            expected = _count(expected_runs, "expected_runs")
            await self._db.execute(
                "UPDATE index_requests SET document_count = $2 "
                "WHERE id = $1 AND finished_at IS NULL AND $2 < document_count",
                request_id, expected,
            )
        await self._close_request_if_done(request_id)
        row = await self._db.fetchrow("SELECT * FROM index_requests WHERE id = $1", request_id)
        if row is None:
            raise StoreValidationError("O pedido de indexação não existe.")
        return _row_to_index_request(row)

    async def get_index_request(self, request_id: int) -> IndexRequest | None:
        """O pedido de indexar, ou `None` se não existe."""
        row = await self._db.fetchrow("SELECT * FROM index_requests WHERE id = $1", _id(request_id, "request_id"))
        return None if row is None else _row_to_index_request(row)

    async def get_latest_index_request(self, project_id: int, kind: str) -> IndexRequest | None:
        """O pedido mais recente do projeto com o `kind` dado (ou `None`); projeto inexistente é `ProjectNotFoundError`."""
        project_id = _id(project_id, "project_id")
        _choice(kind, INDEX_REQUEST_KINDS, "kind")
        row = await self._db.fetchrow(
            "SELECT * FROM index_requests WHERE project_id = $1 AND kind = $2 ORDER BY id DESC LIMIT 1",
            project_id, kind,
        )
        if row is None:
            await self._require_project(project_id)
            return None
        return _row_to_index_request(row)

    async def list_index_request_document_ids(self, request_id: int) -> list[int]:
        """Documentos que o pedido de fato indexou (têm run dele), em ordem crescente de id."""
        rows = await self._db.fetch(
            "SELECT DISTINCT document_id FROM index_runs WHERE request_id = $1 ORDER BY document_id",
            _id(request_id, "request_id"),
        )
        return [row["document_id"] for row in rows]

    async def list_index_sample_facts(self, project_id: int) -> list[IndexSampleFact]:
        """Motor e tamanho do Markdown (em code points) do resultado vigente de cada documento com resultado e mapa
        de páginas presente, por `document_id`; base da amostra proposta (FR-024)."""
        project_id = _id(project_id, "project_id")
        rows = await self._db.fetch(
            "SELECT d.id AS document_id, cur.engine, "
            "       COALESCE((SELECT max((e->>'end')::bigint) FROM jsonb_array_elements(pm.entries) e), 0) AS chars "
            "FROM documents d "
            "JOIN LATERAL (SELECT j.id AS job_id, r.engine FROM jobs j JOIN job_results r ON r.job_id = j.id "
            "               WHERE j.document_id = d.id AND j.status = 'succeeded' "
            "               ORDER BY j.requested_at DESC, j.id DESC LIMIT 1) cur ON true "
            "JOIN job_page_maps pm ON pm.job_id = cur.job_id "
            "WHERE d.project_id = $1 ORDER BY d.id",
            project_id,
        )
        if not rows:
            await self._require_project(project_id)
        return [IndexSampleFact(row["document_id"], row["engine"], int(row["chars"])) for row in rows]

    async def get_index_request_measures(self, request_id: int) -> IndexRequestMeasures:
        """Medições do pedido a partir das runs e dos trechos gravados (FR-025)."""
        request_id = _id(request_id, "request_id")
        if await self._db.fetchval("SELECT 1 FROM index_requests WHERE id = $1", request_id) is None:
            raise StoreValidationError("O pedido de indexação não existe.")
        runs = await self._db.fetchrow(
            "SELECT count(*) AS runs, count(*) FILTER (WHERE status = 'succeeded') AS succeeded, "
            "       count(*) FILTER (WHERE status = 'failed') AS failed, "
            "       COALESCE(sum(EXTRACT(EPOCH FROM (finished_at - started_at))) "
            "                FILTER (WHERE started_at IS NOT NULL AND finished_at IS NOT NULL), 0)::float8 AS seconds "
            "FROM index_runs WHERE request_id = $1",
            request_id,
        )
        stored = await self._db.fetchrow(
            "SELECT count(*) AS chunks, COALESCE(sum(pg_column_size(c)), 0)::bigint AS bytes "
            "FROM chunks c JOIN index_runs r ON r.id = c.run_id WHERE r.request_id = $1 AND r.status = 'succeeded'",
            request_id,
        )
        return IndexRequestMeasures(
            request_id=request_id, runs=int(runs["runs"]), succeeded=int(runs["succeeded"]),
            failed=int(runs["failed"]), seconds=float(runs["seconds"]), chunks=int(stored["chunks"]),
            bytes=int(stored["bytes"]),
        )

    async def get_current_index_request(self, project_id: int) -> IndexRequestProgress | None:
        """Pedido em curso do projeto (`finished_at` nulo; o mais recente) com o progresso das runs, ou `None`."""
        project_id = _id(project_id, "project_id")
        row = await self._db.fetchrow(
            "SELECT r.*, (SELECT count(*) FROM index_runs x WHERE x.request_id = r.id "
            "             AND x.status IN ('succeeded', 'failed', 'cancelled')) AS done "
            "FROM index_requests r WHERE r.project_id = $1 AND r.finished_at IS NULL "
            "ORDER BY r.id DESC LIMIT 1",
            project_id,
        )
        if row is None:
            await self._require_project(project_id)
            return None
        return IndexRequestProgress(request=_row_to_index_request(row), done=int(row["done"]))

    async def get_index_settings(self, project_id: int) -> IndexSettings:
        """Configuração do índice do projeto; sem linha, os padrões (FR-036: indexação automática ligada)."""
        project_id = _id(project_id, "project_id")
        row = await self._db.fetchrow("SELECT * FROM project_index_settings WHERE project_id = $1", project_id)
        if row is None:
            await self._require_project(project_id)
            return IndexSettings(project_id=project_id)
        return _row_to_index_settings(row)

    async def update_index_settings(
        self, project_id: int, *, auto_index: bool | None = None, set_sample: bool = False,
        sample_request_id: int | None = None, confirm_full_load: bool = False,
    ) -> IndexSettings:
        """Grava só o que foi pedido (upsert): `auto_index`, a amostra corrente (`set_sample=True` aponta para
        `sample_request_id`, que precisa ser pedido do projeto) e a confirmação da carga completa (grava o instante
        só na primeira vez)."""
        project_id = _id(project_id, "project_id")
        if auto_index is not None and not isinstance(auto_index, bool):
            raise StoreValidationError("O campo auto_index precisa ser verdadeiro ou falso.")
        if not isinstance(set_sample, bool) or not isinstance(confirm_full_load, bool):
            raise StoreValidationError("Os indicadores de gravação precisam ser verdadeiro ou falso.")
        if set_sample and sample_request_id is not None:
            sample_request_id = _id(sample_request_id, "sample_request_id")
            if await self._db.fetchval(
                "SELECT 1 FROM index_requests WHERE id = $1 AND project_id = $2", sample_request_id, project_id
            ) is None:
                raise StoreValidationError("O pedido de amostra não existe ou não pertence a este projeto.")
        row = await self._db.fetchrow(
            "INSERT INTO project_index_settings (project_id, auto_index, sample_request_id, full_load_confirmed_at) "
            "VALUES ($1, COALESCE($2::boolean, true), CASE WHEN $3::boolean THEN $4::bigint END, "
            "        CASE WHEN $5::boolean THEN now() END) "
            "ON CONFLICT (project_id) DO UPDATE SET "
            "  auto_index = COALESCE($2::boolean, project_index_settings.auto_index), "
            "  sample_request_id = CASE WHEN $3::boolean THEN $4::bigint "
            "                           ELSE project_index_settings.sample_request_id END, "
            "  full_load_confirmed_at = CASE WHEN $5::boolean "
            "      THEN COALESCE(project_index_settings.full_load_confirmed_at, now()) "
            "      ELSE project_index_settings.full_load_confirmed_at END, "
            "  updated_at = now() "
            "RETURNING *",
            project_id, auto_index, set_sample, sample_request_id, confirm_full_load,
            fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        return _row_to_index_settings(row)

    async def get_index_status(self, project_id: int, embedding_model_id: int) -> IndexStatus:
        """Contagens do status do índice a partir do estado gravado, nunca de contador em memória (FR-020, FR-021).

        Calculada sobre `list_index_documents`: cada documento está em exatamente uma categoria, então
        `eligible = indexed + failed + pending + in_progress + outdated` e `total = eligible + not_eligible + absent`.
        """
        states = await self.list_index_documents(project_id, embedding_model_id)
        return index_status_from_states(project_id, states)

    # -- Trava contra remoção em massa (FR-027 a FR-032; data-model.md §IndexRemovalConfirmation e §IndexRemoval) --

    async def lock_index_removal_scope(self, project_id: int) -> IndexRemovalScope:
        """Trava o projeto até o fim da transação (serializa pedidos de remoção) e devolve o que o índice tem agora:
        documentos com ponteiro ativo (inclusive `absent`) e os trechos desses ponteiros. 404 se o projeto não existe."""
        project_id = _id(project_id, "project_id")
        await self._lock_project(project_id)
        row = await self._db.fetchrow(
            "SELECT count(*) AS documents, COALESCE(sum(c.n), 0) AS chunks FROM index_documents x "
            "CROSS JOIN LATERAL (SELECT count(*) AS n FROM chunks k WHERE k.run_id = x.active_run_id) c "
            "WHERE x.project_id = $1 AND x.active_run_id IS NOT NULL",
            project_id,
        )
        return IndexRemovalScope(documents=int(row["documents"]), chunks=int(row["chunks"]))

    async def sum_index_removals_in_window(self, project_id: int, window: timedelta) -> int:
        """Documentos removidos na janela (`removed_at > agora - window`), sem `document_reprocess` (FR-032)."""
        project_id = _id(project_id, "project_id")
        if not isinstance(window, timedelta) or window <= timedelta(0):
            raise StoreValidationError("A janela precisa ser uma duração positiva.")
        total = await self._db.fetchval(
            "SELECT COALESCE(sum(documents_count), 0) FROM index_removals "
            "WHERE project_id = $1 AND operation <> 'document_reprocess' AND removed_at > now() - $2::interval",
            project_id, window,
        )
        return int(total)

    async def issue_index_removal_confirmation(
        self, project_id: int, operation: str, token_sha256: bytes, documents: int, chunks: int, ttl: timedelta
    ) -> IndexRemovalConfirmation:
        """Emite a confirmação (só o SHA-256 do token vai ao banco). Na mesma transação apaga o token ainda não usado
        da mesma (projeto, operação) e as linhas vencidas (um token vivo por (projeto, operação))."""
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        if not isinstance(token_sha256, (bytes, bytearray)) or len(token_sha256) != 32:
            raise StoreValidationError("O hash do token precisa ter 32 bytes.")
        if not isinstance(ttl, timedelta) or ttl <= timedelta(0):
            raise StoreValidationError("A validade precisa ser uma duração positiva.")
        await self._db.execute(
            "DELETE FROM index_removal_confirmations "
            "WHERE expires_at <= now() OR (project_id = $1 AND operation = $2 AND used_at IS NULL)",
            project_id, operation,
        )
        row = await self._db.fetchrow(
            "INSERT INTO index_removal_confirmations "
            "(project_id, operation, token_sha256, documents_count, chunks_count, expires_at) "
            "VALUES ($1, $2, $3, $4, $5, now() + $6::interval) RETURNING *",
            project_id, operation, bytes(token_sha256), documents, chunks, ttl,
            fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        return _row_to_removal_confirmation(row)

    async def get_live_index_removal_confirmation(
        self, project_id: int, operation: str
    ) -> tuple[IndexRemovalConfirmation, datetime] | None:
        """Confirmação ainda não usada da (projeto, operação), vencida ou não, e o instante `now()` do banco (para
        o serviço conferir a validade sem relógio próprio); `None` se não há nenhuma."""
        project_id = _id(project_id, "project_id")
        operation = _choice(operation, REMOVAL_OPERATIONS, "operation")
        row = await self._db.fetchrow(
            "SELECT c.*, now() AS db_now FROM index_removal_confirmations c "
            "WHERE c.project_id = $1 AND c.operation = $2 AND c.used_at IS NULL",
            project_id, operation,
        )
        if row is None:
            return None
        return _row_to_removal_confirmation(row), row["db_now"]

    async def consume_index_removal_confirmation(
        self, project_id: int, operation: str, token_sha256: bytes, documents: int, chunks: int
    ) -> bool:
        """Consumo atômico de uso único: `used_at = now()` só se ainda não usada, não vencida, do mesmo projeto e da
        mesma operação, com as contagens apresentadas. `False` = nada consumido (o chamador recusa e emite outra)."""
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        if not isinstance(token_sha256, (bytes, bytearray)):
            raise StoreValidationError("O hash do token precisa ser binário.")
        row = await self._db.fetchrow(
            "UPDATE index_removal_confirmations SET used_at = now() "
            "WHERE token_sha256 = $1 AND used_at IS NULL AND expires_at > now() AND project_id = $2 "
            "AND operation = $3 AND documents_count = $4 AND chunks_count = $5 RETURNING id",
            bytes(token_sha256), project_id, operation, documents, chunks,
        )
        return row is not None

    async def record_index_removal(
        self, project_id: int, operation: str, documents: int, chunks: int, origin: str
    ) -> IndexRemoval:
        """Remoção efetivada: linha em `index_removals` (alimenta a soma da janela) e evento `index_removed` (FR-028)."""
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks, reprocess=True)
        _choice(origin, INDEX_ORIGINS, "origin")
        row = await self._db.fetchrow(
            "INSERT INTO index_removals (project_id, operation, documents_count, chunks_count, origin) "
            "VALUES ($1, $2, $3, $4, $5) RETURNING *",
            project_id, operation, documents, chunks, origin,
            fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        await self._emit(
            project_id, "index_removed",
            f"Remoção do índice efetivada ({REMOVAL_LABELS[operation]}): {documents} documentos e {chunks} trechos.",
        )
        return _row_to_index_removal(row)

    async def record_index_removal_refusal(
        self, project_id: int, operation: str, documents: int, chunks: int
    ) -> HistoryEvent:
        """Recusa da trava no histórico, só-acréscimo (FR-030); nada é apagado."""
        project_id = _id(project_id, "project_id")
        operation, documents, chunks = _removal_args(operation, documents, chunks)
        return await self._emit(
            project_id, "index_removal_refused",
            f"Remoção recusada sem confirmação ({REMOVAL_LABELS[operation]}): "
            f"removeria {documents} documentos e {chunks} trechos.",
        )

    async def record_project_deletion_audit(
        self, project_id: int, documents: int, chunks: int, origin: str
    ) -> ProjectDeletionAudit:
        """Auditoria da exclusão de projeto com índice, FORA da cascata (block-008): só o identificador numérico, as
        contagens, a origem e o instante. Chamar na MESMA transação que exclui o projeto."""
        project_id = _id(project_id, "project_id")
        documents, chunks = _count(documents, "documents"), _count(chunks, "chunks")
        _choice(origin, INDEX_ORIGINS, "origin")
        row = await self._db.fetchrow(
            "INSERT INTO project_deletion_audit (project_id, documents_count, chunks_count, origin) "
            "VALUES ($1, $2, $3, $4) RETURNING *",
            project_id, documents, chunks, origin,
        )
        return _row_to_deletion_audit(row)

    async def list_project_deletion_audit(self, project_id: int) -> list[ProjectDeletionAudit]:
        """Linhas de auditoria do projeto (por id), inclusive de um projeto que já foi excluído; só leitura."""
        rows = await self._db.fetch(
            "SELECT * FROM project_deletion_audit WHERE project_id = $1 ORDER BY id", _id(project_id, "project_id")
        )
        return [_row_to_deletion_audit(row) for row in rows]

    async def mark_absent_documents(
        self, project_id: int, source_id: int, present_paths: Sequence[str]
    ) -> AbsentSync:
        """Lista de documentos de uma fonte que encolheu (pasta vazia ou inacessível): os documentos da fonte cujo
        caminho NÃO está em `present_paths` ficam marcados `absent` (`absent_at`) e os que voltaram à lista são
        desmarcados. Nada é apagado do índice nem dos documentos (FR-031); a remoção definitiva passa pela trava
        (`delete_documents`). Lista vazia marca todos. Nenhuma rota atual chama esta operação (tarefa 10.6.3)."""
        project_id = _id(project_id, "project_id")
        source_id = _id(source_id, "source_id")
        if isinstance(present_paths, (str, bytes)) or not isinstance(present_paths, Sequence):
            raise StoreValidationError("O campo present_paths precisa ser uma lista de caminhos.")
        paths = [_text(path, "present_paths") for path in present_paths]
        await self._lock_project(project_id)
        if await self._db.fetchval(
            "SELECT 1 FROM sources WHERE id = $1 AND project_id = $2", source_id, project_id
        ) is None:
            raise StoreValidationError("A fonte informada não existe ou não pertence a este projeto.")
        gone = await self._db.fetch(
            "SELECT d.id FROM documents d LEFT JOIN index_documents x ON x.document_id = d.id "
            "WHERE d.project_id = $1 AND d.source_id = $2 AND NOT (d.path = ANY($3::text[])) "
            "AND x.absent_at IS NULL ORDER BY d.id",
            project_id, source_id, paths,
        )
        marked = [row["id"] for row in gone]
        if marked:
            await self._db.execute(
                "INSERT INTO index_documents (document_id, project_id, absent_at) "
                "SELECT d.id, d.project_id, now() FROM documents d WHERE d.id = ANY($1::bigint[]) "
                "ON CONFLICT (document_id) DO UPDATE SET absent_at = now(), updated_at = now()",
                marked,
            )
        back = await self._db.fetch(
            "UPDATE index_documents x SET absent_at = NULL, updated_at = now() FROM documents d "
            "WHERE d.id = x.document_id AND d.project_id = $1 AND d.source_id = $2 "
            "AND d.path = ANY($3::text[]) AND x.absent_at IS NOT NULL RETURNING x.document_id",
            project_id, source_id, paths,
        )
        return AbsentSync(marked=tuple(marked), cleared=tuple(sorted(row["document_id"] for row in back)))

    async def list_absent_indexed_documents(self, project_id: int) -> list[tuple[int, int]]:
        """`(document_id, chunks)` dos documentos `absent` que ainda têm trechos ativos no índice, por id."""
        project_id = _id(project_id, "project_id")
        rows = await self._db.fetch(
            "SELECT x.document_id, (SELECT count(*) FROM chunks k WHERE k.run_id = x.active_run_id) AS chunks "
            "FROM index_documents x WHERE x.project_id = $1 AND x.absent_at IS NOT NULL "
            "AND x.active_run_id IS NOT NULL ORDER BY x.document_id",
            project_id,
        )
        if not rows:
            await self._require_project(project_id)
        return [(row["document_id"], int(row["chunks"])) for row in rows]

    async def delete_documents_index(self, project_id: int, document_ids: Sequence[int]) -> IndexRemovalOutcome:
        """Apaga o índice dos documentos indicados (trechos, runs e ponteiro); os documentos e a marca `absent`
        ficam. O CHAMADOR confere a trava antes, com a operação `delete_documents` (FR-027, FR-031)."""
        project_id = _id(project_id, "project_id")
        ids = sorted({_id(value, "document_ids") for value in document_ids})
        await self._lock_project(project_id)
        pointed = await self._db.fetchval(
            "SELECT count(*) FROM index_documents WHERE project_id = $1 AND document_id = ANY($2::bigint[]) "
            "AND active_run_id IS NOT NULL",
            project_id, ids,
        )
        await self._db.execute(
            "UPDATE index_documents SET active_run_id = NULL, updated_at = now() "
            "WHERE project_id = $1 AND document_id = ANY($2::bigint[])",
            project_id, ids,
        )
        await self._db.execute(
            "DELETE FROM index_documents WHERE project_id = $1 AND document_id = ANY($2::bigint[]) "
            "AND absent_at IS NULL",
            project_id, ids,
        )
        chunks = _row_count(await self._db.execute(
            "DELETE FROM chunks WHERE project_id = $1 AND document_id = ANY($2::bigint[])", project_id, ids
        ))
        runs = _row_count(await self._db.execute(
            "DELETE FROM index_runs WHERE project_id = $1 AND document_id = ANY($2::bigint[])", project_id, ids
        ))
        return IndexRemovalOutcome(documents=int(pointed), chunks=chunks, runs=runs, requests=0)

    async def delete_project_index(self, project_id: int) -> IndexRemovalOutcome:
        """Apaga o índice do projeto (trechos, runs, pedidos e o ponteiro de cada documento); projeto, fontes,
        documentos, configuração do índice e a marca `absent` ficam. O CHAMADOR confere a trava antes (FR-027)."""
        project_id = _id(project_id, "project_id")
        await self._lock_project(project_id)
        pointed = await self._db.fetchval(
            "SELECT count(*) FROM index_documents WHERE project_id = $1 AND active_run_id IS NOT NULL", project_id
        )
        # Ordem das chaves estrangeiras; cada comando é constante e o único valor entra como parâmetro.
        await self._db.execute(
            "UPDATE index_documents SET active_run_id = NULL, updated_at = now() WHERE project_id = $1", project_id
        )
        await self._db.execute("DELETE FROM index_documents WHERE project_id = $1 AND absent_at IS NULL", project_id)
        chunks = _row_count(await self._db.execute("DELETE FROM chunks WHERE project_id = $1", project_id))
        runs = _row_count(await self._db.execute("DELETE FROM index_runs WHERE project_id = $1", project_id))
        await self._db.execute(
            "UPDATE project_index_settings SET sample_request_id = NULL, updated_at = now() WHERE project_id = $1",
            project_id,
        )
        requests = _row_count(await self._db.execute("DELETE FROM index_requests WHERE project_id = $1", project_id))
        return IndexRemovalOutcome(documents=int(pointed), chunks=chunks, runs=runs, requests=requests)

    async def _set_search_timeout(self, statement_timeout_ms: int | None) -> None:
        """`statement_timeout` só desta transação (`set_config(..., true)` = `SET LOCAL`); o valor é inteiro validado e
        vai como parâmetro. Estouro vira `DatabaseUnavailableError` (`QueryCanceledError` em `_translate`)."""
        if statement_timeout_ms is not None:
            await self._db.fetchval("SELECT set_config('statement_timeout', $1, true)", str(statement_timeout_ms))

    async def search_index_text(
        self, project_id: int, query: str, embedding_model_id: int, limit: int = INDEX_CANDIDATES,
        document_ids: Sequence[int] | None = None, statement_timeout_ms: int | None = None,
    ) -> list[TextHit]:
        """Candidatos da busca textual: só trechos da run ativa, do projeto e do modelo vigente (FR-015, FR-018).

        O texto da consulta é SEMPRE parâmetro posicional de `websearch_to_tsquery('simple', ...)`: aspas, barras e
        comandos de banco viram texto comum. Quem chama normaliza a consulta como normalizou `search_text`.
        """
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        clean = _index_query(query)
        limit = _candidate_limit(limit)
        only = _search_document_ids(document_ids)
        await self._set_search_timeout(_statement_timeout(statement_timeout_ms))
        rows = await self._db.fetch(
            "SELECT c.id, c.run_id, c.project_id, c.document_id, c.embedding_model_id, c.ordinal, c.page_kind, "
            "c.page_start, c.page_end, c.char_start, c.char_end, c.text, r.job_id, "
            "ts_rank_cd(c.search_vector, q.query) AS text_rank "
            "FROM chunks c "
            "JOIN index_documents x ON x.active_run_id = c.run_id AND x.document_id = c.document_id "
            "JOIN index_runs r ON r.id = c.run_id "
            "CROSS JOIN websearch_to_tsquery('simple', $2) AS q(query) "
            "WHERE c.project_id = $1 AND c.embedding_model_id = $3 AND c.search_vector @@ q.query "
            "AND ($5::bigint[] IS NULL OR c.document_id = ANY($5::bigint[])) "
            "ORDER BY text_rank DESC, c.id LIMIT $4",
            project_id, clean, model_id, limit, only,
        )
        if not rows:
            await self._require_project(project_id)
        return [TextHit(chunk=_row_to_index_chunk(row), job_id=row["job_id"], rank=float(row["text_rank"])) for row in rows]

    async def search_index_vector(
        self, project_id: int, query_vector: Sequence[float], embedding_model_id: int, limit: int = INDEX_CANDIDATES,
        document_ids: Sequence[int] | None = None, statement_timeout_ms: int | None = None,
    ) -> list[VectorHit]:
        """Candidatos da busca vetorial por distância de cosseno (FR-015, dec-050).

        Filtra por `project_id` e `embedding_model_id` e usa `SET LOCAL hnsw.iterative_scan = relaxed_order`: o filtro
        do pgvector 0.8.7 é aplicado depois da varredura do índice, e a varredura iterativa evita devolver menos do
        que existe. O `relaxed_order` pode trocar a ordem de vizinhos próximos, então o `ORDER BY` externo reordena
        por distância. O `SET LOCAL` vale até o fim da transação corrente (uma busca avulsa tem a sua).
        """
        project_id = _id(project_id, "project_id")
        model_id = _id(embedding_model_id, "embedding_model_id")
        vector = vector_text(query_vector, "da consulta")
        limit = _candidate_limit(limit)
        only = _search_document_ids(document_ids)
        await self._set_search_timeout(_statement_timeout(statement_timeout_ms))
        await self._db.execute("SET LOCAL hnsw.iterative_scan = relaxed_order")
        rows = await self._db.fetch(
            "SELECT cand.* FROM ("
            "SELECT c.id, c.run_id, c.project_id, c.document_id, c.embedding_model_id, c.ordinal, c.page_kind, "
            "c.page_start, c.page_end, c.char_start, c.char_end, c.text, r.job_id, "
            "c.embedding <=> $1::vector AS distance "
            "FROM chunks c "
            "JOIN index_documents x ON x.active_run_id = c.run_id AND x.document_id = c.document_id "
            "JOIN index_runs r ON r.id = c.run_id "
            "WHERE c.project_id = $2 AND c.embedding_model_id = $3 AND c.embedding IS NOT NULL "
            "AND ($5::bigint[] IS NULL OR c.document_id = ANY($5::bigint[])) "
            "ORDER BY c.embedding <=> $1::vector LIMIT $4"
            ") AS cand ORDER BY cand.distance, cand.id",
            vector, project_id, model_id, limit, only,
        )
        if not rows:
            await self._require_project(project_id)
        return [VectorHit(chunk=_row_to_index_chunk(row), job_id=row["job_id"], distance=float(row["distance"])) for row in rows]

    # -- Assistente do acervo (migração 0006, feature chat-engine) --

    async def create_conversation(
        self, project_id: int | None, title: str | None = None, mode: str = DEFAULT_CHAT_MODE
    ) -> Conversation:
        """Cria a conversa de um projeto ativo (ou de todos, com `project_id` nulo). O `mode` é fixado aqui e nenhuma
        operação o altera (FR-026). Projeto inexistente → `ProjectNotFoundError`; arquivado → `ProjectArchivedError`."""
        _choice(mode, CHAT_MODES, "mode")
        clean = _chat_title(title)
        if project_id is not None:
            project = await self._db.fetchrow(
                "SELECT status FROM projects WHERE id = $1 FOR SHARE", _id(project_id, "project_id")
            )
            if project is None:
                raise ProjectNotFoundError("Projeto não encontrado.")
            if project["status"] == "archived":
                raise ProjectArchivedError("O projeto está arquivado; desarquive para abrir uma conversa.")
        row = await self._db.fetchrow(
            "WITH c AS (INSERT INTO chat_conversations (project_id, title, mode) VALUES ($1, $2, $3) RETURNING *) "
            "SELECT c.*, p.name AS project_name, NULL::bigint AS gateway_token_id "
            "FROM c LEFT JOIN projects p ON p.id = c.project_id",
            project_id, clean, mode, fk_error=ProjectNotFoundError("Projeto não encontrado."),
        )
        return _row_to_conversation(row)

    async def get_conversation(self, conversation_id: int) -> Conversation:
        row = await self._db.fetchrow(
            "SELECT c.*, p.name AS project_name, g.token_id AS gateway_token_id FROM chat_conversations c "
            "LEFT JOIN projects p ON p.id = c.project_id "
            "LEFT JOIN gateway_conversations g ON g.conversation_id = c.id WHERE c.id = $1",
            _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ConversationNotFoundError("Conversa não encontrada.")
        return _row_to_conversation(row)

    async def list_conversations(
        self, project_id: int | None = None, include_all_scope: bool = False, limit: int = 100, offset: int = 0
    ) -> list[Conversation]:
        """Mais recentes primeiro (`updated_at`, depois `id`, decrescentes). Sem `project_id`, lista todas as conversas;
        com ele, as do projeto e, só se `include_all_scope`, também as de escopo "todos os projetos"."""
        limit = _page_limit(limit, MAX_CHAT_PAGE)
        offset = _page_offset(offset)
        if project_id is not None:
            project_id = _id(project_id, "project_id")
        rows = await self._db.fetch(
            "SELECT c.*, p.name AS project_name, g.token_id AS gateway_token_id FROM chat_conversations c "
            "LEFT JOIN projects p ON p.id = c.project_id "
            "LEFT JOIN gateway_conversations g ON g.conversation_id = c.id "
            "WHERE ($1::bigint IS NULL OR c.project_id = $1 OR ($2::boolean AND c.project_id IS NULL)) "
            "ORDER BY c.updated_at DESC, c.id DESC LIMIT $3 OFFSET $4",
            project_id, bool(include_all_scope), limit, offset,
        )
        return [_row_to_conversation(row) for row in rows]

    async def delete_conversation(self, conversation_id: int) -> None:
        """Remove a conversa e, em cascata, mensagens, trechos, citações, chamadas e propostas (US2)."""
        deleted = await self._db.fetchval(
            "DELETE FROM chat_conversations WHERE id = $1 RETURNING id", _id(conversation_id, "conversation_id")
        )
        if deleted is None:
            raise ConversationNotFoundError("Conversa não encontrada.")

    async def _touch_conversation(self, conversation_id: int) -> None:
        await self._db.execute(
            "UPDATE chat_conversations SET updated_at = clock_timestamp() WHERE id = $1", conversation_id
        )

    async def _require_conversation(self, conversation_id: int, *, lock: bool = False) -> None:
        if lock:
            found = await self._db.fetchval("SELECT 1 FROM chat_conversations WHERE id = $1 FOR UPDATE", conversation_id)
        else:
            found = await self._db.fetchval("SELECT 1 FROM chat_conversations WHERE id = $1", conversation_id)
        if found is None:
            raise ConversationNotFoundError("Conversa não encontrada.")

    async def add_user_message(self, conversation_id: int, content: str) -> ChatMessage:
        """Grava a pergunta (`completed`) ANTES da primeira chamada ao provedor: falha do provedor nunca a perde."""
        conversation_id = _id(conversation_id, "conversation_id")
        text = _text(content, "content")
        row = await self._db.fetchrow(
            "INSERT INTO chat_messages (conversation_id, role, content, status, finished_at) "
            "VALUES ($1, 'user', $2, 'completed', clock_timestamp()) RETURNING *",
            conversation_id, text, fk_error=ConversationNotFoundError("Conversa não encontrada."),
        )
        await self._touch_conversation(conversation_id)
        return _row_to_chat_message(row)

    async def start_assistant_message(
        self, conversation_id: int, provider: str | None = None, model: str | None = None
    ) -> ChatMessage:
        """Abre a resposta em `generating`. A segunda numa conversa viola o índice único parcial e vira
        `GenerationActiveError` (FR-007)."""
        conversation_id = _id(conversation_id, "conversation_id")
        if provider is not None:
            _choice(provider, ASSISTANT_PROVIDERS, "provider")
        if model is not None and not _MODEL_ID.fullmatch(model):
            raise StoreValidationError("O campo model precisa ter de 1 a 128 caracteres de [A-Za-z0-9._:-].")
        row = await self._db.fetchrow(
            "INSERT INTO chat_messages (conversation_id, role, content, status, provider, model) "
            "VALUES ($1, 'assistant', '', 'generating', $2, $3) RETURNING *",
            conversation_id, provider, model, fk_error=ConversationNotFoundError("Conversa não encontrada."),
        )
        await self._touch_conversation(conversation_id)
        return _row_to_chat_message(row)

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
        """`generating` → estado final (`completed`, `interrupted`, `error` ou `incomplete`). Estado final não muda
        mais: uma segunda gravação é `ChatMessageStateError`."""
        message_id = _id(message_id, "message_id")
        _choice(status, FINAL_CHAT_MESSAGE_STATUSES, "status")
        text = _text(content, "content", allow_empty=status != "completed")
        if provider is not None:
            _choice(provider, ASSISTANT_PROVIDERS, "provider")
        if model is not None and not _MODEL_ID.fullmatch(model):
            raise StoreValidationError("O campo model precisa ter de 1 a 128 caracteres de [A-Za-z0-9._:-].")
        if cost_status is not None:
            _choice(cost_status, CHAT_COST_STATUSES, "cost_status")
        amount = _cost_amount(cost_amount_usd)
        if amount is not None and cost_status not in ("computed", "local_zero"):
            raise StoreValidationError("O valor do custo só existe em computed e local_zero.")
        if not isinstance(tool_rounds, int) or isinstance(tool_rounds, bool) or tool_rounds < 0:
            raise StoreValidationError("O campo tool_rounds precisa ser um inteiro maior ou igual a 0.")
        row = await self._db.fetchrow(
            "UPDATE chat_messages SET status = $2, content = $3, status_reason = $4, error_message = $5, "
            "provider = COALESCE($6, provider), model = COALESCE($7, model), finish_reason = $8, "
            "provider_finish_reason = $9, usage = $10::jsonb, cost_status = $11, cost_amount_usd = $12, "
            "cost_calls = $13::jsonb, annotations = $14::jsonb, notices = $15::jsonb, tool_rounds = $16, "
            "finished_at = clock_timestamp() "
            "WHERE id = $1 AND role = 'assistant' AND status = 'generating' RETURNING *",
            message_id, status, text, _optional_text(status_reason, "status_reason"),
            _optional_text(error_message, "error_message"), provider, model,
            _optional_text(finish_reason, "finish_reason"),
            _optional_text(provider_finish_reason, "provider_finish_reason"),
            _json_or_none(usage), cost_status, amount, _json_or_none(cost_calls), _json_or_none(annotations),
            _json(list(notices)), tool_rounds,
        )
        if row is None:
            existing = await self._db.fetchval(
                "SELECT 1 FROM chat_messages WHERE id = $1 AND role = 'assistant'", message_id
            )
            if existing is None:
                raise ChatMessageNotFoundError("Mensagem não encontrada.")
            raise ChatMessageStateError("A resposta já está em estado final e não pode mais ser alterada.")
        await self._touch_conversation(row["conversation_id"])
        return _row_to_chat_message(row)

    async def get_message(self, message_id: int) -> ChatMessage:
        row = await self._db.fetchrow("SELECT * FROM chat_messages WHERE id = $1", _id(message_id, "message_id"))
        if row is None:
            raise ChatMessageNotFoundError("Mensagem não encontrada.")
        return _row_to_chat_message(row)

    async def interrupt_stale_generations(self, exclude_message_ids: Sequence[int] = ()) -> list[ChatMessage]:
        """Respostas `generating` que NÃO estão em `exclude_message_ids` (o registro em memória da API) passam a
        `interrupted` com o aviso `api_restarted` e custo `unavailable` (Decision 15)."""
        excluded = [_id(item, "exclude_message_ids") for item in exclude_message_ids]
        rows = await self._db.fetch(
            "UPDATE chat_messages SET status = 'interrupted', status_reason = 'api_restarted', "
            "cost_status = 'unavailable', cost_amount_usd = NULL, "
            "notices = notices || $2::jsonb, finished_at = clock_timestamp() "
            "WHERE status = 'generating' AND NOT (id = ANY($1::bigint[])) RETURNING *",
            excluded, _json([{"code": "api_restarted", "message": API_RESTARTED_MESSAGE}]),
        )
        messages = sorted((_row_to_chat_message(row) for row in rows), key=lambda message: message.id)
        for conversation_id in sorted({message.conversation_id for message in messages}):
            await self._touch_conversation(conversation_id)
        return messages

    async def list_messages(self, conversation_id: int, limit: int = 100, offset: int = 0) -> list[ChatMessage]:
        """Mensagens por `id` crescente (ordem da conversa, SC-005), com as citações já conferidas e o trecho de cada
        uma (`document_state` calculado agora, sem gravar)."""
        conversation_id = _id(conversation_id, "conversation_id")
        limit = _page_limit(limit, MAX_CHAT_PAGE)
        offset = _page_offset(offset)
        rows = await self._db.fetch(
            "SELECT * FROM chat_messages WHERE conversation_id = $1 ORDER BY id LIMIT $2 OFFSET $3",
            conversation_id, limit, offset,
        )
        if not rows:
            await self._require_conversation(conversation_id)
            return []
        citations = await self._citations_of([row["id"] for row in rows])
        return [
            _row_to_chat_message(row, tuple(citations.get(row["id"], ()))) for row in rows
        ]

    # -- Assistente: trechos recuperados, chamadas de ferramenta e citações --

    async def record_passages(
        self, conversation_id: int, message_id: int, passages: Sequence[PassageInput]
    ) -> list[RetrievedPassage]:
        """Grava o retrato de cada trecho recuperado (FR-015) e devolve um `RetrievedPassage` por item, na ordem da
        entrada. O mesmo `chunk_id` reaproveita a `ref` da conversa; os novos recebem a `ref` seguinte (sequencial por
        conversa, a partir de 1). Trecho inexistente → `StoreValidationError`."""
        conversation_id = _id(conversation_id, "conversation_id")
        message_id = _id(message_id, "message_id")
        items = list(passages)
        for item in items:
            if not isinstance(item, PassageInput):
                raise StoreValidationError("Os trechos a registrar precisam ser PassageInput.")
        # Serializa a alocação de `ref` por conversa.
        await self._require_conversation(conversation_id, lock=True)
        if await self._db.fetchval(
            "SELECT 1 FROM chat_messages WHERE id = $1 AND conversation_id = $2", message_id, conversation_id
        ) is None:
            raise ChatMessageNotFoundError("Mensagem não encontrada.")
        wanted = list(dict.fromkeys(item.chunk_id for item in items))
        existing = {
            row["chunk_id"]: row["ref"]
            for row in await self._db.fetch(
                "SELECT chunk_id, ref FROM chat_passages WHERE conversation_id = $1 AND chunk_id = ANY($2::bigint[])",
                conversation_id, wanted,
            )
        }
        fresh = [chunk_id for chunk_id in wanted if chunk_id not in existing]
        if fresh:
            sources = {
                row["id"]: row
                for row in await self._db.fetch(
                    "SELECT c.id, c.run_id, c.ordinal, c.project_id, pr.name AS project_name, c.document_id, "
                    "d.path AS document_path, c.page_kind, c.page_start, c.page_end, c.text "
                    "FROM chunks c JOIN documents d ON d.id = c.document_id JOIN projects pr ON pr.id = c.project_id "
                    "WHERE c.id = ANY($1::bigint[])",
                    fresh,
                )
            }
            missing = [chunk_id for chunk_id in fresh if chunk_id not in sources]
            if missing:
                raise StoreValidationError("Algum trecho a registrar não existe no índice.")
            flags = {item.chunk_id: item for item in items}
            next_ref = (
                await self._db.fetchval(
                    "SELECT COALESCE(max(ref), 0) FROM chat_passages WHERE conversation_id = $1", conversation_id
                )
            ) + 1
            for chunk_id in fresh:
                source = sources[chunk_id]
                await self._db.execute(
                    "INSERT INTO chat_passages (conversation_id, ref, chunk_id, run_id, ordinal, project_id, "
                    "project_name, document_id, document_name, page_kind, page_start, page_end, text, outdated, "
                    "document_absent, source_message_id) "
                    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16)",
                    conversation_id, next_ref, chunk_id, source["run_id"], source["ordinal"], source["project_id"],
                    source["project_name"], source["document_id"], _document_name(source["document_path"]),
                    source["page_kind"], source["page_start"], source["page_end"], source["text"],
                    flags[chunk_id].outdated, flags[chunk_id].document_absent, message_id,
                )
                existing[chunk_id] = next_ref
                next_ref += 1
        by_ref = {
            passage.ref: passage
            for passage in await self.list_passages(conversation_id, [existing[chunk_id] for chunk_id in wanted])
        }
        return [by_ref[existing[item.chunk_id]] for item in items]

    async def list_passages(
        self, conversation_id: int, refs: Sequence[int] | None = None
    ) -> list[RetrievedPassage]:
        """Trechos recuperados da conversa por `ref` crescente (todos, ou só os de `refs`), com `document_state`."""
        conversation_id = _id(conversation_id, "conversation_id")
        wanted = None if refs is None else [_id(ref, "ref") for ref in refs]
        rows = await self._db.fetch(
            _PASSAGES_LIST_SQL, conversation_id, wanted,
        )
        return [_row_to_passage(row) for row in rows]

    async def get_passage_by_ref(self, conversation_id: int, ref: int) -> RetrievedPassage | None:
        """O trecho da conversa com essa `ref`, ou `None` (a `ref` nunca foi recuperada nesta conversa)."""
        if isinstance(ref, bool) or not isinstance(ref, int) or not 0 < ref < 2**31:
            return None  # `ref` fora do inteiro positivo nunca existe (marcador inventado pelo modelo)
        rows = await self._db.fetch(_PASSAGE_BY_REF_SQL, _id(conversation_id, "conversation_id"), ref)
        return _row_to_passage(rows[0]) if rows else None

    async def get_neighbor_chunk(self, run_id: int, ordinal: int, direction: str) -> IndexChunk | None:
        """Trecho vizinho (`ordinal` mais ou menos 1) da MESMA run; `None` nos extremos e quando a run não existe
        mais (reindexação remove a run antiga em cascata)."""
        _choice(direction, ("previous", "next"), "direction")
        target = _count(ordinal, "ordinal") + (1 if direction == "next" else -1)
        if target < 0:
            return None
        row = await self._db.fetchrow(
            "SELECT * FROM chunks WHERE run_id = $1 AND ordinal = $2", _id(run_id, "run_id"), target
        )
        return None if row is None else _row_to_index_chunk(row)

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
        """Grava uma chamada de ferramenta, válida ou não (FR-012). `arguments` e `result` são conteúdo: ficam só
        no banco local (FR-028)."""
        message_id = _id(message_id, "message_id")
        _count(round, "round", minimum=1)
        _choice(outcome, CHAT_TOOL_OUTCOMES, "outcome")
        if not isinstance(arguments, dict):
            raise StoreValidationError("Os argumentos da chamada precisam ser um objeto.")
        if result is not None and not isinstance(result, dict):
            raise StoreValidationError("O resultado da chamada precisa ser um objeto.")
        row = await self._db.fetchrow(
            "INSERT INTO chat_tool_calls (message_id, round, call_id, name, arguments, outcome, result, truncated) "
            "VALUES ($1, $2, $3, $4, $5::jsonb, $6, $7::jsonb, $8) RETURNING *",
            message_id, round, _text(call_id, "call_id"), _text(name, "name"), _json(arguments), outcome,
            _json_or_none(result), bool(truncated), fk_error=ChatMessageNotFoundError("Mensagem não encontrada."),
        )
        return _row_to_tool_invocation(row)

    async def list_tool_results(
        self, conversation_id: int, message_id: int | None = None
    ) -> list[ToolInvocation]:
        """Chamadas com resultado gravado, em ordem de `id`, com `name` e `outcome` junto de cada `result`: a
        conferência de números separa, pela ferramenta de origem, o numeral estruturado do texto de trecho (FR-018)."""
        conversation_id = _id(conversation_id, "conversation_id")
        if message_id is not None:
            message_id = _id(message_id, "message_id")
        rows = await self._db.fetch(
            "SELECT t.* FROM chat_tool_calls t JOIN chat_messages m ON m.id = t.message_id "
            "WHERE m.conversation_id = $1 AND ($2::bigint IS NULL OR t.message_id = $2) AND t.result IS NOT NULL "
            "ORDER BY t.id",
            conversation_id, message_id,
        )
        return [_row_to_tool_invocation(row) for row in rows]

    async def record_citations(self, message_id: int, citations: Sequence[CitationInput]) -> list[Citation]:
        """Grava as citações da resposta (substitui as já gravadas dela: a gravação é idempotente). Uma citação
        `verified` só pode apontar para trecho da MESMA conversa."""
        message_id = _id(message_id, "message_id")
        items = list(citations)
        for item in items:
            if not isinstance(item, CitationInput):
                raise StoreValidationError("As citações a gravar precisam ser CitationInput.")
        conversation_id = await self._db.fetchval(
            "SELECT conversation_id FROM chat_messages WHERE id = $1 AND role = 'assistant'", message_id
        )
        if conversation_id is None:
            raise ChatMessageNotFoundError("Mensagem não encontrada.")
        passage_ids = sorted({item.passage_id for item in items if item.passage_id is not None})
        if passage_ids:
            found = await self._db.fetchval(
                "SELECT count(*) FROM chat_passages WHERE conversation_id = $1 AND id = ANY($2::bigint[])",
                conversation_id, passage_ids,
            )
            if found != len(passage_ids):
                raise StoreValidationError("Alguma citação aponta para um trecho que não é desta conversa.")
        await self._db.execute("DELETE FROM chat_citations WHERE message_id = $1", message_id)
        if items:
            await self._db.execute(
                "INSERT INTO chat_citations (message_id, ref, passage_id, status, span_start, span_end) "
                "SELECT $1, ref, passage_id, status, span_start, span_end FROM unnest("
                "$2::int[], $3::bigint[], $4::text[], $5::int[], $6::int[]) "
                "AS t(ref, passage_id, status, span_start, span_end)",
                message_id, [item.ref for item in items], [item.passage_id for item in items],
                [item.status for item in items], [item.span_start for item in items],
                [item.span_end for item in items],
            )
        return (await self._citations_of([message_id])).get(message_id, [])

    async def _citations_of(self, message_ids: Sequence[int]) -> dict[int, list[Citation]]:
        rows = await self._db.fetch(_CITATIONS_SQL, list(message_ids))
        grouped: dict[int, list[Citation]] = {}
        for row in rows:
            passage = _row_to_passage(row) if row["id"] is not None else None
            grouped.setdefault(row["message_id"], []).append(
                Citation(
                    id=row["citation_id"], message_id=row["message_id"], ref=row["citation_ref"],
                    status=row["citation_status"], span_start=row["span_start"], span_end=row["span_end"],
                    passage=passage,
                )
            )
        return grouped

    # -- Assistente: propostas de ação e custo --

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
        """Grava a proposta `pending`. Só grava: nenhuma regra de elegibilidade nem job (validação ao propor é do
        chamador; a confirmação é a única que cria job, FR-022)."""
        _choice(kind, PROPOSAL_KINDS, "kind")
        _choice(engine, REQUESTED_ENGINES, "engine")
        clean_reason = _text(reason, "reason").strip()
        if not 1 <= len(clean_reason) <= MAX_PROPOSAL_REASON_CHARS:
            raise StoreValidationError(f"O campo reason precisa ter de 1 a {MAX_PROPOSAL_REASON_CHARS} caracteres.")
        row = await self._db.fetchrow(
            "INSERT INTO chat_proposals (conversation_id, message_id, kind, document_id, document_name, project_id, "
            "engine, reason) SELECT $1, $2, $3, $4, $5, $6, $7, $8 "
            "WHERE EXISTS (SELECT 1 FROM chat_messages WHERE id = $2 AND conversation_id = $1 AND role = 'assistant') "
            "RETURNING *",
            _id(conversation_id, "conversation_id"), _id(message_id, "message_id"), kind,
            _id(document_id, "document_id"), _text(document_name, "document_name"), _id(project_id, "project_id"),
            engine, clean_reason,
        )
        if row is None:
            raise ChatMessageNotFoundError("Mensagem não encontrada.")
        return _row_to_proposal(row)

    async def get_proposal(self, conversation_id: int, proposal_id: int) -> ActionProposal:
        row = await self._db.fetchrow(
            "SELECT * FROM chat_proposals WHERE id = $1 AND conversation_id = $2",
            _id(proposal_id, "proposal_id"), _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ProposalNotFoundError("Proposta não encontrada.")
        return _row_to_proposal(row)

    async def list_proposals(self, conversation_id: int, message_id: int | None = None) -> list[ActionProposal]:
        """Propostas da conversa (ou de uma resposta) por `id` crescente."""
        if message_id is not None:
            message_id = _id(message_id, "message_id")
        rows = await self._db.fetch(
            "SELECT * FROM chat_proposals WHERE conversation_id = $1 AND ($2::bigint IS NULL OR message_id = $2) "
            "ORDER BY id",
            _id(conversation_id, "conversation_id"), message_id,
        )
        return [_row_to_proposal(row) for row in rows]

    async def decline_proposal(self, conversation_id: int, proposal_id: int) -> ActionProposal:
        """`pending → declined`; `declined` é idempotente; `confirmed` e `failed` não podem ser recusadas
        (`ProposalStateError`, 409 `invalid_transition`)."""
        row = await self._db.fetchrow(
            "SELECT * FROM chat_proposals WHERE id = $1 AND conversation_id = $2 FOR UPDATE",
            _id(proposal_id, "proposal_id"), _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ProposalNotFoundError("Proposta não encontrada.")
        if row["status"] == "declined":
            return _row_to_proposal(row)
        if row["status"] != "pending":
            raise ProposalStateError("Uma proposta já confirmada ou que falhou não pode ser recusada.")
        updated = await self._db.fetchrow(
            "UPDATE chat_proposals SET status = 'declined', decided_at = clock_timestamp() WHERE id = $1 RETURNING *",
            row["id"],
        )
        return _row_to_proposal(updated)

    async def confirm_proposal(self, conversation_id: int, proposal_id: int) -> ProposalConfirmation:
        """Confirma a proposta numa única transação (research Decision 11; FR-023, FR-024, FR-029).

        Trava a proposta (`FOR UPDATE`): confirmações simultâneas se enfileiram e a segunda enxerga `confirmed`.
        Ordem das recusas (`contracts/chat-http.md`): proposta inexistente ou de outra conversa
        (`ProposalNotFoundError`); conversa `read_only`, ou proposta `declined`/`failed` (`ProposalStateError`);
        `confirmed` devolve a mesma proposta e o mesmo job, sem criar outro (idempotente). `pending`: revalida
        documento, escopo da conversa e projeto ativo e cria o job com as regras do pedido manual (`create_job`,
        que recusa job ativo). Revalidação recusada ou job ativo levam a proposta a `failed` com `failure_code` e
        `failure_message` em português, sem criar job; a chamada NÃO levanta (o COMMIT grava a falha). Sucesso grava
        `confirmed` com `job_id` na mesma transação. A publicação da mensagem é de quem chama, depois do COMMIT.

        Como no pedido manual, o projeto não é travado: arquivar o projeto em paralelo é uma corrida que as duas
        rotas compartilham (o job criado é cancelado se o arquivamento o enxergar)."""
        row = await self._db.fetchrow(
            "SELECT * FROM chat_proposals WHERE id = $1 AND conversation_id = $2 FOR UPDATE",
            _id(proposal_id, "proposal_id"), _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ProposalNotFoundError("Proposta não encontrada.")
        conversation = await self.get_conversation(conversation_id)
        if conversation.mode != "full":
            raise ProposalStateError("Uma conversa só de leitura não confirma propostas.")
        status = row["status"]
        if status in ("declined", "failed"):
            raise ProposalStateError("Uma proposta recusada ou que falhou não pode ser confirmada.")
        if status == "confirmed":
            job = await self._db.fetchrow("SELECT * FROM jobs WHERE id = $1", row["job_id"]) if row["job_id"] else None
            return ProposalConfirmation(_row_to_proposal(row), None if job is None else _row_to_job(job))
        refusal = await self._revalidate_proposal(conversation, row)
        job: Job | None = None
        document_path: str | None = None
        if refusal is None:
            document = await self.get_document(row["document_id"])
            try:
                job = await self.create_job(document.id, row["engine"])
                document_path = document.path
            except ActiveJobExistsError:
                refusal = ("active_job_exists", "O documento já tem um job pendente ou em andamento; nada foi executado.")
        if refusal is not None:
            code, message = refusal
            updated = await self._db.fetchrow(
                "UPDATE chat_proposals SET status = 'failed', failure_code = $2, failure_message = $3, "
                "decided_at = clock_timestamp() WHERE id = $1 RETURNING *",
                row["id"], code, message,
            )
            return ProposalConfirmation(_row_to_proposal(updated), None)
        updated = await self._db.fetchrow(
            "UPDATE chat_proposals SET status = 'confirmed', job_id = $2, decided_at = clock_timestamp() "
            "WHERE id = $1 RETURNING *",
            row["id"], job.id,
        )
        return ProposalConfirmation(_row_to_proposal(updated), job, True, document_path)

    async def _revalidate_proposal(self, conversation: Conversation, proposal: Any) -> tuple[str, str] | None:
        """Repete na confirmação a validação ao propor (FR-022): documento existe, está no escopo da conversa e o
        projeto dele está ativo. Devolve `(failure_code, mensagem em português)` ou `None` se tudo confere."""
        document_row = await self._db.fetchrow(
            "SELECT d.project_id, p.status AS project_status FROM documents d JOIN projects p ON p.id = d.project_id "
            "WHERE d.id = $1",
            proposal["document_id"],
        )
        if document_row is None:
            return "not_found", "O documento da proposta não existe mais; nada foi executado."
        if conversation.project_id is not None and document_row["project_id"] != conversation.project_id:
            return "out_of_scope", "O documento não pertence ao escopo desta conversa; nada foi executado."
        if document_row["project_status"] != "active":
            return "project_archived", "O projeto do documento está arquivado; nada foi executado."
        return None

    async def conversation_cost_totals(self, conversation_id: int) -> ChatCostTotals:
        """Soma só as mensagens `computed`; conta à parte `local_zero`, `unknown` e `unavailable` (Decision 12)."""
        row = await self._db.fetchrow(
            "SELECT COALESCE(sum(m.cost_amount_usd) FILTER (WHERE m.cost_status = 'computed'), 0) AS computed_usd, "
            "count(m.id) FILTER (WHERE m.cost_status = 'computed') AS computed_messages, "
            "count(m.id) FILTER (WHERE m.cost_status = 'local_zero') AS local_zero_messages, "
            "count(m.id) FILTER (WHERE m.cost_status = 'unknown') AS unknown_messages, "
            "count(m.id) FILTER (WHERE m.cost_status = 'unavailable') AS unavailable_messages "
            "FROM chat_conversations c LEFT JOIN chat_messages m ON m.conversation_id = c.id AND m.role = 'assistant' "
            "WHERE c.id = $1 GROUP BY c.id",
            _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ConversationNotFoundError("Conversa não encontrada.")
        return ChatCostTotals(
            computed_usd=Decimal(row["computed_usd"]), computed_messages=row["computed_messages"],
            local_zero_messages=row["local_zero_messages"], unknown_messages=row["unknown_messages"],
            unavailable_messages=row["unavailable_messages"],
        )


    # -- Gateway externo do chat (migração 0007, feature chat-gateway) --

    async def create_gateway_token(
        self, label: str, token_hash: bytes, cost_cap_usd: Any, expires_at: datetime, project_ids: Sequence[int]
    ) -> GatewayToken:
        """Emite o token numa transação única: linha do token e escopo. Recebe só o SHA-256 (32 bytes) do valor; o
        valor nunca passa por aqui. Escopo com ≥ 1 projeto, sem repetição, todos existentes e ativos. Os máximos de
        validade e de teto são política configurável conferida pelo plano de controle, não pelo store."""
        clean = _gateway_label(label)
        digest = _gateway_token_hash(token_hash)
        cap = _gateway_cost_cap(cost_cap_usd)
        expiry = _gateway_expiry(expires_at)
        if isinstance(project_ids, (str, bytes)) or not isinstance(project_ids, Sequence):
            raise GatewayScopeError("O escopo do token precisa ser uma lista de projetos.")
        scope = [_id(item, "project_ids") for item in project_ids]
        if not scope:
            raise GatewayScopeError("O token precisa de pelo menos um projeto no escopo.")
        if len(set(scope)) != len(scope):
            raise GatewayScopeError("O escopo do token não pode repetir projeto.")
        rows = await self._db.fetch(
            "SELECT id, status FROM projects WHERE id = ANY($1::bigint[]) ORDER BY id FOR SHARE", scope
        )
        found = {row["id"]: row["status"] for row in rows}
        if len(found) != len(scope):
            raise ProjectNotFoundError("Projeto do escopo não encontrado.")
        if any(status != "active" for status in found.values()):
            raise ProjectArchivedError("Um projeto do escopo está arquivado.")
        token_id = await self._db.fetchval(
            "INSERT INTO gateway_tokens (label, token_hash, cost_cap_usd, expires_at) VALUES ($1, $2, $3, $4) "
            "RETURNING id",
            clean, digest, cap, expiry,
        )
        await self._db.execute(
            "INSERT INTO gateway_token_projects (token_id, project_id) SELECT $1, unnest($2::bigint[])",
            token_id, sorted(scope), fk_error=ProjectNotFoundError("Projeto do escopo não encontrado."),
        )
        return await self.get_gateway_token(token_id)

    async def get_gateway_token(self, token_id: int) -> GatewayToken:
        row = await self._db.fetchrow(_GATEWAY_TOKEN_BY_ID, _id(token_id, "token_id"))
        if row is None:
            raise GatewayTokenNotFoundError("Token não encontrado.")
        return _row_to_gateway_token(row)

    async def find_gateway_token_by_hash(self, token_hash: bytes) -> GatewayToken | None:
        """Busca por IGUALDADE do hash (único); `None` se não existe. A comparação em tempo constante, o estado e a
        validade ficam na camada de serviço, que decide o que fazer com o token encontrado."""
        row = await self._db.fetchrow(_GATEWAY_TOKEN_BY_HASH, _gateway_token_hash(token_hash))
        return None if row is None else _row_to_gateway_token(row)

    async def touch_gateway_token(self, token_id: int) -> None:
        """Marca `last_used_at`; quem chama só o faz em pedido ACEITO (data-model.md)."""
        touched = await self._db.fetchval(
            "UPDATE gateway_tokens SET last_used_at = clock_timestamp() WHERE id = $1 RETURNING id",
            _id(token_id, "token_id"),
        )
        if touched is None:
            raise GatewayTokenNotFoundError("Token não encontrado.")

    async def list_gateway_tokens(self, limit: int = 100, offset: int = 0) -> list[GatewayToken]:
        """Do mais recente ao mais antigo (`id` decrescente), paginado; nunca traz o valor do token."""
        limit = _page_limit(limit, MAX_GATEWAY_PAGE)
        offset = _page_offset(offset)
        rows = await self._db.fetch(_GATEWAY_TOKEN_PAGE, limit, offset)
        return [_row_to_gateway_token(row) for row in rows]

    async def revoke_gateway_token(self, token_id: int) -> GatewayToken:
        """Idempotente: `revoked_at` só é gravado se ainda nulo e nunca volta a nulo. Token expirado pode ser
        revogado. Token inexistente → `GatewayTokenNotFoundError`."""
        token_id = _id(token_id, "token_id")
        await self._db.execute(
            "UPDATE gateway_tokens SET revoked_at = clock_timestamp() WHERE id = $1 AND revoked_at IS NULL", token_id
        )
        return await self.get_gateway_token(token_id)

    async def revoke_all_gateway_tokens(self) -> list[int]:
        """Revoga todos os tokens ATIVOS (nem revogados nem expirados) e devolve os ids revogados agora, crescentes."""
        rows = await self._db.fetch(
            "UPDATE gateway_tokens SET revoked_at = clock_timestamp() "
            "WHERE revoked_at IS NULL AND expires_at > clock_timestamp() RETURNING id"
        )
        return sorted(row["id"] for row in rows)

    async def _require_gateway_token(self, token_id: int, *, lock: bool = False) -> None:
        if lock:
            found = await self._db.fetchval("SELECT 1 FROM gateway_tokens WHERE id = $1 FOR SHARE", token_id)
        else:
            found = await self._db.fetchval("SELECT 1 FROM gateway_tokens WHERE id = $1", token_id)
        if found is None:
            raise GatewayTokenNotFoundError("Token não encontrado.")

    async def create_gateway_conversation(
        self, token_id: int, project_id: int, title: str | None = None
    ) -> Conversation:
        """Cria a conversa `read_only` de UM projeto do escopo do token e a marca como externa, numa transação. Projeto
        fora do escopo → `GatewayScopeError`; inexistente → `ProjectNotFoundError`; arquivado → `ProjectArchivedError`."""
        token_id = _id(token_id, "token_id")
        project_id = _id(project_id, "project_id")
        await self._require_gateway_token(token_id, lock=True)
        in_scope = await self._db.fetchval(
            "SELECT 1 FROM gateway_token_projects WHERE token_id = $1 AND project_id = $2", token_id, project_id
        )
        if in_scope is None:
            raise GatewayScopeError("O projeto está fora do escopo do token.")
        conversation = await self.create_conversation(project_id, title, "read_only")
        await self._db.execute(
            "INSERT INTO gateway_conversations (conversation_id, token_id) VALUES ($1, $2)", conversation.id, token_id
        )
        return dataclasses.replace(conversation, gateway_token_id=token_id)

    async def get_gateway_conversation(self, token_id: int, conversation_id: int) -> Conversation:
        """Só devolve a conversa criada por ESTE token: conversa de outro token, do app ou inexistente são
        indistinguíveis (`ConversationNotFoundError`, FR-011)."""
        row = await self._db.fetchrow(
            "SELECT c.*, p.name AS project_name, g.token_id AS gateway_token_id FROM chat_conversations c "
            "JOIN gateway_conversations g ON g.conversation_id = c.id "
            "LEFT JOIN projects p ON p.id = c.project_id WHERE g.token_id = $1 AND c.id = $2",
            _id(token_id, "token_id"), _id(conversation_id, "conversation_id"),
        )
        if row is None:
            raise ConversationNotFoundError("Conversa não encontrada.")
        return _row_to_conversation(row)

    async def list_gateway_generations(self, token_id: int) -> list[tuple[int, int]]:
        """Respostas em geração (`generating`) das conversas do token, como `(conversation_id, message_id)`, por
        `message_id` crescente: o que a revogação precisa cancelar."""
        rows = await self._db.fetch(
            "SELECT m.conversation_id, m.id AS message_id FROM gateway_conversations g "
            "JOIN chat_messages m ON m.conversation_id = g.conversation_id "
            "WHERE g.token_id = $1 AND m.status = 'generating' ORDER BY m.id",
            _id(token_id, "token_id"),
        )
        return [(row["conversation_id"], row["message_id"]) for row in rows]

    async def list_gateway_usages(self, token_ids: Sequence[int]) -> dict[int, GatewayUsage]:
        """Valores derivados de cada token pedido, numa consulta só sobre as mensagens das conversas dele. Soma só
        `computed`; `unknown` e `unavailable` entram em `unpriced_responses`; `local_zero` só é contado à parte.
        Token inexistente não aparece no resultado."""
        ids = sorted({_id(item, "token_ids") for item in token_ids})
        if not ids:
            return {}
        rows = await self._db.fetch(
            "SELECT t.id AS token_id, "
            "COALESCE(sum(m.cost_amount_usd) FILTER (WHERE m.role = 'assistant' AND m.cost_status = 'computed'), 0) "
            "AS computed_usd, "
            "count(m.id) FILTER (WHERE m.role = 'assistant' AND m.cost_status IN ('unknown', 'unavailable')) "
            "AS unpriced_responses, "
            "count(m.id) FILTER (WHERE m.role = 'assistant' AND m.cost_status = 'local_zero') AS local_zero_responses, "
            "count(m.id) FILTER (WHERE m.status = 'generating') AS active_generations "
            "FROM gateway_tokens t "
            "LEFT JOIN gateway_conversations g ON g.token_id = t.id "
            "LEFT JOIN chat_messages m ON m.conversation_id = g.conversation_id "
            "WHERE t.id = ANY($1::bigint[]) GROUP BY t.id",
            ids,
        )
        return {
            row["token_id"]: GatewayUsage(
                computed_usd=Decimal(row["computed_usd"]), unpriced_responses=row["unpriced_responses"],
                local_zero_responses=row["local_zero_responses"], active_generations=row["active_generations"],
            )
            for row in rows
        }

    async def get_gateway_usage(self, token_id: int) -> GatewayUsage:
        usages = await self.list_gateway_usages([_id(token_id, "token_id")])
        if token_id not in usages:
            raise GatewayTokenNotFoundError("Token não encontrado.")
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
        """Grava um registro de acesso SEM conteúdo (nunca token, cabeçalho, corpo nem texto de conversa).
        `occurred_at` (opcional, com fuso) preserva o instante do pedido nos lotes relatados pelo gateway.

        Com `token_id`: uma linha por chamada. Sem `token_id` (token não reconhecido, rota inexistente, origem
        bloqueada): `unattributed_cap` (teto R de linhas sem token) é obrigatório; se `coalesce_window` vier, soma
        `occurrences` à linha sem token mais recente de mesmo (`outcome`, `origin`) ainda dentro da janela, em vez de
        abrir outra; depois descarta, na MESMA transação, as linhas sem token mais antigas além do teto."""
        _choice(method, GATEWAY_ACCESS_METHODS, "method")
        _choice(outcome, GATEWAY_ACCESS_OUTCOMES, "outcome")
        _choice(source, GATEWAY_ACCESS_SOURCES, "source")
        clean_route = _text(route, "route")
        if isinstance(status, bool) or not isinstance(status, int) or not 100 <= status <= 599:
            raise StoreValidationError("O status precisa ser um código HTTP de 100 a 599.")
        if isinstance(occurrences, bool) or not isinstance(occurrences, int) or not 1 <= occurrences < 2**31:
            raise StoreValidationError("O campo occurrences precisa ser um inteiro maior ou igual a 1.")
        ip = _gateway_origin(origin)
        if occurred_at is not None and (not isinstance(occurred_at, datetime) or occurred_at.tzinfo is None):
            raise StoreValidationError("O instante do registro precisa ter fuso horário.")
        if token_id is not None:
            row = await self._db.fetchrow(
                "INSERT INTO gateway_access_records (token_id, method, route, status, outcome, origin, occurrences, "
                "source, occurred_at) VALUES ($1, $2, $3, $4, $5, $6::inet, $7, $8, COALESCE($9::timestamptz, now())) "
                "RETURNING *",
                _id(token_id, "token_id"), method, clean_route, status, outcome, ip, occurrences, source, occurred_at,
                fk_error=GatewayTokenNotFoundError("Token não encontrado."),
            )
            return _row_to_gateway_access_record(row)
        if isinstance(unattributed_cap, bool) or not isinstance(unattributed_cap, int) or unattributed_cap < 1:
            raise StoreValidationError("O teto de registros sem token precisa ser um inteiro maior ou igual a 1.")
        if coalesce_window is not None and (not isinstance(coalesce_window, timedelta) or coalesce_window <= timedelta(0)):
            raise StoreValidationError("A janela de coalescência precisa ser positiva.")
        row = None
        if coalesce_window is not None:
            row = await self._db.fetchrow(
                "UPDATE gateway_access_records SET occurrences = occurrences + $4 WHERE id = ("
                "SELECT id FROM gateway_access_records WHERE token_id IS NULL AND outcome = $1 "
                "AND origin IS NOT DISTINCT FROM $2::inet AND occurred_at >= clock_timestamp() - $3::interval "
                "ORDER BY id DESC LIMIT 1 FOR UPDATE) RETURNING *",
                outcome, ip, coalesce_window, occurrences,
            )
        if row is None:
            row = await self._db.fetchrow(
                "INSERT INTO gateway_access_records (method, route, status, outcome, origin, occurrences, source, "
                "occurred_at) VALUES ($1, $2, $3, $4, $5::inet, $6, $7, COALESCE($8::timestamptz, now())) RETURNING *",
                method, clean_route, status, outcome, ip, occurrences, source, occurred_at,
            )
        await self._db.execute(
            "DELETE FROM gateway_access_records WHERE token_id IS NULL AND id NOT IN ("
            "SELECT id FROM gateway_access_records WHERE token_id IS NULL ORDER BY id DESC LIMIT $1)",
            unattributed_cap,
        )
        return _row_to_gateway_access_record(row)

    async def list_gateway_access_records(
        self, token_id: int, limit: int = 100, offset: int = 0
    ) -> list[GatewayAccessRecord]:
        """Registros do token, mais recentes primeiro (`id` decrescente). Registros sem token não são listados aqui."""
        token_id = _id(token_id, "token_id")
        limit = _page_limit(limit, MAX_GATEWAY_PAGE)
        offset = _page_offset(offset)
        await self._require_gateway_token(token_id)
        rows = await self._db.fetch(
            "SELECT * FROM gateway_access_records WHERE token_id = $1 ORDER BY id DESC LIMIT $2 OFFSET $3",
            token_id, limit, offset,
        )
        return [_row_to_gateway_access_record(row) for row in rows]

    async def delete_gateway_access_records(self, token_id: int) -> int:
        """Apaga os registros do token (retenção até o app apagar) e devolve quantos. Não toca o token nem as linhas
        sem token. Idempotente."""
        token_id = _id(token_id, "token_id")
        await self._require_gateway_token(token_id)
        rows = await self._db.fetch("DELETE FROM gateway_access_records WHERE token_id = $1 RETURNING id", token_id)
        return len(rows)


# Operações públicas replicadas em `Store` (cada uma numa transação curta).
_OPERATIONS = (
    "create_project", "get_project", "list_projects", "archive_project", "unarchive_project", "delete_project",
    "add_source", "add_document", "list_documents", "create_job", "start_job", "record_attempt", "complete_job",
    "fail_job", "cancel_job", "get_result", "list_attempts", "add_event", "list_events",
    # project-api (migração 0002)
    "rename_project", "get_source", "list_sources", "get_document", "get_job", "list_project_job_ids",
    "mark_job_published", "list_unpublished_jobs",
    # project-api (fluxo ao vivo)
    "list_open_jobs",
    # llm-providers (migração 0004)
    "get_assistant_settings", "save_assistant_settings", "list_notice_acceptances", "accept_notice",
    # document-index (migração 0005)
    "register_embedding_model", "create_index_request", "open_index_run", "get_index_run", "add_index_chunks",
    "write_index_vectors", "start_index_run", "fail_index_run", "cancel_index_run", "complete_index_run",
    "set_index_document_absent", "get_index_document", "list_index_chunks", "list_index_documents",
    "get_index_status", "search_index_text", "search_index_vector",
    # document-index: marca real/teste do índice (FR-033)
    "get_index_scope", "mark_index_scope_test", "clear_test_index",
    # document-index (fase 8): consultas de um documento para o serviço de indexação
    "get_document_result", "get_open_index_run", "list_open_index_runs",
    # document-index (fase 8): configuração por projeto e ciclo de vida do pedido de indexar
    "get_index_settings", "update_index_settings", "get_current_index_request", "finish_index_request",
    "get_index_request", "get_latest_index_request", "list_index_request_document_ids", "list_index_sample_facts",
    "get_index_request_measures",
    # document-index (fase 10): trava contra remoção em massa
    "lock_index_removal_scope", "sum_index_removals_in_window", "issue_index_removal_confirmation",
    "get_live_index_removal_confirmation", "consume_index_removal_confirmation", "record_index_removal",
    "record_index_removal_refusal", "record_project_deletion_audit", "list_project_deletion_audit",
    "delete_project_index", "mark_absent_documents", "list_absent_indexed_documents", "delete_documents_index",
    # chat-engine (migração 0006)
    "create_conversation", "get_conversation", "list_conversations", "delete_conversation", "add_user_message",
    "start_assistant_message", "finish_assistant_message", "get_message", "interrupt_stale_generations",
    "list_messages", "record_passages", "list_passages", "get_passage_by_ref", "get_neighbor_chunk",
    "record_tool_call", "list_tool_results", "record_citations", "create_proposal", "get_proposal",
    "list_proposals", "decline_proposal", "confirm_proposal", "conversation_cost_totals",
    # chat-gateway (migração 0007)
    "create_gateway_token", "get_gateway_token", "find_gateway_token_by_hash", "touch_gateway_token",
    "list_gateway_tokens", "revoke_gateway_token", "revoke_all_gateway_tokens", "create_gateway_conversation",
    "get_gateway_conversation", "list_gateway_generations", "list_gateway_usages", "get_gateway_usage",
    "record_gateway_access", "list_gateway_access_records", "delete_gateway_access_records",
)


# --- Ciclo de vida --------------------------------------------------------------------------------------


class Store:
    """Pool de conexões e operações do repositório (todas `async`, FR-014)."""

    def __init__(self, pool: Any, *, acquire_timeout: float, command_timeout: float | None) -> None:
        self._pool = pool
        self._acquire_timeout = acquire_timeout
        self._command_timeout = command_timeout
        self._queries = 0

    @classmethod
    async def open(
        cls,
        settings: DbSettings,
        *,
        min_size: int = 1,
        max_size: int = 5,
        connect_timeout: float = 10.0,
        command_timeout: float = 30.0,
        acquire_timeout: float = 10.0,
    ) -> "Store":
        """Abre o pool com argumentos nomeados (nunca um DSN em texto); falha vira `DatabaseUnavailableError`."""
        host = settings.resolve_connect_host()  # recusa host remoto antes de qualquer conexão (StoreConfigError)
        try:
            pool = await asyncpg.create_pool(
                min_size=min_size,
                max_size=max_size,
                host=host,
                port=settings.port,
                user=settings.user,
                password=settings.password,
                database=settings.database,
                timeout=connect_timeout,
                command_timeout=command_timeout,
            )
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError, asyncio.TimeoutError):
            # Mensagem fixa: nada do erro do driver (usuário, banco, senha) é repassado.
            raise DatabaseUnavailableError(
                f"Não foi possível conectar ao Postgres em {settings.host}:{settings.port}. "
                "Confira se a stack está no ar (sh stack/up.sh)."
            ) from None
        return cls(pool, acquire_timeout=acquire_timeout, command_timeout=command_timeout)

    async def close(self) -> None:
        pool, self._pool = self._pool, None
        if pool is not None:
            with contextlib.suppress(Exception):
                await pool.close()

    async def __aenter__(self) -> "Store":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.close()

    @property
    def query_count(self) -> int:
        """Quantidade de comandos SQL de operações enviados por este `Store` (para o teste de SC-003)."""
        return self._queries

    def reset_query_count(self) -> None:
        self._queries = 0

    @contextlib.asynccontextmanager
    async def transaction(self) -> AsyncIterator[StoreSession]:
        """Adquire uma conexão e abre uma transação; as operações da sessão compartilham a mesma transação."""
        if self._pool is None:
            raise DatabaseUnavailableError("O Store está fechado; abra-o de novo com Store.open.")
        pool = self._pool
        try:
            connection = await pool.acquire(timeout=self._acquire_timeout)
        except (asyncio.TimeoutError, TimeoutError):
            raise DatabaseUnavailableError(
                "Todas as conexões com o banco estão ocupadas; tente de novo."
            ) from None
        except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError):
            raise DatabaseUnavailableError(
                "Não foi possível obter uma conexão com o banco; tente de novo."
            ) from None
        try:
            try:
                async with connection.transaction():
                    yield StoreSession(_Executor(connection, self))
            except StoreError:
                raise
            except Exception as exc:
                # Erros do driver no BEGIN/COMMIT (inclui o gatilho diferido de "job concluído sem resultado").
                translated = _translate(exc, command_timeout=self._command_timeout)
                if translated is None:
                    raise
                raise translated from None
        finally:
            with contextlib.suppress(Exception):
                await pool.release(connection)


def _delegate(name: str) -> Any:
    session_method = getattr(StoreSession, name)

    @functools.wraps(session_method)
    async def method(self: Store, *args: Any, **kwargs: Any) -> Any:
        async with self.transaction() as session:
            return await getattr(session, name)(*args, **kwargs)

    return method


for _name in _OPERATIONS:
    setattr(Store, _name, _delegate(_name))
del _name
