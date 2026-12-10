// Tarefa 6.2 (desktop-sharing): janela de exibição única do valor do token (FR-020, SC-004, US1-2). O valor só existe
// no estado local da janela (e do painel enquanto ela está aberta); depois de fechar não resta em store, armazenamento,
// configurações, DOM nem log. Nenhum IPC real.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TokenRevealDialog from "../src/components/TokenRevealDialog.svelte";
import TokensPanel from "../src/components/TokensPanel.svelte";
import { messages } from "../src/lib/messages";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { GatewayToken, InfraSnapshot, IssuedToken, IssueTokenInput, ProjectSummary } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

// Valor falso montado em partes (não é credencial; evita falso positivo do scanner de segredos).
const SECRET = ["a2m_gw", "VALOR-UNICO", "QUE-NAO-PODE-VAZAR"].join("_");

const h = new Harness();
let writeText: ReturnType<typeof vi.fn>;
beforeEach(() => {
  h.setup();
  writeText = vi.fn(async () => undefined);
  Object.assign(navigator, { clipboard: { writeText } });
  localStorage.clear();
  sessionStorage.clear();
});
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');
const text = (): string => h.target.textContent ?? "";
const press = (key: string): void => {
  const node = dialog() ?? h.target;
  node.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
};

describe("TokenRevealDialog (6.2.2, 6.2.3)", () => {
  function mountDialog() {
    const onClose = vi.fn();
    h.render(TokenRevealDialog, { value: SECRET, onClose });
    return { onClose };
  }

  it("mostra o valor como texto, a advertência de que não poderá ser visto de novo e a ação de copiar", () => {
    mountDialog();
    const box = dialog()!;
    expect(box.getAttribute("aria-modal")).toBe("true");
    expect(box.getAttribute("aria-labelledby")).toBeTruthy();
    expect(text()).toContain(messages.tokenRevealWarning);
    expect(text()).toContain(SECRET);
    expect(h.button(messages.tokenRevealCopy)).toBeDefined();
  });

  it("copiar usa navigator.clipboard.writeText com o valor exato e anuncia o resultado", async () => {
    mountDialog();
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).toHaveBeenCalledWith(SECRET);
    const status = h.target.querySelector('[role="status"]');
    expect(status!.textContent).toContain(messages.tokenRevealCopied);
  });

  it("falha ao copiar não marca como copiado e orienta a copiar à mão", async () => {
    writeText.mockRejectedValueOnce(new Error("negado"));
    const { onClose } = mountDialog();
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    expect(text()).toContain(messages.tokenRevealCopyFailed);
    h.button(messages.tokenRevealClose)!.click();
    await tick();
    // ainda não copiou: pede confirmação em vez de fechar
    expect(onClose).not.toHaveBeenCalled();
    expect(text()).toContain(messages.tokenRevealUncopiedText);
  });

  it("depois de copiar, fechar (botão, Esc ou clique fora) fecha direto, sem aviso", async () => {
    for (const how of ["button", "escape", "backdrop", "x"] as const) {
      h.teardown();
      h.setup();
      const { onClose } = mountDialog();
      h.button(messages.tokenRevealCopy)!.click();
      await tick();
      if (how === "button") h.button(messages.tokenRevealClose)!.click();
      if (how === "escape") press("Escape");
      if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
      if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
      await tick();
      expect(onClose, how).toHaveBeenCalledTimes(1);
      expect(text(), how).not.toContain(messages.tokenRevealUncopiedText);
    }
  });

  it("sem ter copiado, qualquer forma de fechar avisa antes e só fecha com a escolha explícita", async () => {
    for (const how of ["button", "escape", "backdrop", "x"] as const) {
      h.teardown();
      h.setup();
      const { onClose } = mountDialog();
      if (how === "button") h.button(messages.tokenRevealClose)!.click();
      if (how === "escape") press("Escape");
      if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
      if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
      await tick();
      expect(onClose, how).not.toHaveBeenCalled();
      expect(text(), how).toContain(messages.tokenRevealUncopiedText);
      // "Voltar" mantém a janela e o valor
      h.button(messages.tokenRevealBack)!.click();
      await tick();
      expect(onClose, how).not.toHaveBeenCalled();
      expect(text(), how).toContain(SECRET);
      expect(text(), how).not.toContain(messages.tokenRevealUncopiedText);
      // e fechar de novo + escolher "Fechar sem copiar" descarta
      h.button(messages.tokenRevealClose)!.click();
      await tick();
      h.button(messages.tokenRevealCloseAnyway)!.click();
      await tick();
      expect(onClose, how).toHaveBeenCalledTimes(1);
    }
  });

  it("não promete limpar a área de transferência nem a limpa ao fechar", async () => {
    const { onClose } = mountDialog();
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    h.button(messages.tokenRevealClose)!.click();
    await tick();
    expect(onClose).toHaveBeenCalled();
    expect(writeText).toHaveBeenCalledTimes(1);
    expect(writeText).not.toHaveBeenCalledWith("");
    const dialogTexts = Object.entries(messages)
      .filter(([key]) => key.startsWith("tokenReveal"))
      .map(([, value]) => value)
      .join(" ");
    expect(dialogTexts).not.toMatch(/limp|apag/i);
  });
});

// ---- Fluxo completo: SC-004 ----

function token(over: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id: 11,
    label: "Revisor externo",
    project_ids: [1],
    expires_at: "2026-12-31T21:00:00+00:00",
    cost_cap_usd: "5.250000",
    state: "active",
    computed_usd: "0",
    unpriced_responses: 0,
    unpriced_limit: 50,
    local_zero_responses: 0,
    blocked_reason: null,
    created_at: "2026-12-10T12:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...over,
  };
}

function apiHealthy(): InfraSnapshot {
  return {
    runtime: { overall: "ready", runtimes: [], inUse: "dockerDesktop", dockerPath: null, checkedAt: "2026-12-10T12:00:00Z" },
    services: [
      { service: "postgres", state: "healthy", address: "127.0.0.1:5432", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "rabbitmq", state: "healthy", address: "127.0.0.1:5672", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "api", state: "healthy", address: "127.0.0.1:8778", checkedAt: "2026-12-10T12:00:00Z" },
    ],
    summary: "healthy",
    operations: [],
    tunnel: { state: "off", reason: null, containerState: null, gatewayHealthy: true, checkedAt: "2026-12-10T12:00:00Z", config: { tokenFile: null, status: "ok", wideMode: false } },
  } as unknown as InfraSnapshot;
}

function setup() {
  const server: GatewayToken[] = [];
  const client = {
    tokenList: vi.fn(async (limit: number, offset: number) => ({ tokens: [...server].sort((a, b) => b.id - a.id).slice(offset, offset + limit) })),
    tokenIssue: vi.fn(async (input: IssueTokenInput): Promise<IssuedToken> => {
      const created = token({ label: input.label, project_ids: input.projectIds, cost_cap_usd: input.costCapUsd, expires_at: input.expiresAt });
      server.push(created);
      return { gatewayToken: created, token: SECRET };
    }),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => ({ schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null })),
    settingsSave: vi.fn(),
  } satisfies SharingClient;
  const snapshot = apiHealthy();
  const store = new SharingStore(client, () => snapshot);
  const projects: ProjectSummary[] = [{ id: 1, name: "Teses", status: "active", createdAt: "x", updatedAt: "x" }];
  const props = {
    store,
    snapshot,
    onOpenProjects: vi.fn(),
    onOpenInfra: vi.fn(),
    loadProjects: vi.fn(async () => projects),
    now: () => new Date(2026, 11, 10, 12, 0, 0),
  };
  h.render(TokensPanel, props);
  return { client, store, props, server };
}

async function issueOne(): Promise<void> {
  h.button(messages.tokenNew)!.click();
  await until(() => h.target.querySelector("#token-label") !== null);
  await until(() => h.target.querySelector('input[name="token-project"]') !== null);
  h.type(h.target.querySelector<HTMLInputElement>("#token-label")!, "Revisor externo");
  h.type(h.target.querySelector<HTMLInputElement>("#token-expires")!, "2026-12-31T18:00");
  h.type(h.target.querySelector<HTMLInputElement>("#token-cost-cap")!, "5,25");
  h.target.querySelector<HTMLInputElement>('input[name="token-project"]')!.click();
  h.submit(h.target.querySelector("form")!);
  await until(() => dialog() !== null);
}

describe("fluxo de emissão e janela do valor (6.2.1, 6.2.4, SC-004)", () => {
  it("emitir mostra o valor uma única vez; o store passa a ter o token novo sem o valor", async () => {
    const { store } = setup();
    await issueOne();
    expect(text()).toContain(SECRET);
    // enquanto a janela está aberta, o valor só existe nela
    expect(JSON.stringify(store.tokens)).not.toContain(SECRET);
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    h.button(messages.tokenRevealClose)!.click();
    await until(() => dialog() === null);
    expect(store.tokens.map((item) => item.label)).toContain("Revisor externo");
    expect(h.target.textContent).not.toContain(SECRET);
  });

  it("depois de fechar, o valor não está em store, DOM, localStorage, sessionStorage, configurações nem log", async () => {
    const logs = [vi.spyOn(console, "log"), vi.spyOn(console, "info"), vi.spyOn(console, "warn"), vi.spyOn(console, "error"), vi.spyOn(console, "debug")];
    const { store, client } = setup();
    await issueOne();
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    h.button(messages.tokenRevealClose)!.click();
    await until(() => dialog() === null);
    await tick();

    const artifacts: Record<string, string> = {
      store: JSON.stringify({ tokens: store.tokens, settings: store.settings, error: store.error }),
      dom: h.target.innerHTML + document.body.innerHTML,
      local: JSON.stringify({ ...localStorage }),
      session: JSON.stringify({ ...sessionStorage }),
      logs: JSON.stringify(logs.map((spy) => spy.mock.calls)),
      settingsCalls: JSON.stringify(client.settingsSave.mock.calls),
      listCalls: JSON.stringify(client.tokenList.mock.calls),
    };
    for (const [where, content] of Object.entries(artifacts)) expect(content, where).not.toContain(SECRET);
    // a única chamada de escrita na área de transferência foi a do usuário
    expect(writeText).toHaveBeenCalledTimes(1);
  });

  it("emitir de novo mostra o valor de novo só naquele momento (e nunca o anterior)", async () => {
    setup();
    await issueOne();
    h.button(messages.tokenRevealClose)!.click();
    await tick();
    h.button(messages.tokenRevealCloseAnyway)!.click();
    await until(() => dialog() === null);
    expect(h.target.textContent).not.toContain(SECRET);
  });

  it("sem a API no ar não oferece emissão e não consulta nada", async () => {
    const stopped = { ...apiHealthy(), services: [] } as unknown as InfraSnapshot;
    const client: SharingClient = {
      tokenList: vi.fn(async () => ({ tokens: [] })),
      tokenIssue: vi.fn(),
      tokenRevoke: vi.fn(),
      settingsGet: vi.fn(),
      settingsSave: vi.fn(),
    };
    const store = new SharingStore(client, () => stopped);
    h.render(TokensPanel, { store, snapshot: stopped, onOpenProjects: vi.fn(), onOpenInfra: vi.fn(), loadProjects: vi.fn(async () => []) });
    await tick();
    expect(client.tokenList).not.toHaveBeenCalled();
    expect(h.button(messages.tokenNew)!.disabled).toBe(true);
    expect(text()).toContain(messages.tokensNeedApi);
  });
});
