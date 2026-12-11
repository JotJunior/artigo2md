// Tarefas 5.1.4, 5.2.5, 5.3.5, 5.4.5, 5.5.4 e 5.6.4: componentes da área de processamento (aba, monitor, histórico,
// ações e exportação). API simulada pelo módulo `api` (os stores usam o cliente real, que cai nesse simulado).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getProjectTree: vi.fn(),
  pickSource: vi.fn(),
  discardSelection: vi.fn(),
  addSelection: vi.fn(),
  cancelOperation: vi.fn(),
  refreshSource: vi.fn(),
  enqueueProject: vi.fn(),
  enqueueDocument: vi.fn(),
  readProjectMarkdown: vi.fn(),
  readMarkdown: vi.fn(),
  readImage: vi.fn(),
  resolveLink: vi.fn(),
  getProcessingSnapshot: vi.fn(),
  getJobs: vi.fn(),
  cancelJob: vi.fn(),
  getJobDetails: vi.fn(),
  getDocumentResult: vi.fn(),
  getDocumentHistory: vi.fn(),
  retryDocument: vi.fn(),
  reprocessDocument: vi.fn(),
  getConsumerStatus: vi.fn(),
  openProjectEvents: vi.fn(),
  closeProjectEvents: vi.fn(),
  exportProjectMarkdown: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import EngineDialog from "../src/components/EngineDialog.svelte";
import ProcessingPanel from "../src/components/ProcessingPanel.svelte";
import ProjectDetail from "../src/components/ProjectDetail.svelte";
import {
  ENGINE_CHOICES,
  formatBytes,
  formatDateTime,
  formatScore,
  formatSeconds,
} from "../src/lib/processing-messages";
import { exportState, historyState, processingState } from "../src/lib/processing.svelte";
import type { LiveBatch, LiveItem } from "../src/lib/processing-types";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import { tabKeyTarget } from "../src/lib/tabs";
import type { ProjectSummary, ProjectTree } from "../src/lib/types";
import { FakeWorker, Harness, tick, until } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const archived: ProjectSummary = { ...active, status: "archived" };
const apiError = (status: number, code: string, message: string) => ({ code: "apiError", detail: null, api: { status, code, message } });

const tree = (status = "running"): ProjectTree => ({
  projectId: 1,
  notProcessedCount: 0,
  sources: [
    {
      sourceId: 5,
      kind: "folder",
      mode: "in_place",
      displayName: "pasta",
      canRefresh: true,
      children: [{ type: "document", name: "a.pdf", relativePath: "a.pdf", documentId: 9, status, hasResult: status === "succeeded", missingOnDisk: false }],
    },
  ],
});

const doc = (documentId: number, status = "running", jobId: number | null = documentId + 100, name: string | null = `doc-${documentId}.pdf`) => ({
  documentId,
  name: name ?? "",
  status,
  latestJobId: jobId,
  latestJobRequestedAt: "2026-11-28T13:00:00Z",
});
const snapshot = (active: ReturnType<typeof doc>[], hasAnyResult = true) => ({
  projectId: 1,
  active,
  activeCount: active.length,
  hasAnyResult,
});
const job = (id: number, documentId: number, status = "running", engine = "docling") => ({
  id,
  documentId,
  requestedEngine: engine,
  status,
  requestedAt: "2026-11-28T13:00:00Z",
  startedAt: null,
  finishedAt: null,
  errorSummary: null,
});
const quality = { score: 87.5, accepted: true, tablesFound: 2, tablesExpected: 3, charsPerPage: 1800, issues: ["tabela sem cabeçalho"] };
const attempt = (position: number, over: Record<string, unknown> = {}) => ({ position, engine: "docling", seconds: 12.34, quality, error: null, ...over });
const event = (id: number, jobId: number | null, eventType: string, message = "msg") => ({
  id,
  jobId,
  eventType,
  occurredAt: "2026-11-28T13:00:00Z",
  message,
});

let onBatch: (batch: LiveBatch) => void = () => undefined;
const emit = (...events: LiveItem[]) => onBatch({ projectId: 1, generation: 1, events });
const live = (kind: LiveItem["kind"], jobId: number, documentId: number, message: string, over: Partial<LiveItem> = {}): LiveItem => ({
  kind,
  jobId,
  documentId,
  attempt: 1,
  message,
  ...over,
});

// Os fontes entram como texto pelo Vite (`?raw`), sem depender das APIs do Node.
const svelteSources = import.meta.glob<string>("../src/components/*.svelte", { query: "?raw", import: "default", eager: true });

const h = new Harness();
const panelProps = (over: Record<string, unknown> = {}) => ({
  selectedNode: null,
  selectedDocumentId: null,
  onSelect: vi.fn(),
  onOpenMarkdown: vi.fn(),
  onRefreshTree: vi.fn(),
  onGone: vi.fn(),
  ...over,
});
const detailProps = () => ({ onBack: vi.fn(), onOpenSettings: vi.fn(), onGone: vi.fn() });
const text = () => h.target.textContent ?? "";
const exact = (label: string) => h.button(label);

beforeEach(() => {
  h.setup();
  vi.stubGlobal("Worker", FakeWorker);
  for (const fn of Object.values(api)) fn.mockReset();
  api.getProjectTree.mockResolvedValue(tree());
  api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30)]));
  api.getJobs.mockResolvedValue([job(30, 9)]);
  api.getConsumerStatus.mockResolvedValue({ consumerConnected: true, publisherConnected: true });
  api.closeProjectEvents.mockResolvedValue(true);
  api.openProjectEvents.mockImplementation((_projectId: number, cb: (batch: LiveBatch) => void) => {
    onBatch = cb;
    return new Promise(() => undefined);
  });
  api.getDocumentHistory.mockResolvedValue({ events: [], offset: 0, nextOffset: null });
  api.getDocumentResult.mockResolvedValue({ result: null });
  api.getJobDetails.mockResolvedValue({ job: job(30, 9), attempts: [] });
  processingState.close();
  historyState.clear();
  exportState.reset();
  projectsState.close();
  projectsState.dropNotice = null;
  projectsState.dragActive = false;
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  processingState.close();
  historyState.clear();
  vi.unstubAllGlobals();
});

describe("formatos de exibição (research Decision 17)", () => {
  it("data pt-BR no fuso local; ausente ou ilegível vira traço", () => {
    expect(formatDateTime("2026-11-28T13:00:00Z")).toMatch(/^\d{2}\/\d{2}\/\d{4},? \d{2}:\d{2}:\d{2}$/);
    expect(formatDateTime(null)).toBe("—");
    expect(formatDateTime("lixo")).toBe("—");
  });

  it("duração com 1 casa e vírgula; nota como recebida com vírgula; tamanho em unidade binária", () => {
    expect(formatSeconds(12.34)).toBe("12,3 s");
    expect(formatScore(87.5)).toBe("87,5");
    expect(formatScore(90)).toBe("90");
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(1536)).toBe("1,5 KiB");
  });
});

describe("painel de processamento no detalhe do projeto (5.1)", () => {
  it("setas, Home e End trocam de aba; outra tecla não navega", () => {
    const ids = ["queue", "history", "export"] as const;
    expect(tabKeyTarget(ids, "queue", "ArrowRight")).toBe("history");
    expect(tabKeyTarget(ids, "export", "ArrowRight")).toBe("queue");
    expect(tabKeyTarget(ids, "queue", "ArrowLeft")).toBe("export");
    expect(tabKeyTarget(ids, "export", "Home")).toBe("queue");
    expect(tabKeyTarget(ids, "queue", "End")).toBe("export");
    expect(tabKeyTarget(ids, "queue", "a")).toBeNull();
  });

  it("o painel abre embaixo do documento, que continua à vista; fechado, o acompanhamento ao vivo não roda", async () => {
    h.render(ProjectDetail, detailProps());
    await tick();
    const toggle = () => h.target.querySelector<HTMLElement>("#project-tab-processing")!;
    expect(toggle().textContent!.trim()).toBe("Processamento");
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(h.target.querySelector("#project-tabpanel-processing")).toBeNull();
    expect(api.getProcessingSnapshot).not.toHaveBeenCalled();

    toggle().click();
    await tick();
    expect(toggle().getAttribute("aria-expanded")).toBe("true");
    expect(h.target.querySelector("#project-tabpanel-processing")).not.toBeNull();
    expect(api.getProcessingSnapshot).toHaveBeenCalledWith(1);
    // O documento e a árvore não saem da tela quando o painel abre.
    expect(h.target.querySelector("#project-tabpanel-files")).not.toBeNull();
    expect(h.target.querySelector('[role="tree"]')).not.toBeNull();

    const tabs = () => Array.from(h.target.querySelectorAll<HTMLElement>('.processing-panel [role="tab"]'));
    const shown = () =>
      Array.from(h.target.querySelectorAll<HTMLElement>('.processing-panel [role="tabpanel"]')).filter((p) => !p.hidden).map((p) => p.id);
    expect(tabs().map((tab) => tab.textContent!.trim().replace(/\d+$/, ""))).toEqual(["Fila", "Histórico do documento", "Exportar", "Índice"]);
    expect(tabs()[0].getAttribute("aria-selected")).toBe("true");
    expect(tabs()[0].tabIndex).toBe(0);
    expect(tabs()[1].tabIndex).toBe(-1);
    expect(shown()).toEqual(["processing-panel-queue"]);

    tabs()[0].dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true, cancelable: true }));
    await tick();
    expect(tabs()[1].getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(tabs()[1]);
    expect(shown()).toEqual(["processing-panel-history"]);
    expect(h.target.textContent).toContain("Selecione um documento para ver o histórico dele.");

    tabs()[1].dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true, cancelable: true }));
    await tick();
    expect(tabs()[0].getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(tabs()[0]);

    toggle().click();
    await tick();
    expect(h.target.querySelector("#project-tabpanel-processing")).toBeNull();
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(api.closeProjectEvents).toHaveBeenCalled();
    expect(h.button("Adicionar pasta…")).toBeDefined();
  });

  it("'Abrir Markdown' abre o documento em uma aba, no Viewer herdado, sem fechar o painel", async () => {
    api.getProjectTree.mockResolvedValue(tree("succeeded"));
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    api.getDocumentResult.mockResolvedValue({
      result: { jobId: 30, engine: "docling", quality, warnings: [], createdAt: "2026-11-28T13:00:00Z", attempts: [attempt(1)] },
    });
    api.getDocumentHistory.mockResolvedValue({ events: [event(1, 30, "job_succeeded")], offset: 0, nextOffset: null });
    api.getJobs.mockResolvedValue([job(30, 9, "succeeded")]);
    api.readProjectMarkdown.mockResolvedValue({ documentId: 9, content: "# Título", sizeBytes: 8, isLarge: false });
    projectsState.expanded.add("s5");
    h.render(ProjectDetail, detailProps());
    await tick();
    h.button("Processamento")!.click();
    await tick();
    h.target.querySelector<HTMLElement>('[role="treeitem"][aria-level="2"] .tree-row')!.click();
    await until(() => h.button("Abrir Markdown") !== undefined);
    h.button("Abrir Markdown")!.click();
    await tick();
    expect(api.readProjectMarkdown).toHaveBeenCalledWith(9);
    expect(h.target.querySelector(".doc-tab.active")!.getAttribute("data-document-id")).toBe("9");
    expect(h.target.querySelector("#project-tabpanel-processing")).not.toBeNull();
  });

  it("documentos abertos ficam em abas: selecionar abre, a aba ativa segue a seleção e fechar passa à vizinha", async () => {
    const two = tree("succeeded");
    two.sources[0]!.children.push({
      type: "document",
      name: "b.pdf",
      relativePath: "b.pdf",
      documentId: 10,
      status: "succeeded",
      hasResult: true,
      missingOnDisk: false,
    });
    api.getProjectTree.mockResolvedValue(two);
    api.readProjectMarkdown.mockResolvedValue({ documentId: 9, content: "# Título", sizeBytes: 8, isLarge: false });
    projectsState.expanded.add("s5");
    h.render(ProjectDetail, detailProps());
    await tick();
    expect(h.target.querySelector(".doc-tabs")).toBeNull(); // nada aberto: sem faixa de abas
    const rows = () => Array.from(h.target.querySelectorAll<HTMLElement>('[role="treeitem"][aria-level="2"] .tree-row'));
    rows()[0]!.click();
    await tick();
    rows()[1]!.click();
    await tick();
    const open = () => Array.from(h.target.querySelectorAll<HTMLElement>(".doc-tab")).map((t) => t.dataset.documentId);
    const activeTab = () => h.target.querySelector<HTMLElement>(".doc-tab.active")?.dataset.documentId;
    expect(open()).toEqual(["9", "10"]);
    expect(activeTab()).toBe("10");
    rows()[0]!.click(); // já aberto: só ativa, não duplica
    await tick();
    expect(open()).toEqual(["9", "10"]);
    expect(activeTab()).toBe("9");
    h.target.querySelector<HTMLButtonElement>('.doc-tab[data-document-id="9"] .doc-tab-close')!.click();
    await tick();
    expect(open()).toEqual(["10"]);
    expect(activeTab()).toBe("10");
    h.target.querySelector<HTMLButtonElement>(".doc-tab-close")!.click();
    await tick();
    expect(h.target.querySelector(".doc-tabs")).toBeNull();
    expect(h.target.textContent).toContain("Selecione um documento do projeto para ver o resultado.");
  });
});

describe("monitor da fila (5.2, US1)", () => {
  it("lista documentos ativos com status, motor pedido, hora e sem percentual, barra nem ETA", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30), doc(10, "pending", 31)]));
    api.getJobs.mockResolvedValue([job(30, 9, "running", "docling"), job(31, 10, "pending", "auto")]);
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("doc-10.pdf"));
    await until(() => text().includes("Motor pedido: docling"));
    expect(text()).toContain("Processando");
    expect(text()).toContain("Na fila");
    expect(text()).toContain("Motor pedido: auto");
    expect(text()).not.toMatch(/%|ETA|restante/i);
    expect(h.target.querySelector("progress, [role='progressbar']")).toBeNull();
  });

  it("eventos ao vivo atualizam só a linha do documento: progresso, tentativa, aviso e final", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30), doc(10, "running", 31)]));
    api.getJobs.mockResolvedValue([job(30, 9), job(31, 10)]);
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("doc-10.pdf"));
    emit(live("progress", 30, 9, "Convertendo página 3", { attempt: 2 }), live("warning", 31, 10, "Tabela difícil"));
    await until(() => text().includes("Convertendo página 3"));
    const rows = Array.from(h.target.querySelectorAll<HTMLElement>("[data-active-row]"));
    expect(rows[0].textContent).toContain("Tentativa 2");
    expect(rows[0].textContent).not.toContain("Tabela difícil");
    expect(rows[1].textContent).toContain("Tabela difícil");
    expect(rows[1].textContent).toContain("Processando");

    emit(live("jobState", 30, 9, "Concluído em 3 s", { status: "succeeded" }));
    await until(() => h.target.querySelector("[data-finished-row]") !== null);
    expect(h.target.querySelectorAll("[data-active-row]")).toHaveLength(1);
    expect(h.target.querySelector("[data-finished-row]")!.textContent).toContain("Concluído");
    expect(text()).toContain("Finalizados nesta sessão");
    expect(text()).toContain("Concluído: 1");

    // evento tardio do mesmo job não reabre a linha final
    emit(live("progress", 30, 9, "atrasado"));
    await tick(10);
    expect(h.target.querySelectorAll("[data-active-row]")).toHaveLength(1);
  });

  it("nome desconhecido mostra o id do documento, nunca um nome suposto", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    h.render(ProcessingPanel, panelProps());
    await tick();
    processingState.rows.set(77, {
      documentId: 77,
      name: null,
      status: "running",
      jobId: 5,
      requestedEngine: null,
      requestedAt: null,
      attempt: null,
      lastMessage: null,
      warnings: [],
      cancelPending: false,
    });
    await tick();
    expect(h.target.querySelector("[data-active-row='77']")!.textContent).toContain("Documento nº 77");
    expect(h.target.querySelector("[data-active-row='77']")!.textContent).toContain("Motor pedido: —");
  });

  it("estado vazio em português e 'Atualizar' reconsulta os documentos", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([], false));
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("Nenhum documento em processamento"));
    const before = api.getProcessingSnapshot.mock.calls.length;
    exact("Atualizar")!.click();
    await tick();
    expect(api.getProcessingSnapshot.mock.calls.length).toBeGreaterThan(before);
  });

  it("'Mostrar mais' revela as linhas além de 50", async () => {
    const many = Array.from({ length: 60 }, (_, index) => doc(index + 1, "pending", index + 1000));
    api.getProcessingSnapshot.mockResolvedValue(snapshot(many));
    api.getJobs.mockResolvedValue([]);
    h.render(ProcessingPanel, panelProps());
    await until(() => h.target.querySelectorAll("[data-active-row]").length === 50);
    expect(text()).toContain("10 itens ocultos");
    exact("Mostrar mais")!.click();
    await until(() => h.target.querySelectorAll("[data-active-row]").length === 60);
    expect(exact("Mostrar mais")).toBeUndefined();
  });

  it("selecionar uma linha chama onSelect com o documento", async () => {
    const props = panelProps();
    h.render(ProcessingPanel, props);
    await until(() => text().includes("doc-9.pdf"));
    h.button("doc-9.pdf")!.click();
    expect(props.onSelect).toHaveBeenCalledWith(9);
  });
});

describe("avisos do fluxo e do consumidor (5.2.2)", () => {
  it("fluxo interrompido avisa; recusa 503 mostra a mensagem e 'Tentar de novo' reabre o fluxo", async () => {
    api.openProjectEvents.mockRejectedValueOnce(apiError(503, "too_many_streams", "Muitos acompanhamentos abertos."));
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("Muitos acompanhamentos abertos."));
    expect(text()).toContain("Acompanhamento ao vivo interrompido");
    expect(text()).toContain('Use "Tentar de novo"');
    api.openProjectEvents.mockClear();
    exact("Tentar de novo")!.click();
    await tick();
    expect(api.openProjectEvents).toHaveBeenCalledTimes(1);
    expect(text()).not.toContain("Muitos acompanhamentos abertos.");
  });

  it("API indisponível: o fluxo interrompido oferece 'Tentar de novo', que refaz a abertura na hora", async () => {
    api.openProjectEvents.mockRejectedValueOnce({ code: "apiUnavailable", detail: null });
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("Acompanhamento ao vivo interrompido"));
    api.openProjectEvents.mockClear();
    exact("Tentar de novo")!.click();
    await tick();
    expect(api.openProjectEvents).toHaveBeenCalledTimes(1);
  });

  it("projeto inexistente (404) avisa e chama onGone, sem nova tentativa", async () => {
    api.openProjectEvents.mockRejectedValueOnce(apiError(404, "not_found", "Projeto não encontrado."));
    const props = panelProps();
    h.render(ProcessingPanel, props);
    await until(() => props.onGone.mock.calls.length > 0);
    expect(text()).toContain("O projeto não existe mais.");
    await tick(10);
    expect(api.openProjectEvents).toHaveBeenCalledTimes(1);
  });

  it("consumidor parado: 'O processamento está parado' com a orientação para Infraestrutura", async () => {
    api.getConsumerStatus.mockResolvedValue({ consumerConnected: false, publisherConnected: true });
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("O processamento está parado"));
    expect(text()).toContain("Confira a stack em Infraestrutura.");
  });

  it("falha da consulta de documentos mostra a mensagem em português e a ação 'Atualizar' continua", async () => {
    api.getProcessingSnapshot.mockRejectedValue({ code: "apiUnavailable", detail: null });
    h.render(ProcessingPanel, panelProps({ port: 8777 }));
    await until(() => h.target.querySelector("[role='alert']") !== null);
    expect(text()).toContain("8777");
    expect(exact("Atualizar")).toBeDefined();
  });
});

describe("cancelar (5.2.3, US2)", () => {
  const cancelButtons = () => Array.from(h.target.querySelectorAll<HTMLButtonElement>("[data-active-row] button")).filter((b) => b.textContent!.trim().startsWith("Cancel"));

  it("só para pending/running; pede confirmação e só então cancela o job indicado", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30), doc(10, "pending", 31)]));
    api.getJobs.mockResolvedValue([job(30, 9), job(31, 10, "pending")]);
    api.cancelJob.mockResolvedValue(job(30, 9, "cancelled"));
    h.render(ProcessingPanel, panelProps());
    await until(() => cancelButtons().length === 2);
    cancelButtons()[0].click();
    await tick();
    const dialog = h.target.querySelector('[role="dialog"]')!;
    expect(dialog.textContent).toContain("Cancelar o processamento");
    expect(api.cancelJob).not.toHaveBeenCalled();
    Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent === "Cancelar o job")!.click();
    await until(() => api.cancelJob.mock.calls.length === 1);
    expect(api.cancelJob).toHaveBeenCalledWith(30);
    await until(() => h.target.querySelector("[data-finished-row]") !== null);
    expect(h.target.querySelector("[data-finished-row]")!.textContent).toContain("Cancelado");
    expect(h.target.querySelectorAll("[data-active-row]")).toHaveLength(1);
    expect(text()).not.toContain("Cancelar tudo");
  });

  it("Esc na confirmação não cancela nada e devolve o foco ao botão que a abriu", async () => {
    h.render(ProcessingPanel, panelProps());
    await until(() => cancelButtons().length === 1);
    const opener = cancelButtons()[0];
    opener.click();
    await tick();
    h.target.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(api.cancelJob).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(opener);
  });

  it("409 mostra a mensagem em português e reconsulta o status real", async () => {
    api.cancelJob.mockRejectedValue(apiError(409, "invalid_transition", "O job já terminou."));
    h.render(ProcessingPanel, panelProps());
    await until(() => cancelButtons().length === 1);
    const before = api.getProcessingSnapshot.mock.calls.length;
    cancelButtons()[0].click();
    await tick();
    Array.from(h.target.querySelectorAll<HTMLElement>('[role="dialog"] button')).find((b) => b.textContent === "Cancelar o job")!.click();
    await until(() => text().includes("O job já terminou."));
    await until(() => api.getProcessingSnapshot.mock.calls.length > before);
  });

  it("segundo clique durante o pedido não faz outro pedido: botão desabilitado e 'Cancelando…'", async () => {
    let resolve!: (value: unknown) => void;
    api.cancelJob.mockReturnValue(new Promise((r) => (resolve = r)));
    h.render(ProcessingPanel, panelProps());
    await until(() => cancelButtons().length === 1);
    cancelButtons()[0].click();
    await tick();
    Array.from(h.target.querySelectorAll<HTMLElement>('[role="dialog"] button')).find((b) => b.textContent === "Cancelar o job")!.click();
    await until(() => text().includes("Cancelando…"));
    const pending = Array.from(h.target.querySelectorAll<HTMLButtonElement>("[data-active-row] button")).find((b) => b.textContent!.includes("Cancelando…"))!;
    expect(pending.disabled).toBe(true);
    pending.click();
    await tick();
    expect(api.cancelJob).toHaveBeenCalledTimes(1);
    resolve(job(30, 9, "cancelled"));
    await tick();
  });
});

describe("histórico do documento (5.3, US3)", () => {
  const withHistory = () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    api.getDocumentHistory.mockResolvedValue({
      events: [event(1, 30, "job_created", "Job criado"), event(2, 31, "job_failed", "Falhou"), event(3, 31, "evento_novo", "x")],
      offset: 0,
      nextOffset: 100,
    });
    api.getDocumentResult.mockResolvedValue({
      result: {
        jobId: 30,
        engine: "docling",
        quality,
        warnings: ["tabela sem cabeçalho"],
        createdAt: "2026-11-28T13:00:00Z",
        attempts: [attempt(1, { engine: "docling" })],
      },
    });
    api.getJobs.mockResolvedValue([job(30, 9, "succeeded", "auto"), { ...job(31, 9, "failed", "mineru"), errorSummary: "motor ausente" }]);
    api.getJobDetails.mockImplementation(async (jobId: number) => ({
      job: job(jobId, 9),
      attempts: jobId === 31 ? [attempt(2, { engine: "pymupdf", quality: null, error: "falha ao abrir" }), attempt(1, { engine: "mineru", quality: { ...quality, score: 40, accepted: false } })] : [],
    }));
  };
  const open = async () => {
    h.render(ProcessingPanel, panelProps({ selectedDocumentId: 9, selectedNode: { type: "document", name: "a.pdf", relativePath: "a.pdf", documentId: 9, status: "succeeded", hasResult: true } }));
    await until(() => text().includes("Resultado vigente"));
  };

  it("linha do tempo com tipo traduzido, data e mensagem; tipo desconhecido vira 'Outro evento'; 'Carregar mais' usa o offset", async () => {
    withHistory();
    await open();
    expect(text()).toContain("Job criado: Job criado");
    expect(text()).toContain("Job falhou: Falhou");
    expect(text()).toContain("Outro evento: x");
    api.getDocumentHistory.mockResolvedValueOnce({ events: [event(4, 30, "job_succeeded", "ok")], offset: 100, nextOffset: null });
    exact("Carregar mais")!.click();
    await until(() => text().includes("Job concluído: ok"));
    expect(api.getDocumentHistory).toHaveBeenLastCalledWith(9, 100);
    expect(exact("Carregar mais")).toBeUndefined();
  });

  it("resultado vigente destacado com motor, nota como recebida, 'aceita', avisos e 'Abrir Markdown'", async () => {
    withHistory();
    const props = panelProps({ selectedDocumentId: 9, selectedNode: null });
    h.render(ProcessingPanel, props);
    await until(() => text().includes("Resultado vigente"));
    const current = h.target.querySelector(".current-result")!;
    expect(current.textContent).toContain("Motor usado: docling");
    expect(current.textContent).toContain("Nota: 87,5");
    expect(current.textContent).toContain("aceita");
    expect(current.textContent).toContain("tabela sem cabeçalho");
    h.button("Abrir Markdown")!.click();
    expect(props.onOpenMarkdown).toHaveBeenCalledWith(9);
  });

  it("jobs com status, motor pedido e erro; expandir carrega as tentativas na ordem de position, sem inventar nota", async () => {
    withHistory();
    await open();
    await until(() => h.target.querySelector("[data-job-id='31']")?.textContent?.includes("motor ausente") === true);
    const item = h.target.querySelector("[data-job-id='31']") as HTMLElement;
    expect(item.textContent).toContain("Falhou");
    expect(item.textContent).toContain("Motor pedido: mineru");
    // Decision 17: o texto ISO original de cada data do resumo fica no `title`.
    const titles = Array.from(item.querySelectorAll<HTMLElement>(".field-hint [title]")).map((el) => el.title);
    expect(titles).toContain("2026-11-28T13:00:00Z");
    expect(api.getJobDetails).not.toHaveBeenCalledWith(31);
    item.querySelector<HTMLElement>("button")!.click();
    await until(() => item.textContent!.includes("falha ao abrir"));
    expect(api.getJobDetails).toHaveBeenCalledWith(31);
    const attempts = Array.from(item.querySelectorAll(".attempt")).map((li) => li.textContent!);
    expect(attempts[0]).toContain("Motor usado: mineru");
    expect(attempts[0]).toContain("Nota: 40");
    expect(attempts[0]).toContain("não aceita");
    expect(attempts[0]).toContain("Tabelas encontradas/esperadas: 2/3");
    expect(attempts[0]).toContain("Caracteres por página: 1800");
    expect(attempts[0]).toContain("12,3 s");
    expect(attempts[1]).toContain("Motor usado: pymupdf");
    expect(attempts[1]).toContain("Sem nota de qualidade");
    expect(attempts[1]).toContain("Erro: falha ao abrir");
  });

  it("job sem tentativas mostra 'Sem tentativas ainda'", async () => {
    withHistory();
    await open();
    await until(() => h.target.querySelector("[data-job-id='30']") !== null);
    h.target.querySelector<HTMLElement>("[data-job-id='30'] button")!.click();
    await until(() => h.target.querySelector("[data-job-id='30']")!.textContent!.includes("Sem tentativas ainda"));
  });

  it("documento sem jobs: 'Este documento ainda não foi processado'", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    h.render(ProcessingPanel, panelProps({ selectedDocumentId: 9 }));
    await until(() => text().includes("Este documento ainda não foi processado"));
    expect(text()).toContain("Nenhum evento registrado");
  });

  it("falha de uma parte avisa naquela parte e o restante continua visível", async () => {
    withHistory();
    api.getDocumentResult.mockRejectedValue(apiError(503, "data_dir_unavailable", "Pasta de dados indisponível."));
    h.render(ProcessingPanel, panelProps({ selectedDocumentId: 9 }));
    await until(() => text().includes("Pasta de dados indisponível."));
    expect(text()).toContain("Não foi possível carregar o resultado vigente.");
    await until(() => text().includes("Job criado: Job criado"));
    expect(text()).not.toContain("Este documento ainda não foi processado");
  });

  it("detalhe de job que falha mostra a mensagem só naquele job", async () => {
    withHistory();
    await open();
    api.getJobDetails.mockRejectedValue(apiError(404, "not_found", "Job não encontrado."));
    await until(() => h.target.querySelector("[data-job-id='31']") !== null);
    h.target.querySelector<HTMLElement>("[data-job-id='31'] button")!.click();
    await until(() => text().includes("Job não encontrado."));
    expect(text()).toContain("Não foi possível carregar as tentativas deste job.");
  });
});

describe("tentar de novo e reprocessar (5.4, US4)", () => {
  const withStatus = async (status: string, project: ProjectSummary = active) => {
    projectsState.open(project);
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    h.render(ProcessingPanel, panelProps({ selectedDocumentId: 9, selectedNode: { type: "document", name: "a.pdf", relativePath: "a.pdf", documentId: 9, status, hasResult: false } }));
    // As ações ficam na aba "Histórico do documento" do painel.
    h.target.querySelector<HTMLElement>("#processing-tab-history")!.click();
    await until(() => h.target.querySelector(".document-history") !== null);
  };
  const retry = () => exact("Tentar de novo");
  const reprocess = () => exact("Reprocessar com outro motor…");

  it("ações por status: failed/cancelled → as duas; succeeded → só reprocessar; running/not_processed → nenhuma", async () => {
    await withStatus("failed");
    expect(retry()).toBeDefined();
    expect(reprocess()).toBeDefined();
    h.teardown();
    h.setup();
    await withStatus("succeeded");
    expect(retry()).toBeUndefined();
    expect(reprocess()).toBeDefined();
    h.teardown();
    h.setup();
    await withStatus("running");
    expect(retry()).toBeUndefined();
    expect(reprocess()).toBeUndefined();
    h.teardown();
    h.setup();
    await withStatus("not_processed");
    expect(retry()).toBeUndefined();
    expect(reprocess()).toBeUndefined();
  });

  it("projeto arquivado: nenhuma ação que cria job", async () => {
    await withStatus("failed", archived);
    expect(retry()).toBeUndefined();
    expect(reprocess()).toBeUndefined();
  });

  it("'Tentar de novo' sem confirmação pede o job e avisa; os botões ficam desabilitados durante o pedido", async () => {
    let resolve!: (value: unknown) => void;
    api.retryDocument.mockReturnValue(new Promise((r) => (resolve = r)));
    await withStatus("failed");
    retry()!.click();
    await tick();
    expect(api.retryDocument).toHaveBeenCalledWith(1, 9);
    expect(retry()!.disabled).toBe(true);
    expect(reprocess()!.disabled).toBe(true);
    retry()!.click();
    expect(api.retryDocument).toHaveBeenCalledTimes(1);
    resolve({ job: job(40, 9, "pending"), failedToQueue: false });
    await until(() => text().includes("Novo job pedido"));
    expect(retry()!.disabled).toBe(false);
  });

  it("'Reprocessar…' abre o diálogo com exatamente os cinco motores, sem aviso de instalação, e só pede após confirmar", async () => {
    api.reprocessDocument.mockResolvedValue({ job: job(41, 9, "pending", "pymupdf"), failedToQueue: false });
    await withStatus("succeeded");
    reprocess()!.click();
    await tick();
    const dialog = h.target.querySelector('[role="dialog"]')!;
    const values = Array.from(dialog.querySelectorAll<HTMLInputElement>("input[type=radio]")).map((i) => i.value);
    expect(values).toEqual(["auto", "docling", "pymupdf", "mineru", "markitdown"]);
    expect(dialog.textContent).not.toMatch(/instalad/i);
    const confirm = Array.from(dialog.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === "Reprocessar")!;
    expect(confirm.disabled).toBe(true);
    dialog.querySelector<HTMLInputElement>("input[value=pymupdf]")!.click();
    await tick();
    expect(confirm.disabled).toBe(false);
    expect(api.reprocessDocument).not.toHaveBeenCalled();
    confirm.click();
    await until(() => api.reprocessDocument.mock.calls.length === 1);
    expect(api.reprocessDocument).toHaveBeenCalledWith(1, 9, "pymupdf");
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
  });

  it("Esc no diálogo de motor não pede nada e devolve o foco ao botão", async () => {
    await withStatus("succeeded");
    const opener = reprocess()!;
    opener.click();
    await tick();
    h.target.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(api.reprocessDocument).not.toHaveBeenCalled();
    expect(document.activeElement).toBe(opener);
  });

  it("a lista de motores é a lista fixa de cinco valores", () => {
    expect(ENGINE_CHOICES.map((choice) => choice.value)).toEqual(["auto", "docling", "pymupdf", "mineru", "markitdown"]);
    h.render(EngineDialog, { documentName: "a.pdf", onConfirm: vi.fn(), onCancel: vi.fn() });
    expect(h.target.querySelectorAll("input[type=radio]")).toHaveLength(5);
    expect(h.target.querySelector("input:checked")).toBeNull();
  });

  it.each([
    [409, "active_job_exists", "Já existe um job ativo.", "Já existe um job ativo."],
    [422, "validation_failed", "Motor inválido.", "Motor inválido."],
    [503, "broker_unavailable", "Fila indisponível.", "Fila indisponível."],
  ])("erro %s %s mostra a mensagem recebida em português", async (status, code, message, expected) => {
    api.retryDocument.mockRejectedValue(apiError(status as number, code as string, message as string));
    await withStatus("failed");
    retry()!.click();
    await until(() => text().includes(expected as string));
  });

  it("503 com o job falho registrado: informa que a fila está fora do ar e que o job ficou falho", async () => {
    api.retryDocument.mockResolvedValue({ job: job(42, 9, "failed"), failedToQueue: true });
    await withStatus("failed");
    retry()!.click();
    await until(() => text().includes("A fila está fora do ar; o job ficou registrado como falho."));
  });

  it("status que mudou no servidor (invalidParams) vira mensagem em português", async () => {
    api.retryDocument.mockRejectedValue({ code: "invalidParams", detail: null });
    await withStatus("failed");
    retry()!.click();
    await until(() => text().includes("O status do documento mudou."));
  });

  it("depois do pedido o painel reconsulta árvore e histórico", async () => {
    api.retryDocument.mockResolvedValue({ job: job(43, 9, "pending"), failedToQueue: false });
    const props = panelProps({ selectedDocumentId: 9, selectedNode: { type: "document", name: "a.pdf", relativePath: "a.pdf", documentId: 9, status: "failed", hasResult: false } });
    api.getProcessingSnapshot.mockResolvedValue(snapshot([]));
    h.render(ProcessingPanel, props);
    await until(() => retry() !== undefined);
    const before = api.getDocumentHistory.mock.calls.length;
    retry()!.click();
    await until(() => props.onRefreshTree.mock.calls.length > 0);
    expect(api.getDocumentHistory.mock.calls.length).toBeGreaterThan(before);
  });
});

describe("exportação (5.5, US5)", () => {
  // O botão da exportação fica na aba "Exportar" do painel (a aba em si também começa com "Exportar").
  const exportButton = () => h.target.querySelector<HTMLButtonElement>(".export-box button") ?? undefined;

  it("habilitada só com resultado vigente; sem ele aparece desabilitada com o motivo", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([], false));
    h.render(ProcessingPanel, panelProps());
    await until(() => text().includes("Nenhum documento convertido para exportar"));
    expect(exportButton()!.disabled).toBe(true);
  });

  it("'Exportando…' durante o pedido (sem segundo pedido) e 'Exportação concluída' com tamanho e nota do LEIA-ME", async () => {
    let resolve!: (value: unknown) => void;
    api.exportProjectMarkdown.mockReturnValue(new Promise((r) => (resolve = r)));
    h.render(ProcessingPanel, panelProps());
    await until(() => exportButton() !== undefined && !exportButton()!.disabled);
    exportButton()!.click();
    await tick();
    expect(exportButton()!.textContent!.trim()).toBe("Exportando…");
    expect(exportButton()!.disabled).toBe(true);
    exportButton()!.click();
    expect(api.exportProjectMarkdown).toHaveBeenCalledTimes(1);
    expect(api.exportProjectMarkdown).toHaveBeenCalledWith(1);
    resolve({ saved: true, sizeBytes: 1536 });
    await until(() => text().includes("Exportação concluída"));
    expect(text()).toContain("1,5 KiB");
    expect(text()).toContain("LEIA-ME.txt");
    expect(exportButton()!.textContent!.trim()).toBe("Exportar Markdown (.zip)");
  });

  it("diálogo cancelado não mostra mensagem nenhuma", async () => {
    api.exportProjectMarkdown.mockResolvedValue({ saved: false, sizeBytes: null });
    h.render(ProcessingPanel, panelProps());
    await until(() => exportButton() !== undefined && !exportButton()!.disabled);
    exportButton()!.click();
    await tick();
    expect(text()).not.toContain("Exportação concluída");
    expect(h.target.querySelector("[role='alert']")).toBeNull();
  });

  it("erros da API e de gravação aparecem em português; exportação de outro cliente (409) permite tentar de novo", async () => {
    api.exportProjectMarkdown.mockRejectedValueOnce(apiError(409, "export_in_progress", "Já há uma exportação em andamento."));
    h.render(ProcessingPanel, panelProps());
    await until(() => exportButton() !== undefined && !exportButton()!.disabled);
    exportButton()!.click();
    await until(() => text().includes("Já há uma exportação em andamento."));
    expect(text()).toContain("Tente de novo daqui a pouco.");
    expect(exportButton()!.disabled).toBe(false);
    api.exportProjectMarkdown.mockRejectedValueOnce(apiError(413, "payload_too_large", "O zip passa do limite."));
    exportButton()!.click();
    await until(() => text().includes("O zip passa do limite."));
  });

  it("projeto arquivado: a exportação continua disponível", async () => {
    projectsState.open(archived);
    h.render(ProcessingPanel, panelProps());
    await until(() => exportButton() !== undefined && !exportButton()!.disabled);
  });
});

describe("texto puro, foco e marcas (5.6)", () => {
  it("nenhum componente novo usa {@html}", () => {
    const names = ["ProcessingPanel", "QueueMonitor", "DocumentHistory", "JobAttempts", "EngineDialog", "ExportButton"];
    for (const name of names) {
      const source = svelteSources[`../src/components/${name}.svelte`];
      expect(source, name).toBeDefined();
      expect(source).not.toContain("{@html");
    }
  });

  it("mensagens, avisos, erros e nomes com marcação aparecem literais, sem criar elementos", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30, "<img src=x onerror=alert(1)>.pdf")]));
    api.getDocumentHistory.mockResolvedValue({ events: [event(1, 30, "job_failed", "<b>negrito</b> & <i>x</i>")], offset: 0, nextOffset: null });
    api.getJobs.mockResolvedValue([{ ...job(30, 9, "running"), errorSummary: "<script>x</script>" }]);
    h.render(ProcessingPanel, panelProps({ selectedDocumentId: 9 }));
    await until(() => text().includes("<img src=x onerror=alert(1)>.pdf"));
    emit(live("progress", 30, 9, "**não é markdown** <u>x</u>"), live("warning", 30, 9, "<a href='x'>aviso</a>"));
    await until(() => text().includes("<a href='x'>aviso</a>"));
    expect(text()).toContain("**não é markdown** <u>x</u>");
    await until(() => text().includes("<b>negrito</b> & <i>x</i>"));
    await until(() => text().includes("<script>x</script>"));
    expect(h.target.querySelector("img, b, i, u, a, script")).toBeNull();
  });

  it("todo status tem marca além da cor (rótulo + ícone de forma própria)", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30), doc(10, "pending", 31)]));
    h.render(ProcessingPanel, panelProps());
    await until(() => h.target.querySelectorAll(".status-badge").length >= 2);
    const shapes = new Set<string>();
    for (const badge of Array.from(h.target.querySelectorAll(".status-badge"))) {
      const icon = badge.querySelector("svg[aria-hidden='true'] path")!;
      expect(icon.getAttribute("d")).not.toBe("");
      shapes.add(icon.getAttribute("d")!);
      expect(badge.textContent!.trim()).not.toBe("");
    }
    expect(shapes.size).toBe(2); // "Processando" e "Na fila" não se distinguem só pela cor
  });

  it("navegação só por teclado: botões nativos alcançáveis, sem tabindex positivo; título do monitor focável por programa", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30)]));
    h.render(ProcessingPanel, panelProps());
    await until(() => h.button("doc-9.pdf") !== undefined);
    const controls = Array.from(h.target.querySelectorAll<HTMLElement>("button"));
    expect(controls.length).toBeGreaterThan(2);
    for (const control of controls) expect(control.tabIndex).toBeLessThanOrEqual(0);
    const title = h.target.querySelector<HTMLElement>("#queue-monitor-title")!;
    expect(title.getAttribute("tabindex")).toBe("-1");
  });

  it("linha que sai do monitor com o foco dentro: o foco vai para a próxima linha", async () => {
    api.getProcessingSnapshot.mockResolvedValue(snapshot([doc(9, "running", 30), doc(10, "running", 31)]));
    api.getJobs.mockResolvedValue([job(30, 9), job(31, 10)]);
    h.render(ProcessingPanel, panelProps());
    await until(() => h.target.querySelectorAll("[data-active-row]").length === 2);
    h.button("doc-9.pdf")!.focus();
    emit(live("jobState", 30, 9, "fim", { status: "succeeded" }));
    await until(() => h.target.querySelectorAll("[data-active-row]").length === 1);
    await tick();
    expect(document.activeElement).toBe(h.target.querySelector("[data-active-row] .monitor-select"));
  });
});
