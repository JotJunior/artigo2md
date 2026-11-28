// Modelos IPC da área de processamento: espelham, campo a campo e em camelCase, os modelos de
// `desktop/src-tauri/src/processing_model.rs` e `docs/specs/desktop-processing/contracts/commands.md`.
// Nenhum campo carrega caminho de arquivo (FR-030). `status` e `eventType` ficam como texto para tolerar
// valores novos da API (FR-031): quem exibe passa por `statusDisplay` / `eventTypeLabel`.

/**
 * Motores aceitos por `POST /v1/documents/{id}/jobs` (fonte: `store/models.py`, `REQUESTED_ENGINES`, espelhado em
 * `api_client/processing.rs`). A lista de escolha do usuário usa exatamente estes cinco valores (FR-021).
 */
export const REQUESTED_ENGINES = ["auto", "docling", "pymupdf", "mineru", "markitdown"] as const;
export type RequestedEngine = (typeof REQUESTED_ENGINES)[number];

/** Documento com job ativo (`pending`/`running`); `name` é o último componente do caminho. */
export interface ActiveDocument {
  documentId: number;
  name: string;
  status: string;
  latestJobId: number | null;
  latestJobRequestedAt: string | null;
}

/** Retorno de `get_processing_snapshot`. */
export interface ProcessingSnapshot {
  projectId: number;
  active: ActiveDocument[];
  activeCount: number;
  hasAnyResult: boolean;
}

/** Resumo de um job (`Job` da API). */
export interface JobSummary {
  id: number;
  documentId: number;
  requestedEngine: string;
  status: string;
  requestedAt: string;
  startedAt: string | null;
  finishedAt: string | null;
  errorSummary: string | null;
}

/** Nota de qualidade exatamente como a API a enviou (faixa 0..100, sem converter escala). */
export interface QualityView {
  score: number;
  accepted: boolean;
  tablesFound: number;
  tablesExpected: number;
  charsPerPage: number;
  issues: string[];
}

/** Uma tentativa de um job. */
export interface AttemptView {
  position: number;
  engine: string;
  seconds: number;
  quality: QualityView | null;
  error: string | null;
}

/** Retorno de `get_job_details`. */
export interface JobDetails {
  job: JobSummary;
  attempts: AttemptView[];
}

/** Resultado vigente de um documento (sem o caminho do Markdown). */
export interface CurrentResult {
  jobId: number;
  engine: string;
  quality: QualityView | null;
  warnings: string[];
  createdAt: string;
  attempts: AttemptView[];
}

/** Retorno de `get_document_result`: `404 no_result` chega como `result: null`. */
export interface DocumentResultOutcome {
  result: CurrentResult | null;
}

/** Um evento do histórico do documento. */
export interface HistoryItem {
  id: number;
  jobId: number | null;
  eventType: string;
  occurredAt: string;
  message: string;
}

/** Retorno de `get_document_history`; `nextOffset` é `null` quando não há mais páginas. */
export interface HistoryPage {
  events: HistoryItem[];
  offset: number;
  nextOffset: number | null;
}

/** Retorno de `get_consumer_status`. */
export interface ConsumerHealth {
  consumerConnected: boolean;
  publisherConnected: boolean;
}

export type LiveKind = "progress" | "jobState" | "warning";

/** Um evento ao vivo já validado pelo núcleo; `status` só existe em `jobState`. */
export interface LiveItem {
  kind: LiveKind;
  jobId: number;
  documentId: number;
  attempt: number | null;
  status?: string;
  message: string;
}

/** Lote de eventos entregue pelo canal de `open_project_events`. */
export interface LiveBatch {
  projectId: number;
  generation: number;
  events: LiveItem[];
}

export type StreamEndReason = "closed" | "superseded" | "readTimeout" | "frameTooLarge";

/** Retorno de `open_project_events` ao terminar o fluxo. */
export interface StreamEnd {
  reason: StreamEndReason;
  generation: number;
}

/** Retorno de `retry_document` e `reprocess_document` (202, ou 503 `broker_unavailable` com `job`). */
export interface RequeueOutcome {
  job: JobSummary;
  failedToQueue: boolean;
}

/** Retorno de `export_project_markdown`: nunca o destino escolhido. */
export interface ExportOutcome {
  saved: boolean;
  sizeBytes: number | null;
}
