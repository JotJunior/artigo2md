// Espelho dos contratos de docs/specs/desktop-shell/contracts/commands.md e data-model.md.
// Nomes de campo em camelCase, exatamente como o Rust serializa (serde rename_all).

export const ERROR_CODES = [
  "noFolderOpen",
  "folderUnavailable",
  "permissionDenied",
  "notFound",
  "outsideFolder",
  "notMarkdown",
  "notText",
  "unsupportedFormat",
  "tooLarge",
  "invalidSettings",
  "io",
  "operationInProgress",
  "anotherInstance",
  "dockerNotReady",
  "repoInvalid",
  "dataDirInvalid",
  "imagesMissing",
  "confirmationRequired",
  "insufficientDisk",
  "invalidParams",
  "dockerUnavailable",
  "portInUse",
  "serviceUnhealthy",
  "stopFailed",
  "scriptFailed",
  "modelsMissing",
  "stackNotRunning",
  "workerExited",
  "downloadFailed",
  "invalidStackSettings",
  "apiUnavailable",
  "apiError",
  "dataDirUnavailable",
  "selectionExpired",
  "invalidName",
  "projectArchived",
  "keychainUnavailable",
  "conversationBusy",
  "generationLimit",
  "validationFailed",
  "tunnelNotConfigured",
  "tunnelTokenFileInvalid",
  "gatewayUnhealthy",
  "tunnelStartFailed",
  "tunnelStopFailed",
  "tunnelRunning",
  "composeProfilesSet",
  "indexModelsMissing",
] as const;
export type ErrorCode = (typeof ERROR_CODES)[number];

/** Corpo de erro da project-api, presente só em `apiError`; `message` é texto, nunca HTML. */
export interface ApiErrorInfo {
  status: number;
  code: string;
  message: string;
}

/** Erro devolvido pela rejeição do `invoke`; `detail` é sempre `null` na interface. */
export interface AppError {
  code: ErrorCode;
  detail: null;
  /** Só existe quando `code` é `apiError`. */
  api?: ApiErrorInfo;
}

export const APPEARANCES = ["system", "light", "dark"] as const;
export type Appearance = (typeof APPEARANCES)[number];

export const FONT_SIZES = ["small", "medium", "large"] as const;
export type FontSize = (typeof FONT_SIZES)[number];

export const SIDEBAR_WIDTH_MIN = 200;
export const SIDEBAR_WIDTH_MAX = 480;
export const SIDEBAR_WIDTH_DEFAULT = 260;

/**
 * Configurações trocadas com o Rust: entrada de `save_settings` e retorno de `get_startup_state`,
 * `save_settings` e `reset_settings`. Não há `lastFolder`: o caminho absoluto fica só no Rust
 * (plan.md, "Fronteira de confiança"). A pasta de dados e a porta da API da área "Projetos" não
 * ficam aqui: vêm da configuração da infraestrutura (`StackSettings`, FR-021).
 */
export interface UserSettings {
  schemaVersion: 1;
  appearance: Appearance;
  viewerFontSize: FontSize;
  sidebarCollapsed: boolean;
  sidebarWidth: number;
}

export type Warning = "settingsReset" | "lastFolderUnavailable";

export interface OpenFolderInfo {
  displayName: string;
}

export interface StartupState {
  settings: UserSettings;
  warnings: Warning[];
  folder: OpenFolderInfo | null;
}

export interface OpenFolderResult {
  folder: OpenFolderInfo | null;
}

export type EntryKind = "directory" | "file" | "symlink";
export type Access = "ok" | "denied";
export type SymlinkTarget = "insideFile" | "insideDirectory" | "outside" | "broken";

export interface TreeEntry {
  name: string;
  relativePath: string;
  kind: EntryKind;
  access: Access;
  isMarkdown: boolean;
  symlinkTarget: SymlinkTarget | null;
}

export interface ListDirResult {
  entries: TreeEntry[];
}

export interface MarkdownDocument {
  relativePath: string;
  content: string;
  sizeBytes: number;
  isLarge: boolean;
}

export interface ResolveLinkResult {
  relativePath: string;
}

export type ImageStatus =
  | "loading"
  | "loaded"
  | "remoteBlocked"
  | "notFound"
  | "outsideFolder"
  | "unsupportedFormat"
  | "tooLarge"
  | "readError"
  | "projectUnavailable";

/** Telas da barra lateral. */
export type View = "files" | "projects" | "assistant" | "settings" | "infra" | "sharing";

// ---- desktop-projects: modelos IPC (espelho de src-tauri/src/project_model.rs) ----

/** `status` da API: só `active` permite escrita; qualquer outro valor conta como arquivado. */
export const PROJECT_STATUS_ACTIVE = "active";

export interface ProjectSummary {
  id: number;
  name: string;
  status: string;
  createdAt: string;
  updatedAt: string;
}

export interface ProjectListResponse {
  projects: ProjectSummary[];
}

export interface ArchiveOutcome {
  project: ProjectSummary;
  cancelledJobs: number;
}

export interface ApiStatus {
  reachable: boolean;
  port: number;
}

/** `status` de documento da API como texto; valores conhecidos em `project-status.ts`. */
export type DocumentStatusValue = string;

export interface TreeNode {
  type: "folder" | "document";
  name: string;
  relativePath: string;
  /** Só em pastas. */
  children?: TreeNode[];
  /** Só em documentos. */
  documentId?: number;
  status?: DocumentStatusValue;
  hasResult?: boolean;
  missingOnDisk?: boolean;
}

export interface SourceNode {
  sourceId: number;
  /** `folder` ou `file`; outro valor aparece como "Tipo desconhecido" (FR-043). */
  kind: string;
  /** `in_place` ou `copied`; outro valor aparece como "Modo desconhecido" (FR-043). */
  mode: string;
  displayName: string;
  canRefresh: boolean;
  children: TreeNode[];
}

export interface ProjectTree {
  projectId: number;
  sources: SourceNode[];
  notProcessedCount: number;
}

export type SelectionKind = "folder" | "file";
export type AddMode = "in_place" | "copied";

export interface SelectionItem {
  displayName: string;
  kind: "folder" | "pdf";
}

export interface SelectionInfo {
  selectionId: string;
  items: SelectionItem[];
  ignored: string[];
}

export interface RejectedItem {
  relativePath: string;
  message: string;
}

export interface CopyFailure {
  relativePath: string;
  /** `permissionDenied`, `noSpace`, `notFound`, `io` ou `outsideFolder`. */
  reason: string;
}

export interface AddedSource {
  displayName: string;
  registered: boolean;
  noPdf: boolean;
  created: number;
  existing: number;
  rejected: RejectedItem[];
  nonUtf8Skipped: number;
  symlinksIgnored: number;
  inaccessible: string[];
  copyFailures: CopyFailure[];
  copiedUnregistered: boolean;
  /** A pessoa cancelou enquanto este item era listado ou copiado: nada dele foi registrado (FR-047). */
  cancelled: boolean;
  error: AppError | null;
}

export interface AddOutcome {
  sources: AddedSource[];
  ignored: string[];
  /** A operação foi cancelada: itens já registrados ficam; o em andamento e os seguintes não (FR-047). */
  cancelled: boolean;
}

export type OperationPhase = "listing" | "copying" | "registering";

export interface OperationProgress {
  phase: OperationPhase;
  done: number;
  /** `null` enquanto a listagem não termina. */
  total: number | null;
}

export interface SkippedItem {
  documentId: number;
  message: string;
}

export interface FailedItem {
  documentId: number;
  errorSummary: string | null;
}

export interface EnqueueProjectOutcome {
  enqueued: number;
  skipped: SkippedItem[];
  failed: FailedItem[];
}

export interface EnqueueDocumentOutcome {
  jobStatus: string;
  failedToQueue: boolean;
}

export interface ProjectMarkdown {
  documentId: number;
  content: string;
  sizeBytes: number;
  isLarge: boolean;
}

export type DragDropSignalType = "enter" | "leave" | "drop";

export interface DragDropSignal {
  type: DragDropSignalType;
  selection: SelectionInfo | null;
}

/** Fonte do visualizador: pasta aberta na tela "Arquivos" ou resultado de um documento de projeto. */
export type ViewerSource =
  | { kind: "folder"; path: string }
  | {
      kind: "projectResult";
      documentId: number;
      name: string;
      status: DocumentStatusValue;
      hasResult: boolean;
    };

// ---------------------------------------------------------------------------------------------
// Infraestrutura (desktop-stack-control): espelho de data-model.md e de
// contracts/tauri-commands.md. Os nomes e valores seguem exatamente a serialização do Rust
// (serde camelCase); `tests/infra.test.ts` confere a paridade lendo o código-fonte do Rust e a
// fixture gerada por ele, sem listas escritas à mão como única fonte.
// ---------------------------------------------------------------------------------------------

export const RUNTIME_KINDS = ["dockerDesktop", "orbstack", "colima"] as const;
export type RuntimeKind = (typeof RUNTIME_KINDS)[number];

export const RUNTIME_STATES = ["notInstalled", "stopped", "running"] as const;
export type RuntimeState = (typeof RUNTIME_STATES)[number];

export const RUNTIME_OVERALLS = ["ready", "noRuntime", "stopped", "composeMissing", "ambiguous", "dockerUntrusted"] as const;
export type RuntimeOverall = (typeof RUNTIME_OVERALLS)[number];

export interface RuntimeEntry {
  kind: RuntimeKind;
  state: RuntimeState;
  context: string | null;
}

export interface RuntimeReport {
  runtimes: RuntimeEntry[];
  inUse: RuntimeKind | null;
  overall: RuntimeOverall;
  dockerPath: string | null;
  /** ISO 8601; texto vazio no retrato inicial, antes da primeira verificação. */
  checkedAt: string;
}

export const REPO_STATUSES = [
  "ok",
  "notSet",
  "missingFolder",
  "missingStackFiles",
  "missingProjectFiles",
  "uvNotFound",
  "uvUntrusted",
  "uvEnvBroken",
  "modelsUnsupported",
] as const;
export type RepoStatus = (typeof REPO_STATUSES)[number];

export interface RepoCheck {
  status: RepoStatus;
  uvPath: string | null;
  missing: string[];
}

export const DATA_DIR_STATUSES = ["ok", "missing", "notDirectory", "notWritable", "notCanonical", "forbidden"] as const;
export type DataDirStatus = (typeof DATA_DIR_STATUSES)[number];

export interface DataDirCheck {
  path: string;
  status: DataDirStatus;
  canonicalPath: string | null;
}

export const SERVICE_NAMES = ["postgres", "rabbitmq", "api"] as const;
export type ServiceName = (typeof SERVICE_NAMES)[number];

export const SERVICE_STATES = ["stopped", "starting", "healthy", "unhealthy"] as const;
export type ServiceState = (typeof SERVICE_STATES)[number];

export interface ServiceStatus {
  service: ServiceName;
  state: ServiceState;
  /** `127.0.0.1:<porta>`. */
  address: string;
  checkedAt: string;
}

export const WORKER_POOL_STATES = ["stopped", "starting", "running", "stopping", "crashed", "orphanFound"] as const;
export type WorkerPoolState = (typeof WORKER_POOL_STATES)[number];

export const WORKER_EXIT_REASONS = [
  "stopped",
  "failure",
  "usage",
  "queueExtraMissing",
  "credentials",
  "topology",
  "killed",
  "unknown",
] as const;
export type WorkerExitReason = (typeof WORKER_EXIT_REASONS)[number];

/** Estados do worker de embeddings do índice (feature desktop-index; espelho de `stack/embed_worker.rs`). */
export const EMBED_WORKER_STATES = ["stopped", "starting", "running", "stopping", "crashed", "orphanFound", "adopted"] as const;
export type EmbedWorkerState = (typeof EMBED_WORKER_STATES)[number];

export const EMBED_EXIT_REASONS = [
  "stopped",
  "killed",
  "usage",
  "embeddingsExtraMissing",
  "credentials",
  "topology",
  "modelsUnavailable",
  "failure",
  "unknown",
] as const;
export type EmbedExitReason = (typeof EMBED_EXIT_REASONS)[number];

/** Worker de embeddings (`InfraSnapshot.embedWorker`, data-model.md `EmbedWorker`); `lines` ≤ 200, já mascaradas. */
export interface EmbedWorker {
  state: EmbedWorkerState;
  checkedAt: string;
  startedAt: string | null;
  device: string | null;
  exitReason: EmbedExitReason | null;
  exitCode: number | null;
  memoryWarning: boolean;
  lines: string[];
}

export interface WorkerPool {
  state: WorkerPoolState;
  workers: number;
  minFreeMemoryMb: number;
  exitCode: number | null;
  reason: WorkerExitReason | null;
  lines: string[];
  memoryWarning: boolean;
  adopted: boolean;
}

export const STEP_KINDS = ["images", "models", "indexModels"] as const;
export type StepKind = (typeof STEP_KINDS)[number];

export const STEP_STATES = ["pending", "downloading", "done", "failed"] as const;
export type StepState = (typeof STEP_STATES)[number];

export const DOWNLOAD_FAILURES = [
  "noNetwork",
  "diskFull",
  "interrupted",
  "other",
  "integrity",
  "endpointRefused",
  "offlineRefused",
  "embeddingsExtraMissing",
  "registryUnavailable",
] as const;
export type DownloadFailure = (typeof DOWNLOAD_FAILURES)[number];

export interface FirstRunStep {
  step: StepKind;
  state: StepState;
  downloadedBytes: number | null;
  totalBytes: number | null;
  itemsDone: number;
  itemsTotal: number;
  updatedAt: string | null;
  failure: DownloadFailure | null;
  approxSize: string;
  location: string;
  /** Só da etapa `indexModels` (omitido nas demais). */
  currentModel?: string;
  /** Só da etapa `indexModels`; omitido quando vazio. */
  verifiedModels?: string[];
}

export const OPERATION_KINDS = [
  "startStack",
  "stopStack",
  "startWorkers",
  "stopWorkers",
  "prepareImages",
  "prepareModels",
  "prepareIndexModels",
  "startTunnel",
  "stopTunnel",
  "cutAccess",
] as const;
export type OperationKind = (typeof OPERATION_KINDS)[number];

export const OPERATION_STAGES = [
  "checkingRepo",
  "checkingDataDir",
  "ensuringParams",
  "validatingParams",
  "checkingImages",
  "pullingImages",
  "buildingApi",
  "runningUp",
  "runningDown",
  "startingWorkers",
  "stoppingWorkers",
  "forcingStop",
  "checkingDisk",
  "downloadingModels",
] as const;
export type OperationStage = (typeof OPERATION_STAGES)[number];

export interface OperationResult {
  ok: boolean;
  code: ErrorCode | null;
  service: string | null;
  port: number | null;
  failure: DownloadFailure | null;
  shortfallBytes: number | null;
  alreadyInState: boolean | null;
}

export interface Operation {
  kind: OperationKind;
  stage: OperationStage;
  startedAt: string;
  result: OperationResult | null;
}

export const SUMMARIES = ["healthy", "partial", "stopped"] as const;
export type Summary = (typeof SUMMARIES)[number];

export const TUNNEL_STATES = ["off", "starting", "on", "problem"] as const;
export type TunnelState = (typeof TUNNEL_STATES)[number];

export const TUNNEL_REASONS = [
  "probeFailed",
  "gatewayUnhealthy",
  "containerState",
  "runtimeUnavailable",
] as const;
export type TunnelReason = (typeof TUNNEL_REASONS)[number];

export const TOKEN_FILE_STATUSES = [
  "notConfigured",
  "ok",
  "notAbsolute",
  "missing",
  "notRegularFile",
  "empty",
  "unreadable",
  "insideRepo",
  "unsupportedChars",
] as const;
export type TokenFileStatus = (typeof TOKEN_FILE_STATUSES)[number];

/** Configuração do túnel: o caminho registrado, nunca o conteúdo do arquivo do token. */
export interface TunnelConfig {
  tokenFile: string | null;
  status: TokenFileStatus;
  wideMode: boolean;
}

/** Estado do túnel externo (campo `tunnel` do retrato). */
export interface TunnelStatus {
  state: TunnelState;
  reason: TunnelReason | null;
  /** `State` do `cloudflared` como o Compose devolveu. */
  containerState: string | null;
  /** `gateway` em execução e saudável; `null` sem sondagem. */
  gatewayHealthy: boolean | null;
  checkedAt: string | null;
  config: TunnelConfig;
}

export interface InfraSnapshot {
  readOnly: boolean;
  runtime: RuntimeReport;
  repo: RepoCheck;
  dataDir: DataDirCheck;
  services: ServiceStatus[];
  pool: WorkerPool;
  firstRun: FirstRunStep[];
  operations: Operation[];
  summary: Summary;
  consumerConnected: boolean | null;
  tunnel: TunnelStatus;
  embedWorker: EmbedWorker;
}

// ---- desktop-index: tipos do índice do projeto (data-model.md; contracts/tauri-commands.md, index-api-usage.md) ----
// Espelham, em camelCase, os DTOs de `src-tauri/src/index_types.rs` (fonte: `http-index.md` e
// `src/artigo2md/api/routes/index.py`). `kind`, `state` e `reason` ficam como texto para tolerar valor novo da API.

/** Estados de documento aceitos pelo filtro `state` de `list_index_documents` (`http-index.md`). */
export const INDEX_DOCUMENT_STATES = ["indexed", "failed", "pending", "in_progress", "outdated", "not_eligible", "absent"] as const;
export type IndexDocumentState = (typeof INDEX_DOCUMENT_STATES)[number];

/** Tipos de pedido da fila do índice (`current_request.kind`); valor fora da lista é tratado como pedido genérico. */
export const INDEX_REQUEST_KINDS = ["sample", "full_load", "document", "retry", "auto", "rebuild"] as const;
export type IndexRequestKind = (typeof INDEX_REQUEST_KINDS)[number];

export interface EmbeddingModelInfo {
  name: string;
  revision: string;
  dimension: number;
}

export interface IndexCounts {
  total: number;
  eligible: number;
  indexed: number;
  failed: number;
  pending: number;
  inProgress: number;
  outdated: number;
  notEligible: number;
  absent: number;
}

export interface IndexCurrentRequest {
  id: number;
  kind: string;
  done: number;
  total: number;
}

/** `GET /index` e a resposta de `PATCH /index/settings`. Os números são exibidos como vieram (FR-016). */
export interface IndexStatus {
  projectId: number;
  embeddingModel: EmbeddingModelInfo;
  counts: IndexCounts;
  searchableChunks: number;
  autoIndex: boolean;
  fullLoadConfirmedAt: string | null;
  currentRequest: IndexCurrentRequest | null;
}

export interface IndexDocument {
  documentId: number;
  path: string;
  state: string;
  reason: string | null;
  message: string | null;
  attempts: number;
  failedAt: string | null;
  indexedJobId: number | null;
  chunkCount: number;
}

export interface IndexDocumentPage {
  documents: IndexDocument[];
  total: number;
  limit: number;
  offset: number;
}

export interface SampleProposal {
  documentIds: number[];
  size: number;
  eligible: number;
  isFullLoad: boolean;
}

export interface SampleRequested {
  requestId: number;
  kind: string;
  documentCount: number;
  isFullLoad: boolean;
}

export interface SampleMeasured {
  seconds: number;
  bytes: number;
  chunks: number;
}

export interface FullLoadEstimate {
  label: string;
  documents: number;
  seconds: number;
  bytes: number;
}

/** `GET /index/sample`; 404 (nenhuma amostra pedida) chega como `AppError` `apiError`, nunca como este tipo. */
export interface SampleResult {
  requestId: number;
  finished: boolean;
  documents: number;
  indexed: number;
  failed: number;
  failureRate: number;
  measured: SampleMeasured;
  fullLoadEstimate: FullLoadEstimate;
}

export interface FullLoadRequested {
  requestId: number;
  kind: string;
  documentCount: number;
}

export interface RetryRequested {
  requestId: number;
  documentCount: number;
}

/** Fase do índice do projeto derivada só de campos da API (data-model.md, `IndexSectionState.phase`). */
export const INDEX_PHASES = ["noEligible", "sampleReady", "sampleRunning", "fullLoadReady", "fullLoadRunning", "complete", "archived"] as const;
export type IndexPhase = (typeof INDEX_PHASES)[number];

/** Ação de `resolve_previous_embed_worker`. */
export type PreviousEmbedAction = "stop" | "keep";

/** Limites conferidos também no núcleo Rust (`api_client/index.rs`; contracts/tauri-commands.md). */
export const INDEX_LIST_LIMIT_MAX = 500;
export const INDEX_RETRY_IDS_MAX = 100;

// ---- desktop-sharing: tipos da área "Compartilhamento" (data-model.md e contracts/tauri-commands.md) ----

export const EXIT_POLICIES = ["ask", "stopAndExit", "exitWithoutStopping"] as const;
export type ExitPolicy = (typeof EXIT_POLICIES)[number];

/** Configurações da área (`sharing-settings.json`); `publicAddress` é texto informado, nunca verificado nem aberto. */
export interface SharingSettings {
  schemaVersion: 1;
  exitPolicy: ExitPolicy;
  publicAddress: string | null;
}

/** Resposta de `tunnel_token_file_pick`: `path` nulo = seletor fechado. Não grava nada. */
export interface TunnelTokenFilePick {
  path: string | null;
  check: TunnelConfig;
}

/**
 * Espelho de `GatewayToken` do contrato (`gateway-local-http.md`), em snake_case como a API. Nunca traz o valor do
 * token. `state` e `blocked_reason` são texto: valor novo da API aparece pelo original (FR-025, SC-009).
 */
export interface GatewayToken {
  id: number;
  label: string;
  project_ids: number[];
  expires_at: string;
  /** Decimal em texto, mostrado exatamente como veio (FR-023). */
  cost_cap_usd: string;
  state: string;
  computed_usd: string;
  unpriced_responses: number;
  unpriced_limit: number;
  local_zero_responses: number;
  blocked_reason: string | null;
  created_at: string;
  revoked_at: string | null;
  last_used_at: string | null;
}

/** Estados do token do gateway conhecidos (`GatewayToken.state`); valor novo da API aparece pelo original. */
export const TOKEN_STATES = ["active", "expired", "revoked"] as const;
export type TokenState = (typeof TOKEN_STATES)[number];

/** Motivos de bloqueio de token ativo (`GatewayToken.blocked_reason`). */
export const BLOCKED_REASONS = ["cost_cap_reached", "unpriced_limit_reached"] as const;
export type BlockedReason = (typeof BLOCKED_REASONS)[number];

/**
 * Lista fechada de `outcome` do registro de acessos, na ordem de `docs/specs/chat-gateway/data-model.md` (AccessRecord,
 * 22 valores). O teste confere esta lista contra o documento; valor fora dela aparece pelo original (SC-009).
 */
export const ACCESS_OUTCOMES = [
  "accepted",
  "token_invalid",
  "token_expired",
  "token_revoked",
  "project_not_allowed",
  "not_found",
  "route_not_found",
  "rate_limited",
  "origin_blocked",
  "cost_cap_reached",
  "unpriced_limit_reached",
  "generation_limit",
  "origin_not_allowed",
  "invalid_request",
  "validation_failed",
  "payload_too_large",
  "unsupported_media_type",
  "conversation_busy",
  "project_archived",
  "assistant_unavailable",
  "unavailable",
  "internal_error",
] as const;
export type AccessOutcome = (typeof ACCESS_OUTCOMES)[number];

/** Conjunto fixo de `method` (`CHECK` do data-model da chat-gateway). */
export const ACCESS_METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "OTHER"] as const;
export type AccessMethod = (typeof ACCESS_METHODS)[number];

/** `source` do registro: quem gravou. */
export const ACCESS_SOURCES = ["api", "gateway"] as const;
export type AccessSource = (typeof ACCESS_SOURCES)[number];

/** Entrada de `gateway_token_issue` (os quatro campos de `IssueTokenInput`). */
export interface IssueTokenInput {
  label: string;
  projectIds: number[];
  expiresAt: string;
  costCapUsd: string;
}

/** Resposta da emissão: `token` (o valor) existe SÓ aqui e nunca vai a store, armazenamento ou registro (FR-020). */
export interface IssuedToken {
  gatewayToken: GatewayToken;
  token: string;
}

export interface TokenList {
  tokens: GatewayToken[];
}

export interface RevokeTokenResult {
  token: GatewayToken;
  cancelled_generations: number;
}

/** Espelho de `AccessRecord` do contrato; `outcome`, `method` e `source` desconhecidos aparecem pelo original. */
export interface AccessRecord {
  id: number;
  occurred_at: string;
  method: string;
  route: string;
  status: number;
  outcome: string;
  origin: string | null;
  occurrences: number;
  source: string;
}

export interface AccessRecordPage {
  token: GatewayToken;
  access_records: AccessRecord[];
}

export const TUNNEL_CUT_RESULTS = ["stopped", "alreadyOff", "failed", "busy"] as const;
export type TunnelCutResult = (typeof TUNNEL_CUT_RESULTS)[number];

export const TOKENS_CUT_RESULTS = ["revoked", "failed"] as const;
export type TokensCutResult = (typeof TOKENS_CUT_RESULTS)[number];

/** Resposta de `sharing_cut_all`: as contagens vêm só da API, nunca estimadas. */
export interface CutResult {
  tunnel: TunnelCutResult;
  tunnelManualCommand: string | null;
  tokens: TokensCutResult;
  revokedTokens: number | null;
  cancelledGenerations: number | null;
  tokensErrorCode: string | null;
  complete: boolean;
  nothingToCut: boolean;
}

export const EXIT_PROMPT_KINDS = ["ask", "askUnconfirmed", "stopFailed"] as const;
export type ExitPromptKind = (typeof EXIT_PROMPT_KINDS)[number];

/** Pergunta do núcleo ao fechar o app com o túnel ligado (canal de `sharing_exit_watch`). */
export interface ExitPrompt {
  kind: ExitPromptKind;
  manualCommand: string | null;
}

export const EXIT_CHOICES = ["stopAndExit", "exitWithoutStopping", "cancel", "retry", "exitAnyway"] as const;
export type ExitChoice = (typeof EXIT_CHOICES)[number];

export interface GuideProgress {
  /** `null` = ainda na comparação dos runtimes. */
  runtime: RuntimeKind | null;
  step: number;
}

/** Configurações da infraestrutura; `repoPath` e `dataDir` só mudam pelos seletores nativos (M1). */
export interface StackSettings {
  schemaVersion: 1;
  repoPath: string | null;
  workers: number;
  minFreeMemoryMb: number;
  dataDir: string;
  guide: GuideProgress | null;
}

export interface StackPorts {
  postgres: number;
  rabbitmq: number;
  api: number;
}

export interface StackSettingsResponse {
  settings: StackSettings;
  /** `null` quando o `.env` ainda não existe: a interface mostra os padrões. */
  ports: StackPorts | null;
}

export interface LifecycleOutcome {
  alreadyInState: boolean;
}

export interface OperationLog {
  lines: string[];
}

export type PreviousPoolAction = "stop" | "keep";

/** Portas padrão de `stack/.env.example:25-28` (mostradas quando o `.env` ainda não existe). */
export const DEFAULT_STACK_PORTS: StackPorts = { postgres: 5432, rabbitmq: 5672, api: 8778 };

/**
 * Chaves de cada objeto do contrato, na ordem do Rust. O teste de paridade compara estas listas com
 * as `struct` do Rust (lidas do código-fonte) e com a fixture serializada por ele.
 */
export const CONTRACT_KEYS = {
  InfraSnapshot: ["readOnly", "runtime", "repo", "dataDir", "services", "pool", "firstRun", "operations", "summary", "consumerConnected", "tunnel", "embedWorker"],
  RuntimeReport: ["runtimes", "inUse", "overall", "dockerPath", "checkedAt"],
  RuntimeEntry: ["kind", "state", "context"],
  RepoCheck: ["status", "uvPath", "missing"],
  DataDirCheck: ["path", "status", "canonicalPath"],
  ServiceStatus: ["service", "state", "address", "checkedAt"],
  WorkerPool: ["state", "workers", "minFreeMemoryMb", "exitCode", "reason", "lines", "memoryWarning", "adopted"],
  EmbedWorker: ["state", "checkedAt", "startedAt", "device", "exitReason", "exitCode", "memoryWarning", "lines"],
  FirstRunStep: ["step", "state", "downloadedBytes", "totalBytes", "itemsDone", "itemsTotal", "updatedAt", "failure", "approxSize", "location", "currentModel", "verifiedModels"],
  Operation: ["kind", "stage", "startedAt", "result"],
  TunnelStatus: ["state", "reason", "containerState", "gatewayHealthy", "checkedAt", "config"],
  TunnelConfig: ["tokenFile", "status", "wideMode"],
  OperationResult: ["ok", "code", "service", "port", "failure", "shortfallBytes", "alreadyInState"],
  StackSettings: ["schemaVersion", "repoPath", "workers", "minFreeMemoryMb", "dataDir", "guide"],
  GuideProgress: ["runtime", "step"],
  StackPorts: ["postgres", "rabbitmq", "api"],
  StackSettingsResponse: ["settings", "ports"],
  LifecycleOutcome: ["alreadyInState"],
  EmbeddingModelInfo: ["name", "revision", "dimension"],
  IndexCounts: ["total", "eligible", "indexed", "failed", "pending", "inProgress", "outdated", "notEligible", "absent"],
  IndexCurrentRequest: ["id", "kind", "done", "total"],
  IndexStatus: ["projectId", "embeddingModel", "counts", "searchableChunks", "autoIndex", "fullLoadConfirmedAt", "currentRequest"],
  IndexDocument: ["documentId", "path", "state", "reason", "message", "attempts", "failedAt", "indexedJobId", "chunkCount"],
  IndexDocumentPage: ["documents", "total", "limit", "offset"],
  SampleProposal: ["documentIds", "size", "eligible", "isFullLoad"],
  SampleRequested: ["requestId", "kind", "documentCount", "isFullLoad"],
  SampleMeasured: ["seconds", "bytes", "chunks"],
  FullLoadEstimate: ["label", "documents", "seconds", "bytes"],
  SampleResult: ["requestId", "finished", "documents", "indexed", "failed", "failureRate", "measured", "fullLoadEstimate"],
  FullLoadRequested: ["requestId", "kind", "documentCount"],
  RetryRequested: ["requestId", "documentCount"],
} as const satisfies Record<string, readonly string[]>;
