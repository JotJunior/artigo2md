"""Registros devolvidos pela camada e constantes dos valores enumerados.

Não importa `router` (que puxa `pdfscan`/pypdfium2, ausente na imagem da API): `QualityRecord` espelha
`router.Quality` e um teste confere que os nomes dos campos coincidem (research, Decision 8).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal

from .errors import StoreValidationError

# --- Valores enumerados (iguais aos CHECK do SQL; um teste confere) ---------------------------------
PROJECT_STATUSES = ("active", "archived")
SOURCE_KINDS = ("folder", "file")
SOURCE_MODES = ("in_place", "copied")
JOB_STATUSES = ("pending", "running", "succeeded", "failed", "cancelled")
FINAL_JOB_STATUSES = ("succeeded", "failed", "cancelled")
# Igual a `router.ENGINES` (src/artigo2md/router.py); um teste confere a igualdade.
REQUESTED_ENGINES = ("auto", "docling", "pymupdf", "mineru", "markitdown")
EVENT_TYPES = (
    "project_created",
    "project_archived",
    "project_unarchived",
    "source_added",
    "document_added",
    "job_created",
    "job_started",
    "attempt_started",
    "attempt_recorded",
    "job_succeeded",
    "job_failed",
    "job_cancelled",
    "project_renamed",
    # Índice de busca (migração 0005, FR-030).
    "index_requested",
    "index_started",
    "index_succeeded",
    "index_failed",
    "index_full_load_confirmed",
    "index_removal_refused",
    "index_removed",
)
# Assistente (migração 0004): iguais ao CHECK de `assistant_settings.provider` e ao padrão sem linha (FR-025).
ASSISTANT_PROVIDERS = ("anthropic", "ollama")
DEFAULT_ASSISTANT_PROVIDER = "anthropic"
DEFAULT_REMOTE_MODEL = "claude-haiku-5-5"
# Índice de busca (migração 0005): iguais aos CHECK do SQL; tests/test_index_store_models.py confere.
EMBEDDING_DIMENSION = 768  # `chunks.embedding vector(768)`: outra dimensão exige migração nova (data-model.md)
INDEX_REQUEST_KINDS = ("sample", "full_load", "document", "retry", "auto", "rebuild")
INDEX_RUN_STATUSES = ("pending", "running", "succeeded", "failed", "cancelled")
OPEN_INDEX_RUN_STATUSES = ("pending", "running")
CHUNK_PAGE_KINDS = ("page", "range", "unknown")
REMOVAL_OPERATIONS = ("delete_index", "rebuild_index", "delete_project", "delete_documents")
INDEX_REMOVAL_OPERATIONS = REMOVAL_OPERATIONS + ("document_reprocess",)
INDEX_ORIGINS = ("api", "auto")
# Categorias do status do índice, na precedência de data-model.md §Categoria; cada documento cai em exatamente uma.
INDEX_DOCUMENT_STATES = ("absent", "not_eligible", "in_progress", "failed", "outdated", "indexed", "pending")
NOT_ELIGIBLE_REASONS = ("no_result", "no_page_map", "page_map_unavailable")
# Marca do índice (`index_scope`, FR-033): a migração grava `real`; só o preparo do banco de teste grava `test`.
INDEX_SCOPES = ("real", "test")
# Prefixo dos bancos temporários de teste (tests/store_db.py); é a SEGUNDA checagem, independente da marca no banco.
TEST_DATABASE_PREFIX = "artigo2md_test_"


def is_test_database_name(name: object) -> bool:
    """`True` só para um nome de banco que começa por `artigo2md_test_` e tem algo depois do prefixo."""
    return isinstance(name, str) and name.startswith(TEST_DATABASE_PREFIX) and len(name) > len(TEST_DATABASE_PREFIX)
# Assistente do acervo (migração 0006, feature chat-engine): iguais aos CHECK do SQL; um teste confere.
CHAT_MODES = ("full", "read_only")
DEFAULT_CHAT_MODE = "full"
DEFAULT_CHAT_TITLE = "Nova conversa"
MAX_CHAT_TITLE_CHARS = 200
CHAT_ROLES = ("user", "assistant")
CHAT_MESSAGE_STATUSES = ("generating", "completed", "interrupted", "error", "incomplete")
FINAL_CHAT_MESSAGE_STATUSES = ("completed", "interrupted", "error", "incomplete")
CHAT_COST_STATUSES = ("computed", "unknown", "unavailable", "local_zero")
CHAT_TOOL_OUTCOMES = ("ok", "invalid_arguments", "unknown_tool", "not_allowed", "failed", "skipped_limit")
CHAT_CITATION_STATUSES = ("verified", "unverified")
# Estado atual do documento citado, calculado na leitura (data-model.md, RetrievedPassage); nunca gravado.
CHAT_DOCUMENT_STATES = ("current", "changed", "absent", "deleted")
PROPOSAL_KINDS = ("convert", "reprocess")
PROPOSAL_STATUSES = ("pending", "confirmed", "declined", "failed")
MAX_PROPOSAL_REASON_CHARS = 500
GATEWAY_TOKEN_STATES = ("active", "expired", "revoked")
GATEWAY_BLOCKED_REASONS = ("cost_cap_reached", "unpriced_limit_reached")
MAX_GATEWAY_LABEL_CHARS = 200
GATEWAY_ACCESS_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "OTHER")
GATEWAY_ACCESS_SOURCES = ("api", "gateway")
# Lista fechada de `outcome` (data-model.md do chat-gateway, 22 valores; igual ao CHECK da migração 0007).
GATEWAY_ACCESS_OUTCOMES = (
    "accepted", "token_invalid", "token_expired", "token_revoked", "project_not_allowed", "not_found",
    "route_not_found", "rate_limited", "origin_blocked", "cost_cap_reached", "unpriced_limit_reached",
    "generation_limit", "origin_not_allowed", "invalid_request", "validation_failed", "payload_too_large",
    "unsupported_media_type", "conversation_busy", "project_archived", "assistant_unavailable", "unavailable",
    "internal_error",
)
NOT_PROCESSED = "not_processed"
DOCUMENT_STATUSES = (NOT_PROCESSED,) + JOB_STATUSES


def _finite(value: float) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


@dataclass(frozen=True)
class QualityRecord:
    """Espelho de `router.Quality` (mesmos seis campos); `issues` é imutável e mantém a ordem."""

    score: float
    accepted: bool
    tables_found: int
    tables_expected: int
    chars_per_page: float
    issues: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        """Recusa valores fora de faixa antes de qualquer SQL (FR-007)."""
        if not _finite(self.score) or not 0 <= self.score <= 100:
            raise StoreValidationError("A nota de qualidade (score) precisa estar entre 0 e 100.")
        if not isinstance(self.accepted, bool):
            raise StoreValidationError("O campo accepted da qualidade precisa ser verdadeiro ou falso.")
        for name in ("tables_found", "tables_expected"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise StoreValidationError(f"O campo {name} da qualidade precisa ser um inteiro não negativo.")
        if not _finite(self.chars_per_page) or self.chars_per_page < 0:
            raise StoreValidationError("O campo chars_per_page da qualidade não pode ser negativo.")
        object.__setattr__(self, "issues", tuple(self.issues))
        if not all(isinstance(item, str) for item in self.issues):
            raise StoreValidationError("Cada item de issues da qualidade precisa ser texto.")


@dataclass(frozen=True)
class Project:
    id: int
    name: str
    status: str
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class Source:
    id: int
    project_id: int
    kind: str
    mode: str
    path: str
    created_at: datetime


@dataclass(frozen=True)
class Document:
    id: int
    project_id: int
    source_id: int
    path: str
    created_at: datetime


@dataclass(frozen=True)
class Job:
    id: int
    project_id: int
    document_id: int
    requested_engine: str
    status: str
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error_summary: str | None
    # Instante em que a API confirmou a publicação do job na fila (migração 0002); `None` = não publicado.
    published_at: datetime | None = None


@dataclass(frozen=True)
class Attempt:
    id: int
    job_id: int
    position: int
    engine: str
    seconds: float
    quality: QualityRecord | None
    error: str | None
    created_at: datetime


PAGE_MAP_STATUSES = ("present", "unavailable")


@dataclass(frozen=True)
class PageMapEntryRecord:
    """Um trecho do mapa de páginas (data-model.md, `PageMapEntry`); offsets em code points do Markdown gravado."""

    start: int
    end: int
    pages: tuple[int, ...]
    kind: str  # "content" | "empty_page"
    source: str  # "engine" | "fallback" | "unknown"


@dataclass(frozen=True)
class PageMapRecord:
    """Mapa de páginas de um resultado (feature page-provenance).

    `status = "present"`: `entries`/`unlocated_pages` valem e o mapa é gravado em `job_page_maps`.
    `status = "unavailable"`: só `warnings` valem (o mapa não foi gerado ou foi descartado).
    """

    status: str
    page_count: int = 0
    entries: tuple[PageMapEntryRecord, ...] = ()
    unlocated_pages: tuple[int, ...] = ()
    warnings: tuple[str, ...] = ()
    format_version: int = 1


@dataclass(frozen=True)
class Result:
    job_id: int
    markdown_path: str
    engine: str
    quality: QualityRecord
    created_at: datetime
    # `None` = resultado sem mapa de páginas (anterior à feature ou de worker antigo); nunca "mapa vazio".
    page_map_status: str | None = None
    page_map_warnings: tuple[str, ...] = ()
    page_map: PageMapRecord | None = None

    @property
    def warnings(self) -> tuple[str, ...]:
        """Os avisos do resultado são as próprias `issues` da avaliação do motor vencedor (FR-007)."""
        return self.quality.issues


@dataclass(frozen=True)
class HistoryEvent:
    id: int
    project_id: int
    document_id: int | None
    job_id: int | None
    event_type: str
    occurred_at: datetime
    message: str


@dataclass(frozen=True)
class ResultSummary:
    job_id: int
    markdown_path: str
    engine: str
    score: float
    accepted: bool
    created_at: datetime


@dataclass(frozen=True)
class DocumentStatus:
    document_id: int
    project_id: int
    source_id: int
    path: str
    status: str
    latest_job_id: int | None
    latest_job_requested_at: datetime | None
    last_result: ResultSummary | None


@dataclass(frozen=True)
class ArchiveOutcome:
    project: Project
    cancelled_job_ids: tuple[int, ...]


@dataclass(frozen=True)
class AssistantSettings:
    """Configuração do assistente (migração 0004). `updated_at` é `None` quando vale o padrão, sem linha gravada."""

    provider: str
    remote_model: str
    local_model: str | None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class NoticeAcceptance:
    """Aceite de uma versão do aviso da Exceção A (migração 0004)."""

    id: int
    notice_version: int
    accepted_at: datetime


# --- Índice de busca (migração 0005, feature document-index) -----------------------------------------------


@dataclass(frozen=True)
class EmbeddingModel:
    """Modelo que gerou vetores (`embedding_models`); a dimensão é sempre `EMBEDDING_DIMENSION`."""

    id: int
    name: str
    revision: str
    dimension: int
    created_at: datetime


@dataclass(frozen=True)
class IndexRequest:
    """Pedido de indexar (`index_requests`); em curso enquanto `finished_at` é `None`."""

    id: int
    project_id: int
    kind: str
    document_count: int
    created_at: datetime
    finished_at: datetime | None = None


@dataclass(frozen=True)
class IndexRequestProgress:
    """Pedido de indexar com o progresso medido das runs (`done` = runs do pedido em estado final; total previsto =
    `request.document_count`). Calculado do estado gravado, nunca de contador em memória (FR-021)."""

    request: IndexRequest
    done: int


@dataclass(frozen=True)
class IndexSampleFact:
    """Dado de um documento apto para propor a amostra (FR-024): motor do resultado vigente e tamanho do Markdown em
    code points (fim da última entrada do mapa de páginas; 0 sem mapa). Lido do estado gravado, sem tocar no disco."""

    document_id: int
    engine: str
    markdown_chars: int


@dataclass(frozen=True)
class IndexRequestMeasures:
    """Medições de um pedido, calculadas das runs e dos trechos gravados (FR-025; nunca contadores guardados):
    `seconds` = soma de `finished_at - started_at`; `chunks` e `bytes` (`pg_column_size` da linha de cada trecho) só
    das runs `succeeded`; `runs` = runs criadas pelo pedido."""

    request_id: int
    runs: int
    succeeded: int
    failed: int
    seconds: float
    chunks: int
    bytes: int


@dataclass(frozen=True)
class IndexSettings:
    """Configuração do índice de um projeto (`project_index_settings`; FR-024, FR-026, FR-036).

    Projeto sem linha tem os padrões: `auto_index` ligado, nenhuma amostra e carga completa não confirmada
    (`updated_at = None`)."""

    project_id: int
    auto_index: bool = True
    sample_request_id: int | None = None
    full_load_confirmed_at: datetime | None = None
    updated_at: datetime | None = None


@dataclass(frozen=True)
class IndexRun:
    """Execução de indexação de um documento para um resultado vigente (`index_runs`).

    `run_nonce` fica fora do `repr` (nunca em log nem em mensagem de erro, FR-040).
    """

    id: int
    project_id: int
    document_id: int
    request_id: int
    job_id: int
    embedding_model_id: int
    status: str
    batch_count: int
    chunk_count: int
    attempts: int
    error_code: str | None
    error_message: str | None
    requested_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    run_nonce: str = field(repr=False, default="")


def _text_field(value: object, label: str, *, allow_empty: bool = False) -> str:
    if not isinstance(value, str):
        raise StoreValidationError(f"O campo {label} do trecho precisa ser um texto.")
    if not allow_empty and value.strip() == "":
        raise StoreValidationError(f"O campo {label} do trecho não pode ficar vazio.")
    if "\x00" in value:
        raise StoreValidationError(f"O campo {label} do trecho não pode conter o caractere nulo.")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise StoreValidationError(f"O campo {label} do trecho contém caracteres inválidos.") from None
    return value


def _int_field(value: object, label: str, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value < 2**31:
        raise StoreValidationError(f"O campo {label} do trecho precisa ser um inteiro maior ou igual a {minimum}.")
    return value


@dataclass(frozen=True)
class ChunkInput:
    """Trecho a gravar (sem vetor). Repete os CHECK de `chunks` antes de qualquer SQL (FR-004, data-model.md).

    `page_kind = "page"`: `page_start == page_end`; `"range"`: `page_start < page_end`; `"unknown"`: ambos `None`.
    As páginas vêm da entrada do mapa, nunca interpoladas; offsets em code points do Markdown gravado.
    """

    ordinal: int
    page_kind: str
    page_start: int | None
    page_end: int | None
    char_start: int
    char_end: int
    text: str
    search_text: str

    def __post_init__(self) -> None:
        _int_field(self.ordinal, "ordinal", minimum=0)
        if not isinstance(self.page_kind, str) or self.page_kind not in CHUNK_PAGE_KINDS:
            raise StoreValidationError(
                f"O campo page_kind do trecho precisa ser um destes valores: {', '.join(CHUNK_PAGE_KINDS)}."
            )
        if self.page_kind == "unknown":
            if self.page_start is not None or self.page_end is not None:
                raise StoreValidationError("Um trecho de página desconhecida não pode ter página inicial nem final.")
        else:
            start = _int_field(self.page_start, "page_start", minimum=1)
            end = _int_field(self.page_end, "page_end", minimum=1)
            if self.page_kind == "page" and end != start:
                raise StoreValidationError("Um trecho de uma página precisa ter page_start igual a page_end.")
            if self.page_kind == "range" and end <= start:
                raise StoreValidationError("Um trecho de várias páginas precisa ter page_end maior que page_start.")
        start_char = _int_field(self.char_start, "char_start", minimum=0)
        end_char = _int_field(self.char_end, "char_end", minimum=0)
        if end_char <= start_char:
            raise StoreValidationError("O deslocamento final do trecho precisa ser maior que o inicial.")
        _text_field(self.text, "text")
        _text_field(self.search_text, "search_text", allow_empty=True)


@dataclass(frozen=True)
class IndexChunk:
    """Trecho gravado, como a busca o devolve (sem vetor nem texto normalizado)."""

    id: int
    run_id: int
    project_id: int
    document_id: int
    embedding_model_id: int
    ordinal: int
    page_kind: str
    page_start: int | None
    page_end: int | None
    char_start: int
    char_end: int
    text: str


@dataclass(frozen=True)
class TextHit:
    """Candidato da busca textual: `rank` maior = mais relevante (`ts_rank_cd`); `job_id` é o resultado indexado."""

    chunk: IndexChunk
    job_id: int
    rank: float


@dataclass(frozen=True)
class VectorHit:
    """Candidato da busca vetorial: `distance` menor = mais próximo (distância de cosseno, operador `<=>`)."""

    chunk: IndexChunk
    job_id: int
    distance: float


@dataclass(frozen=True)
class VectorWriteOutcome:
    """Resultado de gravar um lote de vetores: `written` + `already_present` + `unknown` = tamanho do lote."""

    written: int
    already_present: int
    unknown: int


@dataclass(frozen=True)
class IndexSwap:
    """Conclusão atômica de uma run: a run `succeeded`, a run que o ponteiro substituiu e os trechos removidos."""

    run: IndexRun
    replaced_run_id: int | None
    removed_chunks: int


@dataclass(frozen=True)
class IndexDocument:
    """Estado do documento no índice (`index_documents`): ponteiro `active_run_id` e marca de ausência."""

    document_id: int
    project_id: int
    active_run_id: int | None
    absent_at: datetime | None
    updated_at: datetime


@dataclass(frozen=True)
class IndexDocumentState:
    """Categoria de um documento no status do índice (derivada do estado gravado, FR-020, FR-021).

    `reason` só existe em `not_eligible`. As colunas `last_*` descrevem a última run, em qualquer categoria
    (motivo em português, instante e tentativas de um documento falho, FR-022); `searchable_chunks` conta os
    trechos da run ativa (zero = indexado "sem conteúdo pesquisável" ou nada indexado).
    """

    document_id: int
    project_id: int
    state: str
    reason: str | None
    active_run_id: int | None
    searchable_chunks: int
    last_run_id: int | None
    last_run_status: str | None
    last_error_code: str | None
    last_error_message: str | None
    last_finished_at: datetime | None
    last_attempts: int
    path: str = ""
    active_job_id: int | None = None
    # A run ativa difere do resultado vigente ou do modelo vigente, mesmo com reindexação em curso (`in_progress`):
    # os trechos antigos seguem pesquisáveis e saem marcados `outdated` até a troca atômica (FR-009, FR-035).
    stale_active: bool = False


@dataclass(frozen=True)
class IndexStatus:
    """Contagens do status do índice. `eligible = indexed + failed + pending + in_progress + outdated` e
    `total = eligible + not_eligible + absent`; os três `not_eligible_*` somam `not_eligible`."""

    project_id: int
    total: int
    eligible: int
    indexed: int
    failed: int
    pending: int
    in_progress: int
    outdated: int
    not_eligible: int
    absent: int
    not_eligible_no_result: int
    not_eligible_no_page_map: int
    not_eligible_page_map_unavailable: int
    searchable_chunks: int


@dataclass(frozen=True)
class IndexRemovalConfirmation:
    """Confirmação de uso único da trava de remoção (`index_removal_confirmations`); só o hash do token existe,
    e ele fica fora do `repr` (nunca em log, histórico, auditoria nem erro)."""

    id: int
    project_id: int
    operation: str
    documents_count: int
    chunks_count: int
    created_at: datetime
    expires_at: datetime
    used_at: datetime | None = None
    token_sha256: bytes = field(repr=False, default=b"")


@dataclass(frozen=True)
class IndexRemoval:
    """Remoção efetivada (`index_removals`), para a soma na janela e a auditoria (FR-028, FR-032)."""

    id: int
    project_id: int
    operation: str
    documents_count: int
    chunks_count: int
    origin: str
    removed_at: datetime


@dataclass(frozen=True)
class ProjectDeletionAudit:
    """Auditoria da exclusão de um projeto com índice, fora da cascata (`project_deletion_audit`, block-008).

    Só identificador numérico, contagens, origem e instante: nunca nome, caminho, conteúdo nem token (FR-040).
    """

    id: int
    project_id: int
    documents_count: int
    chunks_count: int
    origin: str
    removed_at: datetime


@dataclass(frozen=True)
class IndexRemovalScope:
    """O que uma remoção do índice inteiro levaria do projeto agora: documentos com ponteiro ativo (`indexed` agora,
    inclusive os `absent`) e os trechos desses ponteiros (FR-028)."""

    documents: int
    chunks: int


@dataclass(frozen=True)
class IndexRemovalOutcome:
    """Linhas apagadas por `delete_project_index` (só o índice do projeto; projeto, fontes e documentos ficam)."""

    documents: int
    chunks: int
    runs: int
    requests: int


@dataclass(frozen=True)
class AbsentSync:
    """Resultado de `mark_absent_documents`: ids marcados agora (`absent_at` novo) e ids desmarcados (voltaram à lista).
    Nada é apagado do índice (FR-031)."""

    marked: tuple[int, ...]
    cleared: tuple[int, ...]


@dataclass(frozen=True)
class IndexScope:
    """Marca única do banco (`index_scope`): `scope` é `real` ou `test` (FR-033)."""

    scope: str
    marked_at: datetime


@dataclass(frozen=True)
class IndexClearOutcome:
    """Linhas apagadas pela limpeza do índice de teste (só índice; projetos e documentos ficam)."""

    chunks: int
    runs: int
    documents: int
    requests: int


# --- Assistente do acervo (migração 0006, feature chat-engine) ---------------------------------------------


def _one_of(value: object, allowed: tuple[str, ...], label: str) -> str:
    if not isinstance(value, str) or value not in allowed:
        raise StoreValidationError(f"O campo {label} precisa ser um destes valores: {', '.join(allowed)}.")
    return value


@dataclass(frozen=True)
class Conversation:
    """Conversa (`chat_conversations`). `project_id` nulo = escopo "todos os projetos"; `project_name` vem do
    projeto na leitura (nulo no escopo "todos"). `mode` é imutável depois da criação (FR-026)."""

    id: int
    project_id: int | None
    title: str
    mode: str
    created_at: datetime
    updated_at: datetime
    project_name: str | None = None
    # Token do gateway que criou a conversa (junção com `gateway_conversations`); nulo = conversa do app.
    gateway_token_id: int | None = None

    def __post_init__(self) -> None:
        _one_of(self.mode, CHAT_MODES, "mode")
        if self.project_id is None and self.project_name is not None:
            raise StoreValidationError("Uma conversa de todos os projetos não tem nome de projeto.")


@dataclass(frozen=True)
class RetrievedPassage:
    """Retrato do trecho no momento da recuperação (`chat_passages`; FR-015). `document_state` é calculado na
    leitura (`CHAT_DOCUMENT_STATES`) e fica `None` quando a operação não o calcula; página desconhecida nunca
    recebe número deduzido (FR-017)."""

    id: int
    conversation_id: int
    ref: int
    chunk_id: int
    run_id: int
    ordinal: int
    project_id: int
    project_name: str
    document_id: int
    document_name: str
    page_kind: str
    page_start: int | None
    page_end: int | None
    text: str = field(repr=False)
    outdated: bool
    document_absent: bool
    source_message_id: int
    retrieved_at: datetime
    document_state: str | None = None

    def __post_init__(self) -> None:
        _one_of(self.page_kind, CHUNK_PAGE_KINDS, "page_kind")
        if self.page_kind == "unknown":
            if self.page_start is not None or self.page_end is not None:
                raise StoreValidationError("Um trecho de página desconhecida não pode ter página inicial nem final.")
        elif self.page_start is None or self.page_end is None:
            raise StoreValidationError("Um trecho de página conhecida precisa de página inicial e final.")
        if self.document_state is not None:
            _one_of(self.document_state, CHAT_DOCUMENT_STATES, "document_state")


@dataclass(frozen=True)
class CitationInput:
    """Citação a gravar (`record_citations`): `passage_id` só quando a `ref` existe na conversa (`verified`)."""

    ref: int
    passage_id: int | None
    status: str
    span_start: int
    span_end: int

    def __post_init__(self) -> None:
        _int_field(self.ref, "ref", minimum=0)  # número escrito no marcador: 0 é possível (e nunca verified)
        _one_of(self.status, CHAT_CITATION_STATUSES, "status")
        if (self.status == "verified") != (self.passage_id is not None):
            raise StoreValidationError("Uma citação é verified exatamente quando aponta para um trecho recuperado.")
        start = _int_field(self.span_start, "span_start", minimum=0)
        end = _int_field(self.span_end, "span_end", minimum=1)
        if end <= start:
            raise StoreValidationError("A posição final da citação precisa ser maior que a inicial.")


@dataclass(frozen=True)
class Citation:
    """Citação gravada (`chat_citations`) com o trecho que a sustenta (`None` quando `unverified`)."""

    id: int
    message_id: int
    ref: int
    status: str
    span_start: int
    span_end: int
    passage: RetrievedPassage | None = None

    def __post_init__(self) -> None:
        _one_of(self.status, CHAT_CITATION_STATUSES, "status")
        if (self.status == "verified") != (self.passage is not None):
            raise StoreValidationError("Uma citação é verified exatamente quando aponta para um trecho recuperado.")


@dataclass(frozen=True)
class ChatMessage:
    """Mensagem da conversa (`chat_messages`). Os campos JSON (`usage`, `cost_calls`, `annotations`, `notices`) são
    valores JSON já decodificados; `citations` só vem preenchida por `list_messages`."""

    id: int
    conversation_id: int
    role: str
    content: str = field(repr=False)
    status: str
    status_reason: str | None
    error_message: str | None
    provider: str | None
    model: str | None
    finish_reason: str | None
    provider_finish_reason: str | None
    usage: list | None
    cost_status: str | None
    cost_amount_usd: Decimal | None
    cost_calls: list | None
    annotations: dict | None
    notices: list
    tool_rounds: int
    created_at: datetime
    finished_at: datetime | None
    citations: tuple[Citation, ...] = ()

    def __post_init__(self) -> None:
        _one_of(self.role, CHAT_ROLES, "role")
        _one_of(self.status, CHAT_MESSAGE_STATUSES, "status")
        if self.role == "user" and self.status != "completed":
            raise StoreValidationError("A pergunta do usuário é sempre completed.")
        if self.provider is not None:
            _one_of(self.provider, ASSISTANT_PROVIDERS, "provider")
        if self.cost_status is not None:
            _one_of(self.cost_status, CHAT_COST_STATUSES, "cost_status")
        if self.cost_amount_usd is not None and self.cost_status not in ("computed", "local_zero"):
            raise StoreValidationError("O valor do custo só existe em computed e local_zero.")


@dataclass(frozen=True)
class ToolInvocation:
    """Chamada de ferramenta pedida pelo modelo (`chat_tool_calls`), válida ou não (FR-012). `arguments` e `result`
    são conteúdo: nunca vão a log (FR-028)."""

    id: int
    message_id: int
    round: int
    call_id: str
    name: str
    arguments: dict = field(repr=False)
    outcome: str
    result: dict | None = field(repr=False)
    truncated: bool
    created_at: datetime

    def __post_init__(self) -> None:
        _one_of(self.outcome, CHAT_TOOL_OUTCOMES, "outcome")


@dataclass(frozen=True)
class ActionProposal:
    """Proposta de ação do assistente (`chat_proposals`): nunca executa nada sozinha (FR-022). O estado do job é lido
    de `jobs` por quem consulta; a proposta só guarda o `job_id`."""

    id: int
    conversation_id: int
    message_id: int
    kind: str
    document_id: int
    document_name: str
    project_id: int
    engine: str
    reason: str = field(repr=False)
    status: str
    job_id: int | None
    failure_code: str | None
    failure_message: str | None
    created_at: datetime
    decided_at: datetime | None

    def __post_init__(self) -> None:
        _one_of(self.kind, PROPOSAL_KINDS, "kind")
        _one_of(self.engine, REQUESTED_ENGINES, "engine")
        _one_of(self.status, PROPOSAL_STATUSES, "status")


@dataclass(frozen=True)
class ProposalConfirmation:
    """Resultado de `confirm_proposal` (research Decision 11). `job` é o job da proposta `confirmed` (o recém-criado ou,
    na confirmação repetida, o já existente; `None` se a proposta falhou ou o job foi removido depois). `job_created`
    é verdadeiro só quando ESTA chamada criou o job: quem chama publica a mensagem DEPOIS do COMMIT. `document_path`
    é o caminho do documento para a mensagem de job (só vem preenchido quando `job_created`)."""

    proposal: ActionProposal
    job: Job | None
    job_created: bool = False
    document_path: str | None = None


@dataclass(frozen=True)
class ChatCostTotals:
    """Total de custo da conversa (Decision 12): `computed_usd` soma só as mensagens `computed`; os demais estados
    são contados à parte e nunca somados como zero (SC-007)."""

    computed_usd: Decimal
    computed_messages: int
    local_zero_messages: int
    unknown_messages: int
    unavailable_messages: int


@dataclass(frozen=True)
class PassageInput:
    """Trecho a registrar numa conversa (`record_passages`). Os indicadores `outdated` e `document_absent` vêm da
    busca no momento da recuperação (categoria do documento, FR-009); o store não os recalcula."""

    chunk_id: int
    outdated: bool = False
    document_absent: bool = False

    def __post_init__(self) -> None:
        if isinstance(self.chunk_id, bool) or not isinstance(self.chunk_id, int) or not 0 < self.chunk_id < 2**63:
            raise StoreValidationError("O identificador chunk_id precisa ser um inteiro positivo.")
        if not isinstance(self.outdated, bool) or not isinstance(self.document_absent, bool):
            raise StoreValidationError("Os indicadores outdated e document_absent precisam ser booleanos.")


# --- Gateway externo do chat (migração 0007, feature chat-gateway) -----------------------------------------


def gateway_token_state(revoked_at: datetime | None, expires_at: datetime, now: datetime | None = None) -> str:
    """Estado derivado do token (não é coluna): `revoked` se há `revoked_at`; senão `expired` se `expires_at <= agora`;
    senão `active`. A revogação vence a expiração na exibição."""
    if revoked_at is not None:
        return "revoked"
    moment = datetime.now(timezone.utc) if now is None else now
    return "expired" if expires_at <= moment else "active"


@dataclass(frozen=True)
class GatewayToken:
    """Token de acesso externo (`gateway_tokens`) com o escopo (`gateway_token_projects`). O valor do token e o seu
    hash NUNCA fazem parte do registro: o valor só existe na resposta da emissão e o hash fica só no banco.
    `project_ids` em ordem crescente; projeto excluído sai por cascata, arquivado continua."""

    id: int
    label: str
    cost_cap_usd: Decimal
    expires_at: datetime
    created_at: datetime
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    project_ids: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        if not isinstance(self.label, str) or not 1 <= len(self.label.strip()) <= MAX_GATEWAY_LABEL_CHARS:
            raise StoreValidationError(f"O rótulo precisa ter de 1 a {MAX_GATEWAY_LABEL_CHARS} caracteres.")
        if (
            isinstance(self.cost_cap_usd, bool)
            or not isinstance(self.cost_cap_usd, Decimal)
            or not self.cost_cap_usd.is_finite()
            or self.cost_cap_usd <= 0
        ):
            raise StoreValidationError("O teto de custo precisa ser um decimal finito maior que zero.")
        if self.expires_at <= self.created_at:
            raise StoreValidationError("A validade do token precisa ser posterior à emissão.")

    def state(self, now: datetime | None = None) -> str:
        return gateway_token_state(self.revoked_at, self.expires_at, now)


@dataclass(frozen=True)
class GatewayUsage:
    """Valores derivados do token, calculados na leitura sobre as mensagens das conversas dele (nunca colunas).
    `computed_usd` soma só respostas `computed`; `unknown` e `unavailable` entram em `unpriced_responses` e nunca
    somam; `local_zero` é informativo (não soma nem conta como sem custo calculado)."""

    computed_usd: Decimal = Decimal(0)
    unpriced_responses: int = 0
    local_zero_responses: int = 0
    active_generations: int = 0

    def __post_init__(self) -> None:
        if not isinstance(self.computed_usd, Decimal) or not self.computed_usd.is_finite() or self.computed_usd < 0:
            raise StoreValidationError("O custo calculado precisa ser um decimal finito e não negativo.")
        for label, value in (
            ("unpriced_responses", self.unpriced_responses),
            ("local_zero_responses", self.local_zero_responses),
            ("active_generations", self.active_generations),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise StoreValidationError(f"O contador {label} precisa ser um inteiro maior ou igual a 0.")


def gateway_blocked_reason(
    token: GatewayToken, usage: GatewayUsage, unpriced_limit: int, now: datetime | None = None
) -> str | None:
    """Por que um token `active` recusa novas perguntas: `cost_cap_reached` se `computed_usd >= cost_cap_usd`; senão
    `unpriced_limit_reached` se `unpriced_responses >= unpriced_limit`; senão `None`. `None` também quando o estado não
    é `active` (mesma precedência do contrato: teto antes do limite de respostas sem custo calculado)."""
    if token.state(now) != "active":
        return None
    if usage.computed_usd >= token.cost_cap_usd:
        return "cost_cap_reached"
    if usage.unpriced_responses >= unpriced_limit:
        return "unpriced_limit_reached"
    return None


@dataclass(frozen=True)
class GatewayAccessRecord:
    """Registro de acesso (`gateway_access_records`), sem conteúdo: nunca traz token (nem prefixo), cabeçalho, corpo,
    texto de conversa ou título. `route` é o MODELO da rota (ou `unmatched`); `method`, `outcome` e `source` vêm de
    listas fechadas; `origin` é o IP de terceiros quando válido (dado pessoal, nulo senão); `occurrences > 1` só nos
    registros agregados."""

    id: int
    occurred_at: datetime
    token_id: int | None
    method: str
    route: str
    status: int
    outcome: str
    origin: str | None
    occurrences: int
    source: str

    def __post_init__(self) -> None:
        _one_of(self.method, GATEWAY_ACCESS_METHODS, "method")
        _one_of(self.outcome, GATEWAY_ACCESS_OUTCOMES, "outcome")
        _one_of(self.source, GATEWAY_ACCESS_SOURCES, "source")
        if isinstance(self.occurrences, bool) or not isinstance(self.occurrences, int) or self.occurrences < 1:
            raise StoreValidationError("O campo occurrences precisa ser um inteiro maior ou igual a 1.")
        if isinstance(self.status, bool) or not isinstance(self.status, int):
            raise StoreValidationError("O campo status precisa ser um inteiro.")
        if not isinstance(self.route, str) or self.route.strip() == "":
            raise StoreValidationError("O campo route não pode ficar vazio.")
