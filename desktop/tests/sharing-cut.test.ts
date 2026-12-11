// Tarefa 6.5 (desktop-sharing): corte de todo acesso externo na interface (FR-007, FR-014 a FR-017, FR-042; US3). Cliente
// falso: nenhum IPC, nenhuma rede. O corte nunca é marcado como completo quando uma parte falha, e nada é religado.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class { onmessage: unknown = null; } }));
vi.mock("@tauri-apps/api/core", () => core);

const api = vi.hoisted(() => ({
  getStartupState: vi.fn(),
  openFolder: vi.fn(),
  listDir: vi.fn(),
  readMarkdown: vi.fn(),
  readImage: vi.fn(),
  resolveLink: vi.fn(),
  saveSettings: vi.fn(),
  resetSettings: vi.fn(),
  getInfraSnapshot: vi.fn(),
  refreshInfra: vi.fn(),
  startStack: vi.fn(),
  stopStack: vi.fn(),
  startWorkers: vi.fn(),
  stopWorkers: vi.fn(),
  resolvePreviousPool: vi.fn(),
  prepareImages: vi.fn(),
  prepareModels: vi.fn(),
  getStackSettings: vi.fn(),
  saveStackSettings: vi.fn(),
  pickRepoFolder: vi.fn(),
  pickDataDir: vi.fn(),
  saveGuideProgress: vi.fn(),
  getOperationLog: vi.fn(),
  setGuideOpen: vi.fn(),
  getMacosVersion: vi.fn(),
  watchDragDrop: vi.fn(),
  checkApi: vi.fn(),
  listProjects: vi.fn(),
  createProject: vi.fn(),
  renameProject: vi.fn(),
  archiveProject: vi.fn(),
  unarchiveProject: vi.fn(),
  readProjectMarkdown: vi.fn(),
  enqueueProject: vi.fn(),
  enqueueDocument: vi.fn(),
  pickSource: vi.fn(),
  discardSelection: vi.fn(),
  getProjectTree: vi.fn(),
  addSelection: vi.fn(),
  refreshSource: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import App from "../src/App.svelte";
import CutAccessDialog from "../src/components/CutAccessDialog.svelte";
import SharingView from "../src/components/SharingView.svelte";
import StatusBar from "../src/components/StatusBar.svelte";
import { infra } from "../src/lib/infra.svelte";
import { cutTokensRevokedText, messages } from "../src/lib/messages";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { AppError, CutResult, InfraSnapshot, TunnelState } from "../src/lib/types";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => {
  h.setup();
  // Comandos que o teste não trata (assistente, configurações) falham como um IPC indisponível, sem valores nulos.
  core.invoke.mockReset();
  core.invoke.mockRejectedValue({ code: "io", detail: null });
});
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');
const text = (): string => h.target.textContent ?? "";
const dialogButton = (label: string): HTMLButtonElement =>
  Array.from(dialog()!.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === label)!;

function cutResult(over: Partial<CutResult> = {}): CutResult {
  return {
    tunnel: "stopped",
    tunnelManualCommand: null,
    tokens: "revoked",
    revokedTokens: 3,
    cancelledGenerations: 2,
    tokensErrorCode: null,
    complete: true,
    nothingToCut: false,
    ...over,
  };
}

function mountDialog(result: CutResult | (() => Promise<CutResult>) = cutResult(), props: Record<string, unknown> = {}) {
  const cut = vi.fn<(confirmed: boolean) => Promise<CutResult>>(typeof result === "function" ? result : async () => result);
  const onClose = vi.fn();
  const onResult = vi.fn();
  h.render(CutAccessDialog, { cut, onClose, onResult, ...props });
  return { cut, onClose, onResult };
}

describe("confirmação (6.5.1, FR-014, FR-042, US3-7)", () => {
  it("é curta, diz que a revogação não se desfaz e não chama nada antes de confirmar", () => {
    const { cut } = mountDialog();
    const box = dialog()!;
    expect(box.getAttribute("aria-modal")).toBe("true");
    expect(box.textContent).toContain(messages.cutConfirmText);
    expect(box.textContent).toContain(messages.cutIrreversible);
    expect(box.textContent).toMatch(/não se desfaz/);
    expect(cut).not.toHaveBeenCalled();
  });

  it("cancelar, Esc, clique fora e botão de fechar não cortam nada e fecham", async () => {
    for (const how of ["cancel", "escape", "backdrop", "x"] as const) {
      h.teardown();
      h.setup();
      const { cut, onClose } = mountDialog();
      if (how === "cancel") h.button(messages.cancel)!.click();
      if (how === "escape") dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
      if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
      await tick();
      expect(cut, how).not.toHaveBeenCalled();
      expect(onClose, how).toHaveBeenCalledTimes(1);
    }
  });

  it("o foco inicial vai para Cancelar (confirmar exige um gesto deliberado)", () => {
    mountDialog();
    expect(document.activeElement).toBe(h.button(messages.cancel));
  });
});

describe("resultado por parte (6.5.1, 6.5.3, FR-015, FR-016, US3-1)", () => {
  it("corte completo: túnel, tokens revogados e gerações encerradas, separados e com os números da API", async () => {
    const { cut, onResult } = mountDialog(cutResult({ revokedTokens: 7, cancelledGenerations: 4 }));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    expect(cut).toHaveBeenCalledTimes(1);
    expect(cut).toHaveBeenCalledWith(true);
    await until(() => text().includes(messages.cutCompleteTitle));
    const parts = Array.from(h.target.querySelectorAll(".cut-part")).map((part) => part.textContent!.trim());
    expect(parts).toHaveLength(2);
    expect(parts[0]).toContain(messages.cutPartTunnel);
    expect(parts[0]).toContain(messages.cutTunnelStopped);
    expect(parts[1]).toContain(messages.cutPartTokens);
    expect(parts[1]).toContain(cutTokensRevokedText(7, 4));
    expect(parts[1]).toContain("7 tokens revogados");
    expect(parts[1]).toContain("4 gerações em andamento encerradas");
    expect(h.target.querySelector('[role="status"]')).not.toBeNull();
    expect(onResult).toHaveBeenCalledTimes(1);
    expect(onResult.mock.calls[0]![0].complete).toBe(true);
  });

  it("idempotente: sem nada ligado e sem token ativo diz que já não havia acesso externo", async () => {
    const { cut } = mountDialog(cutResult({ tunnel: "alreadyOff", revokedTokens: 0, cancelledGenerations: 0, nothingToCut: true }));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutNothingToCut));
    expect(text()).toContain(messages.cutTunnelAlreadyOff);
    expect(text()).not.toContain(messages.cutIncompleteTitle);
  });

  it("API fora do ar: túnel desligado, tokens não revogados, com o próximo passo, e NUNCA marcado como completo (6.5.4)", async () => {
    const { cut } = mountDialog(
      cutResult({ tokens: "failed", revokedTokens: null, cancelledGenerations: null, tokensErrorCode: "apiUnavailable", complete: false }),
    );
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutIncompleteTitle));
    expect(text()).toContain(messages.cutTunnelStopped);
    expect(text()).toContain(messages.cutTokensFailed);
    expect(text()).not.toContain(messages.cutCompleteTitle);
    expect(text()).not.toContain(messages.cutNothingToCut);
    // sem números inventados: nada de "0 tokens revogados" quando a API não respondeu
    expect(text()).not.toMatch(/\b0 tokens revogados/);
    expect(text()).not.toMatch(/quantidade de tokens revogados não informada/);
    expect(h.button(messages.cutRetry)).toBeDefined();
  });

  it("Docker indisponível: tokens revogados, túnel não desligado, com o comando manual e a orientação", async () => {
    const command = "docker compose --project-name artigo2md -f /repo/stack/compose.yaml stop cloudflared";
    const { cut } = mountDialog(cutResult({ tunnel: "failed", tunnelManualCommand: command, complete: false }));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutIncompleteTitle));
    expect(text()).toContain(messages.cutTunnelFailed);
    expect(text()).toContain(messages.cutTunnelFailedNote);
    expect(h.target.querySelector(".manual-command")!.textContent).toBe(command);
    expect(text()).toContain(cutTokensRevokedText(3, 2));
    expect(text()).not.toContain(messages.cutCompleteTitle);
  });

  it("túnel ocupado por outra operação: diz o que ficou por fazer e não marca completo", async () => {
    const { cut } = mountDialog(cutResult({ tunnel: "busy", complete: false }));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutTunnelBusy));
    expect(text()).toContain(messages.cutIncompleteTitle);
    expect(text()).not.toContain(messages.cutCompleteTitle);
  });

  it("um resultado marcado como incompleto nunca vira completo só porque os textos parecem bons", async () => {
    const { cut } = mountDialog(cutResult({ complete: false }));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutIncompleteTitle));
    expect(text()).not.toContain(messages.cutCompleteTitle);
  });

  it("avisa que o corte não invalida o token do túnel da Cloudflare", async () => {
    const { cut } = mountDialog();
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await until(() => text().includes(messages.cutCompleteTitle));
    expect(text()).toContain(messages.cutCloudflareNote);
    expect(text()).toMatch(/Rotate token/);
  });

  it("nada é religado sozinho: um único corte, e nova tentativa só por clique do usuário", async () => {
    const results = [cutResult({ tokens: "failed", revokedTokens: null, cancelledGenerations: null, complete: false }), cutResult()];
    const { cut } = mountDialog(async () => results.shift()!);
    dialogButton(messages.cutConfirm).click();
    await until(() => text().includes(messages.cutIncompleteTitle));
    await tick(20);
    expect(cut).toHaveBeenCalledTimes(1);
    expect(text()).toContain(messages.cutNotRelit);
    h.button(messages.cutRetry)!.click();
    await until(() => text().includes(messages.cutCompleteTitle));
    expect(cut).toHaveBeenCalledTimes(2);
    expect(cut).toHaveBeenLastCalledWith(true);
    expect(h.button(messages.cutRetry)).toBeUndefined();
  });

  it("enquanto corta, mostra o andamento em texto, não fecha com Esc e só fecha depois do resultado", async () => {
    let release: (value: CutResult) => void = () => undefined;
    const { cut, onClose } = mountDialog(() => new Promise<CutResult>((resolve) => (release = resolve)));
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await tick();
    expect(text()).toContain(messages.cutRunning);
    expect(dialog()!.getAttribute("aria-busy")).toBe("true");
    dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
    await tick();
    expect(onClose).not.toHaveBeenCalled();
    expect(cut).toHaveBeenCalledTimes(1);
    release(cutResult());
    await until(() => text().includes(messages.cutCompleteTitle));
    dialogButton(messages.cutClose).click();
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("falha ao pedir o corte mostra o erro em português e deixa tentar de novo", async () => {
    const { cut } = mountDialog(async () => {
      throw { code: "anotherInstance", detail: null } satisfies AppError;
    });
    dialogButton(messages.cutConfirm).click();
    await until(() => cut.mock.calls.length > 0);
    await tick();
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
    expect(text()).not.toContain(messages.cutCompleteTitle);
    expect(h.button(messages.cutRetry)).toBeDefined();
  });
});

// ---- Indicador da barra de status (6.5.2) ----

function snap(state: TunnelState, over: Partial<InfraSnapshot> = {}): InfraSnapshot {
  return {
    readOnly: false,
    runtime: { runtimes: [], inUse: "dockerDesktop", overall: "ready", dockerPath: null, checkedAt: "2026-12-10T12:00:00Z" },
    repo: { status: "ok", uvPath: null, missing: [] },
    dataDir: { path: "/x", status: "ok", canonicalPath: "/x" },
    services: [
      { service: "postgres", state: "healthy", address: "127.0.0.1:5432", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "rabbitmq", state: "healthy", address: "127.0.0.1:5672", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "api", state: "healthy", address: "127.0.0.1:8778", checkedAt: "2026-12-10T12:00:00Z" },
    ],
    pool: { state: "stopped", workers: 4, minFreeMemoryMb: 4822, exitCode: null, reason: null, lines: [], memoryWarning: false, adopted: false },
    embedWorker: { state: "stopped", checkedAt: "2026-12-10T12:00:00Z", startedAt: null, device: null, exitReason: null, exitCode: null, memoryWarning: false, lines: [] },
    firstRun: [],
    operations: [],
    summary: "healthy",
    consumerConnected: null,
    tunnel: {
      state,
      reason: null,
      containerState: null,
      gatewayHealthy: true,
      checkedAt: "2026-12-10T12:00:00Z",
      config: { tokenFile: "/Users/x/t", status: "ok", wideMode: false },
    },
    ...over,
  };
}

describe("indicador na barra de status (6.5.2, FR-007)", () => {
  function mountBar(snapshot: InfraSnapshot | null, onCut = vi.fn()) {
    h.render(StatusBar, { context: "Projetos", snapshot, onOpenInfra: vi.fn(), onCut });
    return { onCut };
  }

  it("com o túnel ligado mostra 'Acesso externo ligado' em texto, com role=status, e leva ao corte", () => {
    const { onCut } = mountBar(snap("on"));
    const indicator = h.target.querySelector<HTMLElement>(".status-external")!;
    expect(indicator).not.toBeNull();
    expect(indicator.textContent).toContain(messages.cutIndicator);
    expect(indicator.closest('[role="status"]')).not.toBeNull();
    const button = indicator.querySelector("button") ?? (indicator as HTMLElement);
    expect(button.tagName).toBe("BUTTON");
    expect(button.getAttribute("aria-label")).toBe(messages.cutIndicatorAria);
    // nunca só cor: tem texto e ícone decorativo
    expect(button.querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
    button.click();
    expect(onCut).toHaveBeenCalledTimes(1);
  });

  it("com o túnel desligado, ligando ou com problema, ou sem retrato, o indicador não aparece", () => {
    for (const state of ["off", "starting", "problem"] as const) {
      h.teardown();
      h.setup();
      mountBar(snap(state));
      expect(h.target.querySelector(".status-external"), state).toBeNull();
      expect(h.target.textContent, state).not.toContain(messages.cutIndicator);
    }
    h.teardown();
    h.setup();
    mountBar(null);
    expect(h.target.querySelector(".status-external")).toBeNull();
  });

  it("não aparece sem a ação de corte (a barra não desenha um indicador morto)", () => {
    h.render(StatusBar, { context: "Projetos", snapshot: snap("on"), onOpenInfra: vi.fn() });
    expect(h.target.querySelector(".status-external")).toBeNull();
  });
});

// ---- Cabeçalho da área (FR-014b, US3-6) ----

describe("ação no cabeçalho da área Compartilhamento (6.5.2, US3-6)", () => {
  function mountView(snapshot: InfraSnapshot, onCut = vi.fn()) {
    const client: SharingClient = {
      tokenList: vi.fn(async () => ({ tokens: [] })),
      tokenIssue: vi.fn(),
      tokenRevoke: vi.fn(),
      settingsGet: vi.fn(async () => ({ schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null })),
      settingsSave: vi.fn(),
    };
    h.render(SharingView, {
      store: new SharingStore(client, () => snapshot),
      snapshot,
      onOpenInfra: vi.fn(),
      onOpenAssistantSettings: vi.fn(),
      gate: readyGate(),
      onCut,
    });
    return { onCut };
  }

  it("está no cabeçalho, visível em todas as abas, com o túnel desligado e até com a infraestrutura parada", () => {
    mountView(snap("off", { summary: "stopped" }));
    const header = h.target.querySelector(".view-toolbar")!;
    const button = Array.from(header.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.sharingCutAll)!;
    expect(button).toBeDefined();
    expect(button.disabled).toBe(false);
    for (const id of ["tunnel", "tokens", "records"]) {
      h.target.querySelector<HTMLElement>(`#sharing-tab-${id}`)!.click();
      flushSync();
      expect(header.contains(button)).toBe(true);
      expect(button.closest("[hidden]")).toBeNull();
    }
  });

  it("acionar pede o corte (a confirmação é do diálogo, não do botão)", () => {
    const { onCut } = mountView(snap("off"));
    const header = h.target.querySelector(".view-toolbar")!;
    Array.from(header.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.sharingCutAll)!.click();
    expect(onCut).toHaveBeenCalledTimes(1);
  });
});

// ---- Dois passos a partir de qualquer tela (6.5.1, US3-5) ----

describe("App: no máximo dois passos com o túnel ligado (6.5.1, FR-014, US3-5)", () => {
  const startup = { settings: { ...DEFAULT_SETTINGS }, warnings: [], folder: null };
  let mounted: Array<Record<string, unknown>> = [];

  beforeEach(() => {
    vi.stubGlobal("Worker", class {
      postMessage(): void {}
      terminate(): void {}
    });
    for (const fn of Object.values(api)) fn.mockReset();
    api.setGuideOpen.mockResolvedValue(undefined);
    api.watchDragDrop.mockResolvedValue(undefined);
    api.listDir.mockResolvedValue([]);
    api.getStartupState.mockResolvedValue(startup);
    api.getStackSettings.mockResolvedValue({
      settings: { schemaVersion: 1, repoPath: "/Users/x/artigo2md", workers: 4, minFreeMemoryMb: 4822, dataDir: "/Users/x/dados", guide: null },
      ports: null,
    });
    api.checkApi.mockResolvedValue({ reachable: true, port: 8778 });
    api.listProjects.mockResolvedValue([]);
    settings.init({ ...DEFAULT_SETTINGS });
  });

  afterEach(() => {
    for (const instance of mounted) void unmount(instance);
    mounted = [];
    vi.unstubAllGlobals();
    infra.stop();
    infra.snapshot = null;
    infra.readFailed = false;
    infra.notice = null;
  });

  async function openApp(snapshot: InfraSnapshot): Promise<void> {
    api.getInfraSnapshot.mockResolvedValue(snapshot);
    mounted.push(mount(App, { target: h.target, props: {} }) as Record<string, unknown>);
    flushSync();
    await tick();
  }

  it("em outra tela: acionar o indicador (1) e confirmar (2) chamam o corte com confirmed=true", async () => {
    core.invoke.mockImplementation(async (command: string) => {
      if (command === "sharing_cut_all") return cutResult();
      if (command === "gateway_token_list") return { tokens: [] };
      throw { code: "io", detail: null };
    });
    await openApp(snap("on"));
    const indicator = h.target.querySelector<HTMLButtonElement>(".status-external button")!;
    expect(indicator).not.toBeNull();
    // passo 1
    indicator.click();
    await tick();
    expect(dialog()).not.toBeNull();
    expect(core.invoke.mock.calls.filter((call) => call[0] === "sharing_cut_all")).toHaveLength(0);
    // passo 2
    dialogButton(messages.cutConfirm).click();
    await until(() => core.invoke.mock.calls.some((call) => call[0] === "sharing_cut_all"));
    const call = core.invoke.mock.calls.find((c) => c[0] === "sharing_cut_all")!;
    expect(call[1]).toEqual({ confirmed: true });
    await until(() => text().includes(messages.cutCompleteTitle));
  });

  it("com o túnel desligado não há indicador; o corte está na área Compartilhamento", async () => {
    await openApp(snap("off"));
    expect(h.target.querySelector(".status-external")).toBeNull();
    Array.from(h.target.querySelectorAll<HTMLButtonElement>(".nav-item")).find((b) => b.textContent!.includes("Compartilhamento"))!.click();
    await tick();
    const header = h.target.querySelector(".sharing-view .view-toolbar")!;
    expect(Array.from(header.querySelectorAll("button")).some((b) => b.textContent!.trim() === messages.sharingCutAll)).toBe(true);
  });

  it("depois do corte o retrato da infraestrutura é relido (o indicador some quando o túnel desliga)", async () => {
    core.invoke.mockImplementation(async (command: string) => {
      if (command === "sharing_cut_all") return cutResult();
      if (command === "gateway_token_list") return { tokens: [] };
      throw { code: "io", detail: null };
    });
    await openApp(snap("on"));
    api.getInfraSnapshot.mockResolvedValue(snap("off"));
    api.refreshInfra.mockResolvedValue(snap("off"));
    h.target.querySelector<HTMLButtonElement>(".status-external button")!.click();
    await tick();
    dialogButton(messages.cutConfirm).click();
    await until(() => text().includes(messages.cutCompleteTitle));
    expect(api.refreshInfra.mock.calls.length + api.getInfraSnapshot.mock.calls.length).toBeGreaterThan(1);
  });
});
