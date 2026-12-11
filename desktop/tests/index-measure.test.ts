// Tarefa 9.4.1 (desktop-index): SC-003 / FR-018 — a mudança de andamento do pedido aparece na aba "Índice" em até 5 s,
// medida com relógio falso. O valor `[PROPOSTA]` de consulta (2 s, `INDEX_POLL_MS`) é registrado ao lado do medido.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import { INDEX_POLL_MS } from "../src/lib/index.svelte";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { IndexStatus, ProjectSummary } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const h = new Harness();
let current: IndexStatus;

const running = (done: number): IndexStatus => ({
  projectId: 1,
  embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
  counts: { total: 12, eligible: 10, indexed: done, failed: 0, pending: 10 - done, inProgress: 0, outdated: 0, notEligible: 2, absent: 0 },
  searchableChunks: 0,
  autoIndex: false,
  fullLoadConfirmedAt: null,
  currentRequest: { id: 4, kind: "sample", done, total: 10 },
});

/** Avança o relógio falso em passos de 100 ms até a condição valer; devolve os ms decorridos. */
async function elapsedUntil(condition: () => boolean, limitMs: number): Promise<number> {
  let elapsed = 0;
  while (!condition() && elapsed <= limitMs) {
    await vi.advanceTimersByTimeAsync(100);
    flushSync();
    elapsed += 100;
  }
  return elapsed;
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = running(1);
  api.getIndexStatus.mockImplementation(async () => current);
  api.getIndexSample.mockRejectedValue({ code: "apiError", detail: null, api: { status: 404, code: "not_found", message: "Nenhuma amostra pedida." } });
  api.listIndexDocuments.mockResolvedValue({ documents: [], total: 0, limit: 100, offset: 0 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

describe("SC-003: o andamento aparece em até 5 s", () => {
  it("o valor proposto de consulta (2 s) cabe na meta de 5 s", () => {
    expect(INDEX_POLL_MS).toBe(2000);
    expect(INDEX_POLL_MS).toBeLessThanOrEqual(5000);
  });

  it("pior caso: a API muda logo depois de uma consulta e a tela mostra a mudança em até 5 s", async () => {
    h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: { snapshot: null } });
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
    const line = () => h.target.querySelector("[data-index-request]")?.textContent ?? "";
    expect(line()).toContain("1 de 10");
    // a consulta seguinte só ocorre daqui a INDEX_POLL_MS: a mudança acontece logo após a leitura
    await vi.advanceTimersByTimeAsync(50);
    current = running(7);
    const elapsed = await elapsedUntil(() => line().includes("7 de 10"), 6000);
    console.info(`SC-003: mudança refletida em ${elapsed} ms (consulta proposta: ${INDEX_POLL_MS} ms; meta: 5000 ms)`);
    expect(line()).toContain("7 de 10");
    expect(elapsed).toBeLessThanOrEqual(5000);
    expect(elapsed).toBeLessThanOrEqual(INDEX_POLL_MS);
  });

  it("com a API sem resposta, 'sem resposta' aparece em até uma consulta mais o prazo de leitura (2 s + 5 s)", async () => {
    h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: { snapshot: null } });
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
    api.getIndexStatus.mockImplementation(() => new Promise(() => {}));
    const elapsed = await elapsedUntil(() => h.target.querySelector("[data-index-no-response]") !== null, 12000);
    console.info(`SC-003: "sem resposta" apareceu em ${elapsed} ms (consulta ${INDEX_POLL_MS} ms + prazo de leitura 5000 ms)`);
    expect(h.target.querySelector("[data-index-no-response]")).not.toBeNull();
    expect(elapsed).toBeLessThanOrEqual(INDEX_POLL_MS + 5000 + 100);
  });
});
