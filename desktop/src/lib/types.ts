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
export type View = "files" | "projects" | "assistant" | "settings" | "infra";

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

export const STEP_KINDS = ["images", "models"] as const;
export type StepKind = (typeof STEP_KINDS)[number];

export const STEP_STATES = ["pending", "downloading", "done", "failed"] as const;
export type StepState = (typeof STEP_STATES)[number];

export const DOWNLOAD_FAILURES = ["noNetwork", "diskFull", "interrupted", "other"] as const;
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
}

export const OPERATION_KINDS = [
  "startStack",
  "stopStack",
  "startWorkers",
  "stopWorkers",
  "prepareImages",
  "prepareModels",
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
}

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
  InfraSnapshot: ["readOnly", "runtime", "repo", "dataDir", "services", "pool", "firstRun", "operations", "summary", "consumerConnected", "tunnel"],
  RuntimeReport: ["runtimes", "inUse", "overall", "dockerPath", "checkedAt"],
  RuntimeEntry: ["kind", "state", "context"],
  RepoCheck: ["status", "uvPath", "missing"],
  DataDirCheck: ["path", "status", "canonicalPath"],
  ServiceStatus: ["service", "state", "address", "checkedAt"],
  WorkerPool: ["state", "workers", "minFreeMemoryMb", "exitCode", "reason", "lines", "memoryWarning", "adopted"],
  FirstRunStep: ["step", "state", "downloadedBytes", "totalBytes", "itemsDone", "itemsTotal", "updatedAt", "failure", "approxSize", "location"],
  Operation: ["kind", "stage", "startedAt", "result"],
  TunnelStatus: ["state", "reason", "containerState", "gatewayHealthy", "checkedAt", "config"],
  TunnelConfig: ["tokenFile", "status", "wideMode"],
  OperationResult: ["ok", "code", "service", "port", "failure", "shortfallBytes", "alreadyInState"],
  StackSettings: ["schemaVersion", "repoPath", "workers", "minFreeMemoryMb", "dataDir", "guide"],
  GuideProgress: ["runtime", "step"],
  StackPorts: ["postgres", "rabbitmq", "api"],
  StackSettingsResponse: ["settings", "ports"],
  LifecycleOutcome: ["alreadyInState"],
} as const satisfies Record<string, readonly string[]>;
