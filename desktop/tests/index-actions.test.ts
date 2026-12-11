// Tarefa 8.2.6 (desktop-index): ação principal única, amostra, aviso "Indexar mesmo assim" e erros de estado, com `api`
// simulado e relógio falso. A lógica pura (`mainAction`, `workerNeedsWarning`) é testada sem componente.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
  getIndexSampleProposal: vi.fn(),
  requestIndexSample: vi.fn(),
  retryIndexDocuments: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import { mainAction, workerNeedsWarning } from "../src/lib/index-actions";
import { indexMessages } from "../src/lib/index-messages";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AppError, EmbedWorkerState, IndexStatus, ProjectSummary, SampleResult } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const apiError = (status: number, code: string, message: string): AppError => ({ code: "apiError", detail: null, api: { status, code, message } });
const noSample = apiError(404, "not_found", "Nenhuma amostra pedida.");

function status(over: Partial<IndexStatus> = {}, counts: Partial<IndexStatus["counts"]> = {}): IndexStatus {
  return {
    projectId: 1,
    embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
    counts: { total: 12, eligible: 10, indexed: 0, failed: 0, pending: 10, inProgress: 0, outdated: 0, notEligible: 2, absent: 0, ...counts },
    searchableChunks: 0,
    autoIndex: false,
    fullLoadConfirmedAt: null,
    currentRequest: null,
    ...over,
  };
}

function sampleResult(over: Partial<SampleResult> = {}): SampleResult {
  return {
    requestId: 7,
    finished: true,
    documents: 5,
    indexed: 4,
    failed: 1,
    failureRate: 0.2,
    measured: { seconds: 30, bytes: 2048, chunks: 40 },
    fullLoadEstimate: { label: "Estimativa derivada do medido", documents: 5, seconds: 90, bytes: 4096 },
    ...over,
  };
}

const h = new Harness();
let current: IndexStatus;
let worker: { snapshot: { embedWorker: { state: EmbedWorkerState } } | null };

async function settle(ms = 0): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
  for (let i = 0; i < 4; i += 1) {
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
  }
}

const text = () => h.target.textContent ?? "";
const main = () => h.target.querySelector<HTMLButtonElement>("[data-index-main-action]")!;
const dialog = () => h.target.querySelector('[role="dialog"]');
const polite = () => h.target.querySelector('[data-announcer="polite"]')!.textContent ?? "";

async function mountPanel(): Promise<void> {
  h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: worker });
  await settle();
}
const withWorker = (state: EmbedWorkerState | null) => {
  worker.snapshot = state === null ? null : { embedWorker: { state } };
};

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = status();
  worker = { snapshot: { embedWorker: { state: "running" } } };
  api.getIndexStatus.mockImplementation(async () => current);
  api.getIndexSample.mockRejectedValue(noSample);
  api.listIndexDocuments.mockResolvedValue({ documents: [], total: 0, limit: 100, offset: 0 });
  api.getIndexSampleProposal.mockResolvedValue({ documentIds: [1, 2, 3, 4, 5], size: 5, eligible: 10, isFullLoad: false });
  api.requestIndexSample.mockResolvedValue({ requestId: 7, kind: "sample", documentCount: 5, isFullLoad: false });
  api.retryIndexDocuments.mockResolvedValue({ requestId: 8, documentCount: 3 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

describe("mainAction e workerNeedsWarning (funções puras)", () => {
  const input = (over: Partial<Parameters<typeof mainAction>[0]> = {}) => ({ archived: false, status: status(), sample: "none" as const, busy: false, ...over });

  it("reflete a fase: amostra, indexar o restante e tentar de novo os que falharam", () => {
    expect(mainAction(input())).toMatchObject({ kind: "sample", label: "Indexar amostra", disabledReason: null });
    expect(mainAction(input({ sample: sampleResult() }))).toMatchObject({ kind: "rest", label: "Indexar o restante", disabledReason: null });
    const complete = status({ fullLoadConfirmedAt: "2026-12-10T10:00:00Z" }, { failed: 2, pending: 8 });
    expect(mainAction(input({ status: complete, sample: sampleResult() }))).toMatchObject({ kind: "retry", disabledReason: null });
  });

  it("desabilita com explicação em português: sem aptos, arquivado, amostra, carga completa e pedido em curso", () => {
    expect(mainAction(input({ status: status({}, { eligible: 0, indexed: 0, pending: 0, notEligible: 4 }) })).disabledReason).toContain("não tem documentos aptos");
    expect(mainAction(input({ status: status({}, { eligible: 0, indexed: 0, pending: 0, notEligible: 4 }) })).disabledReason).toContain("reprocessados");
    expect(mainAction(input({ archived: true })).disabledReason).toBe(indexMessages.disabledArchived);
    const sampleRunning = status({ currentRequest: { id: 1, kind: "sample", done: 1, total: 5 } });
    expect(mainAction(input({ status: sampleRunning })).disabledReason).toBe(indexMessages.disabledSampleRunning);
    const fullRunning = status({ currentRequest: { id: 1, kind: "full_load", done: 1, total: 5 } });
    expect(mainAction(input({ status: fullRunning, sample: sampleResult() })).disabledReason).toBe(indexMessages.disabledFullLoadRunning);
    const retryRunning = status({ fullLoadConfirmedAt: "x", currentRequest: { id: 1, kind: "retry", done: 0, total: 2 } }, { failed: 2 });
    expect(mainAction(input({ status: retryRunning })).disabledReason).toBe(indexMessages.disabledRequestRunning);
    expect(mainAction(input({ busy: true })).disabledReason).toBe(indexMessages.disabledBusy);
    const noFailed = status({ fullLoadConfirmedAt: "x" }, { indexed: 10, pending: 0 });
    expect(mainAction(input({ status: noFailed })).disabledReason).toBe(indexMessages.disabledComplete);
  });

  it("a frase de índice completo só aparece quando os números a sustentam (FR-017)", () => {
    const base = { fullLoadConfirmedAt: "x" };
    const complete = status(base, { eligible: 10, indexed: 10, pending: 0 });
    expect(mainAction(input({ status: complete })).disabledReason).toBe(indexMessages.disabledComplete);
    // Documentos novos (pendentes), desatualizados ou em andamento depois da carga completa: nenhum falhou, mas o
    // índice não está completo.
    for (const counts of [{ indexed: 8, pending: 2 }, { indexed: 8, outdated: 2 }, { indexed: 8, inProgress: 2 }]) {
      const reason = mainAction(input({ status: status(base, { eligible: 10, pending: 0, ...counts }) })).disabledReason;
      expect(reason, JSON.stringify(counts)).toBe(indexMessages.disabledNoFailed);
      expect(reason).not.toBe(indexMessages.disabledComplete);
    }
  });

  it("só running e adopted seguem sem aviso", () => {
    expect(workerNeedsWarning("running")).toBe(false);
    expect(workerNeedsWarning("adopted")).toBe(false);
    for (const state of ["stopped", "starting", "stopping", "crashed", "orphanFound"] as const) expect(workerNeedsWarning(state), state).toBe(true);
    expect(workerNeedsWarning(null)).toBe(true);
  });
});

describe("IndexActions: amostra (US4-1, US4-4)", () => {
  it("consulta a proposta, informa 'amostra de N entre M aptos' e só então pede a amostra sem corpo", async () => {
    await mountPanel();
    main().click();
    await settle();
    expect(api.getIndexSampleProposal).toHaveBeenCalledWith(1);
    expect(api.requestIndexSample).toHaveBeenCalledWith(1);
    expect(api.getIndexSampleProposal.mock.invocationCallOrder[0]).toBeLessThan(api.requestIndexSample.mock.invocationCallOrder[0]);
    expect(h.target.querySelector("[data-index-proposal]")!.textContent).toContain("amostra de 5 documentos entre 10 aptos");
    expect(dialog()).toBeNull();
    expect(polite()).toBe("Pedido de amostra enviado para 5 documentos.");
  });

  it("is_full_load: explica que todos os aptos serão indexados e não mostra passo de confirmação", async () => {
    api.getIndexSampleProposal.mockResolvedValue({ documentIds: [1, 2, 3], size: 3, eligible: 3, isFullLoad: true });
    api.requestIndexSample.mockResolvedValue({ requestId: 7, kind: "sample", documentCount: 3, isFullLoad: true });
    current = status({}, { total: 3, eligible: 3, pending: 3, notEligible: 0 });
    await mountPanel();
    main().click();
    await settle();
    expect(h.target.querySelector("[data-index-proposal]")!.textContent).toBe(indexMessages.sampleFullLoadExplanation);
    expect(dialog()).toBeNull();
    expect(api.requestIndexSample).toHaveBeenCalledTimes(1);
  });

  it("sem aptos: ação desabilitada com o motivo e nenhuma chamada", async () => {
    current = status({}, { eligible: 0, indexed: 0, pending: 0, notEligible: 2 });
    await mountPanel();
    expect(main().disabled).toBe(true);
    expect(h.target.querySelector("[data-index-action-reason]")!.textContent).toContain("não tem documentos aptos");
    main().click();
    await settle();
    expect(api.getIndexSampleProposal).not.toHaveBeenCalled();
  });
});

describe("IndexActions: aviso 'Indexar mesmo assim' (FR-022, US4-7)", () => {
  it.each(["stopped", "crashed", "orphanFound", "starting", "stopping"] as const)("worker %s: avisa, e recusar não chama a API", async (state) => {
    withWorker(state);
    await mountPanel();
    main().click();
    await settle();
    expect(dialog()!.textContent).toContain("Indexar mesmo assim");
    expect(dialog()!.textContent).toContain("painel de infraestrutura");
    h.button("Cancelar")!.click();
    await settle();
    expect(dialog()).toBeNull();
    expect(api.getIndexSampleProposal).not.toHaveBeenCalled();
    expect(api.requestIndexSample).not.toHaveBeenCalled();
  });

  it("retrato da infraestrutura indisponível também avisa; confirmar segue com o pedido", async () => {
    withWorker(null);
    await mountPanel();
    main().click();
    await settle();
    expect(dialog()).not.toBeNull();
    h.button("Indexar mesmo assim")!.click();
    await settle();
    expect(api.requestIndexSample).toHaveBeenCalledWith(1);
    expect(dialog()).toBeNull();
  });

  it("worker adotado ou em execução: sem aviso", async () => {
    withWorker("adopted");
    await mountPanel();
    main().click();
    await settle();
    expect(dialog()).toBeNull();
    expect(api.requestIndexSample).toHaveBeenCalledTimes(1);
  });

  it("a nova tentativa também passa pelo aviso e envia o pedido sem lista de documentos", async () => {
    withWorker("stopped");
    current = status({ fullLoadConfirmedAt: "2026-12-10T10:00:00Z" }, { failed: 3, indexed: 7, pending: 0 });
    api.getIndexSample.mockResolvedValue(sampleResult());
    await mountPanel();
    expect(main().textContent!.trim()).toBe("Tentar de novo os que falharam");
    main().click();
    await settle();
    expect(api.retryIndexDocuments).not.toHaveBeenCalled();
    h.button("Indexar mesmo assim")!.click();
    await settle();
    expect(api.retryIndexDocuments).toHaveBeenCalledWith(1);
    expect(polite()).toBe("Nova tentativa pedida para 3 documentos.");
  });
});

describe("IndexActions: erros de estado (FR-027, FR-031)", () => {
  it("409 invalid_transition: mostra a message da API e recarrega o status", async () => {
    api.requestIndexSample.mockRejectedValue(apiError(409, "invalid_transition", "Já existe uma amostra em andamento."));
    await mountPanel();
    const reads = api.getIndexStatus.mock.calls.length;
    main().click();
    await settle();
    expect(h.target.querySelector("[data-index-error]")!.textContent).toContain("Já existe uma amostra em andamento.");
    expect(api.getIndexStatus.mock.calls.length).toBeGreaterThan(reads);
    expect(h.target.querySelector('[data-announcer="alert"]')!.textContent).toContain("Já existe uma amostra em andamento.");
  });

  it("index_queue_unavailable: message da API e orientação de iniciar a infraestrutura", async () => {
    api.requestIndexSample.mockRejectedValue(apiError(503, "index_queue_unavailable", "A fila de indexação está indisponível."));
    await mountPanel();
    main().click();
    await settle();
    const error = h.target.querySelector("[data-index-error]")!.textContent!;
    expect(error).toContain("A fila de indexação está indisponível.");
    expect(error).toContain("Inicie a infraestrutura");
    expect(h.target.querySelector("[data-index-proposal]")).toBeNull();
  });
});

describe("IndexActions: resultado da amostra (FR-025, US4-3)", () => {
  it("mostra os números medidos e a estimativa com o label da API como 'estimativa, não garantia'", async () => {
    api.getIndexSample.mockResolvedValue(sampleResult());
    await mountPanel();
    const box = h.target.querySelector("[data-index-sample]")!;
    expect(box.querySelector('[data-sample="documents"]')!.textContent).toBe("5");
    expect(box.querySelector('[data-sample="indexed"]')!.textContent).toBe("4");
    expect(box.querySelector('[data-sample="failed"]')!.textContent).toBe("1");
    expect(box.querySelector('[data-sample="failureRate"]')!.textContent).toBe("20%");
    expect(box.querySelector('[data-sample="seconds"]')!.textContent).toBe("30 s");
    expect(box.querySelector('[data-sample="chunks"]')!.textContent).toBe("40 trechos pesquisáveis");
    expect(box.querySelector("[data-index-estimate-heading]")!.textContent).toBe("Estimativa derivada do medido (estimativa, não garantia)");
    expect(box.querySelector("[data-index-estimate]")!.textContent).toContain("1 min 30 s");
  });

  it("amostra com finished = false aparece em andamento, sem resultado final", async () => {
    api.getIndexSample.mockResolvedValue(sampleResult({ finished: false }));
    current = status({ currentRequest: { id: 7, kind: "sample", done: 2, total: 5 } });
    await mountPanel();
    expect(h.target.querySelector("[data-index-sample-running]")!.textContent).toBe(indexMessages.sampleRunning);
    expect(h.target.querySelector("[data-index-sample]")).toBeNull();
    expect(main().disabled).toBe(true);
    expect(text()).not.toContain("Indexar o restante");
  });
});
