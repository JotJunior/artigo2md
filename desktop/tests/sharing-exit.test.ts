// Tarefa 7.2 (desktop-sharing): diálogo de saída com o túnel ligado (FR-013, FR-042; US2-8, US2-9). Cliente falso:
// nenhum IPC, nenhuma rede. O núcleo (`sharing/exit.rs`) decide; a interface só mostra a pergunta e envia a escolha.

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
import ExitTunnelDialog from "../src/components/ExitTunnelDialog.svelte";
import { infra } from "../src/lib/infra.svelte";
import { messages } from "../src/lib/messages";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { ExitChoice, ExitPrompt } from "../src/lib/types";
import { Harness, tick } from "./ui-helpers";

const h = new Harness();
beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
  core.invoke.mockRejectedValue({ code: "io", detail: null });
});
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');
const dialogButton = (label: string): HTMLButtonElement | undefined =>
  Array.from(dialog()?.querySelectorAll<HTMLButtonElement>("button") ?? []).find((b) => b.textContent!.trim() === label);

const MANUAL = "docker compose -p artigo2md --profile tunnel stop cloudflared";
const ask: ExitPrompt = { kind: "ask", manualCommand: null };
const failed: ExitPrompt = { kind: "stopFailed", manualCommand: MANUAL };
const unconfirmed: ExitPrompt = { kind: "askUnconfirmed", manualCommand: null };

function mountDialog(decideImpl: (choice: ExitChoice) => Promise<null> = async () => null) {
  let push: (prompt: ExitPrompt) => void = () => undefined;
  const watch = vi.fn(async (onPrompt: (prompt: ExitPrompt) => void) => {
    push = onPrompt;
    return null;
  });
  const decide = vi.fn(decideImpl);
  h.render(ExitTunnelDialog, { watch, decide });
  return {
    watch,
    decide,
    show: async (prompt: ExitPrompt) => {
      push(prompt);
      flushSync();
      await tick();
    },
  };
}

describe("registro do canal (7.2.2)", () => {
  it("registra a pergunta ao montar e não mostra nada enquanto não há pergunta", async () => {
    const { watch } = mountDialog();
    await tick();
    expect(watch).toHaveBeenCalledTimes(1);
    expect(dialog()).toBeNull();
  });

  it("falha ao registrar o canal não quebra a tela (o núcleo usa o diálogo nativo)", async () => {
    const watch = vi.fn(() => {
      throw new Error("sem IPC");
    });
    h.render(ExitTunnelDialog, { watch, decide: vi.fn() });
    await tick();
    expect(dialog()).toBeNull();
  });
});

describe("pergunta de saída (7.2.1, FR-013, US2-8)", () => {
  it("três opções, 'Desligar e sair' com o foco inicial e o aviso de que saindo sem desligar o acesso continua ligado", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    const box = dialog()!;
    expect(box.getAttribute("aria-modal")).toBe("true");
    expect(box.textContent).toContain(messages.exitAskTitle);
    expect(box.textContent).toContain(messages.exitKeepsOnNote);
    expect(box.textContent).toMatch(/continua ligado/);
    expect(dialogButton(messages.exitStopAndExit)).toBeDefined();
    expect(dialogButton(messages.exitWithoutStopping)).toBeDefined();
    expect(dialogButton(messages.cancel)).toBeDefined();
    expect(document.activeElement).toBe(dialogButton(messages.exitStopAndExit));
    expect(decide).not.toHaveBeenCalled();
  });

  it("'Sair sem desligar' envia exitWithoutStopping e fecha", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    dialogButton(messages.exitWithoutStopping)!.click();
    await tick();
    expect(decide).toHaveBeenCalledExactlyOnceWith("exitWithoutStopping");
    expect(dialog()).toBeNull();
  });

  it("'Cancelar' envia cancel e fecha, sem desligar nem sair", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    dialogButton(messages.cancel)!.click();
    await tick();
    expect(decide).toHaveBeenCalledExactlyOnceWith("cancel");
    expect(dialog()).toBeNull();
  });

  it("'Desligar e sair' envia stopAndExit, mostra o andamento em texto e trava as opções", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    dialogButton(messages.exitStopAndExit)!.click();
    await tick();
    expect(decide).toHaveBeenCalledExactlyOnceWith("stopAndExit");
    expect(dialog()).not.toBeNull();
    expect(dialog()!.querySelector("[role=status]")!.textContent).toContain(messages.exitStopping);
    expect(dialog()!.getAttribute("aria-busy")).toBe("true");
    for (const button of Array.from(dialog()!.querySelectorAll<HTMLButtonElement>(".dialog-actions button"))) expect(button.disabled).toBe(true);
    // durante o desligamento, fechar não envia nada (o núcleo ignora, e a operação já está em curso)
    dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
    await tick();
    expect(decide).toHaveBeenCalledTimes(1);
  });
});

describe("pergunta de saída com a sondagem sem confirmação (dec-054, dec-077)", () => {
  it("diz que o estado do túnel não pôde ser confirmado e oferece as mesmas três opções, com 'Desligar e sair' no foco", async () => {
    const { show, decide } = mountDialog();
    await show(unconfirmed);
    const box = dialog()!;
    expect(box.textContent).toContain(messages.exitUnconfirmedTitle);
    expect(box.textContent).toContain(messages.exitUnconfirmedText);
    expect(messages.exitUnconfirmedText).toMatch(/não foi possível confirmar/i);
    expect(messages.exitUnconfirmedText).toMatch(/pode estar ligado/);
    expect(box.textContent).toContain(messages.exitKeepsOnNote);
    expect(box.textContent).not.toContain(messages.exitAskText);
    expect(dialogButton(messages.exitStopAndExit)).toBeDefined();
    expect(dialogButton(messages.exitWithoutStopping)).toBeDefined();
    expect(dialogButton(messages.cancel)).toBeDefined();
    expect(document.activeElement).toBe(dialogButton(messages.exitStopAndExit));
    expect(decide).not.toHaveBeenCalled();
  });

  it("cada botão envia a escolha da pergunta inicial e fechar sem escolher vale cancelar", async () => {
    for (const [label, choice] of [
      [messages.exitWithoutStopping, "exitWithoutStopping"],
      [messages.cancel, "cancel"],
    ] as const) {
      const { show, decide } = mountDialog();
      await show(unconfirmed);
      dialogButton(label)!.click();
      await tick();
      expect(decide).toHaveBeenCalledExactlyOnceWith(choice);
      expect(dialog()).toBeNull();
    }
    const { show, decide } = mountDialog();
    await show(unconfirmed);
    dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await tick();
    expect(decide).toHaveBeenCalledExactlyOnceWith("cancel");
    const second = mountDialog();
    await second.show(unconfirmed);
    dialogButton(messages.exitStopAndExit)!.click();
    await tick();
    expect(second.decide).toHaveBeenCalledExactlyOnceWith("stopAndExit");
    expect(dialog()!.querySelector("[role=status]")!.textContent).toContain(messages.exitStopping);
  });
});

describe("falha ao desligar (7.2.1, FR-013, US2-8)", () => {
  it("avisa, mostra o comando manual e oferece 'Tentar de novo' (foco) e 'Sair assim mesmo'", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    dialogButton(messages.exitStopAndExit)!.click();
    await tick();
    await show(failed);
    const box = dialog()!;
    expect(box.textContent).toContain(messages.exitFailedTitle);
    expect(box.querySelector("code")!.textContent).toBe(MANUAL);
    expect(box.textContent).toContain(messages.exitFailedText);
    expect(dialogButton(messages.exitRetry)).toBeDefined();
    expect(dialogButton(messages.exitAnyway)).toBeDefined();
    expect(document.activeElement).toBe(dialogButton(messages.exitRetry));
    expect(box.querySelector("[role=status]")).toBeNull();

    dialogButton(messages.exitRetry)!.click();
    await tick();
    expect(decide).toHaveBeenLastCalledWith("retry");
    expect(dialog()!.textContent).toContain(messages.exitStopping);
    await show(failed);
    dialogButton(messages.exitAnyway)!.click();
    await tick();
    expect(decide).toHaveBeenLastCalledWith("exitAnyway");
    expect(dialog()).toBeNull();
  });

  it("falha que chega antes da resposta do envio não deixa o diálogo preso em 'Desligando'", async () => {
    let push: (prompt: ExitPrompt) => void = () => undefined;
    const watch = vi.fn(async (onPrompt: (prompt: ExitPrompt) => void) => {
      push = onPrompt;
      return null;
    });
    const decide = vi.fn(async () => {
      push(failed);
      return null;
    });
    h.render(ExitTunnelDialog, { watch, decide });
    await tick();
    push(ask);
    flushSync();
    await tick();
    dialogButton(messages.exitStopAndExit)!.click();
    await tick();
    expect(dialog()!.textContent).toContain(messages.exitFailedTitle);
    expect(dialog()!.querySelector("[role=status]")).toBeNull();
    expect(dialogButton(messages.exitRetry)!.disabled).toBe(false);
  });

  it("sem comando manual não inventa um: mostra o texto genérico", async () => {
    const { show } = mountDialog();
    await show({ kind: "stopFailed", manualCommand: null });
    expect(dialog()!.querySelector("code")).toBeNull();
    expect(dialog()!.textContent).toContain(messages.exitFailedNoCommand);
  });

  it("copia o comando manual", async () => {
    const writeText = vi.fn(async () => undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    const { show } = mountDialog();
    await show(failed);
    dialogButton(messages.sharingCopy)!.click();
    await tick();
    expect(writeText).toHaveBeenCalledWith(MANUAL);
    vi.unstubAllGlobals();
  });
});

describe("fechar sem escolher (7.2.3, FR-042, US2-9)", () => {
  for (const [kind, prompt] of [["ask", ask], ["stopFailed", failed]] as const) {
    for (const how of ["escape", "backdrop", "x"] as const) {
      it(`${kind}: ${how} equivale a Cancelar (envia cancel, nada mais)`, async () => {
        const { show, decide } = mountDialog();
        await show(prompt);
        if (how === "escape") dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
        if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
        if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
        await tick();
        expect(decide).toHaveBeenCalledExactlyOnceWith("cancel");
        expect(dialog()).toBeNull();
      });
    }
  }

  it("clique dentro do diálogo não fecha", async () => {
    const { show, decide } = mountDialog();
    await show(ask);
    dialog()!.click();
    await tick();
    expect(decide).not.toHaveBeenCalled();
    expect(dialog()).not.toBeNull();
  });

  it("falha ao enviar a escolha avisa e mantém a pergunta aberta para tentar de novo", async () => {
    let fail = true;
    const { show, decide } = mountDialog(async () => {
      if (fail) throw { code: "invalidParams", detail: null };
      return null;
    });
    await show(ask);
    dialogButton(messages.cancel)!.click();
    await tick();
    expect(dialog()).not.toBeNull();
    expect(dialog()!.querySelector("[role=alert]")!.textContent).toContain(messages.exitDecideFailed);
    for (const button of Array.from(dialog()!.querySelectorAll<HTMLButtonElement>(".dialog-actions button"))) expect(button.disabled).toBe(false);
    fail = false;
    dialogButton(messages.cancel)!.click();
    await tick();
    expect(decide).toHaveBeenCalledTimes(2);
    expect(dialog()).toBeNull();
  });
});

describe("App monta o diálogo sempre (7.2.2)", () => {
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
    api.getInfraSnapshot.mockRejectedValue({ code: "io", detail: null });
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

  it("registra sharing_exit_watch com o canal ao montar o App e mostra a pergunta que chega", async () => {
    let channel: { onmessage: ((prompt: ExitPrompt) => void) | null } | null = null;
    core.invoke.mockImplementation(async (command: string, args?: { onPrompt?: typeof channel }) => {
      if (command === "sharing_exit_watch") {
        channel = args!.onPrompt!;
        return null;
      }
      throw { code: "io", detail: null };
    });
    mounted.push(mount(App, { target: h.target, props: {} }) as Record<string, unknown>);
    flushSync();
    await tick();
    expect(core.invoke.mock.calls.filter((call) => call[0] === "sharing_exit_watch")).toHaveLength(1);
    expect(dialog()).toBeNull();
    channel!.onmessage!(ask);
    flushSync();
    await tick();
    expect(dialog()!.textContent).toContain(messages.exitAskTitle);
  });
});
