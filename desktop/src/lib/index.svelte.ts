// Estado reativo da seção "Índice" de um projeto (desktop-index, data-model.md `IndexSectionState`; FR-017, FR-018,
// FR-020, FR-027; research Decision 10). Lê o status e a amostra pelo núcleo, mostra os números como a API os devolveu e
// deriva a fase só de campos dela, sem recalcular contagens (FR-016). Com pedido em curso e a aba visível consulta a cada
// 2 s `[PROPOSTA]`, com prazo de leitura de 5 s e guarda de geração (`ticket`) para descartar respostas atrasadas. Falha de
// consulta marca "sem resposta" e mantém o último valor sem apresentá-lo como atual.

import * as api from "./api";
import { describeIndexError, isIndexProjectGone, isNoSample, isSampleChanged, shouldReloadAfter, type IndexErrorContext } from "./index-errors";
import type { AppError, IndexPhase, IndexStatus, SampleResult } from "./types";

/** Intervalo de consulta com pedido em curso `[PROPOSTA]` (FR-018: mudança refletida em até 5 s). */
export const INDEX_POLL_MS = 2000;
/** Prazo de uma leitura: passado dele, a consulta conta como "sem resposta". */
export const INDEX_READ_TIMEOUT_MS = 5000;

export interface IndexApi {
  getIndexStatus(projectId: number): Promise<IndexStatus>;
  getIndexSample(projectId: number): Promise<SampleResult>;
}

/** `"none"` = 404 (nenhuma amostra pedida); `null` = ainda não lida. */
export type SampleState = SampleResult | "none" | null;

export interface PhaseInput {
  /** Projeto não gravável (arquivado). */
  archived: boolean;
  status: IndexStatus | null;
  sample: SampleState;
}

/**
 * Fase do índice, só de campos da API (data-model.md): `archived` primeiro; `noEligible` com `counts.eligible = 0`;
 * `sampleRunning`/`fullLoadRunning` por `current_request.kind`; `complete` com `full_load_confirmed_at` e sem pedido em
 * curso; `fullLoadReady` com amostra concluída e carga ainda não confirmada; `sampleReady` nos demais casos. Um pedido de
 * outro tipo (nova tentativa, indexação automática, documento) não muda a fase: ela segue o estado da amostra e da carga.
 */
export function deriveIndexPhase(input: PhaseInput): IndexPhase {
  const { archived, status, sample } = input;
  if (archived) return "archived";
  if (status === null || status.counts.eligible === 0) return "noEligible";
  const request = status.currentRequest;
  if (request !== null && request.kind === "sample") return "sampleRunning";
  if (request !== null && request.kind === "full_load") return "fullLoadRunning";
  if (status.fullLoadConfirmedAt !== null) return "complete";
  if (sample !== null && sample !== "none" && sample.finished) return "fullLoadReady";
  return "sampleReady";
}

export interface IndexStoreOptions {
  client?: IndexApi;
  /** Chamado quando o núcleo responde 404 de projeto: o projeto deixou de existir. */
  onGone?: () => void;
  now?: () => Date;
}

export type ActionResult<T> = { ok: true; value: T } | { ok: false; error: AppError };

function withTimeout<T>(promise: Promise<T>, ms: number): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const timer = setTimeout(() => reject(new Error("timeout")), ms);
    promise.then(
      (value) => {
        clearTimeout(timer);
        resolve(value);
      },
      (error: unknown) => {
        clearTimeout(timer);
        reject(error);
      },
    );
  });
}

function asAppError(raw: unknown): AppError {
  if (typeof raw === "object" && raw !== null && "code" in raw) return raw as AppError;
  // Prazo estourado (ou qualquer falha sem código): o núcleo não respondeu a tempo.
  return { code: "apiUnavailable", detail: null };
}

export class IndexStore {
  status = $state<IndexStatus | null>(null);
  lastOkAt = $state<Date | null>(null);
  /** Última consulta falhou: o valor antigo (se houver) não é o atual (FR-018). */
  noResponse = $state(false);
  sample = $state<SampleState>(null);
  error = $state<string | null>(null);
  busy = $state(false);
  /** Guarda de geração: respostas de leituras anteriores à última são descartadas. */
  ticket = $state(0);
  archived = $state(false);
  projectId = $state<number | null>(null);

  private visible = false;
  private timer: ReturnType<typeof setTimeout> | null = null;
  private readonly client: IndexApi;
  private readonly onGone: (() => void) | undefined;
  private readonly now: () => Date;

  constructor(options: IndexStoreOptions = {}) {
    this.client = options.client ?? api;
    this.onGone = options.onGone;
    this.now = options.now ?? (() => new Date());
  }

  get phase(): IndexPhase {
    return deriveIndexPhase({ archived: this.archived, status: this.status, sample: this.sample });
  }

  /** Há pedido de indexação em curso segundo o último status lido. */
  get requestRunning(): boolean {
    return this.status?.currentRequest != null;
  }

  /** Abre a seção de um projeto: zera o estado, invalida leituras em voo e lê uma vez. */
  async open(projectId: number, archived: boolean): Promise<void> {
    this.reset();
    this.projectId = projectId;
    this.archived = archived;
    await this.refresh();
  }

  /** Fecha a seção (troca de projeto, saída da aba): para a consulta e descarta o que estiver em voo. */
  close(): void {
    this.clearTimer();
    this.reset();
  }

  setArchived(archived: boolean): void {
    this.archived = archived;
  }

  /**
   * A aba "Índice" está selecionada com o painel aberto? Só então há consulta periódica. Ao ficar visível, lê na hora
   * (sem pedido em curso, a leitura é ao abrir e depois de cada ação).
   */
  async setVisible(visible: boolean): Promise<void> {
    if (visible === this.visible) return;
    this.visible = visible;
    if (!visible) {
      this.clearTimer();
      return;
    }
    if (this.projectId !== null) await this.refresh();
  }

  /** Uma leitura de status e, com status 200, da amostra do mesmo ciclo. Nunca lança. */
  async refresh(): Promise<void> {
    const projectId = this.projectId;
    if (projectId === null) return;
    const mine = ++this.ticket;
    this.clearTimer();
    let status: IndexStatus;
    try {
      status = await withTimeout(this.client.getIndexStatus(projectId), INDEX_READ_TIMEOUT_MS);
    } catch (raw) {
      if (mine !== this.ticket) return;
      this.failRead(asAppError(raw));
      return;
    }
    if (mine !== this.ticket) return;
    // O status respondeu 200 neste ciclo: só agora a amostra é lida (index-api-usage.md, "GET .../index/sample").
    let sample: SampleState = this.sample;
    let sampleError: AppError | null = null;
    try {
      sample = await withTimeout(this.client.getIndexSample(projectId), INDEX_READ_TIMEOUT_MS);
    } catch (raw) {
      const error = asAppError(raw);
      if (isNoSample(error)) sample = "none";
      else sampleError = error;
    }
    if (mine !== this.ticket) return;
    if (sampleError !== null) {
      this.failRead(sampleError);
      return;
    }
    this.status = status;
    this.sample = sample;
    this.lastOkAt = this.now();
    this.noResponse = false;
    this.error = null;
    this.schedule();
  }

  /**
   * Executa uma ação de escrita (pedido de amostra, carga completa, nova tentativa, opção automática). Uma de cada vez;
   * ao fim lê o status de novo. Erro de estado (409) e troca de amostra (422 em `full-load`) também recarregam.
   */
  async perform<T>(action: () => Promise<T>, context: IndexErrorContext = "generic"): Promise<ActionResult<T>> {
    if (this.busy) return { ok: false, error: { code: "operationInProgress", detail: null } };
    this.busy = true;
    this.error = null;
    try {
      const value = await action();
      await this.refresh();
      return { ok: true, value };
    } catch (raw) {
      const error = asAppError(raw);
      if (isIndexProjectGone(error)) {
        this.handleGone();
      } else {
        this.error = describeIndexError(error, { context });
        if (shouldReloadAfter(error) || isSampleChanged(error, context)) {
          const message = this.error;
          await this.refresh();
          // A leitura bem-sucedida limpa o erro; o motivo da recusa continua visível.
          if (this.error === null) this.error = message;
        }
      }
      return { ok: false, error };
    } finally {
      this.busy = false;
    }
  }

  /** Aplica o status devolvido por uma ação que o traz no corpo (`PATCH .../index/settings`, FR-030). */
  applyStatus(status: IndexStatus): void {
    this.status = status;
    this.lastOkAt = this.now();
    this.noResponse = false;
  }

  dismissError(): void {
    this.error = null;
  }

  private failRead(error: AppError): void {
    if (isIndexProjectGone(error)) {
      this.handleGone();
      return;
    }
    // O último valor fica, mas deixa de ser apresentado como atual; a consulta tenta de novo no ciclo seguinte.
    this.noResponse = true;
    this.error = describeIndexError(error);
    this.schedule();
  }

  private handleGone(): void {
    this.clearTimer();
    this.onGone?.();
  }

  private reset(): void {
    this.ticket += 1;
    this.status = null;
    this.lastOkAt = null;
    this.noResponse = false;
    this.sample = null;
    this.error = null;
    this.busy = false;
    this.projectId = null;
    this.archived = false;
  }

  private clearTimer(): void {
    if (this.timer !== null) clearTimeout(this.timer);
    this.timer = null;
  }

  /** Só há laço com a aba visível e um pedido em curso (o último conhecido, também quando a leitura falhou). */
  private schedule(): void {
    this.clearTimer();
    if (!this.visible || this.projectId === null || !this.requestRunning) return;
    this.timer = setTimeout(() => void this.refresh(), INDEX_POLL_MS);
  }
}
