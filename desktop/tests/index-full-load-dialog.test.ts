// Tarefa 8.3.5 (desktop-index): diálogo de confirmação da carga completa (US5, FR-026, FR-028, SC-006) com `api`
// simulado e relógio falso. Cancelar nunca chama a API; confirmar envia o `request_id` da amostra corrente; a troca de
// amostra (422 `validation_failed`) recarrega e pede nova confirmação.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  getIndexSampleProposal: vi.fn(),
  requestIndexSample: vi.fn(),
  retryIndexDocuments: vi.fn(),
  confirmIndexFullLoad: vi.fn(),
  listIndexDocuments: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import { indexMessages } from "../src/lib/index-messages";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AppError, EmbedWorkerState, IndexStatus, ProjectSummary, SampleResult } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const apiError = (status: number, code: string, message: string): AppError => ({ code: "apiError", detail: null, api: { status, code, message } });

function status(over: Partial<IndexStatus> = {}): IndexStatus {
  return {
    projectId: 1,
    embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
    counts: { total: 12, eligible: 10, indexed: 5, failed: 0, pending: 5, inProgress: 0, outdated: 0, notEligible: 2, absent: 0 },
    searchableChunks: 40,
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
    indexed: 5,
    failed: 0,
    failureRate: 0,
    measured: { seconds: 30, bytes: 2048, chunks: 40 },
    fullLoadEstimate: { label: "Estimativa derivada do medido", documents: 5, seconds: 90, bytes: 4096 },
    ...over,
  };
}

const h = new Harness();
let current: IndexStatus;
let currentSample: SampleResult;
let worker: { snapshot: { embedWorker: { state: EmbedWorkerState } } | null };

async function settle(ms = 0): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
  for (let i = 0; i < 4; i += 1) {
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
  }
}

const main = () => h.target.querySelector<HTMLButtonElement>("[data-index-main-action]")!;
const dialog = () => h.target.querySelector<HTMLElement>('[role="dialog"]');
const confirmButton = () => h.target.querySelector<HTMLButtonElement>("[data-index-confirm]");
const polite = () => h.target.querySelector('[data-announcer="polite"]')!.textContent ?? "";

async function openDialog(): Promise<void> {
  h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: worker });
  await settle();
  main().click();
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = status();
  currentSample = sampleResult();
  worker = { snapshot: { embedWorker: { state: "running" } } };
  api.getIndexStatus.mockImplementation(async () => current);
  api.getIndexSample.mockImplementation(async () => currentSample);
  api.confirmIndexFullLoad.mockResolvedValue({ requestId: 9, kind: "full_load", documentCount: 5 });
  api.listIndexDocuments.mockResolvedValue({ documents: [], total: 0, limit: 20, offset: 0 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

describe("IndexFullLoadDialog (FR-026)", () => {
  it("mostra o resumo da amostra e a estimativa rotulada num diálogo modal com rótulo e foco", async () => {
    await openDialog();
    const box = dialog()!;
    expect(box.getAttribute("aria-modal")).toBe("true");
    expect(box.querySelector("#index-full-load-title")!.textContent).toBe(indexMessages.confirmTitle);
    expect(box.getAttribute("aria-labelledby")).toBe("index-full-load-title");
    expect(box.querySelector('[data-sample="documents"]')!.textContent).toBe("5");
    expect(box.querySelector("[data-index-estimate-heading]")!.textContent).toBe("Estimativa derivada do medido (estimativa, não garantia)");
    expect(box.querySelector("[data-index-failure-warning]")).toBeNull();
    // foco inicial dentro do diálogo (dialog-focus.ts)
    expect(box.contains(document.activeElement)).toBe(true);
    expect(api.confirmIndexFullLoad).not.toHaveBeenCalled();
  });

  it("cancelar, fechar com Esc ou sair não chama a API (SC-006)", async () => {
    await openDialog();
    h.button("Cancelar")!.click();
    await settle();
    expect(dialog()).toBeNull();
    main().click();
    await settle();
    expect(dialog()).not.toBeNull();
    dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await settle();
    expect(dialog()).toBeNull();
    expect(api.confirmIndexFullLoad).not.toHaveBeenCalled();
  });

  it("confirmar envia a confirmação literal com o request_id da amostra corrente e fecha o diálogo", async () => {
    await openDialog();
    confirmButton()!.click();
    await settle();
    expect(api.confirmIndexFullLoad).toHaveBeenCalledTimes(1);
    expect(api.confirmIndexFullLoad).toHaveBeenCalledWith(1, 7, true);
    expect(dialog()).toBeNull();
    expect(polite()).toContain("Pedido de carga completa enviado para 5 documentos.");
  });

  it("pedido repetido (a API devolve o existente) é tratado como o mesmo pedido, sem erro", async () => {
    api.confirmIndexFullLoad.mockResolvedValue({ requestId: 4, kind: "sample", documentCount: 5 });
    await openDialog();
    confirmButton()!.click();
    await settle();
    expect(dialog()).toBeNull();
    expect(h.target.querySelector("[data-index-error]")).toBeNull();
  });
});

describe("IndexFullLoadDialog: taxa de falha (FR-028, US5-5)", () => {
  it("a taxa e os documentos falhos aparecem antes do botão de confirmar e a decisão continua da pessoa", async () => {
    currentSample = sampleResult({ indexed: 3, failed: 2, failureRate: 0.4 });
    api.listIndexDocuments.mockResolvedValue({
      documents: [
        { documentId: 3, path: "pasta/a.pdf", state: "failed", reason: null, message: "Falha ao gerar vetores.", attempts: 1, failedAt: null, indexedJobId: null, chunkCount: 0 },
        { documentId: 4, path: "pasta/b.pdf", state: "failed", reason: null, message: null, attempts: 1, failedAt: null, indexedJobId: null, chunkCount: 0 },
      ],
      total: 2,
      limit: 20,
      offset: 0,
    });
    await openDialog();
    const warning = dialog()!.querySelector("[data-index-failure-warning]")!;
    expect(warning.textContent).toContain("taxa de falha 40%");
    expect(warning.textContent).toContain("2 documentos falharam");
    expect(warning.textContent).toContain("pasta/a.pdf");
    expect(warning.textContent).toContain("Falha ao gerar vetores.");
    expect(api.listIndexDocuments).toHaveBeenCalledWith(1, { state: "failed", limit: 20 });
    // A API só filtra por estado: o título diz que a lista é dos falhos do projeto, não "da amostra" (10.10).
    expect(warning.querySelector("h3")!.textContent).toBe(indexMessages.failedDocumentsHeading);
    expect(warning.querySelector("h3")!.textContent).not.toContain("amostra");
    // vem antes do botão de confirmar no DOM
    expect(warning.compareDocumentPosition(confirmButton()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    // não bloqueia: confirmar continua habilitado e funciona
    expect(confirmButton()!.disabled).toBe(false);
    confirmButton()!.click();
    await settle();
    expect(api.confirmIndexFullLoad).toHaveBeenCalledWith(1, 7, true);
  });
});

describe("IndexFullLoadDialog: erros (US5-6, FR-027, FR-031)", () => {
  it("422 validation_failed: recarrega a amostra, informa que mudou e pede nova confirmação com a amostra nova", async () => {
    api.confirmIndexFullLoad
      .mockRejectedValueOnce(apiError(422, "validation_failed", "A amostra informada não é a corrente."))
      .mockResolvedValueOnce({ requestId: 12, kind: "full_load", documentCount: 5 });
    await openDialog();
    currentSample = sampleResult({ requestId: 11, documents: 6, indexed: 6 });
    confirmButton()!.click();
    await settle();
    expect(api.confirmIndexFullLoad).toHaveBeenCalledWith(1, 7, true);
    expect(dialog()).not.toBeNull();
    const error = dialog()!.querySelector("[data-index-confirm-error]")!.textContent!;
    expect(error).toContain("A amostra mudou");
    expect(error).toContain("A amostra informada não é a corrente.");
    expect(dialog()!.querySelector('[data-sample="documents"]')!.textContent).toBe("6");
    confirmButton()!.click();
    await settle();
    expect(api.confirmIndexFullLoad).toHaveBeenLastCalledWith(1, 11, true);
    expect(dialog()).toBeNull();
  });

  it("409 index_sample_required: fecha o diálogo, mostra a message e recarrega o status", async () => {
    api.confirmIndexFullLoad.mockRejectedValue(apiError(409, "index_sample_required", "A carga completa exige uma amostra concluída."));
    await openDialog();
    const reads = api.getIndexStatus.mock.calls.length;
    confirmButton()!.click();
    await settle();
    expect(dialog()).toBeNull();
    expect(h.target.querySelector("[data-index-error]")!.textContent).toContain("A carga completa exige uma amostra concluída.");
    expect(api.getIndexStatus.mock.calls.length).toBeGreaterThan(reads);
  });

  it("503 index_queue_unavailable: o diálogo continua aberto com a message e a orientação de iniciar a infraestrutura", async () => {
    api.confirmIndexFullLoad.mockRejectedValue(apiError(503, "index_queue_unavailable", "A fila de indexação está indisponível."));
    await openDialog();
    confirmButton()!.click();
    await settle();
    expect(dialog()).not.toBeNull();
    expect(dialog()!.querySelector("[data-index-confirm-error]")!.textContent).toContain("Inicie a infraestrutura");
  });
});

describe("IndexFullLoadDialog: aviso do worker (FR-022)", () => {
  it("com o worker parado o aviso vem antes; recusar não abre o diálogo nem chama a API; confirmar abre o diálogo", async () => {
    worker = { snapshot: { embedWorker: { state: "stopped" } } };
    await openDialog();
    expect(dialog()!.textContent).toContain("Indexar mesmo assim");
    expect(dialog()!.querySelector("[data-index-confirm]")).toBeNull();
    h.button("Cancelar")!.click();
    await settle();
    expect(dialog()).toBeNull();
    expect(api.confirmIndexFullLoad).not.toHaveBeenCalled();
    main().click();
    await settle();
    h.button("Indexar mesmo assim")!.click();
    await settle();
    expect(dialog()!.querySelector("#index-full-load-title")).not.toBeNull();
    expect(api.confirmIndexFullLoad).not.toHaveBeenCalled();
  });
});
