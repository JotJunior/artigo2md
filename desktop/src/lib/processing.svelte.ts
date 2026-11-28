// Store do monitor da fila (desktop-processing; data-model.md §3, research Decisions 4, 5, 9, 10, 11 e 17).
// Estado do projeto aberto SÓ em memória: linhas ativas, finalizados da sessão, estado do fluxo ao vivo e do
// consumidor. Segue o padrão de `projects.svelte.ts`: um contador de geração marca cada abertura e toda resposta
// ou lote de geração antiga (ou de outro projeto) é descartado (FR-009). Eventos ao vivo são sinais de interface;
// a consulta de documentos (A1) é a fonte de verdade e reconcilia ao abrir, ao reconectar e em "Atualizar"
// (FR-010). O estado final de um job é definitivo (FR-013). Nada aqui calcula percentual nem tempo estimado
// (FR-007): o andamento é a `message` recebida e o número da tentativa.

import { SvelteMap } from "svelte/reactivity";
import * as api from "./api";
import { isProjectGone } from "./api-errors";
import type {
  ConsumerHealth,
  CurrentResult,
  DocumentResultOutcome,
  ExportOutcome,
  HistoryItem,
  HistoryPage,
  JobDetails,
  JobSummary,
  LiveBatch,
  LiveItem,
  ProcessingSnapshot,
  StreamEnd,
} from "./processing-types";
import type { AppError } from "./types";

/** Estado do fluxo ao vivo (FR-008). */
export type StreamState = "idle" | "connecting" | "live" | "interrupted" | "gone" | "refused";

export const FINAL_STATUSES = ["succeeded", "failed", "cancelled"] as const;
export type FinalStatus = (typeof FINAL_STATUSES)[number];

export function isFinalStatus(status: string | null | undefined): status is FinalStatus {
  return status !== null && status !== undefined && (FINAL_STATUSES as readonly string[]).includes(status);
}

/** Esperas de reconexão [PROPOSTA] (research Decision 4): 1 s, 2 s, 4 s e depois 5 s fixos. */
export const RETRY_DELAYS_MS: readonly number[] = [1000, 2000, 4000, 5000];
/** Consulta do estado do consumidor com o monitor aberto [PROPOSTA] (research Decision 11). */
export const CONSUMER_POLL_MS = 5000;
/** Tamanho da página local de ativos e de finalizados [PROPOSTA] (research Decisions 9 e 17). */
export const PAGE_SIZE = 50;
/** Teto da lista "finalizados nesta sessão" [PROPOSTA] (research Decision 17); o mais antigo sai primeiro. */
export const FINISHED_LIMIT = 200;
/** Ids por chamada de `get_jobs` (contracts/commands.md). */
const JOB_IDS_PER_CALL = 50;

/** Uma linha do monitor. `name` é `null` quando só chegou evento ao vivo e a consulta ainda não o trouxe. */
export interface MonitorRow {
  documentId: number;
  name: string | null;
  status: string;
  jobId: number | null;
  /** De `get_jobs`; falta enquanto a consulta não volta. */
  requestedEngine: string | null;
  requestedAt: string | null;
  attempt: number | null;
  /** Texto do último `progress`/`job_state` recebido; texto puro. */
  lastMessage: string | null;
  /** Eventos `warning` da sessão (FR-017); texto puro. */
  warnings: string[];
  cancelPending: boolean;
}

export type FinishedCounts = Record<FinalStatus, number>;

/** Resultado de `cancel`: `ok` quando o job passou a final; senão o motivo. */
export type CancelOutcome =
  | { ok: true }
  | { ok: false; reason: "unavailable" }
  | { ok: false; reason: "error"; error: AppError };

/** Recorte do `api.ts` que o store usa (permite um cliente falso nos testes). */
export interface ProcessingClient {
  getProcessingSnapshot(projectId: number): Promise<ProcessingSnapshot>;
  getJobs(jobIds: number[]): Promise<JobSummary[]>;
  cancelJob(jobId: number): Promise<JobSummary>;
  getConsumerStatus(): Promise<ConsumerHealth>;
  openProjectEvents(projectId: number, onBatch: (batch: LiveBatch) => void): Promise<StreamEnd>;
  closeProjectEvents(): Promise<boolean>;
}

/** Relógio injetável: um quadro de animação e uma espera. Cada um devolve a função que o cancela. */
export interface Scheduler {
  frame(callback: () => void): () => void;
  delay(callback: () => void, ms: number): () => void;
}

export const browserScheduler: Scheduler = {
  frame(callback) {
    if (typeof requestAnimationFrame === "function") {
      const id = requestAnimationFrame(() => callback());
      return () => cancelAnimationFrame(id);
    }
    const id = setTimeout(callback, 16);
    return () => clearTimeout(id);
  },
  delay(callback, ms) {
    const id = setTimeout(callback, ms);
    return () => clearTimeout(id);
  },
};

/** Marca de uma conexão do fluxo: só vale enquanto o projeto (geração) e a conexão forem os correntes. */
interface Connection {
  projectId: number;
  generation: number;
  serial: number;
  /** Geração do núcleo, aprendida no primeiro lote; lote de outra geração é descartado (FR-009). */
  rustGeneration: number | null;
}

export function asAppError(raw: unknown): AppError {
  if (typeof raw === "object" && raw !== null && typeof (raw as { code?: unknown }).code === "string") {
    return raw as AppError;
  }
  return { code: "io", detail: null };
}

function emptyCounts(): FinishedCounts {
  return { succeeded: 0, failed: 0, cancelled: 0 };
}

export class ProcessingStore {
  projectId = $state<number | null>(null);
  /** Linhas ativas (`pending`/`running`) por documento, na ordem de chegada. */
  readonly rows = new SvelteMap<number, MonitorRow>();
  /** Finalizados nesta sessão, do mais recente ao mais antigo; no máximo `FINISHED_LIMIT`. */
  finished = $state.raw<MonitorRow[]>([]);
  finishedCounts = $state<FinishedCounts>(emptyCounts());
  stream = $state<StreamState>("idle");
  streamError = $state<AppError | null>(null);
  /** Falha da última consulta de documentos (A1), se houve. */
  loadError = $state<AppError | null>(null);
  retryDelayMs = $state(RETRY_DELAYS_MS[0]);
  consumerWarning = $state(false);
  consumer = $state<ConsumerHealth | null>(null);
  visibleLimit = $state(PAGE_SIZE);
  finishedVisibleLimit = $state(PAGE_SIZE);
  /** A primeira consulta de documentos já respondeu (distingue "carregando" de "vazio"). */
  loaded = $state(false);
  hasAnyResult = $state(false);

  private generation = 0;
  private connectionSerial = 0;
  private connection: Connection | null = null;
  private retryIndex = 0;
  private refreshId = 0;
  private eventSeq = 0;
  private cancelRetry: (() => void) | null = null;
  private cancelFrame: (() => void) | null = null;
  private cancelConsumer: (() => void) | null = null;
  private queue: LiveItem[] = [];
  /** Status final recebido por `job_id` (guarda do FR-013). */
  private readonly finalJobs = new Map<number, FinalStatus>();
  /** Nome de cada documento visto numa consulta de documentos. */
  private readonly names = new Map<number, string>();
  /** Número do último evento aplicado por documento (distingue o que veio depois de uma consulta). */
  private readonly touched = new Map<number, number>();
  /** Jobs cujo motor pedido já foi pedido a `get_jobs` (evita repetir). */
  private readonly engineRequested = new Set<number>();

  constructor(
    private readonly client: ProcessingClient = api,
    private readonly scheduler: Scheduler = browserScheduler,
  ) {}

  /** Linhas ativas exibidas agora (paginação local de 50 em 50). */
  get visibleRows(): MonitorRow[] {
    const out: MonitorRow[] = [];
    for (const row of this.rows.values()) {
      if (out.length >= this.visibleLimit) break;
      out.push(row);
    }
    return out;
  }

  get hiddenActiveCount(): number {
    return Math.max(0, this.rows.size - this.visibleLimit);
  }

  get visibleFinished(): MonitorRow[] {
    return this.finished.slice(0, this.finishedVisibleLimit);
  }

  get hiddenFinishedCount(): number {
    return Math.max(0, this.finished.length - this.finishedVisibleLimit);
  }

  /** Total de finalizados da sessão, inclusive os que saíram da lista pelo teto. */
  get finishedTotal(): number {
    return this.finishedCounts.succeeded + this.finishedCounts.failed + this.finishedCounts.cancelled;
  }

  /** Houve descarte pelo teto: o texto deve avisar "mostrando os N mais recentes" (Decision 17). */
  get finishedTruncated(): boolean {
    return this.finishedTotal > this.finished.length;
  }

  /** Abre o monitor de um projeto: limpa o estado anterior, fecha o fluxo antigo e abre o novo (FR-009). */
  open(projectId: number): void {
    this.reset();
    this.projectId = projectId;
    this.stream = "connecting";
    this.startConsumerPolling();
    this.connect();
  }

  /** Sai do monitor ou troca de projeto: encerra o fluxo e descarta tudo o que estava em voo. */
  close(): void {
    const wasOpen = this.projectId !== null;
    this.reset();
    if (wasOpen) void this.client.closeProjectEvents().catch(() => undefined);
  }

  /** "Atualizar": reconsulta os documentos (fonte de verdade, FR-010); não mexe no fluxo. */
  refresh(): Promise<void> {
    return this.reconcile();
  }

  /** "Tentar de novo" do fluxo recusado ou interrompido: zera a espera e reconecta. */
  retryStream(): void {
    if (this.projectId === null || this.stream === "gone") return;
    this.retryIndex = 0;
    this.retryDelayMs = RETRY_DELAYS_MS[0];
    this.dropRetryTimer();
    this.stream = "connecting";
    this.streamError = null;
    this.connect();
  }

  showMore(): void {
    this.visibleLimit += PAGE_SIZE;
    void this.loadEngines();
  }

  showMoreFinished(): void {
    this.finishedVisibleLimit += PAGE_SIZE;
  }

  /** Cancela o job ativo do documento, um por vez; 409 reconsulta e devolve o erro (FR-012). */
  async cancel(documentId: number): Promise<CancelOutcome> {
    const row = this.rows.get(documentId);
    const projectId = this.projectId;
    if (
      projectId === null ||
      row === undefined ||
      row.jobId === null ||
      row.cancelPending ||
      (row.status !== "pending" && row.status !== "running")
    ) {
      return { ok: false, reason: "unavailable" };
    }
    const generation = this.generation;
    const jobId = row.jobId;
    this.patchRow(documentId, jobId, { cancelPending: true });
    let job: JobSummary;
    try {
      job = await this.client.cancelJob(jobId);
    } catch (raw) {
      const error = asAppError(raw);
      if (generation !== this.generation) return { ok: false, reason: "error", error };
      this.patchRow(documentId, jobId, { cancelPending: false });
      if (error.code === "apiError" && error.api?.status === 409) void this.reconcile();
      return { ok: false, reason: "error", error };
    }
    if (generation !== this.generation) return { ok: true };
    if (isFinalStatus(job.status)) {
      this.finalize(job.documentId, job.id, job.status, "");
    } else {
      this.patchRow(documentId, jobId, { cancelPending: false });
      void this.reconcile();
    }
    return { ok: true };
  }

  // ---- ciclo de vida ----

  private reset(): void {
    this.generation += 1;
    this.connection = null;
    this.dropRetryTimer();
    this.cancelFrame?.();
    this.cancelFrame = null;
    this.cancelConsumer?.();
    this.cancelConsumer = null;
    this.queue = [];
    this.rows.clear();
    this.finished = [];
    this.finishedCounts = emptyCounts();
    this.finalJobs.clear();
    this.names.clear();
    this.touched.clear();
    this.engineRequested.clear();
    this.projectId = null;
    this.stream = "idle";
    this.streamError = null;
    this.loadError = null;
    this.retryIndex = 0;
    this.retryDelayMs = RETRY_DELAYS_MS[0];
    this.consumerWarning = false;
    this.consumer = null;
    this.visibleLimit = PAGE_SIZE;
    this.finishedVisibleLimit = PAGE_SIZE;
    this.loaded = false;
    this.hasAnyResult = false;
  }

  private dropRetryTimer(): void {
    this.cancelRetry?.();
    this.cancelRetry = null;
  }

  // ---- fluxo ao vivo e reconexão ----

  private isCurrent(connection: Connection): boolean {
    return (
      this.connection === connection &&
      connection.generation === this.generation &&
      connection.projectId === this.projectId
    );
  }

  /** Abre o fluxo e, em paralelo, reconsulta os documentos: ao reconectar o estado é reconciliado (FR-008). */
  private connect(): void {
    const projectId = this.projectId;
    if (projectId === null) return;
    const connection: Connection = {
      projectId,
      generation: this.generation,
      serial: ++this.connectionSerial,
      rustGeneration: null,
    };
    this.connection = connection;
    this.client.openProjectEvents(projectId, (batch) => this.onBatch(connection, batch)).then(
      (end) => this.onEnd(connection, end),
      (raw) => this.onOpenError(connection, asAppError(raw)),
    );
    void this.reconcile().then(() => {
      // O núcleo não sinaliza a abertura: sem recusa até a consulta responder, o fluxo conta como aberto.
      if (this.isCurrent(connection) && this.stream === "connecting" && this.loadError === null) {
        this.stream = "live";
      }
    });
  }

  private onBatch(connection: Connection, batch: LiveBatch): void {
    if (!this.isCurrent(connection) || batch.projectId !== connection.projectId) return;
    connection.rustGeneration ??= batch.generation;
    if (batch.generation !== connection.rustGeneration) return;
    this.stream = "live";
    this.streamError = null;
    this.retryIndex = 0;
    this.retryDelayMs = RETRY_DELAYS_MS[0];
    for (const item of batch.events) this.queue.push(item);
    if (this.cancelFrame === null && this.queue.length > 0) {
      const generation = this.generation;
      this.cancelFrame = this.scheduler.frame(() => {
        this.cancelFrame = null;
        if (generation === this.generation) this.flush();
      });
    }
  }

  private onEnd(connection: Connection, _end: StreamEnd): void {
    if (!this.isCurrent(connection) || this.stream === "gone" || this.stream === "refused") return;
    // Fim por `closed`, `readTimeout`, `frameTooLarge` ou `superseded` (de fora): o acompanhamento caiu.
    this.stream = "interrupted";
    this.scheduleRetry();
  }

  private onOpenError(connection: Connection, error: AppError): void {
    if (!this.isCurrent(connection)) return;
    this.streamError = error;
    const status = error.code === "apiError" ? error.api?.status : undefined;
    if (status === 404 || isProjectGone(error)) {
      this.markGone();
      return;
    }
    if (status === 503) {
      this.stream = "refused";
      return;
    }
    this.stream = "interrupted";
    this.scheduleRetry();
  }

  /** Projeto inexistente (404): sem novas tentativas, sem consulta do consumidor (FR-008). */
  private markGone(): void {
    this.stream = "gone";
    this.dropRetryTimer();
    this.cancelConsumer?.();
    this.cancelConsumer = null;
  }

  private scheduleRetry(): void {
    this.dropRetryTimer();
    const delay = RETRY_DELAYS_MS[Math.min(this.retryIndex, RETRY_DELAYS_MS.length - 1)];
    this.retryIndex += 1;
    this.retryDelayMs = delay;
    const generation = this.generation;
    this.cancelRetry = this.scheduler.delay(() => {
      this.cancelRetry = null;
      if (generation !== this.generation || this.stream !== "interrupted") return;
      this.stream = "connecting";
      this.connect();
    }, delay);
  }

  // ---- aplicação dos eventos ----

  /** Aplica de uma vez os eventos acumulados no quadro de animação (rajadas não congelam a tela). */
  private flush(): void {
    const events = this.queue;
    this.queue = [];
    let needsReconcile = false;
    for (const item of events) {
      if (this.applyLive(item)) needsReconcile = true;
    }
    if (needsReconcile) void this.reconcile();
    void this.loadEngines();
  }

  /** Devolve `true` quando o evento mostra algo que só a consulta de documentos resolve. */
  private applyLive(item: LiveItem): boolean {
    const known = this.finalJobs.get(item.jobId);
    if (known !== undefined) {
      // FR-013: job final não reabre. Só a mensagem do mesmo final, se faltava, é aproveitada.
      if (item.kind === "jobState" && item.status === known && item.message !== "") {
        this.fillFinishedMessage(item.jobId, item.message);
      }
      return false;
    }
    this.eventSeq += 1;
    this.touched.set(item.documentId, this.eventSeq);
    if (item.kind === "jobState" && isFinalStatus(item.status)) {
      this.finalize(item.documentId, item.jobId, item.status, item.message);
      return false;
    }
    const row = this.rows.get(item.documentId);
    if (row !== undefined && row.jobId !== null && item.jobId < row.jobId) return false; // job mais antigo
    const sameJob = row !== undefined && (row.jobId === null || row.jobId === item.jobId);
    if (item.kind === "jobState") {
      const fresh = sameJob ? row : undefined;
      const name = fresh?.name ?? this.names.get(item.documentId) ?? null;
      this.rows.set(item.documentId, {
        documentId: item.documentId,
        name,
        status: item.status ?? "",
        jobId: item.jobId,
        requestedEngine: fresh?.requestedEngine ?? null,
        requestedAt: fresh?.requestedAt ?? null,
        attempt: item.attempt ?? fresh?.attempt ?? null,
        lastMessage: item.message !== "" ? item.message : (fresh?.lastMessage ?? null),
        warnings: fresh?.warnings ?? [],
        cancelPending: fresh?.cancelPending ?? false,
      });
      return name === null;
    }
    // `progress`/`warning` de um job que a tela ainda não conhece: a consulta traz o status real.
    if (row === undefined || !sameJob) return true;
    this.rows.set(
      item.documentId,
      item.kind === "progress"
        ? { ...row, jobId: item.jobId, attempt: item.attempt ?? row.attempt, lastMessage: item.message }
        : { ...row, jobId: item.jobId, warnings: [...row.warnings, item.message] },
    );
    return false;
  }

  /** Grava o status final do job (definitivo), tira a linha dos ativos e a leva para "finalizados". */
  private finalize(documentId: number, jobId: number, status: FinalStatus, message: string): void {
    if (this.finalJobs.has(jobId)) return;
    this.finalJobs.set(jobId, status);
    const row = this.rows.get(documentId);
    const mine = row !== undefined && (row.jobId === null || row.jobId === jobId);
    // Uma linha de job mais novo (id maior) continua ativa.
    if (row !== undefined && (row.jobId === null || row.jobId <= jobId)) this.rows.delete(documentId);
    const base: MonitorRow = mine
      ? row
      : {
          documentId,
          name: this.names.get(documentId) ?? row?.name ?? null,
          status,
          jobId,
          requestedEngine: null,
          requestedAt: null,
          attempt: null,
          lastMessage: null,
          warnings: [],
          cancelPending: false,
        };
    const entry: MonitorRow = {
      ...base,
      status,
      jobId,
      cancelPending: false,
      lastMessage: message !== "" ? message : base.lastMessage,
    };
    this.finished = [entry, ...this.finished].slice(0, FINISHED_LIMIT);
    this.finishedCounts = { ...this.finishedCounts, [status]: this.finishedCounts[status] + 1 };
  }

  private fillFinishedMessage(jobId: number, message: string): void {
    const index = this.finished.findIndex((entry) => entry.jobId === jobId);
    if (index < 0 || (this.finished[index].lastMessage ?? "") !== "") return;
    const next = this.finished.slice();
    next[index] = { ...next[index], lastMessage: message };
    this.finished = next;
  }

  private patchRow(documentId: number, jobId: number, patch: Partial<MonitorRow>): void {
    const row = this.rows.get(documentId);
    if (row !== undefined && row.jobId === jobId) this.rows.set(documentId, { ...row, ...patch });
  }

  // ---- consulta de documentos (fonte de verdade) ----

  private async reconcile(): Promise<void> {
    const projectId = this.projectId;
    if (projectId === null) return;
    const generation = this.generation;
    const mine = ++this.refreshId;
    const sinceSeq = this.eventSeq;
    let snapshot: ProcessingSnapshot;
    try {
      snapshot = await this.client.getProcessingSnapshot(projectId);
    } catch (raw) {
      if (generation !== this.generation || mine !== this.refreshId) return;
      const error = asAppError(raw);
      this.loadError = error;
      this.loaded = true;
      if (isProjectGone(error)) this.markGone();
      return;
    }
    if (generation !== this.generation || mine !== this.refreshId || snapshot.projectId !== projectId) return;
    this.loadError = null;
    this.loaded = true;
    this.hasAnyResult = snapshot.hasAnyResult;
    this.applySnapshot(snapshot, sinceSeq);
    void this.loadEngines();
  }

  private applySnapshot(snapshot: ProcessingSnapshot, sinceSeq: number): void {
    const seen = new Set<number>();
    for (const doc of snapshot.active) {
      seen.add(doc.documentId);
      this.names.set(doc.documentId, doc.name);
      // FR-013: a consulta não reabre um job que já recebeu o status final.
      if (doc.latestJobId !== null && this.finalJobs.has(doc.latestJobId)) continue;
      const existing = this.rows.get(doc.documentId);
      // O que chegou ao vivo depois do pedido é mais novo que a resposta.
      if (existing !== undefined && (this.touched.get(doc.documentId) ?? 0) > sinceSeq) {
        if (existing.name === null) this.rows.set(doc.documentId, { ...existing, name: doc.name });
        continue;
      }
      const sameJob = existing !== undefined && existing.jobId === doc.latestJobId;
      this.rows.set(doc.documentId, {
        documentId: doc.documentId,
        name: doc.name,
        status: doc.status,
        jobId: doc.latestJobId,
        requestedEngine: sameJob ? existing.requestedEngine : null,
        requestedAt: doc.latestJobRequestedAt ?? (sameJob ? existing.requestedAt : null),
        attempt: sameJob ? existing.attempt : null,
        lastMessage: sameJob ? existing.lastMessage : null,
        warnings: sameJob ? existing.warnings : [],
        cancelPending: sameJob ? existing.cancelPending : false,
      });
    }
    // Linhas que a consulta não lista mais deixaram de ser ativas; o status final vem de `get_jobs`.
    const vanished: number[] = [];
    for (const [documentId, row] of [...this.rows.entries()]) {
      if (seen.has(documentId) || (this.touched.get(documentId) ?? 0) > sinceSeq) continue;
      this.rows.delete(documentId);
      if (row.jobId !== null) vanished.push(row.jobId);
    }
    if (vanished.length > 0) void this.settleVanished(vanished);
  }

  private async settleVanished(jobIds: number[]): Promise<void> {
    const generation = this.generation;
    for (let i = 0; i < jobIds.length; i += JOB_IDS_PER_CALL) {
      let jobs: JobSummary[];
      try {
        jobs = await this.client.getJobs(jobIds.slice(i, i + JOB_IDS_PER_CALL));
      } catch {
        return;
      }
      if (generation !== this.generation) return;
      for (const job of jobs) {
        if (isFinalStatus(job.status)) this.finalize(job.documentId, job.id, job.status, "");
      }
    }
  }

  /** Motor pedido das linhas exibidas, sob demanda e em lotes de até 50 ids (research Decision 9). */
  private async loadEngines(): Promise<void> {
    const generation = this.generation;
    const wanted: number[] = [];
    for (const row of this.visibleRows) {
      if (row.jobId !== null && row.requestedEngine === null && !this.engineRequested.has(row.jobId)) {
        wanted.push(row.jobId);
        this.engineRequested.add(row.jobId);
      }
    }
    for (let i = 0; i < wanted.length; i += JOB_IDS_PER_CALL) {
      const ids = wanted.slice(i, i + JOB_IDS_PER_CALL);
      let jobs: JobSummary[];
      try {
        jobs = await this.client.getJobs(ids);
      } catch {
        for (const id of ids) this.engineRequested.delete(id);
        return;
      }
      if (generation !== this.generation) return;
      for (const job of jobs) {
        if (isFinalStatus(job.status)) {
          this.finalize(job.documentId, job.id, job.status, "");
          continue;
        }
        this.patchRow(job.documentId, job.id, {
          requestedEngine: job.requestedEngine,
          requestedAt: this.rows.get(job.documentId)?.requestedAt ?? job.requestedAt,
        });
      }
    }
  }

  // ---- estado do consumidor ----

  private startConsumerPolling(): void {
    const generation = this.generation;
    const tick = async (): Promise<void> => {
      try {
        const health = await this.client.getConsumerStatus();
        if (generation !== this.generation) return;
        this.consumer = health;
        this.consumerWarning = !health.consumerConnected || !health.publisherConnected;
      } catch {
        // Sem leitura não há o que afirmar: o aviso anterior é mantido; o fluxo interrompido já avisa.
        if (generation !== this.generation) return;
      }
      this.cancelConsumer = this.scheduler.delay(() => void tick(), CONSUMER_POLL_MS);
    };
    void tick();
  }
}

export const processingState = new ProcessingStore();

// ---- Histórico por documento (data-model.md §3 HistoryState; research Decision 12) ----

/** Recorte do `api.ts` que o histórico usa. */
export interface HistoryClient {
  getDocumentHistory(documentId: number, offset: number): Promise<HistoryPage>;
  getDocumentResult(documentId: number): Promise<DocumentResultOutcome>;
  getJobs(jobIds: number[]): Promise<JobSummary[]>;
  getJobDetails(jobId: number): Promise<JobDetails>;
}

/** Detalhes de um job (com as tentativas), buscados só quando a pessoa expande o job (FR-015). */
export type JobDetailEntry =
  | { state: "loading" }
  | { state: "ready"; details: JobDetails }
  | { state: "error"; error: AppError };

/** Falhas por parte (FR-019): cada parte que falha avisa sem esconder o que as outras carregaram. */
export interface HistoryPartErrors {
  events: AppError | null;
  result: AppError | null;
  jobs: AppError | null;
}

function noPartErrors(): HistoryPartErrors {
  return { events: null, result: null, jobs: null };
}

export class HistoryStore {
  documentId = $state<number | null>(null);
  /** Eventos na ordem da API (do mais antigo ao mais novo), sem repetir nenhum. */
  events = $state.raw<HistoryItem[]>([]);
  /** `null` quando não há mais páginas. */
  nextOffset = $state<number | null>(null);
  /** A primeira página já respondeu (distingue "carregando" de "documento sem histórico"). */
  eventsLoaded = $state(false);
  loadingEvents = $state(false);
  /** Resultado vigente; segue visível mesmo com um job mais novo falho (FR-018). */
  current = $state.raw<CurrentResult | null>(null);
  currentLoaded = $state(false);
  partErrors = $state<HistoryPartErrors>(noPartErrors());
  /** Resumo de cada job conhecido (A3); id que a API não devolveu fica de fora. */
  readonly summaries = new SvelteMap<number, JobSummary>();
  readonly details = new SvelteMap<number, JobDetailEntry>();

  private generation = 0;
  private readonly seenEvents = new Set<number>();
  private readonly summaryRequested = new Set<number>();

  constructor(private readonly client: HistoryClient = api) {}

  /** `job_id` distintos dos eventos carregados e do resultado vigente, do mais novo ao mais antigo (L-1). */
  get jobIds(): number[] {
    const ids = new Set<number>();
    for (const event of this.events) if (event.jobId !== null) ids.add(event.jobId);
    if (this.current !== null) ids.add(this.current.jobId);
    return [...ids].sort((a, b) => b - a);
  }

  /** Seleciona um documento: descarta tudo do anterior e carrega a primeira página e o resultado vigente. */
  select(documentId: number): void {
    this.clear();
    this.documentId = documentId;
    void this.loadFirstPage(documentId, this.generation);
    void this.loadResult(documentId, this.generation);
  }

  /** Sai do histórico (outro documento sem seleção, troca de projeto ou de aba). */
  clear(): void {
    this.generation += 1;
    this.documentId = null;
    this.events = [];
    this.nextOffset = null;
    this.eventsLoaded = false;
    this.loadingEvents = false;
    this.current = null;
    this.currentLoaded = false;
    this.partErrors = noPartErrors();
    this.summaries.clear();
    this.details.clear();
    this.seenEvents.clear();
    this.summaryRequested.clear();
  }

  /** Recarrega primeira página e resultado (após tentar de novo/reprocessar); o que já está na tela fica até chegar o novo. */
  reload(): void {
    const documentId = this.documentId;
    if (documentId === null) return;
    this.generation += 1;
    this.details.clear();
    this.summaries.clear();
    this.summaryRequested.clear();
    void this.loadFirstPage(documentId, this.generation);
    void this.loadResult(documentId, this.generation);
  }

  /** "Carregar mais": a página seguinte por `nextOffset`, sem repetir nem pular eventos (FR-014). */
  async loadMore(): Promise<void> {
    const documentId = this.documentId;
    const offset = this.nextOffset;
    if (documentId === null || offset === null || this.loadingEvents) return;
    const generation = this.generation;
    this.loadingEvents = true;
    try {
      const page = await this.client.getDocumentHistory(documentId, offset);
      if (generation !== this.generation) return;
      this.appendEvents(page.events);
      this.nextOffset = page.nextOffset;
      this.partErrors = { ...this.partErrors, events: null };
      void this.loadSummaries(generation);
    } catch (raw) {
      if (generation !== this.generation) return;
      this.partErrors = { ...this.partErrors, events: asAppError(raw) };
    } finally {
      if (generation === this.generation) this.loadingEvents = false;
    }
  }

  /** Detalhes (job + tentativas) de um job, sob demanda; um job já carregado ou em carga não repete o pedido. */
  async loadJob(jobId: number): Promise<void> {
    const known = this.details.get(jobId);
    if (known !== undefined && known.state !== "error") return;
    const generation = this.generation;
    this.details.set(jobId, { state: "loading" });
    try {
      const details = await this.client.getJobDetails(jobId);
      if (generation === this.generation) this.details.set(jobId, { state: "ready", details });
    } catch (raw) {
      if (generation === this.generation) this.details.set(jobId, { state: "error", error: asAppError(raw) });
    }
  }

  private appendEvents(incoming: HistoryItem[]): void {
    const fresh = incoming.filter((event) => !this.seenEvents.has(event.id));
    for (const event of fresh) this.seenEvents.add(event.id);
    if (fresh.length > 0) this.events = [...this.events, ...fresh];
  }

  private async loadFirstPage(documentId: number, generation: number): Promise<void> {
    this.loadingEvents = true;
    try {
      const page = await this.client.getDocumentHistory(documentId, 0);
      if (generation !== this.generation) return;
      this.seenEvents.clear();
      this.events = [];
      this.appendEvents(page.events);
      this.nextOffset = page.nextOffset;
      this.eventsLoaded = true;
      this.partErrors = { ...this.partErrors, events: null };
      void this.loadSummaries(generation);
    } catch (raw) {
      if (generation !== this.generation) return;
      this.eventsLoaded = true;
      this.partErrors = { ...this.partErrors, events: asAppError(raw) };
    } finally {
      if (generation === this.generation) this.loadingEvents = false;
    }
  }

  /** Resultado vigente (A6); `404 no_result` chega como `null`. Em falha, o valor anterior é mantido (FR-018). */
  private async loadResult(documentId: number, generation: number): Promise<void> {
    try {
      const outcome = await this.client.getDocumentResult(documentId);
      if (generation !== this.generation) return;
      this.current = outcome.result;
      this.currentLoaded = true;
      this.partErrors = { ...this.partErrors, result: null };
      void this.loadSummaries(generation);
    } catch (raw) {
      if (generation !== this.generation) return;
      this.currentLoaded = true;
      this.partErrors = { ...this.partErrors, result: asAppError(raw) };
    }
  }

  /** Resumo (status, motor pedido, datas, erro) dos jobs ainda sem resumo, em lotes de até 50 ids. */
  private async loadSummaries(generation: number): Promise<void> {
    const wanted = this.jobIds.filter((id) => !this.summaryRequested.has(id));
    for (const id of wanted) this.summaryRequested.add(id);
    for (let i = 0; i < wanted.length; i += JOB_IDS_PER_CALL) {
      const ids = wanted.slice(i, i + JOB_IDS_PER_CALL);
      try {
        const jobs = await this.client.getJobs(ids);
        if (generation !== this.generation) return;
        for (const job of jobs) this.summaries.set(job.id, job);
        this.partErrors = { ...this.partErrors, jobs: null };
      } catch (raw) {
        if (generation !== this.generation) return;
        for (const id of ids) this.summaryRequested.delete(id);
        this.partErrors = { ...this.partErrors, jobs: asAppError(raw) };
        return;
      }
    }
  }
}

export const historyState = new HistoryStore();

// ---- Exportação do projeto (data-model.md §3 ExportState; FR-026..FR-028) ----

export interface ExportClient {
  exportProjectMarkdown(projectId: number): Promise<ExportOutcome>;
}

export class ExportStore {
  /** Há uma exportação iniciada pelo app em andamento: a ação fica desabilitada (FR-028). */
  running = $state(false);
  /** Resultado da última exportação do projeto exibido; `saved: false` é diálogo cancelado (sem mensagem). */
  lastOutcome = $state.raw<ExportOutcome | null>(null);
  error = $state<AppError | null>(null);

  private generation = 0;

  constructor(private readonly client: ExportClient = api) {}

  /** Troca de projeto: o resultado e o erro da exportação anterior não aparecem no novo (FR-009). */
  reset(): void {
    this.generation += 1;
    this.lastOutcome = null;
    this.error = null;
  }

  async start(projectId: number): Promise<void> {
    if (this.running) return;
    const generation = this.generation;
    this.running = true;
    this.lastOutcome = null;
    this.error = null;
    try {
      const outcome = await this.client.exportProjectMarkdown(projectId);
      if (generation === this.generation) this.lastOutcome = outcome;
    } catch (raw) {
      if (generation === this.generation) this.error = asAppError(raw);
    } finally {
      this.running = false;
    }
  }
}

export const exportState = new ExportStore();
