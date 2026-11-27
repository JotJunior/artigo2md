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
  // desktop-projects (contracts/commands.md, "Erros")
  "apiUnavailable",
  "apiError",
  "dataDirMissing",
  "dataDirUnavailable",
  "operationInProgress",
  "selectionExpired",
  "invalidPort",
  "invalidName",
  "projectArchived",
  "invalidDataDir",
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
 * `save_settings` e `reset_settings`. Não há `lastFolder` nem `dataDir`: o caminho absoluto fica
 * só no Rust (plan.md, "Fronteira de confiança"); a pasta de dados vai à parte, em `DataDirInfo`.
 */
export interface UserSettings {
  schemaVersion: 2;
  appearance: Appearance;
  viewerFontSize: FontSize;
  sidebarCollapsed: boolean;
  sidebarWidth: number;
  /** Inteiro de 1 a 65535; padrão 8778 (FR-021). */
  apiPort: number;
}

/** Pasta de dados mostrada em "Configurações"; `available` = existe e é diretório agora. */
export interface DataDirInfo {
  path: string;
  available: boolean;
}

export const API_PORT_DEFAULT = 8778;

export type Warning = "settingsReset" | "lastFolderUnavailable";

export interface OpenFolderInfo {
  displayName: string;
}

export interface StartupState {
  settings: UserSettings;
  warnings: Warning[];
  folder: OpenFolderInfo | null;
  dataDir: DataDirInfo | null;
}

/** Retorno de `reset_settings`: `dataDir` é sempre `null` (a pasta foi limpa). */
export interface ResetSettingsResult {
  settings: UserSettings;
  dataDir: null;
}

/** Retorno de `pick_data_dir`: `null` = diálogo cancelado, nada mudou. */
export interface PickDataDirResult {
  dataDir: DataDirInfo | null;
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
export type View = "files" | "projects" | "settings";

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
