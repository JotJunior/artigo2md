// Tarefa 8.5.4 (desktop-index): opção "Indexar automaticamente os documentos novos" (US7, FR-030): alternar mostra o valor
// devolvido pela API, erro reverte e mostra a message, aviso antes da carga completa e desabilitada em projeto arquivado.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
  setIndexAuto: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import { indexMessages } from "../src/lib/index-messages";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AppError, IndexStatus, ProjectSummary } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const archived: ProjectSummary = { ...active, status: "archived" };
const apiError = (status: number, code: string, message: string): AppError => ({ code: "apiError", detail: null, api: { status, code, message } });

function status(over: Partial<IndexStatus> = {}): IndexStatus {
  return {
    projectId: 1,
    embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
    counts: { total: 12, eligible: 10, indexed: 10, failed: 0, pending: 0, inProgress: 0, outdated: 0, notEligible: 2, absent: 0 },
    searchableChunks: 40,
    autoIndex: false,
    fullLoadConfirmedAt: "2026-12-10T10:00:00Z",
    currentRequest: null,
    ...over,
  };
}

const h = new Harness();
let current: IndexStatus;

async function settle(): Promise<void> {
  for (let i = 0; i < 5; i += 1) {
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
  }
}

const input = () => h.target.querySelector<HTMLInputElement>("[data-index-auto-input]")!;
const stateText = () => h.target.querySelector("[data-index-auto-state]")!.textContent;
const polite = () => h.target.querySelector('[data-announcer="polite"]')!.textContent ?? "";

async function mountPanel(): Promise<void> {
  h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: { snapshot: null } });
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = status();
  api.getIndexStatus.mockImplementation(async () => current);
  api.getIndexSample.mockRejectedValue(apiError(404, "not_found", "Nenhuma amostra pedida."));
  api.listIndexDocuments.mockResolvedValue({ documents: [], total: 0, limit: 100, offset: 0 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

describe("IndexAutoSetting (FR-030)", () => {
  it("mostra o valor atual de auto_index da API", async () => {
    await mountPanel();
    expect(input().checked).toBe(false);
    expect(stateText()).toBe("desligada");
    expect(h.target.querySelector("[data-index-auto]")!.textContent).toContain(indexMessages.autoOption);
  });

  it("alternar grava pela API e passa a mostrar o valor DEVOLVIDO por ela", async () => {
    // a API devolve o oposto do pedido: a tela segue a API
    api.setIndexAuto.mockImplementation(async () => {
      current = status({ autoIndex: false });
      return current;
    });
    await mountPanel();
    input().click();
    await settle();
    expect(api.setIndexAuto).toHaveBeenCalledWith(1, true);
    expect(input().checked).toBe(false);
    expect(stateText()).toBe("desligada");
    api.setIndexAuto.mockImplementation(async () => {
      current = status({ autoIndex: true });
      return current;
    });
    input().click();
    await settle();
    expect(api.setIndexAuto).toHaveBeenLastCalledWith(1, true);
    expect(input().checked).toBe(true);
    expect(stateText()).toBe("ligada");
    expect(polite()).toBe("Indexação automática ligada.");
  });

  it("erro volta ao valor anterior e mostra a message da API", async () => {
    api.setIndexAuto.mockRejectedValue(apiError(503, "database_unavailable", "O banco de dados está indisponível."));
    await mountPanel();
    input().click();
    await settle();
    expect(input().checked).toBe(false);
    expect(stateText()).toBe("desligada");
    expect(h.target.querySelector("[data-index-error]")!.textContent).toContain("O banco de dados está indisponível.");
    expect(h.target.querySelector("[data-index-auto]")!.textContent).toContain(indexMessages.autoSaveFailed);
  });

  it("antes da carga completa confirmada explica que a escolha só vale depois dela; depois, o texto some", async () => {
    current = status({ fullLoadConfirmedAt: null });
    await mountPanel();
    expect(h.target.querySelector("[data-index-auto]")!.textContent).toContain(indexMessages.autoBeforeFullLoad);
    h.teardown();
    h.setup();
    current = status();
    await mountPanel();
    expect(h.target.querySelector("[data-index-auto]")!.textContent).not.toContain(indexMessages.autoBeforeFullLoad);
  });

  it("projeto arquivado: opção desabilitada com a explicação e nenhuma gravação", async () => {
    projectsState.open(archived);
    await mountPanel();
    expect(input().disabled).toBe(true);
    expect(h.target.querySelector("[data-index-auto]")!.textContent).toContain(indexMessages.disabledArchived);
    input().click();
    await settle();
    expect(api.setIndexAuto).not.toHaveBeenCalled();
  });

  it("409 project_archived (arquivado em outra janela): mostra a message, recarrega e volta ao valor anterior", async () => {
    api.setIndexAuto.mockRejectedValue(apiError(409, "project_archived", "O projeto está arquivado e não aceita alterações."));
    await mountPanel();
    const reads = api.getIndexStatus.mock.calls.length;
    input().click();
    await settle();
    expect(input().checked).toBe(false);
    expect(h.target.querySelector("[data-index-error]")!.textContent).toContain("O projeto está arquivado e não aceita alterações.");
    expect(api.getIndexStatus.mock.calls.length).toBeGreaterThan(reads);
  });
});
