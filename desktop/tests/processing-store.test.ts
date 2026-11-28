// Tarefa 4.3.7: store do monitor da fila. Cliente e relógio falsos: o teste dispara quadros de animação, esperas e
// respostas na ordem que quer, sem rede e sem temporizador real.

import { describe, expect, it, vi } from "vitest";
import {
  CONSUMER_POLL_MS,
  ExportStore,
  FINISHED_LIMIT,
  HistoryStore,
  PAGE_SIZE,
  ProcessingStore,
  type ExportClient,
  type HistoryClient,
  RETRY_DELAYS_MS,
  type ProcessingClient,
  type Scheduler,
} from "../src/lib/processing.svelte";
import type {
  ActiveDocument,
  ConsumerHealth,
  CurrentResult,
  ExportOutcome,
  HistoryItem,
  HistoryPage,
  JobDetails,
  JobSummary,
  LiveBatch,
  LiveItem,
  ProcessingSnapshot,
  StreamEnd,
} from "../src/lib/processing-types";
import type { AppError } from "../src/lib/types";

const settle = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

function fakeScheduler() {
  const frames: Array<() => void> = [];
  const delays: Array<{ callback: () => void; ms: number; cancelled: boolean }> = [];
  const scheduler: Scheduler = {
    frame(callback) {
      frames.push(callback);
      return () => {
        const index = frames.indexOf(callback);
        if (index >= 0) frames.splice(index, 1);
      };
    },
    delay(callback, ms) {
      const entry = { callback, ms, cancelled: false };
      delays.push(entry);
      return () => {
        entry.cancelled = true;
      };
    },
  };
  return {
    scheduler,
    frames,
    delays,
    runFrame() {
      const pending = frames.splice(0);
      for (const callback of pending) callback();
    },
    /** Espera pendente (não cancelada) com o prazo pedido. */
    pendingDelays: (ms: number) => delays.filter((d) => !d.cancelled && d.ms === ms),
    /** Dispara a espera pendente mais recente (a reconexão, criada por último). */
    runLast() {
      const entry = [...delays].reverse().find((d) => !d.cancelled);
      if (entry === undefined) throw new Error("sem espera pendente");
      entry.cancelled = true;
      entry.callback();
    },
    runDelay(ms: number) {
      const entry = delays.find((d) => !d.cancelled && d.ms === ms);
      if (entry === undefined) throw new Error(`sem espera de ${ms} ms`);
      entry.cancelled = true;
      entry.callback();
    },
  };
}

interface OpenCall {
  projectId: number;
  onBatch: (batch: LiveBatch) => void;
  resolve: (end: StreamEnd) => void;
  reject: (error: AppError) => void;
}

function apiError(status: number, code: string): AppError {
  return { code: "apiError", detail: null, api: { status, code, message: `${code} da API` } };
}

const doc = (documentId: number, jobId: number | null, status = "running"): ActiveDocument => ({
  documentId,
  name: `doc-${documentId}.pdf`,
  status,
  latestJobId: jobId,
  latestJobRequestedAt: "2026-11-28T10:00:00Z",
});

const job = (id: number, documentId: number, status = "running", engine = "auto"): JobSummary => ({
  id,
  documentId,
  requestedEngine: engine,
  status,
  requestedAt: "2026-11-28T10:00:00Z",
  startedAt: null,
  finishedAt: null,
  errorSummary: null,
});

function setup(initial: ActiveDocument[] = []) {
  const clock = fakeScheduler();
  const opens: OpenCall[] = [];
  const state = {
    active: initial,
    jobs: new Map<number, JobSummary>(),
    health: { consumerConnected: true, publisherConnected: true } as ConsumerHealth,
    snapshotError: null as AppError | null,
    cancelResult: null as JobSummary | AppError | null,
  };
  const client = {
    getProcessingSnapshot: vi.fn(async (projectId: number): Promise<ProcessingSnapshot> => {
      if (state.snapshotError !== null) throw state.snapshotError;
      return { projectId, active: state.active, activeCount: state.active.length, hasAnyResult: false };
    }),
    getJobs: vi.fn(async (ids: number[]) => ids.flatMap((id) => (state.jobs.has(id) ? [state.jobs.get(id)!] : []))),
    cancelJob: vi.fn(async (jobId: number): Promise<JobSummary> => {
      const result = state.cancelResult;
      if (result === null) return job(jobId, 0, "cancelled");
      if ("code" in result) throw result;
      return result;
    }),
    getConsumerStatus: vi.fn(async () => state.health),
    openProjectEvents: vi.fn(
      (projectId: number, onBatch: (batch: LiveBatch) => void) =>
        new Promise<StreamEnd>((resolve, reject) => {
          opens.push({ projectId, onBatch, resolve, reject });
        }),
    ),
    closeProjectEvents: vi.fn(async () => true),
  } satisfies ProcessingClient;
  const store = new ProcessingStore(client, clock.scheduler);
  return { store, client, clock, opens, state };
}

const progress = (jobId: number, documentId: number, message: string, attempt = 1): LiveItem => ({
  kind: "progress",
  jobId,
  documentId,
  attempt,
  message,
});
const jobState = (jobId: number, documentId: number, status: string, message = ""): LiveItem => ({
  kind: "jobState",
  jobId,
  documentId,
  attempt: null,
  status,
  message,
});
const batch = (projectId: number, events: LiveItem[], generation = 1): LiveBatch => ({
  projectId,
  generation,
  events,
});

describe("abertura e consulta de documentos (FR-005, FR-006, FR-010)", () => {
  it("abre o fluxo, consulta os documentos e pede o motor dos jobs exibidos", async () => {
    const { store, client, opens, state } = setup([doc(1, 11, "running"), doc(2, 12, "pending")]);
    state.jobs.set(11, job(11, 1, "running", "docling"));
    state.jobs.set(12, job(12, 2, "pending", "mineru"));
    store.open(7);
    await settle();
    expect(opens).toHaveLength(1);
    expect(opens[0].projectId).toBe(7);
    expect(client.getProcessingSnapshot).toHaveBeenCalledWith(7);
    expect(store.loaded).toBe(true);
    expect(store.stream).toBe("live");
    expect(store.visibleRows.map((r) => [r.documentId, r.name, r.status, r.requestedEngine])).toEqual([
      [1, "doc-1.pdf", "running", "docling"],
      [2, "doc-2.pdf", "pending", "mineru"],
    ]);
    expect(client.getJobs).toHaveBeenCalledWith([11, 12]);
  });

  it("projeto sem job ativo fica carregado e vazio", async () => {
    const { store } = setup([]);
    store.open(1);
    await settle();
    expect(store.loaded).toBe(true);
    expect(store.rows.size).toBe(0);
  });
});

describe("lotes por quadro de animação (FR-006, FR-033)", () => {
  it("rajada de eventos só é aplicada no quadro e cada evento atualiza só o próprio documento", async () => {
    const { store, clock, opens } = setup([doc(1, 11), doc(2, 12), doc(3, 13)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [progress(11, 1, "lendo página 3", 2), progress(12, 2, "convertendo")]));
    opens[0].onBatch(batch(7, [progress(13, 3, "iniciando"), progress(11, 1, "lendo página 4", 2)]));
    expect(store.rows.get(1)?.lastMessage).toBeNull();
    expect(clock.frames).toHaveLength(1);
    clock.runFrame();
    expect(store.rows.get(1)).toMatchObject({ lastMessage: "lendo página 4", attempt: 2 });
    expect(store.rows.get(2)?.lastMessage).toBe("convertendo");
    expect(store.rows.get(3)?.lastMessage).toBe("iniciando");
  });

  it("rajada de finais não perde o estado final de nenhum documento", async () => {
    const docs = Array.from({ length: 120 }, (_, i) => doc(i + 1, 1000 + i));
    const { store, clock, opens } = setup(docs);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, docs.map((d, i) => jobState(1000 + i, d.documentId, i % 2 === 0 ? "succeeded" : "failed"))));
    clock.runFrame();
    expect(store.rows.size).toBe(0);
    expect(store.finishedCounts).toEqual({ succeeded: 60, failed: 60, cancelled: 0 });
    expect(store.finished).toHaveLength(120);
  });

  it("aviso (`warning`) aparece junto da linha e o job continua em processamento", async () => {
    const { store, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [{ kind: "warning", jobId: 11, documentId: 1, attempt: 1, message: "tabela <b>solta</b>" }]));
    clock.runFrame();
    expect(store.rows.get(1)?.warnings).toEqual(["tabela <b>solta</b>"]);
    expect(store.rows.get(1)?.status).toBe("running");
  });

  it("descarta o lote de outro projeto e o de outra geração do núcleo", async () => {
    const { store, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [progress(11, 1, "primeiro")], 5));
    opens[0].onBatch(batch(99, [progress(11, 1, "de outro projeto")], 5));
    opens[0].onBatch(batch(7, [progress(11, 1, "geração antiga")], 4));
    clock.runFrame();
    expect(store.rows.get(1)?.lastMessage).toBe("primeiro");
  });
});

describe("guarda de final por job (FR-013, research Decision 10)", () => {
  it("evento tardio não reabre job final e a consulta também não", async () => {
    const { store, clock, opens, state } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [jobState(11, 1, "succeeded", "pronto")]));
    clock.runFrame();
    expect(store.rows.size).toBe(0);
    expect(store.finished.map((r) => [r.documentId, r.status, r.lastMessage])).toEqual([[1, "succeeded", "pronto"]]);
    opens[0].onBatch(batch(7, [jobState(11, 1, "running"), progress(11, 1, "atrasado")]));
    clock.runFrame();
    expect(store.rows.size).toBe(0);
    state.active = [doc(1, 11, "running")];
    await store.refresh();
    expect(store.rows.size).toBe(0);
    expect(store.finishedCounts.succeeded).toBe(1);
  });

  it("final fora de ordem (final antes do `running`) mantém o final", async () => {
    const { store, clock, opens } = setup([doc(1, 11, "pending")]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [jobState(11, 1, "failed", "erro"), jobState(11, 1, "running")]));
    clock.runFrame();
    expect(store.rows.size).toBe(0);
    expect(store.finished[0].status).toBe("failed");
  });

  it("job novo do mesmo documento substitui a linha e zera tentativa, mensagem e avisos", async () => {
    const { store, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [progress(11, 1, "velho", 3)]));
    clock.runFrame();
    opens[0].onBatch(batch(7, [jobState(11, 1, "failed"), jobState(12, 1, "pending", "na fila")]));
    clock.runFrame();
    expect(store.rows.get(1)).toMatchObject({ jobId: 12, status: "pending", lastMessage: "na fila", attempt: null, warnings: [] });
    expect(store.finished.map((r) => r.jobId)).toEqual([11]);
    // Evento tardio do job antigo (não final) não derruba a linha do job novo.
    opens[0].onBatch(batch(7, [progress(11, 1, "tardio")]));
    clock.runFrame();
    expect(store.rows.get(1)?.jobId).toBe(12);
  });

  it("mensagem do final que chegou depois do cancelamento é aproveitada se faltava", async () => {
    const { store, clock, opens, state } = setup([doc(1, 11)]);
    state.cancelResult = job(11, 1, "cancelled");
    store.open(7);
    await settle();
    await store.cancel(1);
    expect(store.finished[0]).toMatchObject({ status: "cancelled", lastMessage: null });
    opens[0].onBatch(batch(7, [jobState(11, 1, "cancelled", "cancelado pela pessoa")]));
    clock.runFrame();
    expect(store.finished[0].lastMessage).toBe("cancelado pela pessoa");
    expect(store.finishedCounts.cancelled).toBe(1);
  });

  it("linha que a consulta não lista mais é resolvida por `get_jobs` e vira finalizado", async () => {
    const { store, state } = setup([doc(1, 11), doc(2, 12)]);
    store.open(7);
    await settle();
    state.active = [doc(2, 12)];
    state.jobs.set(11, job(11, 1, "succeeded"));
    await store.refresh();
    await settle();
    expect([...store.rows.keys()]).toEqual([2]);
    expect(store.finished.map((r) => [r.documentId, r.status])).toEqual([[1, "succeeded"]]);
  });

  it("o que chegou ao vivo depois do pedido da consulta prevalece sobre a resposta", async () => {
    const { store, client, clock, opens } = setup([doc(5, 20, "pending")]);
    store.open(7);
    await settle();
    let release: (snapshot: ProcessingSnapshot) => void = () => undefined;
    client.getProcessingSnapshot.mockImplementationOnce(
      () => new Promise<ProcessingSnapshot>((resolve) => (release = resolve)),
    );
    const pending = store.refresh();
    opens[0].onBatch(batch(7, [progress(20, 5, "mais novo que a resposta", 2)]));
    clock.runFrame();
    release({ projectId: 7, active: [doc(5, 20, "pending")], activeCount: 1, hasAnyResult: false });
    await pending;
    expect(store.rows.get(5)).toMatchObject({ jobId: 20, lastMessage: "mais novo que a resposta", attempt: 2 });
  });
});

describe("reconexão (FR-008, research Decision 4)", () => {
  it("fim do fluxo mostra 'interrompido', espera 1, 2, 4, 5, 5 s e reconsulta ao reconectar", async () => {
    const { store, client, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    expect(client.getProcessingSnapshot).toHaveBeenCalledTimes(1);
    const waits: number[] = [];
    for (let i = 0; i < 5; i += 1) {
      opens[i].resolve({ reason: "closed", generation: i + 1 });
      await settle();
      expect(store.stream).toBe("interrupted");
      waits.push(store.retryDelayMs);
      clock.runLast();
      await settle();
      expect(opens).toHaveLength(i + 2);
    }
    expect(waits).toEqual([1000, 2000, 4000, 5000, 5000]);
    expect(RETRY_DELAYS_MS).toEqual([1000, 2000, 4000, 5000]);
    expect(client.getProcessingSnapshot).toHaveBeenCalledTimes(6);
    expect(store.stream).toBe("live");
  });

  it("lote recebido zera a espera crescente", async () => {
    const { store, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].resolve({ reason: "readTimeout", generation: 1 });
    await settle();
    clock.runDelay(1000);
    await settle();
    opens[1].resolve({ reason: "closed", generation: 2 });
    await settle();
    expect(store.retryDelayMs).toBe(2000);
    clock.runDelay(2000);
    await settle();
    opens[2].onBatch(batch(7, [progress(11, 1, "voltou")], 3));
    opens[2].resolve({ reason: "closed", generation: 3 });
    await settle();
    expect(store.retryDelayMs).toBe(1000);
  });

  it("404 na abertura leva a 'gone' sem nova tentativa e sem consulta do consumidor", async () => {
    const { store, clock, opens } = setup([]);
    store.open(7);
    await settle();
    opens[0].reject(apiError(404, "not_found"));
    await settle();
    expect(store.stream).toBe("gone");
    expect(clock.pendingDelays(1000)).toHaveLength(0);
    expect(clock.pendingDelays(CONSUMER_POLL_MS)).toHaveLength(0);
    expect(opens).toHaveLength(1);
  });

  it("404 na consulta de documentos também leva a 'gone'", async () => {
    const { store, state } = setup([]);
    state.snapshotError = apiError(404, "not_found");
    store.open(7);
    await settle();
    expect(store.stream).toBe("gone");
    expect(store.loadError?.code).toBe("apiError");
  });

  it("503 leva a 'refused', sem reconexão automática; 'Tentar de novo' reabre", async () => {
    const { store, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].reject(apiError(503, "too_many_streams"));
    await settle();
    expect(store.stream).toBe("refused");
    expect(store.streamError?.api?.code).toBe("too_many_streams");
    expect(clock.pendingDelays(1000)).toHaveLength(0);
    store.retryStream();
    await settle();
    expect(opens).toHaveLength(2);
    expect(store.stream).toBe("live");
    expect(store.streamError).toBeNull();
  });

  it("API fora do ar na abertura conta como interrupção e tenta de novo", async () => {
    const { store, clock, opens } = setup([]);
    store.open(7);
    await settle();
    opens[0].reject({ code: "apiUnavailable", detail: null });
    await settle();
    expect(store.stream).toBe("interrupted");
    expect(clock.pendingDelays(1000)).toHaveLength(1);
  });
});

describe("troca de projeto (FR-009)", () => {
  it("fecha o fluxo, limpa tudo e descarta respostas e lotes do projeto anterior", async () => {
    const { store, client, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, [progress(11, 1, "de A")]));
    store.open(8);
    expect(store.projectId).toBe(8);
    expect(store.rows.size).toBe(0);
    expect(store.finished).toHaveLength(0);
    clock.runFrame();
    opens[0].onBatch(batch(7, [progress(11, 1, "atrasado de A")]));
    opens[0].resolve({ reason: "superseded", generation: 1 });
    await settle();
    expect(opens).toHaveLength(2);
    expect(opens[1].projectId).toBe(8);
    expect(store.stream).toBe("live");
    expect([...store.rows.values()].every((r) => r.lastMessage === null)).toBe(true);
    expect(clock.pendingDelays(1000)).toHaveLength(0);
    expect(client.closeProjectEvents).not.toHaveBeenCalled();
  });

  it("resposta de consulta do projeto anterior não entra no novo", async () => {
    const { store, client } = setup([]);
    let release: (snapshot: ProcessingSnapshot) => void = () => undefined;
    client.getProcessingSnapshot.mockImplementationOnce(
      () => new Promise<ProcessingSnapshot>((resolve) => (release = resolve)),
    );
    store.open(7);
    store.open(8);
    release({ projectId: 7, active: [doc(1, 11)], activeCount: 1, hasAnyResult: true });
    await settle();
    expect(store.rows.size).toBe(0);
    expect(store.hasAnyResult).toBe(false);
  });

  it("close encerra o fluxo no núcleo, para as esperas e deixa o estado ocioso", async () => {
    const { store, client, clock, opens } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    opens[0].resolve({ reason: "closed", generation: 1 });
    await settle();
    expect(clock.pendingDelays(1000)).toHaveLength(1);
    store.close();
    expect(client.closeProjectEvents).toHaveBeenCalledTimes(1);
    expect(store.stream).toBe("idle");
    expect(store.projectId).toBeNull();
    expect(clock.pendingDelays(1000)).toHaveLength(0);
    expect(clock.pendingDelays(CONSUMER_POLL_MS)).toHaveLength(0);
  });
});

describe("estado do consumidor (FR-011, research Decision 11)", () => {
  it("avisa quando o consumidor ou a publicadora caem e remove o aviso quando voltam", async () => {
    const { store, clock, state } = setup([]);
    store.open(7);
    await settle();
    expect(store.consumerWarning).toBe(false);
    state.health = { consumerConnected: false, publisherConnected: true };
    clock.runDelay(CONSUMER_POLL_MS);
    await settle();
    expect(store.consumerWarning).toBe(true);
    state.health = { consumerConnected: true, publisherConnected: false };
    clock.runDelay(CONSUMER_POLL_MS);
    await settle();
    expect(store.consumerWarning).toBe(true);
    state.health = { consumerConnected: true, publisherConnected: true };
    clock.runDelay(CONSUMER_POLL_MS);
    await settle();
    expect(store.consumerWarning).toBe(false);
  });

  it("leitura que falha mantém o aviso anterior e a consulta continua", async () => {
    const { store, client, clock, state } = setup([]);
    state.health = { consumerConnected: false, publisherConnected: true };
    store.open(7);
    await settle();
    expect(store.consumerWarning).toBe(true);
    client.getConsumerStatus.mockRejectedValueOnce({ code: "apiUnavailable", detail: null });
    clock.runDelay(CONSUMER_POLL_MS);
    await settle();
    expect(store.consumerWarning).toBe(true);
    expect(clock.pendingDelays(CONSUMER_POLL_MS)).toHaveLength(1);
  });
});

describe("paginação local e teto dos finalizados (research Decisions 9 e 17)", () => {
  it("mostra os ativos de 50 em 50 e pede o motor só das linhas exibidas", async () => {
    const docs = Array.from({ length: 120 }, (_, i) => doc(i + 1, 1000 + i));
    const { store, client, state } = setup(docs);
    for (const d of docs) state.jobs.set(d.latestJobId!, job(d.latestJobId!, d.documentId, "running", "docling"));
    store.open(7);
    await settle();
    expect(store.visibleRows).toHaveLength(PAGE_SIZE);
    expect(store.hiddenActiveCount).toBe(70);
    expect(client.getJobs).toHaveBeenCalledTimes(1);
    expect(client.getJobs.mock.calls[0][0]).toHaveLength(PAGE_SIZE);
    store.showMore();
    await settle();
    expect(store.visibleRows).toHaveLength(100);
    expect(client.getJobs).toHaveBeenCalledTimes(2);
    expect(store.visibleRows.every((r) => r.requestedEngine === "docling")).toBe(true);
  });

  it("guarda no máximo 200 finalizados, os mais recentes, e os contadores seguem contando", async () => {
    const total = FINISHED_LIMIT + 30;
    const docs = Array.from({ length: total }, (_, i) => doc(i + 1, 1000 + i));
    const { store, clock, opens } = setup(docs);
    store.open(7);
    await settle();
    opens[0].onBatch(batch(7, docs.map((d, i) => jobState(1000 + i, d.documentId, "succeeded"))));
    clock.runFrame();
    expect(store.finished).toHaveLength(FINISHED_LIMIT);
    expect(store.finished[0].jobId).toBe(1000 + total - 1);
    expect(store.finishedCounts.succeeded).toBe(total);
    expect(store.finishedTruncated).toBe(true);
    expect(store.visibleFinished).toHaveLength(PAGE_SIZE);
    expect(store.hiddenFinishedCount).toBe(FINISHED_LIMIT - PAGE_SIZE);
    store.showMoreFinished();
    expect(store.visibleFinished).toHaveLength(2 * PAGE_SIZE);
  });
});

describe("cancelamento (FR-012)", () => {
  it("cancela um job ativo, trava o segundo clique e finaliza como cancelado", async () => {
    const { store, client, state } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    let release: (value: JobSummary) => void = () => undefined;
    client.cancelJob.mockImplementationOnce(() => new Promise<JobSummary>((resolve) => (release = resolve)));
    const first = store.cancel(1);
    expect(store.rows.get(1)?.cancelPending).toBe(true);
    expect(await store.cancel(1)).toEqual({ ok: false, reason: "unavailable" });
    release(job(11, 1, "cancelled"));
    expect(await first).toEqual({ ok: true });
    expect(client.cancelJob).toHaveBeenCalledTimes(1);
    expect(store.rows.size).toBe(0);
    expect(store.finished[0]).toMatchObject({ documentId: 1, status: "cancelled" });
    void state;
  });

  it("409 devolve o erro, libera o botão e reconsulta os documentos", async () => {
    const { store, client, state } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    state.cancelResult = apiError(409, "invalid_transition");
    state.active = [];
    state.jobs.set(11, job(11, 1, "succeeded"));
    const before = client.getProcessingSnapshot.mock.calls.length;
    const outcome = await store.cancel(1);
    await settle();
    expect(outcome).toMatchObject({ ok: false, reason: "error", error: { code: "apiError" } });
    expect(client.getProcessingSnapshot.mock.calls.length).toBe(before + 1);
    expect(store.finished.map((r) => r.status)).toEqual(["succeeded"]);
  });

  it("não oferece cancelar documento que não está ativo", async () => {
    const { store, client } = setup([doc(1, 11)]);
    store.open(7);
    await settle();
    expect(await store.cancel(99)).toEqual({ ok: false, reason: "unavailable" });
    expect(client.cancelJob).not.toHaveBeenCalled();
  });
});

// ---- Tarefas 4.4.1-4.4.5: histórico por documento e exportação ----

const event = (id: number, jobId: number | null, eventType = "job_started"): HistoryItem => ({
  id,
  jobId,
  eventType,
  occurredAt: "2026-11-28T10:00:00Z",
  message: `evento ${id}`,
});

const page = (events: HistoryItem[], offset: number, nextOffset: number | null): HistoryPage => ({
  events,
  offset,
  nextOffset,
});

const currentResult = (jobId: number): CurrentResult => ({
  jobId,
  engine: "docling",
  quality: null,
  warnings: ["aviso <b>1</b>"],
  createdAt: "2026-11-28T10:00:00Z",
  attempts: [],
});

function historySetup() {
  const state = {
    pages: new Map<number, HistoryPage>(),
    result: { result: null } as { result: CurrentResult | null },
    resultError: null as AppError | null,
    pageError: null as AppError | null,
    jobs: new Map<number, JobSummary>(),
  };
  const client = {
    getDocumentHistory: vi.fn(async (_documentId: number, offset: number): Promise<HistoryPage> => {
      if (state.pageError !== null) throw state.pageError;
      return state.pages.get(offset) ?? page([], offset, null);
    }),
    getDocumentResult: vi.fn(async () => {
      if (state.resultError !== null) throw state.resultError;
      return state.result;
    }),
    getJobs: vi.fn(async (ids: number[]) => ids.flatMap((id) => (state.jobs.has(id) ? [state.jobs.get(id)!] : []))),
    getJobDetails: vi.fn(
      async (jobId: number): Promise<JobDetails> => ({
        job: state.jobs.get(jobId) ?? job(jobId, 1, "failed"),
        attempts: [{ position: 1, engine: "docling", seconds: 12.34, quality: null, error: "falhou" }],
      }),
    ),
  } satisfies HistoryClient;
  return { store: new HistoryStore(client), client, state };
}

describe("histórico paginado (FR-014, FR-015)", () => {
  it("carrega a primeira página, 'Carregar mais' por nextOffset sem repetir nem pular eventos", async () => {
    const { store, client, state } = historySetup();
    state.pages.set(0, page([event(1, 10), event(2, 10)], 0, 2));
    // A segunda página repete o evento 2 (inserção entre as consultas): não pode aparecer duas vezes.
    state.pages.set(2, page([event(2, 10), event(3, 11)], 2, null));
    store.select(5);
    await settle();
    expect(store.events.map((e) => e.id)).toEqual([1, 2]);
    expect(store.nextOffset).toBe(2);
    expect(store.eventsLoaded).toBe(true);
    await store.loadMore();
    expect(client.getDocumentHistory).toHaveBeenLastCalledWith(5, 2);
    expect(store.events.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(store.nextOffset).toBeNull();
    await store.loadMore();
    expect(client.getDocumentHistory).toHaveBeenCalledTimes(2);
  });

  it("jobs saem dos job_id distintos dos eventos e do resultado vigente, e o resumo vem em lote", async () => {
    const { store, client, state } = historySetup();
    state.pages.set(0, page([event(1, 10), event(2, null), event(3, 12), event(4, 10)], 0, null));
    state.result = { result: currentResult(11) };
    state.jobs.set(10, job(10, 5, "failed"));
    state.jobs.set(11, job(11, 5, "succeeded"));
    state.jobs.set(12, job(12, 5, "failed"));
    store.select(5);
    await settle();
    expect(store.jobIds).toEqual([12, 11, 10]);
    expect([...store.summaries.keys()].sort()).toEqual([10, 11, 12]);
    expect(client.getJobs.mock.calls.flatMap((c) => c[0]).sort()).toEqual([10, 11, 12]);
  });

  it("detalhes do job só sob demanda, sem repetir o pedido; falha pode ser tentada de novo", async () => {
    const { store, client, state } = historySetup();
    state.pages.set(0, page([event(1, 10)], 0, null));
    store.select(5);
    await settle();
    expect(client.getJobDetails).not.toHaveBeenCalled();
    await Promise.all([store.loadJob(10), store.loadJob(10)]);
    expect(client.getJobDetails).toHaveBeenCalledTimes(1);
    const entry = store.details.get(10);
    expect(entry?.state === "ready" && entry.details.attempts[0].seconds).toBe(12.34);
    client.getJobDetails.mockRejectedValueOnce({ code: "apiUnavailable", detail: null });
    await store.loadJob(11);
    expect(store.details.get(11)?.state).toBe("error");
    await store.loadJob(11);
    expect(store.details.get(11)?.state).toBe("ready");
  });

  it("documento sem histórico fica carregado e vazio; trocar de documento descarta a resposta antiga", async () => {
    const { store, client, state } = historySetup();
    let release: (value: HistoryPage) => void = () => undefined;
    client.getDocumentHistory.mockImplementationOnce(() => new Promise<HistoryPage>((resolve) => (release = resolve)));
    store.select(5);
    state.pages.set(0, page([], 0, null));
    store.select(6);
    release(page([event(1, 10)], 0, null));
    await settle();
    expect(store.documentId).toBe(6);
    expect(store.events).toEqual([]);
    expect(store.eventsLoaded).toBe(true);
  });
});

describe("resultado vigente e falhas parciais (FR-018, FR-019)", () => {
  it("404 sem resultado chega como null e não é erro de tela", async () => {
    const { store, state } = historySetup();
    state.pages.set(0, page([event(1, 10)], 0, null));
    store.select(5);
    await settle();
    expect(store.current).toBeNull();
    expect(store.currentLoaded).toBe(true);
    expect(store.partErrors.result).toBeNull();
  });

  it("falha do histórico não esconde o resultado vigente, e a falha do resultado não esconde os eventos", async () => {
    const { store, state } = historySetup();
    state.pageError = { code: "apiUnavailable", detail: null };
    state.result = { result: currentResult(11) };
    store.select(5);
    await settle();
    expect(store.partErrors.events?.code).toBe("apiUnavailable");
    expect(store.current?.jobId).toBe(11);

    const other = historySetup();
    other.state.pages.set(0, page([event(1, 10)], 0, null));
    other.state.resultError = apiError(500, "internal");
    other.store.select(5);
    await settle();
    expect(other.store.partErrors.result?.code).toBe("apiError");
    expect(other.store.events).toHaveLength(1);
  });

  it("mantém o resultado vigente quando um job mais novo falhou e quando a releitura falha", async () => {
    const { store, state } = historySetup();
    state.pages.set(0, page([event(1, 10), event(2, 12)], 0, null));
    state.result = { result: currentResult(10) };
    state.jobs.set(10, job(10, 5, "succeeded"));
    state.jobs.set(12, job(12, 5, "failed"));
    store.select(5);
    await settle();
    expect(store.jobIds[0]).toBe(12);
    expect(store.summaries.get(12)?.status).toBe("failed");
    expect(store.current?.jobId).toBe(10);
    state.resultError = { code: "apiUnavailable", detail: null };
    store.reload();
    await settle();
    expect(store.current?.jobId).toBe(10);
    expect(store.partErrors.result).not.toBeNull();
  });

  it("falha no resumo dos jobs vira falha parcial e não esconde os eventos", async () => {
    const { store, client, state } = historySetup();
    state.pages.set(0, page([event(1, 10)], 0, null));
    client.getJobs.mockRejectedValueOnce({ code: "apiUnavailable", detail: null });
    store.select(5);
    await settle();
    expect(store.partErrors.jobs?.code).toBe("apiUnavailable");
    expect(store.events).toHaveLength(1);
  });
});

describe("exportação (FR-026, FR-028)", () => {
  function exportSetup() {
    let release: (value: ExportOutcome) => void = () => undefined;
    let fail: (error: unknown) => void = () => undefined;
    const client = {
      exportProjectMarkdown: vi.fn(
        () =>
          new Promise<ExportOutcome>((resolve, reject) => {
            release = resolve;
            fail = reject;
          }),
      ),
    } satisfies ExportClient;
    return { store: new ExportStore(client), client, release: (v: ExportOutcome) => release(v), fail: (e: unknown) => fail(e) };
  }

  it("uma exportação por vez: o segundo pedido durante a primeira não chama o núcleo", async () => {
    const { store, client, release } = exportSetup();
    const first = store.start(7);
    expect(store.running).toBe(true);
    await store.start(7);
    expect(client.exportProjectMarkdown).toHaveBeenCalledTimes(1);
    release({ saved: true, sizeBytes: 2048 });
    await first;
    expect(store.running).toBe(false);
    expect(store.lastOutcome).toEqual({ saved: true, sizeBytes: 2048 });
    expect(store.error).toBeNull();
  });

  it("diálogo cancelado volta sem erro; falha guarda o erro e libera a ação", async () => {
    const one = exportSetup();
    const cancelled = one.store.start(7);
    one.release({ saved: false, sizeBytes: null });
    await cancelled;
    expect(one.store.lastOutcome).toEqual({ saved: false, sizeBytes: null });
    expect(one.store.error).toBeNull();

    const two = exportSetup();
    const failed = two.store.start(7);
    two.fail(apiError(409, "export_in_progress"));
    await failed;
    expect(two.store.error?.api?.code).toBe("export_in_progress");
    expect(two.store.running).toBe(false);
  });

  it("resultado de uma exportação não aparece depois da troca de projeto", async () => {
    const { store, release } = exportSetup();
    const pending = store.start(7);
    store.reset();
    release({ saved: true, sizeBytes: 10 });
    await pending;
    expect(store.lastOutcome).toBeNull();
    expect(store.running).toBe(false);
  });
});
