// Único ponto de `invoke()` da interface (contracts/commands.md). Nenhum outro módulo chama o
// núcleo Rust diretamente. Nenhum caminho absoluto sai da interface: só caminhos relativos à
// pasta aberta.

import { Channel, invoke } from "@tauri-apps/api/core";
import {
  ERROR_CODES,
  type AddMode,
  type AddOutcome,
  type AddedSource,
  type ApiErrorInfo,
  type ApiStatus,
  type AppError,
  type ArchiveOutcome,
  type DragDropSignal,
  type EnqueueDocumentOutcome,
  type EnqueueProjectOutcome,
  type ErrorCode,
  type FirstRunStep,
  type GuideProgress,
  type InfraSnapshot,
  type LifecycleOutcome,
  type ListDirResult,
  type MarkdownDocument,
  type OpenFolderResult,
  type OperationLog,
  type PreviousPoolAction,
  type OperationProgress,
  type ProjectListResponse,
  type ProjectMarkdown,
  type ProjectSummary,
  type ProjectTree,
  type SelectionInfo,
  type SelectionKind,
  type ResolveLinkResult,
  type StackPorts,
  type StackSettings,
  type StackSettingsResponse,
  type StartupState,
  type TreeEntry,
  type UserSettings,
  type WorkerPool,
} from "./types";
import type {
  ConsumerHealth,
  DocumentResultOutcome,
  ExportOutcome,
  HistoryPage,
  JobDetails,
  JobSummary,
  LiveBatch,
  ProcessingSnapshot,
  RequeueOutcome,
  StreamEnd,
} from "./processing-types";

function toApiInfo(raw: unknown): ApiErrorInfo | null {
  if (typeof raw !== "object" || raw === null) return null;
  const { status, code, message } = raw as Record<string, unknown>;
  if (typeof status === "number" && typeof code === "string" && typeof message === "string") {
    return { status, code, message };
  }
  return null;
}

/**
 * Converte qualquer rejeição do `invoke` em `AppError` (código desconhecido vira `io`). O corpo `api`
 * só é mantido em `apiError` e só se tiver o formato esperado.
 */
export function toAppError(raw: unknown): AppError {
  if (typeof raw === "object" && raw !== null && "code" in raw) {
    const code = (raw as { code: unknown }).code;
    if (typeof code === "string" && (ERROR_CODES as readonly string[]).includes(code)) {
      if (code === "apiError") {
        const api = toApiInfo((raw as { api?: unknown }).api);
        return api ? { code: "apiError", detail: null, api } : { code: "apiError", detail: null };
      }
      return { code: code as ErrorCode, detail: null };
    }
  }
  return { code: "io", detail: null };
}

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(command, args);
  } catch (raw) {
    throw toAppError(raw);
  }
}

export function getStartupState(): Promise<StartupState> {
  return call<StartupState>("get_startup_state");
}

export async function openFolder(): Promise<OpenFolderResult["folder"]> {
  const result = await call<OpenFolderResult>("open_folder");
  return result.folder;
}

export async function listDir(relativePath: string): Promise<TreeEntry[]> {
  const result = await call<ListDirResult>("list_dir", { relativePath });
  return result.entries;
}

export function readMarkdown(relativePath: string): Promise<MarkdownDocument> {
  return call<MarkdownDocument>("read_markdown", { relativePath });
}

/** Bytes da imagem. O `Response` do Tauri chega ao JS como `ArrayBuffer` (research 2.4.4). */
export async function readImage(documentPath: string, src: string): Promise<ArrayBuffer> {
  const raw = await call<ArrayBuffer | number[]>("read_image", { documentPath, src });
  // Plano B da Decision 5: se vier como array de números, converte.
  return raw instanceof ArrayBuffer ? raw : new Uint8Array(raw).buffer;
}

export async function resolveLink(documentPath: string, href: string): Promise<string> {
  const result = await call<ResolveLinkResult>("resolve_link", { documentPath, href });
  return result.relativePath;
}

export function saveSettings(settings: UserSettings): Promise<UserSettings> {
  return call<UserSettings>("save_settings", { settings });
}

export function resetSettings(): Promise<UserSettings> {
  return call<UserSettings>("reset_settings");
}

// ---- desktop-projects: todos os comandos novos; a interface só manda ids e tokens de seleção ----

export function checkApi(): Promise<ApiStatus> {
  return call<ApiStatus>("check_api");
}

export async function listProjects(includeArchived: boolean): Promise<ProjectSummary[]> {
  const result = await call<ProjectListResponse>("list_projects", { includeArchived });
  return result.projects;
}

export function createProject(name: string): Promise<ProjectSummary> {
  return call<ProjectSummary>("create_project", { name });
}

export function renameProject(projectId: number, name: string): Promise<ProjectSummary> {
  return call<ProjectSummary>("rename_project", { projectId, name });
}

export function archiveProject(projectId: number): Promise<ArchiveOutcome> {
  return call<ArchiveOutcome>("archive_project", { projectId });
}

export function unarchiveProject(projectId: number): Promise<ProjectSummary> {
  return call<ProjectSummary>("unarchive_project", { projectId });
}

export function readProjectMarkdown(documentId: number): Promise<ProjectMarkdown> {
  return call<ProjectMarkdown>("read_project_markdown", { documentId });
}

export function enqueueProject(projectId: number): Promise<EnqueueProjectOutcome> {
  return call<EnqueueProjectOutcome>("enqueue_project", { projectId });
}

export function enqueueDocument(documentId: number): Promise<EnqueueDocumentOutcome> {
  return call<EnqueueDocumentOutcome>("enqueue_document", { documentId });
}

/** Diálogo nativo de pasta ou de arquivo PDF; `null` = cancelado. */
export function pickSource(kind: SelectionKind): Promise<SelectionInfo | null> {
  return call<SelectionInfo | null>("pick_source", { kind });
}

export async function discardSelection(selectionId: string): Promise<void> {
  await call<null>("discard_selection", { selectionId });
}

/** Registra o canal de arrastar e soltar; cada sinal chega com tokens de seleção, nunca caminhos. */
export async function watchDragDrop(onEvent: (signal: DragDropSignal) => void): Promise<void> {
  const channel = new Channel<DragDropSignal>();
  channel.onmessage = onEvent;
  await call<null>("watch_drag_drop", { onEvent: channel });
}

export function getProjectTree(projectId: number): Promise<ProjectTree> {
  return call<ProjectTree>("get_project_tree", { projectId });
}

export function addSelection(
  projectId: number,
  selectionId: string,
  mode: AddMode,
  onProgress: (progress: OperationProgress) => void,
): Promise<AddOutcome> {
  const channel = new Channel<OperationProgress>();
  channel.onmessage = onProgress;
  return call<AddOutcome>("add_selection", { projectId, selectionId, mode, onProgress: channel });
}

/**
 * Pede o cancelamento da operação de adicionar em andamento (FR-047). Sem operação em andamento não
 * faz nada; devolve `true` se havia uma operação a cancelar.
 */
export function cancelOperation(): Promise<boolean> {
  return call<boolean>("cancel_operation");
}

export function refreshSource(
  projectId: number,
  sourceId: number,
  onProgress: (progress: OperationProgress) => void,
): Promise<AddedSource> {
  const channel = new Channel<OperationProgress>();
  channel.onmessage = onProgress;
  return call<AddedSource>("refresh_source", { projectId, sourceId, onProgress: channel });
}

// --- Infraestrutura (contracts/tauri-commands.md). Nenhum comando recebe nem devolve credencial. ---

export function getInfraSnapshot(): Promise<InfraSnapshot> {
  return call<InfraSnapshot>("get_infra_snapshot");
}

export function refreshInfra(): Promise<InfraSnapshot> {
  return call<InfraSnapshot>("refresh_infra");
}

export function startStack(): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("start_stack");
}

export function stopStack(): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("stop_stack");
}

export function startWorkers(): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("start_workers");
}

export function stopWorkers(): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("stop_workers");
}

export function resolvePreviousPool(action: PreviousPoolAction): Promise<WorkerPool> {
  return call<WorkerPool>("resolve_previous_pool", { action });
}

/** `confirmed` é só UX: o controle real do download é o diálogo nativo aberto pelo Rust (M16). */
export function prepareImages(confirmed: boolean): Promise<FirstRunStep> {
  return call<FirstRunStep>("prepare_images", { confirmed });
}

export function prepareModels(confirmed: boolean): Promise<FirstRunStep> {
  return call<FirstRunStep>("prepare_models", { confirmed });
}

export function getStackSettings(): Promise<StackSettingsResponse> {
  return call<StackSettingsResponse>("get_stack_settings");
}

/** `repoPath` e `dataDir` precisam ser iguais aos gravados: só mudam pelos seletores nativos. */
export function saveStackSettings(settings: StackSettings, ports: StackPorts | null): Promise<StackSettingsResponse> {
  return call<StackSettingsResponse>("save_stack_settings", { settings, ports });
}

export function pickRepoFolder(): Promise<StackSettings> {
  return call<StackSettings>("pick_repo_folder");
}

export function pickDataDir(): Promise<StackSettings> {
  return call<StackSettings>("pick_data_dir");
}

export function saveGuideProgress(guide: GuideProgress | null): Promise<StackSettings> {
  return call<StackSettings>("save_guide_progress", { guide });
}

export function getOperationLog(): Promise<OperationLog> {
  return call<OperationLog>("get_operation_log");
}

/** Avisa o núcleo que o guia abriu ou fechou: com ele aberto o runtime é verificado a cada 5 s. */
export async function setGuideOpen(open: boolean): Promise<void> {
  await call<null>("set_guide_open", { open });
}

/** Versão do macOS (ex.: "14.5.1"), ou `null` se não foi possível ler. Só alimenta o guia. */
export function getMacosVersion(): Promise<string | null> {
  return call<string | null>("get_macos_version");
}

// --- Processamento (desktop-processing; contracts/commands.md). Tipos em `processing-types.ts`. ---

export function getProcessingSnapshot(projectId: number): Promise<ProcessingSnapshot> {
  return call<ProcessingSnapshot>("get_processing_snapshot", { projectId });
}

export function getJobs(jobIds: number[]): Promise<JobSummary[]> {
  return call<JobSummary[]>("get_jobs", { jobIds });
}

export function cancelJob(jobId: number): Promise<JobSummary> {
  return call<JobSummary>("cancel_job", { jobId });
}

export function getJobDetails(jobId: number): Promise<JobDetails> {
  return call<JobDetails>("get_job_details", { jobId });
}

export function getDocumentResult(documentId: number): Promise<DocumentResultOutcome> {
  return call<DocumentResultOutcome>("get_document_result", { documentId });
}

export function getDocumentHistory(documentId: number, offset: number): Promise<HistoryPage> {
  return call<HistoryPage>("get_document_history", { documentId, offset });
}

export function retryDocument(projectId: number, documentId: number): Promise<RequeueOutcome> {
  return call<RequeueOutcome>("retry_document", { projectId, documentId });
}

export function reprocessDocument(projectId: number, documentId: number, engine: string): Promise<RequeueOutcome> {
  return call<RequeueOutcome>("reprocess_document", { projectId, documentId, engine });
}

export function getConsumerStatus(): Promise<ConsumerHealth> {
  return call<ConsumerHealth>("get_consumer_status");
}

/** Abre o fluxo ao vivo do projeto; resolve com `StreamEnd` quando o fluxo termina. Cria o `Channel` dos lotes. */
export function openProjectEvents(projectId: number, onBatch: (batch: LiveBatch) => void): Promise<StreamEnd> {
  const channel = new Channel<LiveBatch>();
  channel.onmessage = onBatch;
  return call<StreamEnd>("open_project_events", { projectId, onEvent: channel });
}

/** Encerra o fluxo ao vivo, se houver; `true` quando havia um. */
export function closeProjectEvents(): Promise<boolean> {
  return call<boolean>("close_project_events");
}

export function exportProjectMarkdown(projectId: number): Promise<ExportOutcome> {
  return call<ExportOutcome>("export_project_markdown", { projectId });
}
