// Tarefas 5.3.1 e 5.3.4 (desktop-sharing): entrada "Compartilhamento" na faixa de ícones, container com abas
// Túnel / Tokens / Registros e a área aberta com a infraestrutura parada (FR-036, FR-037). Nenhum IPC real: o módulo
// `api` e o cliente do store são falsos.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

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
import Sidebar from "../src/components/Sidebar.svelte";
import SharingView from "../src/components/SharingView.svelte";
import { infra } from "../src/lib/infra.svelte";
import { ICONS } from "../src/lib/icons";
import { messages, runtimeMessage } from "../src/lib/messages";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { InfraSnapshot } from "../src/lib/types";
import { readyGate, tick } from "./ui-helpers";

let target: HTMLElement;
let mounted: Array<Record<string, unknown>> = [];

function render(component: any, props: Record<string, unknown>): HTMLElement {
  mounted.push(mount(component, { target, props }) as Record<string, unknown>);
  flushSync();
  return target;
}

function snap(over: Partial<InfraSnapshot> = {}): InfraSnapshot {
  return {
    readOnly: false,
    runtime: {
      runtimes: [{ kind: "dockerDesktop", state: "running", context: "desktop-linux" }],
      inUse: "dockerDesktop",
      overall: "ready",
      dockerPath: "/usr/local/bin/docker",
      checkedAt: "2026-12-10T12:00:00Z",
    },
    repo: { status: "ok", uvPath: "/opt/homebrew/bin/uv", missing: [] },
    dataDir: { path: "/Users/x/dados", status: "ok", canonicalPath: "/Users/x/dados" },
    services: [
      { service: "postgres", state: "stopped", address: "127.0.0.1:5432", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "rabbitmq", state: "stopped", address: "127.0.0.1:5672", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "api", state: "stopped", address: "127.0.0.1:8778", checkedAt: "2026-12-10T12:00:00Z" },
    ],
    pool: { state: "stopped", workers: 4, minFreeMemoryMb: 4822, exitCode: null, reason: null, lines: [], memoryWarning: false, adopted: false },
    firstRun: [],
    operations: [],
    summary: "stopped",
    consumerConnected: null,
    tunnel: {
      state: "off",
      reason: null,
      containerState: null,
      gatewayHealthy: null,
      checkedAt: "2026-12-10T12:00:00Z",
      config: { tokenFile: null, status: "notConfigured", wideMode: false },
    },
    embedWorker: { state: "stopped", checkedAt: "2026-12-10T12:00:00Z", startedAt: null, device: null, exitReason: null, exitCode: null, memoryWarning: false, lines: [] },
    ...over,
  };
}

function fakeStore(snapshot: InfraSnapshot | null): SharingStore {
  const client: SharingClient = {
    tokenList: vi.fn(async () => ({ tokens: [] })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => ({ schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null })),
    settingsSave: vi.fn(),
  };
  return new SharingStore(client, () => snapshot);
}

function viewProps(snapshot: InfraSnapshot | null, over: Record<string, unknown> = {}) {
  return { store: fakeStore(snapshot), snapshot, onOpenInfra: vi.fn(), onOpenAssistantSettings: vi.fn(), gate: readyGate(), ...over };
}

const text = (): string => target.textContent ?? "";
const nav = (label: string): HTMLButtonElement => {
  const found = Array.from(target.querySelectorAll<HTMLButtonElement>(".nav-item")).find((b) => b.textContent!.includes(label));
  if (!found) throw new Error(`entrada não encontrada: ${label}`);
  return found;
};

beforeEach(() => {
  target = document.createElement("div");
  document.body.append(target);
  vi.stubGlobal("Worker", class {
    postMessage(): void {}
    terminate(): void {}
  });
  for (const fn of Object.values(api)) fn.mockReset();
  api.setGuideOpen.mockResolvedValue(undefined);
  api.watchDragDrop.mockResolvedValue(undefined);
  api.listDir.mockResolvedValue([]);
  settings.init({ ...DEFAULT_SETTINGS });
});

afterEach(() => {
  for (const instance of mounted) void unmount(instance);
  mounted = [];
  target.remove();
  vi.unstubAllGlobals();
  infra.stop();
  infra.snapshot = null;
  infra.readFailed = false;
  infra.notice = null;
});

describe("Sidebar: entrada Compartilhamento (5.3.1, FR-036)", () => {
  const props = (over: Record<string, unknown> = {}) => ({ view: "files", collapsed: false, onSelect: vi.fn(), onToggle: vi.fn(), summary: null, ...over });

  it("aparece na faixa de ícones, logo depois de Infraestrutura e antes de Configurações", () => {
    render(Sidebar, props());
    const labels = Array.from(target.querySelectorAll<HTMLButtonElement>(".nav-item")).map((b) => b.title.split(":")[0]);
    expect(labels).toEqual(["Projetos", "Arquivos", "Assistente", "Infraestrutura", "Compartilhamento", "Configurações"]);
  });

  it("é um botão nativo com nome acessível, dica e ícone decorativo, e pede a troca de tela", () => {
    const p = props();
    render(Sidebar, p);
    const item = nav("Compartilhamento");
    expect(item.tagName).toBe("BUTTON");
    expect(item.tabIndex).toBeGreaterThanOrEqual(0);
    expect(item.title).toBe("Compartilhamento");
    expect(item.querySelector(".visually-hidden")!.textContent).toBe("Compartilhamento");
    expect(item.querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
    item.click();
    expect(p.onSelect).toHaveBeenCalledWith("sharing");
  });

  it("marca aria-current só quando a área é a atual, e continua presente com o painel recolhido", () => {
    render(Sidebar, props({ view: "sharing", collapsed: true }));
    expect(nav("Compartilhamento").getAttribute("aria-current")).toBe("page");
    expect(nav("Arquivos").hasAttribute("aria-current")).toBe(false);
  });

  it("o ícone existe e tem forma própria (não repete o de outra entrada)", () => {
    expect(ICONS.share).toBeTruthy();
    const others = Object.entries(ICONS).filter(([name]) => name !== "share").map(([, path]) => path);
    expect(others).not.toContain(ICONS.share);
  });
});

describe("SharingView: container com abas (5.3.3)", () => {
  it("mostra o título e as abas Túnel, Tokens e Registros, com Túnel selecionada", () => {
    render(SharingView, viewProps(snap({ summary: "healthy" })));
    expect(target.querySelector("h1")!.textContent).toBe("Compartilhamento");
    const tabs = Array.from(target.querySelectorAll<HTMLElement>('[role="tab"]'));
    expect(tabs.map((tab) => tab.textContent!.trim())).toEqual(["Túnel", "Tokens", "Registros"]);
    expect(tabs[0]!.getAttribute("aria-selected")).toBe("true");
    expect(target.querySelector('[role="tablist"]')!.getAttribute("aria-label")).toBe(messages.sharingTabsLabel);
    const panels = Array.from(target.querySelectorAll<HTMLElement>('[role="tabpanel"]'));
    expect(panels).toHaveLength(3);
    expect(panels.filter((panel) => !panel.hidden)).toHaveLength(1);
    for (const tab of tabs) {
      const panel = document.getElementById(tab.getAttribute("aria-controls")!)!;
      expect(panel.getAttribute("aria-labelledby")).toBe(tab.id);
    }
  });

  it("clique e setas/Home/End trocam de aba com foco e tabindex de abas ARIA", () => {
    render(SharingView, viewProps(snap({ summary: "healthy" })));
    const tab = (index: number): HTMLElement => target.querySelectorAll<HTMLElement>('[role="tab"]')[index]!;
    tab(1).click();
    flushSync();
    expect(tab(1).getAttribute("aria-selected")).toBe("true");
    expect(tab(1).tabIndex).toBe(0);
    expect(tab(0).tabIndex).toBe(-1);
    tab(1).dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowRight", bubbles: true }));
    flushSync();
    expect(tab(2).getAttribute("aria-selected")).toBe("true");
    expect(document.activeElement).toBe(tab(2));
    tab(2).dispatchEvent(new KeyboardEvent("keydown", { key: "Home", bubbles: true }));
    flushSync();
    expect(tab(0).getAttribute("aria-selected")).toBe("true");
    tab(0).dispatchEvent(new KeyboardEvent("keydown", { key: "End", bubbles: true }));
    flushSync();
    expect(tab(2).getAttribute("aria-selected")).toBe("true");
  });

  it("o estado do túnel aparece em texto no cabeçalho, vindo do retrato", () => {
    render(SharingView, viewProps(snap({ summary: "healthy" })));
    expect(target.querySelector(".state-summary")!.textContent).toContain("desligado");
  });
});

describe("SharingView: infraestrutura parada (5.3.1, FR-037, FR-004)", () => {
  it("abre mostrando o motivo em português e o atalho ao painel de infraestrutura", () => {
    const p = viewProps(snap({ summary: "stopped" }));
    render(SharingView, p);
    const notice = target.querySelector<HTMLElement>(".sharing-infra-notice")!;
    expect(notice).not.toBeNull();
    expect(notice.getAttribute("role")).toBe("status");
    expect(notice.textContent).toContain(messages.sharingInfraStopped);
    const shortcut = Array.from(notice.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.sharingOpenInfra)!;
    shortcut.click();
    expect(p.onOpenInfra).toHaveBeenCalledTimes(1);
  });

  it("infraestrutura parcial tem motivo próprio", () => {
    render(SharingView, viewProps(snap({ summary: "partial" })));
    expect(text()).toContain(messages.sharingInfraPartial);
    expect(text()).not.toContain(messages.sharingInfraStopped);
  });

  it("Docker indisponível mostra o motivo do runtime, não o de infraestrutura parada", () => {
    const base = snap();
    const noRuntime = snap({ runtime: { ...base.runtime, overall: "noRuntime", inUse: null } });
    render(SharingView, viewProps(noRuntime));
    expect(text()).toContain(runtimeMessage(noRuntime.runtime));
    expect(text()).toContain(messages.sharingOpenInfra);
  });

  it("antes da primeira leitura diz que está verificando, sem afirmar que está parada", () => {
    render(SharingView, viewProps(null));
    expect(text()).toContain(messages.sharingInfraChecking);
    expect(text()).not.toContain(messages.sharingInfraStopped);
  });

  it("com a infraestrutura saudável não há aviso de motivo", () => {
    render(SharingView, viewProps(snap({ summary: "healthy" })));
    expect(target.querySelector(".sharing-infra-notice")).toBeNull();
  });
});

describe("App com a infraestrutura parada (5.3.4, FR-037)", () => {
  const startup = { settings: { ...DEFAULT_SETTINGS }, warnings: [], folder: null };

  async function openApp(): Promise<void> {
    api.getStartupState.mockResolvedValue(startup);
    api.getInfraSnapshot.mockResolvedValue(snap({ summary: "stopped" }));
    api.getStackSettings.mockResolvedValue({
      settings: { schemaVersion: 1, repoPath: "/Users/x/artigo2md", workers: 4, minFreeMemoryMb: 4822, dataDir: "/Users/x/dados", guide: null },
      ports: null,
    });
    api.checkApi.mockResolvedValue({ reachable: false, port: 8778 });
    api.listProjects.mockRejectedValue({ code: "apiUnavailable", detail: null });
    render(App, {});
    await tick();
  }

  it("Compartilhamento abre sem falhar, mostra o motivo e o atalho leva ao painel de infraestrutura", async () => {
    await openApp();
    nav("Compartilhamento").click();
    await tick();
    expect(target.querySelector(".sharing-view")).not.toBeNull();
    expect(text()).toContain(messages.sharingInfraStopped);
    Array.from(target.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.sharingOpenInfra)!.click();
    await tick();
    expect(target.querySelector(".infra-view")).not.toBeNull();
    expect(target.querySelector(".sharing-view")).toBeNull();
  });

  it("Arquivos, Projetos, Configurações e o painel de infraestrutura seguem utilizáveis", async () => {
    await openApp();
    nav("Compartilhamento").click();
    await tick();
    nav("Arquivos").click();
    await tick();
    expect(target.querySelector(".files-view")!.closest("[hidden]")).toBeNull();
    nav("Projetos").click();
    await tick();
    expect(target.querySelector(".projects-view")).not.toBeNull();
    nav("Configurações").click();
    await tick();
    expect(target.querySelector(".settings-view")).not.toBeNull();
    expect(target.querySelector('input[name="appearance"]')).not.toBeNull();
    nav("Infraestrutura").click();
    await tick();
    expect(target.querySelector(".infra-view")).not.toBeNull();
    // Voltar à área de compartilhamento depois de tudo isso continua funcionando.
    nav("Compartilhamento").click();
    await tick();
    expect(target.querySelector(".sharing-view")).not.toBeNull();
  });

  it("a barra de status mostra a área atual", async () => {
    await openApp();
    nav("Compartilhamento").click();
    await tick();
    expect(target.querySelector(".status-bar")!.textContent).toContain("Compartilhamento");
  });
});
