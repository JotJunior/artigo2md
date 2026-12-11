// Tarefa 8.4.5 (desktop-index): lista de documentos do índice (filtro, paginação, motivos) e nova tentativa dos que
// falharam (todos e selecionados), com `api` simulado e relógio falso. O caminho aparece na tela e em nenhum registro.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
  retryIndexDocuments: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import { INDEX_POLL_MS } from "../src/lib/index.svelte";
import { indexMessages } from "../src/lib/index-messages";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AppError, EmbedWorkerState, IndexDocument, IndexStatus, ProjectSummary } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const archived: ProjectSummary = { ...active, status: "archived" };
const noSample = { code: "apiError", detail: null, api: { status: 404, code: "not_found", message: "Nenhuma amostra pedida." } } as AppError;

function status(over: Partial<IndexStatus> = {}, counts: Partial<IndexStatus["counts"]> = {}): IndexStatus {
  return {
    projectId: 1,
    embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
    counts: { total: 12, eligible: 10, indexed: 7, failed: 3, pending: 0, inProgress: 0, outdated: 0, notEligible: 2, absent: 0, ...counts },
    searchableChunks: 40,
    autoIndex: false,
    fullLoadConfirmedAt: "2026-12-10T10:00:00Z",
    currentRequest: null,
    ...over,
  };
}

const doc = (id: number, over: Partial<IndexDocument> = {}): IndexDocument => ({
  documentId: id,
  path: `pasta/doc-${id}.pdf`,
  state: "indexed",
  reason: null,
  message: null,
  attempts: 0,
  failedAt: null,
  indexedJobId: null,
  chunkCount: 3,
  ...over,
});
const failedDoc = (id: number, over: Partial<IndexDocument> = {}) =>
  doc(id, { state: "failed", attempts: 2, failedAt: "2026-12-10T11:00:00Z", message: "Falha ao gerar vetores.", chunkCount: 0, ...over });
const page = (documents: IndexDocument[], total = documents.length, offset = 0) => ({ documents, total, limit: 100, offset });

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

const list = () => h.target.querySelector("[data-index-documents]")!;
const retryAll = () => h.target.querySelector<HTMLButtonElement>("[data-index-retry-all]")!;
const retrySelected = () => h.target.querySelector<HTMLButtonElement>("[data-index-retry-selected]")!;
const checkboxes = () => Array.from(list().querySelectorAll<HTMLInputElement>('input[type="checkbox"]'));
const dialog = () => h.target.querySelector('[role="dialog"]');
const polite = () => h.target.querySelector('[data-announcer="polite"]')!.textContent ?? "";

async function mountPanel(): Promise<void> {
  h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: worker });
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = status();
  worker = { snapshot: { embedWorker: { state: "running" } } };
  api.getIndexStatus.mockImplementation(async () => current);
  api.getIndexSample.mockRejectedValue(noSample);
  api.listIndexDocuments.mockResolvedValue(page([doc(1), failedDoc(2), failedDoc(3, { message: null })]));
  api.retryIndexDocuments.mockResolvedValue({ requestId: 8, documentCount: 2 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("IndexDocumentList: lista, filtro e paginação (FR-019)", () => {
  it("lê uma página de 100 e mostra caminho, estado, tentativas e quando falhou; documento indexado sem texto extra", async () => {
    await mountPanel();
    expect(api.listIndexDocuments).toHaveBeenCalledWith(1, { limit: 100, offset: 0 });
    const rows = list().querySelectorAll("[data-document-id]");
    expect(rows).toHaveLength(3);
    expect(rows[0]!.textContent).toContain("pasta/doc-1.pdf");
    expect(rows[0]!.textContent).toContain("Indexado");
    expect(rows[1]!.textContent).toContain("Com falha");
    expect(rows[1]!.textContent).toContain("Tentativas: 2");
    expect(rows[1]!.textContent).toContain("Falhou em:");
    expect(rows[1]!.textContent).toContain("Falha ao gerar vetores.");
    expect(list().querySelector("[data-index-page-range]")!.textContent).toBe("Mostrando 1 a 3 de 3");
  });

  it("não apto mostra o motivo; estado desconhecido não é inventado nem escondido; não aptos não entram nas contas dos aptos", async () => {
    api.listIndexDocuments.mockResolvedValue(
      page([
        doc(4, { state: "not_eligible", reason: "no_result", message: "Ainda não tem conversão concluída." }),
        doc(5, { state: "not_eligible", reason: "no_page_map", message: null }),
        doc(6, { state: "estado_novo" }),
      ]),
    );
    await mountPanel();
    const rows = list().querySelectorAll("[data-document-id]");
    expect(rows[0]!.textContent).toContain("Ainda não tem conversão concluída.");
    expect(rows[1]!.textContent).toContain("sem mapa de páginas");
    expect(rows[2]!.textContent).toContain("Estado não reconhecido");
    expect(h.target.querySelector('[data-index-count="eligible"] dd')!.textContent).toBe("10");
  });

  it("filtro por estado reinicia na primeira página e usa o filtro na API", async () => {
    await mountPanel();
    const select = list().querySelector<HTMLSelectElement>("[data-index-filter]")!;
    select.value = "failed";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await settle();
    expect(api.listIndexDocuments).toHaveBeenLastCalledWith(1, { state: "failed", limit: 100, offset: 0 });
  });

  it("paginação por offset, nunca todos de uma vez", async () => {
    const ids = Array.from({ length: 100 }, (_, i) => doc(i + 1));
    api.listIndexDocuments.mockImplementation(async (_id: number, options: { offset?: number }) =>
      (options.offset ?? 0) === 0 ? page(ids, 250, 0) : page([doc(101), doc(102)], 250, 100),
    );
    await mountPanel();
    expect(list().querySelector("[data-index-page-range]")!.textContent).toBe("Mostrando 1 a 100 de 250");
    const next = h.button("Próxima página")!;
    next.click();
    await settle();
    expect(api.listIndexDocuments).toHaveBeenLastCalledWith(1, { limit: 100, offset: 100 });
    expect(list().querySelector("[data-index-page-range]")!.textContent).toBe("Mostrando 101 a 102 de 250");
    h.button("Página anterior")!.click();
    await settle();
    expect(api.listIndexDocuments).toHaveBeenLastCalledWith(1, { limit: 100, offset: 0 });
    for (const call of api.listIndexDocuments.mock.calls) expect(call[1].limit).toBeLessThanOrEqual(100);
  });

  it("lista vazia no filtro explica; erro da lista mostra a message e não trava o resto", async () => {
    api.listIndexDocuments.mockResolvedValue(page([]));
    await mountPanel();
    expect(list().querySelector("[data-index-empty]")!.textContent).toBe(indexMessages.emptyList);
    api.listIndexDocuments.mockRejectedValue({ code: "apiError", detail: null, api: { status: 503, code: "database_unavailable", message: "Banco indisponível." } });
    const select = list().querySelector<HTMLSelectElement>("[data-index-filter]")!;
    select.value = "indexed";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await settle();
    expect(list().querySelector("[data-index-list-error]")!.textContent).toContain("Banco indisponível.");
    expect(h.target.querySelector('[data-index-count="indexed"]')).not.toBeNull();
  });

  it("recarrega quando as contagens mudam e mostra o motivo atual de cada documento (US6-5)", async () => {
    current = status({ currentRequest: { id: 8, kind: "retry", done: 0, total: 2 } });
    await mountPanel();
    expect(list().textContent).toContain("Falha ao gerar vetores.");
    api.listIndexDocuments.mockResolvedValue(page([doc(1), failedDoc(2, { message: "Falhou de novo: modelo ausente.", attempts: 3 }), doc(3)]));
    current = status({}, { indexed: 8, failed: 2 });
    await settle(INDEX_POLL_MS);
    expect(list().textContent).toContain("Falhou de novo: modelo ausente.");
    expect(list().textContent).toContain("Tentativas: 3");
  });
});

describe("IndexDocumentList: nova tentativa (FR-029, US6)", () => {
  it("todos: envia o pedido sem lista, mostra a quantidade de falhos e o andamento do pedido", async () => {
    await mountPanel();
    expect(retryAll().textContent).toContain("(3)");
    retryAll().click();
    await settle();
    expect(api.retryIndexDocuments).toHaveBeenCalledWith(1, undefined);
    expect(polite()).toContain("Nova tentativa pedida para 2 documentos.");
  });

  it("selecionados: envia só os ids marcados", async () => {
    await mountPanel();
    expect(retrySelected().disabled).toBe(true);
    const boxes = checkboxes();
    expect(boxes).toHaveLength(2);
    expect(boxes[0]!.getAttribute("aria-label")).toContain("pasta/doc-2.pdf");
    boxes[0]!.click();
    await settle();
    expect(list().querySelector("[data-index-selected]")!.textContent).toBe("1 documento selecionado");
    retrySelected().click();
    await settle();
    expect(api.retryIndexDocuments).toHaveBeenCalledWith(1, [2]);
  });

  it("mais de 100 selecionados: recusa e orienta a usar 'todos'; nada é enviado", async () => {
    const first = Array.from({ length: 100 }, (_, i) => failedDoc(i + 1));
    api.listIndexDocuments.mockImplementation(async (_id: number, options: { offset?: number }) =>
      (options.offset ?? 0) === 0 ? page(first, 101, 0) : page([failedDoc(101)], 101, 100),
    );
    current = status({}, { failed: 101, indexed: 0, eligible: 101, total: 103, pending: 0 });
    await mountPanel();
    for (const box of checkboxes()) box.click();
    await settle();
    h.button("Próxima página")!.click();
    await settle();
    checkboxes()[0]!.click();
    await settle();
    expect(list().querySelector("[data-index-selected]")!.textContent).toBe("101 documentos selecionados");
    retrySelected().click();
    await settle();
    const notice = list().querySelector("[data-index-list-notice]")!.textContent!;
    expect(notice).toContain("no máximo 100");
    expect(notice).toContain("todos os que falharam");
    expect(api.retryIndexDocuments).not.toHaveBeenCalled();
  });

  it("sem falhos: ação desabilitada com explicação", async () => {
    current = status({}, { failed: 0, indexed: 10 });
    await mountPanel();
    expect(retryAll().disabled).toBe(true);
    expect(retrySelected().disabled).toBe(true);
    expect(list().querySelector("[data-index-retry-reason]")!.textContent).toBe(indexMessages.disabledNoFailed);
  });

  it("pedido de nova tentativa em curso: não duplica e mostra o existente", async () => {
    await mountPanel();
    retryAll().click();
    await settle();
    current = status({ currentRequest: { id: 8, kind: "retry", done: 0, total: 2 } });
    await settle(0);
    h.button("Atualizar")!.click();
    await settle();
    expect(retryAll().disabled).toBe(true);
    expect(list().querySelector("[data-index-retry-reason]")!.textContent).toBe(indexMessages.disabledRequestRunning);
    retryAll().click();
    await settle();
    expect(api.retryIndexDocuments).toHaveBeenCalledTimes(1);
    expect(h.target.querySelectorAll("[data-index-request]")).toHaveLength(1);
  });

  it("projeto arquivado: nova tentativa desabilitada com a explicação", async () => {
    projectsState.open(archived);
    await mountPanel();
    expect(retryAll().disabled).toBe(true);
    expect(list().querySelector("[data-index-retry-reason]")!.textContent).toBe(indexMessages.disabledArchived);
  });

  it("worker parado: avisa 'Indexar mesmo assim'; recusar não envia, confirmar envia", async () => {
    worker = { snapshot: { embedWorker: { state: "stopped" } } };
    await mountPanel();
    retryAll().click();
    await settle();
    expect(dialog()!.textContent).toContain("Indexar mesmo assim");
    h.button("Cancelar")!.click();
    await settle();
    expect(api.retryIndexDocuments).not.toHaveBeenCalled();
    retryAll().click();
    await settle();
    h.button("Indexar mesmo assim")!.click();
    await settle();
    expect(api.retryIndexDocuments).toHaveBeenCalledTimes(1);
  });
});

describe("IndexDocumentList: caminho só na tela (FR-036)", () => {
  it("o caminho aparece na tela e não vai a console, armazenamento local nem título", async () => {
    const spies = (["log", "info", "warn", "error", "debug"] as const).map((name) => vi.spyOn(console, name).mockImplementation(() => {}));
    await mountPanel();
    retryAll().click();
    await settle();
    expect(list().textContent).toContain("pasta/doc-2.pdf");
    for (const spy of spies) expect(JSON.stringify(spy.mock.calls)).not.toContain("pasta/doc-");
    expect(JSON.stringify({ ...localStorage })).not.toContain("pasta/doc-");
    expect(JSON.stringify({ ...sessionStorage })).not.toContain("pasta/doc-");
    expect(document.title).not.toContain("pasta/doc-");
    // nem nos argumentos das ações (só ids inteiros)
    expect(JSON.stringify(api.retryIndexDocuments.mock.calls)).not.toContain("pasta/");
  });
});
