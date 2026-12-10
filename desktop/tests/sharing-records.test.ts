// Tarefa 6.4 (desktop-sharing): registro de acessos (FR-025 a FR-027, FR-041b, FR-042, FR-044, SC-009; US4). Cliente
// falso: nenhum IPC, nenhuma rede. Fixture de 150 registros, com `outcome`, `source` e `method` desconhecidos.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import AccessRecords from "../src/components/AccessRecords.svelte";
import {
  accessMethodLabels,
  accessOutcomeLabels,
  accessSourceLabels,
  formatDateTime,
  messages,
} from "../src/lib/messages";
import { AccessRecordsStore, type RecordsClient } from "../src/lib/sharing-records.svelte";
import { SHARING_PAGE_SIZE, SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { AccessRecord, AccessRecordPage, AppError, GatewayToken } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

function token(id: number, over: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id,
    label: `Token ${id}`,
    project_ids: [1],
    expires_at: "2027-01-01T12:00:00+00:00",
    cost_cap_usd: "5.250000",
    state: "active",
    computed_usd: "1.000000",
    unpriced_responses: 0,
    unpriced_limit: 50,
    local_zero_responses: 0,
    blocked_reason: null,
    created_at: "2026-12-01T10:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...over,
  };
}

function record(id: number, over: Partial<AccessRecord> = {}): AccessRecord {
  return {
    id,
    occurred_at: "2026-12-10T12:00:00+00:00",
    method: "POST",
    route: "/v1/conversations/{conversation_id}/messages",
    status: 200,
    outcome: "accepted",
    origin: "203.0.113.7",
    occurrences: 1,
    source: "gateway",
    ...over,
  };
}

/** 150 registros do mais recente (id 150) ao mais antigo (id 1); o de id 7 tem valores que o app não conhece. */
function fixture(): AccessRecord[] {
  return Array.from({ length: 150 }, (_, index) => {
    const id = 150 - index;
    return id === 7
      ? record(id, { method: "TRACE", outcome: "resultado_novo", source: "canal_novo", origin: null, occurrences: 4, status: 418 })
      : record(id);
  });
}

function setup(records: AccessRecord[] = fixture(), tokens: GatewayToken[] = [token(1), token(2, { label: "Outro" })]) {
  const state = { records };
  const list = vi.fn(async (tokenId: number, limit: number, offset: number): Promise<AccessRecordPage> => ({
    token: token(tokenId),
    access_records: state.records.slice(offset, offset + limit),
  }));
  const clear = vi.fn(async (): Promise<null> => {
    state.records = [];
    return null;
  });
  const recordsClient: RecordsClient = { list, clear };
  const sharingClient = {
    tokenList: vi.fn(async () => ({ tokens })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(),
    settingsSave: vi.fn(),
  } satisfies SharingClient;
  const store = new SharingStore(sharingClient, () => null);
  const recordsStore = new AccessRecordsStore(recordsClient);
  return { state, list, clear, store, recordsStore };
}

async function mountRecords(over: Record<string, unknown> = {}, setupOver: Parameters<typeof setup> = []) {
  const made = setup(...setupOver);
  await made.store.loadTokens();
  const onSelect = vi.fn((id: number) => void made.recordsStore.select(id));
  h.render(AccessRecords, { store: made.store, records: made.recordsStore, tokenId: 1, onSelect, ...over });
  await tick();
  return { ...made, onSelect };
}

const rows = (): HTMLTableRowElement[] => Array.from(h.target.querySelectorAll<HTMLTableRowElement>("tbody tr"));
const text = (): string => h.target.textContent ?? "";
const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');
const dialogButton = (label: string): HTMLButtonElement =>
  Array.from(dialog()!.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === label)!;

describe("páginas de 100 e fim da lista (6.4.1, FR-044, US4-5)", () => {
  it("lê 100 primeiro; 'Carregar mais' alcança os 50 restantes e a ação some; ordem do mais recente ao mais antigo", async () => {
    const { list } = await mountRecords();
    expect(list).toHaveBeenCalledWith(1, SHARING_PAGE_SIZE, 0);
    expect(rows()).toHaveLength(100);
    h.button(messages.recordsLoadMore)!.click();
    await until(() => rows().length === 150);
    expect(list).toHaveBeenLastCalledWith(1, SHARING_PAGE_SIZE, 100);
    expect(h.button(messages.recordsLoadMore)).toBeUndefined();
    const ids = rows().map((row) => Number(row.dataset.recordId));
    expect(ids[0]).toBe(150);
    expect(ids[149]).toBe(1);
    expect(new Set(ids).size).toBe(150);
  });

  it("página cheia mantém 'Carregar mais'; a seguinte vazia declara o fim sem erro", async () => {
    await mountRecords({}, [fixture().slice(0, 100)]);
    expect(h.button(messages.recordsLoadMore)).toBeDefined();
    h.button(messages.recordsLoadMore)!.click();
    await until(() => h.button(messages.recordsLoadMore) === undefined);
    expect(rows()).toHaveLength(100);
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("registros repetidos entre páginas aparecem uma vez só", async () => {
    const made = setup(fixture().slice(0, 101));
    made.list.mockImplementation(async (tokenId: number, _limit: number, offset: number) => ({
      token: token(tokenId),
      access_records: offset === 0 ? made.state.records.slice(0, 100) : made.state.records.slice(99, 101),
    }));
    await made.store.loadTokens();
    h.render(AccessRecords, { store: made.store, records: made.recordsStore, tokenId: 1, onSelect: vi.fn() });
    await tick();
    h.button(messages.recordsLoadMore)!.click();
    await until(() => rows().length === 101);
    expect(new Set(rows().map((row) => row.dataset.recordId)).size).toBe(101);
  });

  it("aria-busy e botão desabilitado enquanto carrega mais", async () => {
    const made = setup(fixture());
    let release: () => void = () => undefined;
    const original = made.list.getMockImplementation()!;
    made.list.mockImplementation(async (tokenId: number, limit: number, offset: number) => {
      if (offset > 0) await new Promise<void>((resolve) => (release = resolve));
      return original(tokenId, limit, offset);
    });
    await made.store.loadTokens();
    h.render(AccessRecords, { store: made.store, records: made.recordsStore, tokenId: 1, onSelect: vi.fn() });
    await tick();
    h.button(messages.recordsLoadMore)!.click();
    await tick();
    expect(h.target.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(h.buttonStarting(messages.recordsLoadingMore)!.disabled).toBe(true);
    release();
    await until(() => h.target.querySelector("[aria-busy='true']") === null);
  });
});

describe("colunas e tradução (6.4.1, 6.4.2, SC-009)", () => {
  it("mostra data e hora, método, rota, status, resultado traduzido, origem, repetições e canal", async () => {
    await mountRecords();
    const first = rows()[0]!;
    const cells = Array.from(first.querySelectorAll("td")).map((cell) => cell.textContent!.trim());
    expect(cells).toEqual([
      formatDateTime("2026-12-10T12:00:00+00:00", true),
      accessMethodLabels.POST,
      "/v1/conversations/{conversation_id}/messages",
      "200",
      accessOutcomeLabels.accepted,
      "203.0.113.7",
      "1",
      accessSourceLabels.gateway,
    ]);
    const heads = Array.from(h.target.querySelectorAll("thead th")).map((th) => th.textContent!.trim());
    expect(heads).toEqual([
      messages.recordsColWhen,
      messages.recordsColMethod,
      messages.recordsColRoute,
      messages.recordsColStatus,
      messages.recordsColOutcome,
      messages.recordsColOrigin,
      messages.recordsColRepeats,
      messages.recordsColSource,
    ]);
  });

  it("traduz os 22 resultados conhecidos para português", async () => {
    const outcomes = Object.keys(accessOutcomeLabels);
    expect(outcomes).toHaveLength(22);
    await mountRecords({}, [outcomes.map((outcome, index) => record(index + 1, { outcome })).reverse()]);
    const shown = rows().map((row) => row.querySelectorAll("td")[4]!.textContent!.trim());
    expect(shown.sort()).toEqual(Object.values(accessOutcomeLabels).sort());
  });

  it("valores desconhecidos de resultado, canal e método aparecem pelo original, sem falha", async () => {
    await mountRecords({}, [[...fixture()].reverse().slice(0, 7).reverse()]);
    const unknown = rows().find((row) => row.dataset.recordId === "7")!;
    const cells = Array.from(unknown.querySelectorAll("td")).map((cell) => cell.textContent!.trim());
    expect(cells[1]).toBe("TRACE");
    expect(cells[4]).toBe("resultado_novo");
    expect(cells[3]).toBe("418");
    expect(cells[6]).toBe("4");
    expect(cells[7]).toBe("canal_novo");
    expect(cells[5]).toBe(messages.recordsNoOrigin);
  });

  it("nomes herdados do protótipo (constructor, toString) são valores desconhecidos, não traduções", async () => {
    await mountRecords({}, [[record(2, { outcome: "constructor", source: "toString" })]]);
    const cells = Array.from(rows()[0]!.querySelectorAll("td")).map((cell) => cell.textContent!.trim());
    expect(cells[4]).toBe("constructor");
    expect(cells[7]).toBe("toString");
  });

  it("rota e IP vindos do servidor são texto puro", async () => {
    await mountRecords({}, [[record(2, { route: "<script>alert(1)</script>", origin: "<b>x</b>" })]]);
    expect(h.target.querySelector("script")).toBeNull();
    expect(h.target.querySelector("tbody b")).toBeNull();
    expect(rows()[0]!.textContent).toContain("<script>alert(1)</script>");
  });
});

describe("aviso do IP e estado vazio (6.4.1, FR-027, FR-041b)", () => {
  it("o aviso de que o registro guarda o IP está visível sem nenhuma ação, com registros e sem eles", async () => {
    await mountRecords();
    expect(text()).toContain(messages.recordsIpNotice);
    h.teardown();
    h.setup();
    await mountRecords({}, [[]]);
    expect(text()).toContain(messages.recordsIpNotice);
  });

  it("registro vazio mostra o texto de estado vazio, sem erro", async () => {
    await mountRecords({}, [[]]);
    expect(text()).toContain(messages.sharingEmptyRecords);
    expect(h.target.querySelector("table")).toBeNull();
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("sem token escolhido pede para escolher um; sem nenhum token explica", async () => {
    await mountRecords({ tokenId: null });
    expect(text()).toContain(messages.recordsPickToken);
    expect(text()).toContain(messages.recordsIpNotice);
    h.teardown();
    h.setup();
    await mountRecords({ tokenId: null }, [[], []]);
    expect(text()).toContain(messages.recordsNoTokens);
  });

  it("trocar de token pelo seletor pede o registro do novo token", async () => {
    const { onSelect, list } = await mountRecords();
    const select = h.target.querySelector<HTMLSelectElement>("select")!;
    expect(Array.from(select.options).map((option) => option.text.trim())).toEqual(["Outro", "Token 1"]);
    select.value = "2";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await tick();
    expect(onSelect).toHaveBeenCalledWith(2);
    await until(() => list.mock.calls.some((call) => call[0] === 2));
  });

  it("falha de leitura: mensagem em português e nova tentativa", async () => {
    const made = setup();
    made.list.mockRejectedValueOnce({ code: "apiUnavailable", detail: null } satisfies AppError);
    await made.store.loadTokens();
    h.render(AccessRecords, { store: made.store, records: made.recordsStore, tokenId: 1, onSelect: vi.fn() });
    await tick();
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
    expect(text()).toContain(messages.recordsLoadFailed);
    h.button(messages.recordsRetry)!.click();
    await until(() => rows().length === 100);
  });
});

describe("apagar o registro (6.4.3, 6.4.4, FR-026, FR-042, US4-7)", () => {
  it("o aviso diz do IP, que é definitivo e que token e custo não mudam; e que registros sem token reconhecido não são alcançados", async () => {
    await mountRecords();
    h.button(messages.recordsClear)!.click();
    await tick();
    const box = dialog()!;
    expect(box.textContent).toContain(messages.recordsClearIpWarning);
    expect(box.textContent).toContain(messages.recordsClearPermanent);
    expect(box.textContent).toContain(messages.recordsClearUnaffected);
    expect(box.textContent).toContain(messages.recordsUnrecognizedNote);
  });

  it("cancelar, Esc, clique fora e botão de fechar não apagam nada", async () => {
    for (const how of ["cancel", "escape", "backdrop", "x"] as const) {
      h.teardown();
      h.setup();
      const { clear } = await mountRecords();
      h.button(messages.recordsClear)!.click();
      await tick();
      if (how === "cancel") h.button(messages.cancel)!.click();
      if (how === "escape") dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
      if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
      await tick();
      expect(dialog(), how).toBeNull();
      expect(clear, how).not.toHaveBeenCalled();
      expect(rows(), how).toHaveLength(100);
    }
  });

  it("confirmar apaga, mostra o estado vazio sem erro, mantém o aviso do IP e diz que o token e o custo não mudaram", async () => {
    const { clear } = await mountRecords();
    h.button(messages.recordsClear)!.click();
    await tick();
    dialogButton(messages.recordsClearConfirm).click();
    await until(() => clear.mock.calls.length > 0);
    expect(clear).toHaveBeenCalledWith(1);
    await until(() => h.target.querySelector("table") === null);
    expect(text()).toContain(messages.sharingEmptyRecords);
    expect(text()).toContain(messages.recordsIpNotice);
    expect(h.target.querySelector('[role="status"].records-cleared')!.textContent).toBe(messages.recordsCleared);
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("falha ao apagar mostra o erro em português e mantém os registros", async () => {
    const made = setup();
    made.clear.mockRejectedValueOnce({ code: "apiUnavailable", detail: null } satisfies AppError);
    await made.store.loadTokens();
    h.render(AccessRecords, { store: made.store, records: made.recordsStore, tokenId: 1, onSelect: vi.fn() });
    await tick();
    h.button(messages.recordsClear)!.click();
    await tick();
    dialogButton(messages.recordsClearConfirm).click();
    await until(() => made.clear.mock.calls.length > 0);
    await tick();
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
    expect(rows()).toHaveLength(100);
  });

  it("a ação não é oferecida sem token escolhido", async () => {
    await mountRecords({ tokenId: null });
    expect(h.button(messages.recordsClear)).toBeUndefined();
  });
});

describe("registros sem token reconhecido (6.4.4, FR-026)", () => {
  it("a tela só consulta o registro de um token conhecido e declara que os sem token não aparecem", async () => {
    const { list } = await mountRecords();
    for (const call of list.mock.calls) expect(typeof call[0]).toBe("number");
    expect(text()).toContain(messages.recordsUnrecognizedNote);
    // nenhuma chamada de listagem global
    expect(list.mock.calls.every((call) => call.length === 3)).toBe(true);
  });
});

describe("integração com a área (6.4.2)", () => {
  it("'Ver registros' na lista de tokens leva à aba Registros com aquele token escolhido", async () => {
    const { default: SharingView } = await import("../src/components/SharingView.svelte");
    const made = setup(fixture(), [token(1), token(2, { label: "Outro" })]);
    const snapshot = {
      readOnly: false,
      runtime: { overall: "ready", runtimes: [], inUse: "dockerDesktop", dockerPath: null, checkedAt: "2026-12-10T12:00:00Z" },
      services: [{ service: "api", state: "healthy", address: "127.0.0.1:8778", checkedAt: "2026-12-10T12:00:00Z" }],
      summary: "healthy",
      operations: [],
      tunnel: { state: "off", reason: null, containerState: null, gatewayHealthy: true, checkedAt: "2026-12-10T12:00:00Z", config: { tokenFile: null, status: "ok", wideMode: false } },
    } as unknown as import("../src/lib/types").InfraSnapshot;
    const { readyGate } = await import("./ui-helpers");
    h.render(SharingView, {
      store: made.store,
      snapshot,
      onOpenInfra: vi.fn(),
      onOpenAssistantSettings: vi.fn(),
      gate: readyGate(),
      recordsClient: { list: made.list, clear: made.clear },
    });
    await until(() => made.store.loaded);
    await tick();
    const showButtons = Array.from(h.target.querySelectorAll<HTMLButtonElement>("button")).filter((b) => b.textContent!.trim() === messages.tokenShowRecords);
    expect(showButtons).toHaveLength(2);
    // o primeiro botão é o do token mais recente (id 2)
    showButtons[0]!.click();
    await until(() => made.list.mock.calls.some((call) => call[0] === 2));
    const tab = h.target.querySelector<HTMLElement>("#sharing-tab-records")!;
    expect(tab.getAttribute("aria-selected")).toBe("true");
    await until(() => h.target.querySelectorAll("#sharing-panel-records tbody tr").length === 100);
    expect(h.target.querySelector<HTMLSelectElement>("#records-token")!.value).toBe("2");
  });
});
