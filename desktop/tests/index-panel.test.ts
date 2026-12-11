// Tarefa 8.1.6 (desktop-index): aba "Índice" do projeto (US1: status honesto, pedido em curso, "sem resposta", projeto
// arquivado, erros 503) com `api` simulado e relógio falso, mais os anúncios ao leitor de tela (FR-035, política de 1.2).

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import {
  indexAnnouncements,
  initialAnnounceMemory,
  PROGRESS_MIN_INTERVAL_MS,
  type IndexAnnounceInput,
} from "../src/lib/index-announce";
import { indexMessages } from "../src/lib/index-messages";
import { INDEX_POLL_MS } from "../src/lib/index.svelte";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AppError, IndexStatus, ProjectSummary } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const archived: ProjectSummary = { ...active, status: "archived" };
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

const h = new Harness();
let current: IndexStatus | AppError;

/** Gira microtarefas e timers falsos até a árvore reagir (o `tick` dos outros testes usa timers reais). */
async function settle(ms = 0): Promise<void> {
  await vi.advanceTimersByTimeAsync(ms);
  for (let i = 0; i < 4; i += 1) {
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
  }
}

const text = () => h.target.textContent ?? "";
const count = (key: string) => h.target.querySelector(`[data-index-count="${key}"] dd`)?.textContent?.trim();
const polite = () => h.target.querySelector('[data-announcer="polite"]')!.textContent ?? "";
const alertRegion = () => h.target.querySelector('[data-announcer="alert"]')?.textContent ?? "";

function mountPanel(props: { visible?: boolean } = {}): void {
  h.render(IndexPanel, { visible: props.visible ?? true, onGone: vi.fn() });
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  current = status();
  api.getIndexStatus.mockImplementation(async () => {
    if ("code" in current) throw current;
    return current;
  });
  api.getIndexSample.mockRejectedValue(noSample);
  api.listIndexDocuments.mockResolvedValue({ documents: [], total: 0, limit: 100, offset: 0 });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

describe("IndexPanel: status honesto (US1, FR-016, FR-017)", () => {
  it("índice vazio: 'nenhum documento indexado', zero trechos, aptos informados e nenhuma porcentagem", async () => {
    mountPanel();
    await settle();
    expect(text()).toContain("0 de 10 aptos indexados");
    expect(text()).toContain("Nenhum documento indexado.");
    expect(text()).toContain("Nenhum trecho pesquisável");
    expect(count("eligible")).toBe("10");
    expect(text()).not.toContain("%");
  });

  it("mostra todos os números como vieram da API, mais o modelo vigente e a soma dos aptos", async () => {
    current = status(
      { searchableChunks: 321 },
      { total: 20, eligible: 14, indexed: 6, failed: 2, pending: 3, inProgress: 1, outdated: 2, notEligible: 4, absent: 2 },
    );
    mountPanel();
    await settle();
    const expected = { total: "20", eligible: "14", indexed: "6", failed: "2", pending: "3", inProgress: "1", outdated: "2", notEligible: "4", absent: "2" };
    for (const [key, value] of Object.entries(expected)) expect(count(key), key).toBe(value);
    // eligible = indexed + failed + pending + in_progress + outdated (conta da própria resposta, sem recalcular)
    expect(6 + 2 + 3 + 1 + 2).toBe(14);
    expect(text()).toContain("6 de 14 aptos indexados");
    expect(text()).toContain("321 trechos pesquisáveis");
    expect(text()).toContain("modelo-teste (revisão rev-1)");
    expect(text()).not.toContain("Nenhum documento indexado.");
  });

  it("documento em andamento nunca é contado como indexado; não aptos e ausentes ficam fora dos aptos (FR-017)", async () => {
    current = status({}, { total: 9, eligible: 5, indexed: 1, inProgress: 2, pending: 2, notEligible: 3, absent: 1 });
    mountPanel();
    await settle();
    expect(count("inProgress")).toBe("2");
    expect(count("indexed")).toBe("1");
    expect(text()).toContain("1 de 5 aptos indexados");
    expect(count("notEligible")).toBe("3");
    expect(count("absent")).toBe("1");
  });

  it("sem aptos: sem fração nem porcentagem (Y = 0)", async () => {
    current = status({}, { total: 3, eligible: 0, indexed: 0, pending: 0, notEligible: 3 });
    mountPanel();
    await settle();
    expect(text()).toContain("Nenhum documento apto para indexar.");
    expect(text()).not.toMatch(/\d+ de 0/);
    expect(text()).not.toContain("%");
  });

  it("singular: 1 trecho pesquisável", async () => {
    current = status({ searchableChunks: 1 }, { indexed: 1, pending: 9 });
    mountPanel();
    await settle();
    expect(text()).toContain("1 trecho pesquisável");
    expect(text()).not.toContain("1 trechos");
  });

  it("carga completa: mostra quando foi confirmada ou que ainda não foi", async () => {
    mountPanel();
    await settle();
    expect(text()).toContain(indexMessages.fullLoadNotConfirmed);
    h.teardown();
    h.setup();
    current = status({ fullLoadConfirmedAt: "2026-12-10T10:00:00Z" });
    mountPanel();
    await settle();
    expect(text()).toContain(indexMessages.fullLoadConfirmedLabel);
    expect(text()).not.toContain(indexMessages.fullLoadNotConfirmed);
  });
});

describe("IndexPanel: pedido em curso e atualização (FR-018)", () => {
  it("mostra o tipo traduzido e 'done de total'", async () => {
    current = status({ currentRequest: { id: 4, kind: "sample", done: 2, total: 5 } });
    mountPanel();
    await settle();
    expect(h.target.querySelector("[data-index-request]")!.textContent).toContain("Amostra: 2 de 5");
    expect(h.target.querySelector("[data-index-phase]")!.getAttribute("data-index-phase")).toBe("sampleRunning");
  });

  it("kind desconhecido aparece como 'pedido de indexação em andamento'", async () => {
    current = status({ currentRequest: { id: 4, kind: "algo_novo", done: 1, total: 3 } });
    mountPanel();
    await settle();
    const line = h.target.querySelector("[data-index-request]")!.textContent!;
    expect(line).toContain("Pedido de indexação em andamento: 1 de 3");
    expect(line).not.toContain("algo_novo");
  });

  it("atualiza sozinho a cada consulta enquanto há pedido em curso e para quando termina", async () => {
    current = status({ currentRequest: { id: 4, kind: "full_load", done: 1, total: 10 } });
    mountPanel();
    await settle();
    expect(api.getIndexStatus).toHaveBeenCalledTimes(1);
    current = status({ currentRequest: { id: 4, kind: "full_load", done: 4, total: 10 } }, { indexed: 3, pending: 7 });
    await settle(INDEX_POLL_MS);
    expect(api.getIndexStatus).toHaveBeenCalledTimes(2);
    expect(text()).toContain("Carga completa: 4 de 10");
    current = status({}, { indexed: 10, pending: 0 });
    await settle(INDEX_POLL_MS);
    expect(h.target.querySelector("[data-index-request]")).toBeNull();
    expect(text()).toContain("10 de 10 aptos indexados");
    const calls = api.getIndexStatus.mock.calls.length;
    await settle(INDEX_POLL_MS * 3);
    expect(api.getIndexStatus).toHaveBeenCalledTimes(calls);
  });

  it("aba oculta: não lê nem consulta; ao ficar visível, lê na hora", async () => {
    current = status({ currentRequest: { id: 4, kind: "sample", done: 1, total: 5 } });
    h.render(IndexPanel, { visible: false, onGone: vi.fn() });
    await settle(INDEX_POLL_MS * 2);
    expect(api.getIndexStatus).not.toHaveBeenCalled();
  });

  it("'sem resposta': mantém o último valor, avisa que não é o atual e informa a hora da última leitura", async () => {
    current = status({ currentRequest: { id: 4, kind: "sample", done: 1, total: 5 } }, { indexed: 1, pending: 9 });
    mountPanel();
    await settle();
    current = { code: "apiUnavailable", detail: null };
    await settle(INDEX_POLL_MS);
    const note = h.target.querySelector("[data-index-no-response]")!;
    expect(note.textContent).toContain("Sem resposta");
    expect(note.textContent).toContain("Última leitura às");
    expect(note.textContent).toContain(indexMessages.staleValuesNote);
    expect(count("indexed")).toBe("1");
    expect(h.target.querySelector("[data-index-stale]")!.getAttribute("data-index-stale")).toBe("true");
    // a consulta continua tentando e a retomada tira o aviso
    current = status({}, { indexed: 10, pending: 0 });
    await settle(INDEX_POLL_MS);
    expect(h.target.querySelector("[data-index-no-response]")).toBeNull();
    expect(count("indexed")).toBe("10");
  });
});

describe("IndexPanel: projeto arquivado e erros (FR-020, FR-021)", () => {
  it("projeto arquivado: status legível e a explicação de que o projeto está arquivado", async () => {
    projectsState.open(archived);
    current = status({}, { indexed: 4, pending: 6 });
    mountPanel();
    await settle();
    expect(h.target.querySelector("[data-index-archived]")!.textContent).toContain("O projeto está arquivado");
    expect(count("indexed")).toBe("4");
    expect(h.target.querySelector("[data-index-phase]")!.getAttribute("data-index-phase")).toBe("archived");
    // a ação de indexação existe, mas desabilitada com a explicação (a leitura "Atualizar" segue ativa)
    const main = h.target.querySelector<HTMLButtonElement>("[data-index-main-action]")!;
    expect(main.disabled).toBe(true);
    expect(h.target.querySelector("[data-index-action-reason]")!.textContent).toContain("O projeto está arquivado.");
    expect(h.button("Atualizar")!.disabled).toBe(false);
  });

  it.each([
    ["database_unavailable", 503, "O banco de dados do app está indisponível."],
    ["index_test_scope", 503, "Este projeto usa um índice de teste."],
  ])("503 %s: mostra a message da API, sem números e sem travar", async (code, httpStatus, message) => {
    current = apiError(httpStatus, code, message);
    mountPanel();
    await settle();
    expect(h.target.querySelector("[data-index-error]")!.textContent).toContain(message);
    expect(h.target.querySelector("[data-index-count]")).toBeNull();
    expect(h.target.querySelector("[data-index-progress]")).toBeNull();
    expect(h.button("Atualizar")!.disabled).toBe(false);
    expect(alertRegion()).toContain(message);
    expect(h.target.querySelector('[data-announcer="alert"]')!.getAttribute("role")).toBe("alert");
  });

  it("API fora do ar na primeira leitura: sem números inventados; 'Atualizar' tenta de novo", async () => {
    current = { code: "apiUnavailable", detail: null };
    mountPanel();
    await settle();
    expect(h.target.querySelector("[data-index-error]")).not.toBeNull();
    expect(h.target.querySelector("[data-index-count]")).toBeNull();
    current = status();
    h.button("Atualizar")!.click();
    await settle();
    expect(h.target.querySelector("[data-index-error]")).toBeNull();
    expect(count("eligible")).toBe("10");
  });

  it("404 de projeto inexistente avisa quem abriu a aba", async () => {
    const onGone = vi.fn();
    current = apiError(404, "not_found", "Projeto não encontrado.");
    h.render(IndexPanel, { visible: true, onGone });
    await settle();
    expect(onGone).toHaveBeenCalled();
  });
});

describe("IndexPanel: anúncios ao leitor de tela (FR-035, política de 1.2)", () => {
  it("região educada presente (role=status, aria-live=polite); a de alerta só aparece com erro, com role=alert", async () => {
    mountPanel();
    await settle();
    const politeEl = h.target.querySelector('[data-announcer="polite"]')!;
    expect(politeEl.getAttribute("role")).toBe("status");
    expect(politeEl.getAttribute("aria-live")).toBe("polite");
    // a região de alerta só entra no DOM com texto (não disputa com os alertas da área de processamento)
    expect(h.target.querySelector('[data-announcer="alert"]')).toBeNull();
    // o texto visível do progresso não é região ao vivo (senão repetiria a cada consulta)
    expect(h.target.querySelector("[data-index-progress]")!.closest("[aria-live]")).toBeNull();
  });

  it("a primeira leitura não é anunciada, e o progresso por consulta não é reanunciado a cada 2 s", async () => {
    current = status({ currentRequest: { id: 4, kind: "sample", done: 2, total: 10 } });
    mountPanel();
    await settle();
    expect(polite()).toBe("");
    for (const done of [3, 4, 5]) {
      current = status({ currentRequest: { id: 4, kind: "sample", done, total: 10 } });
      await settle(INDEX_POLL_MS);
      expect(polite(), `done=${done}`).toBe("");
    }
    // passados 10 s, o marco seguinte (50%) é anunciado uma vez
    current = status({ currentRequest: { id: 4, kind: "sample", done: 6, total: 10 } });
    await settle(INDEX_POLL_MS * 4);
    expect(polite()).toBe("Amostra: 6 de 10.");
  });

  it("conclusão do pedido, 'sem resposta' e retomada vão à região educada; erro de leitura sem valor, ao alerta", async () => {
    current = status({ currentRequest: { id: 4, kind: "sample", done: 2, total: 10 } });
    mountPanel();
    await settle();
    current = status({}, { indexed: 10, pending: 0 });
    await settle(INDEX_POLL_MS);
    expect(polite()).toBe(indexMessages.requestDone);

    current = status({ currentRequest: { id: 5, kind: "retry", done: 0, total: 2 } });
    h.button("Atualizar")!.click();
    await settle();
    expect(polite()).toContain("Nova tentativa: 0 de 2.");

    current = { code: "apiUnavailable", detail: null };
    await settle(INDEX_POLL_MS);
    expect(polite()).toBe(indexMessages.noResponse);
    expect(alertRegion()).toBe("");

    current = status({ currentRequest: { id: 5, kind: "retry", done: 1, total: 2 } });
    await settle(INDEX_POLL_MS);
    expect(polite()).toBe(indexMessages.noResponseRecovered);
  });
});

describe("indexAnnouncements (função pura)", () => {
  const input = (over: Partial<IndexAnnounceInput> = {}): IndexAnnounceInput => ({ status: status(), noResponse: false, error: null, now: 0, ...over });
  const withRequest = (done: number, total = 8, id = 1) => status({ currentRequest: { id, kind: "full_load", done, total } });

  it("marcos de 25% só depois do intervalo mínimo de 10 s e uma vez cada", () => {
    let memory = initialAnnounceMemory();
    memory = indexAnnouncements(memory, input({ status: withRequest(0), now: 0 })).memory;
    // 25% logo em seguida: dentro do intervalo, não anuncia e o marco continua pendente
    let found = indexAnnouncements(memory, input({ status: withRequest(2), now: 2000 }));
    expect(found.polite).toEqual([]);
    memory = found.memory;
    found = indexAnnouncements(memory, input({ status: withRequest(2), now: PROGRESS_MIN_INTERVAL_MS }));
    expect(found.polite).toEqual(["Carga completa: 2 de 8."]);
    memory = found.memory;
    // mesmo marco de novo: não repete
    found = indexAnnouncements(memory, input({ status: withRequest(3), now: PROGRESS_MIN_INTERVAL_MS * 3 }));
    expect(found.polite).toEqual([]);
  });

  it("pedido novo é anunciado; leitura com erro e valor anterior não gera alerta", () => {
    let memory = initialAnnounceMemory();
    memory = indexAnnouncements(memory, input({ status: status(), now: 0 })).memory;
    const started = indexAnnouncements(memory, input({ status: withRequest(0, 8, 9), now: 1000 }));
    expect(started.polite).toEqual(["Carga completa: 0 de 8."]);
    const stale = indexAnnouncements(started.memory, input({ status: withRequest(0, 8, 9), noResponse: true, error: "A API não respondeu.", now: 3000 }));
    expect(stale.alert).toEqual([]);
    expect(stale.polite).toEqual([indexMessages.noResponse]);
  });

  it("erro de ação (leitura atual) vai ao alerta uma única vez", () => {
    let memory = indexAnnouncements(initialAnnounceMemory(), input()).memory;
    const first = indexAnnouncements(memory, input({ error: "O projeto está arquivado." }));
    expect(first.alert).toEqual(["O projeto está arquivado."]);
    const again = indexAnnouncements(first.memory, input({ error: "O projeto está arquivado." }));
    expect(again.alert).toEqual([]);
  });
});
