// Linha "Worker de embeddings" no painel de infraestrutura (desktop-index, tarefa 7.1): estados em português, ações
// e recusas, aviso de memória, comando copiável, worker órfão, anúncio ao vivo e ausência de credencial no DOM.
// Nenhum IPC, Docker, worker ou broker reais: o módulo `api` é simulado.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getInfraSnapshot: vi.fn(),
  refreshInfra: vi.fn(),
  startStack: vi.fn(),
  stopStack: vi.fn(),
  startWorkers: vi.fn(),
  stopWorkers: vi.fn(),
  resolvePreviousPool: vi.fn(),
  prepareImages: vi.fn(),
  prepareModels: vi.fn(),
  startEmbedWorker: vi.fn(),
  stopEmbedWorker: vi.fn(),
  resolvePreviousEmbedWorker: vi.fn(),
  prepareIndexModels: vi.fn(),
  getOperationLog: vi.fn(),
  setGuideOpen: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import InfraAnnouncer from "../src/components/InfraAnnouncer.svelte";
import InfraPanel from "../src/components/InfraPanel.svelte";
import { infraAnnouncements } from "../src/lib/infra-announce";
import { InfraStore } from "../src/lib/infra.svelte";
import {
  EMBEDDINGS_EXTRA_COMMAND,
  embedExitReasonMessages,
  embedWorkerAnnouncement,
  embedWorkerStateLabels,
} from "../src/lib/messages";
import { EMBED_WORKER_STATES, type EmbedWorker, type FirstRunStep, type InfraSnapshot } from "../src/lib/types";
import InfraAnnouncerHost from "./InfraAnnouncerHost.svelte";
import { tick } from "./ui-helpers";

let target: HTMLElement;
let mounted: Array<Record<string, unknown>> = [];

function render<P extends Record<string, unknown>>(component: any, props: P): HTMLElement {
  mounted.push(mount(component, { target, props }) as Record<string, unknown>);
  flushSync();
  return target;
}

const text = (): string => target.textContent ?? "";
const button = (label: string): HTMLButtonElement => {
  const found = Array.from(target.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === label);
  if (!found) throw new Error(`botão não encontrado: ${label}`);
  return found;
};
const hasButton = (label: string): boolean => Array.from(target.querySelectorAll("button")).some((b) => b.textContent!.trim() === label);

function worker(over: Partial<EmbedWorker> = {}): EmbedWorker {
  return {
    state: "stopped",
    checkedAt: "2026-12-10T12:00:00Z",
    startedAt: null,
    device: null,
    exitReason: null,
    exitCode: null,
    memoryWarning: false,
    lines: [],
    ...over,
  };
}

function modelsStep(over: Partial<FirstRunStep> = {}): FirstRunStep {
  return {
    step: "indexModels",
    state: "done",
    downloadedBytes: null,
    totalBytes: null,
    itemsDone: 2,
    itemsTotal: 2,
    updatedAt: null,
    failure: null,
    approxSize: "cerca de 2,1 GB",
    location: "~/.cache/huggingface/hub",
    ...over,
  };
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
      { service: "postgres", state: "healthy", address: "127.0.0.1:5432", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "rabbitmq", state: "healthy", address: "127.0.0.1:5672", checkedAt: "2026-12-10T12:00:00Z" },
      { service: "api", state: "healthy", address: "127.0.0.1:8778", checkedAt: "2026-12-10T12:00:00Z" },
    ],
    pool: { state: "stopped", workers: 4, minFreeMemoryMb: 4822, exitCode: null, reason: null, lines: [], memoryWarning: false, adopted: false },
    firstRun: [modelsStep()],
    operations: [],
    summary: "healthy",
    consumerConnected: true,
    tunnel: {
      state: "off",
      reason: null,
      containerState: null,
      gatewayHealthy: null,
      checkedAt: null,
      config: { tokenFile: null, status: "notConfigured", wideMode: false },
    },
    embedWorker: worker(),
    ...over,
  };
}

function mountPanel(snapshot: InfraSnapshot): InfraStore {
  const store = new InfraStore(api as never);
  store.snapshot = snapshot;
  render(InfraPanel, { store, onOpenGuide: vi.fn(), onOpenSettings: vi.fn() });
  return store;
}

const section = (): HTMLElement => target.querySelector<HTMLElement>(".embed-worker")!;

beforeEach(() => {
  target = document.createElement("div");
  document.body.append(target);
  vi.stubGlobal("Worker", class {
    postMessage(): void {}
    terminate(): void {}
  });
  for (const fn of Object.values(api)) fn.mockReset();
  api.setGuideOpen.mockResolvedValue(undefined);
});

afterEach(() => {
  for (const instance of mounted) void unmount(instance);
  mounted = [];
  target.remove();
  vi.unstubAllGlobals();
});

describe("linha do worker de embeddings: estado (7.1.1, FR-001, FR-035)", () => {
  it("cada um dos sete estados aparece em português, com rótulo acessível e hora da última verificação", () => {
    for (const state of EMBED_WORKER_STATES) {
      target.innerHTML = "";
      mountPanel(snap({ embedWorker: worker({ state }) }));
      const pill = section().querySelector<HTMLElement>(".embed-worker-state")!;
      expect(pill.textContent).toContain(embedWorkerStateLabels[state]);
      expect(pill.getAttribute("aria-label")).toBe(`Worker de embeddings: ${embedWorkerStateLabels[state]}`);
      // Estado nunca só por cor: há ícone (SVG) junto do texto.
      expect(pill.querySelector("svg")).not.toBeNull();
      expect(section().textContent).toContain("Verificado às");
    }
  });

  it("aparece ao lado do pool na aba Workers e na visão geral, sem mudar o indicador resumido", () => {
    const store = mountPanel(snap({ embedWorker: worker({ state: "crashed", exitReason: "failure" }), summary: "healthy" }));
    expect(target.querySelector("#infra-panel-workers .embed-worker")).not.toBeNull();
    expect(target.querySelector('[data-overview="embed-worker"]')!.textContent).toContain("parado de forma inesperada");
    expect(store.summary).toBe("healthy");
    expect(target.querySelector(".state-summary")!.textContent).toContain("saudável");
  });
});

describe("ações do worker de embeddings (7.1.2)", () => {
  it("parado: só 'Iniciar worker de embeddings' está disponível e chama o núcleo", async () => {
    api.startEmbedWorker.mockResolvedValue({ alreadyInState: false });
    api.getInfraSnapshot.mockResolvedValue(snap({ embedWorker: worker({ state: "running" }) }));
    const store = mountPanel(snap());
    expect(button("Iniciar worker de embeddings").disabled).toBe(false);
    expect(button("Parar worker de embeddings").disabled).toBe(true);
    button("Iniciar worker de embeddings").click();
    await tick();
    expect(api.startEmbedWorker).toHaveBeenCalledTimes(1);
    expect(store.notice).toEqual({ kind: "info", text: "Worker de embeddings em execução." });
  });

  it.each(["starting", "running", "adopted"] as const)("em %s só 'Parar worker de embeddings' está disponível", async (state) => {
    api.stopEmbedWorker.mockResolvedValue({ alreadyInState: false });
    api.getInfraSnapshot.mockResolvedValue(snap());
    mountPanel(snap({ embedWorker: worker({ state }) }));
    expect(button("Iniciar worker de embeddings").disabled).toBe(true);
    button("Parar worker de embeddings").click();
    await tick();
    expect(api.stopEmbedWorker).toHaveBeenCalledTimes(1);
  });

  it("depois de 'crashed' o botão vira 'Reiniciar' e chama o mesmo comando", async () => {
    api.startEmbedWorker.mockResolvedValue({ alreadyInState: false });
    api.getInfraSnapshot.mockResolvedValue(snap());
    mountPanel(snap({ embedWorker: worker({ state: "crashed", exitReason: "failure" }) }));
    expect(hasButton("Iniciar worker de embeddings")).toBe(false);
    const restart = button("Reiniciar");
    expect(restart.getAttribute("aria-label")).toBe("Reiniciar worker de embeddings");
    restart.click();
    await tick();
    expect(api.startEmbedWorker).toHaveBeenCalledTimes(1);
  });

  it("já em execução: mostra que o worker já estava no estado pedido", async () => {
    api.stopEmbedWorker.mockResolvedValue({ alreadyInState: true });
    api.getInfraSnapshot.mockResolvedValue(snap());
    const store = mountPanel(snap({ embedWorker: worker({ state: "running" }) }));
    button("Parar worker de embeddings").click();
    await tick();
    expect(store.notice!.text).toBe("O worker de embeddings já estava parado.");
  });

  it.each([
    ["stackNotRunning", "A infraestrutura não está em execução."],
    ["repoInvalid", "A pasta do repositório do artigo2md não passou na verificação."],
    ["operationInProgress", "Outra operação da infraestrutura já está em andamento."],
    ["anotherInstance", "Outra janela do artigo2md já controla a infraestrutura."],
  ])("recusa %s mostra a mensagem em português", async (code, expected) => {
    api.startEmbedWorker.mockRejectedValue({ code, detail: null });
    api.getInfraSnapshot.mockResolvedValue(snap());
    const store = mountPanel(snap());
    button("Iniciar worker de embeddings").click();
    await tick();
    expect(store.notice!.kind).toBe("error");
    expect(store.notice!.text).toContain(expected);
    expect(target.querySelector(".infra-banner")!.getAttribute("role")).toBe("alert");
  });

  it("recusa por modelos pendentes mostra a mensagem e leva ao passo 'Preparar modelos de indexação'", async () => {
    api.startEmbedWorker.mockRejectedValue({ code: "indexModelsMissing", detail: null });
    api.getInfraSnapshot.mockResolvedValue(snap({ firstRun: [modelsStep({ state: "pending", itemsDone: 0 })] }));
    const store = mountPanel(snap({ firstRun: [modelsStep({ state: "pending", itemsDone: 0 })] }));
    button("Iniciar worker de embeddings").click();
    await tick();
    expect(store.notice!.text).toContain("Os modelos de indexação ainda não foram preparados.");
    expect(store.attention).toBe("indexModels");
    // A aba da primeira execução é aberta junto e a etapa fica destacada.
    expect(target.querySelector("#infra-tab-firstRun")!.getAttribute("aria-selected")).toBe("true");
    expect(target.querySelector('.first-run-step[data-step="indexModels"]')!.classList.contains("step-attention")).toBe(true);
  });

  it("com modelos pendentes, o atalho 'Preparar modelos de indexação' abre a lista da primeira execução", () => {
    mountPanel(snap({ firstRun: [modelsStep({ state: "pending", itemsDone: 0 })] }));
    const shortcut = section().querySelector<HTMLButtonElement>(".embed-models-hint button")!;
    expect(shortcut.textContent!.trim()).toBe("Preparar modelos de indexação");
    shortcut.click();
    flushSync();
    expect(target.querySelector("#infra-tab-firstRun")!.getAttribute("aria-selected")).toBe("true");
  });

  it("outra instância (somente leitura) ou operação em andamento: nenhuma ação", () => {
    mountPanel(snap({ readOnly: true }));
    expect(button("Iniciar worker de embeddings").disabled).toBe(true);
    expect(button("Parar worker de embeddings").disabled).toBe(true);
  });
});

describe("detalhes do worker de embeddings (7.1.3, FR-005, FR-008, FR-009)", () => {
  it("mostra as mensagens recebidas (até 200) e o dispositivo", () => {
    const lines = Array.from({ length: 200 }, (_, index) => `linha ${index + 1}`);
    mountPanel(snap({ embedWorker: worker({ state: "running", device: "mps", lines }) }));
    const pre = section().querySelector<HTMLElement>(".embed-lines")!;
    expect(pre.textContent!.split("\n")).toHaveLength(200);
    expect(pre.textContent).toContain("linha 200");
    expect(section().textContent).toContain("mps");
  });

  it("sem mensagens: informa que o worker ainda não emitiu nenhuma", () => {
    mountPanel(snap());
    expect(section().textContent).toContain("O worker de embeddings ainda não emitiu mensagens.");
  });

  it("o aviso de pouca memória é informação, não erro, e não impede o worker", () => {
    mountPanel(snap({ embedWorker: worker({ state: "running", memoryWarning: true }) }));
    const warning = section().querySelector<HTMLElement>(".embed-memory-warning")!;
    expect(warning.classList.contains("notice-info")).toBe(true);
    expect(warning.classList.contains("notice-error")).toBe(false);
    expect(warning.textContent).toContain("memória livre está baixa");
    expect(button("Parar worker de embeddings").disabled).toBe(false);
  });

  it("sem dependências de indexação: mostra o comando como texto copiável e nunca o executa", async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal("navigator", { clipboard: { writeText } });
    mountPanel(snap({ embedWorker: worker({ state: "crashed", exitReason: "embeddingsExtraMissing", exitCode: 3 }) }));
    expect(section().querySelector(".embed-command-text")!.textContent).toBe(EMBEDDINGS_EXTRA_COMMAND);
    expect(section().querySelector(".embed-exit-reason")!.textContent).toContain("dependências de indexação");
    button("Copiar comando").click();
    await tick();
    expect(writeText).toHaveBeenCalledWith("uv sync --extra embeddings");
    expect(section().textContent).toContain("Comando copiado.");
    // Copiar não chama nenhum comando do núcleo.
    for (const fn of Object.values(api)) expect(fn).not.toHaveBeenCalledWith(expect.stringContaining("uv sync"));
    expect(api.startEmbedWorker).not.toHaveBeenCalled();
  });

  it("falha ao copiar orienta a copiar à mão", async () => {
    vi.stubGlobal("navigator", { clipboard: { writeText: vi.fn().mockRejectedValue(new Error("negado")) } });
    mountPanel(snap({ embedWorker: worker({ state: "crashed", exitReason: "embeddingsExtraMissing" }) }));
    button("Copiar comando").click();
    await tick();
    expect(section().textContent).toContain("Selecione o texto do comando");
  });

  it("outros motivos de saída são traduzidos e não oferecem comando", () => {
    mountPanel(snap({ embedWorker: worker({ state: "crashed", exitReason: "credentials", exitCode: 4 }) }));
    expect(section().querySelector(".embed-exit-reason")!.textContent).toContain(embedExitReasonMessages.credentials);
    expect(section().querySelector(".embed-command")).toBeNull();
  });
});

describe("worker de uma sessão anterior (7.1.4, FR-007)", () => {
  it("oferece 'parar' e 'continuar usando'", () => {
    mountPanel(snap({ embedWorker: worker({ state: "orphanFound" }) }));
    const offer = section().querySelector<HTMLElement>(".embed-orphan-offer")!;
    expect(offer.textContent).toContain("sessão anterior");
    expect(Array.from(offer.querySelectorAll("button")).map((b) => b.textContent!.trim())).toEqual(["Parar", "Continuar usando"]);
  });

  it.each([
    ["Parar", "stop"],
    ["Continuar usando", "keep"],
  ])("'%s' chama o núcleo com a escolha %s", async (label, action) => {
    api.resolvePreviousEmbedWorker.mockResolvedValue(worker());
    api.getInfraSnapshot.mockResolvedValue(snap());
    mountPanel(snap({ embedWorker: worker({ state: "orphanFound" }) }));
    const choice = Array.from(section().querySelectorAll<HTMLButtonElement>(".embed-orphan-offer button")).find(
      (b) => b.textContent!.trim() === label,
    )!;
    choice.click();
    await tick();
    expect(api.resolvePreviousEmbedWorker).toHaveBeenCalledWith(action);
  });

  it("fora de orphanFound a oferta não aparece", () => {
    mountPanel(snap());
    expect(section().querySelector(".embed-orphan-offer")).toBeNull();
  });
});

describe("anúncio ao leitor de tela (7.1.5, FR-035, política de 1.2)", () => {
  const polite = (): string => target.querySelector('[data-announcer="polite"]')!.textContent!;
  const alert = (): string => target.querySelector('[data-announcer="alert"]')!.textContent!;

  it("as regiões existem desde o início, em português: educada para estado, alerta para falhas", () => {
    render(InfraAnnouncer, { snapshot: null });
    const politeRegion = target.querySelector('[data-announcer="polite"]')!;
    expect(politeRegion.getAttribute("role")).toBe("status");
    expect(politeRegion.getAttribute("aria-live")).toBe("polite");
    expect(target.querySelector('[data-announcer="alert"]')!.getAttribute("role")).toBe("alert");
  });

  it("mudança de estado é anunciada; a primeira leitura e a repetição do mesmo estado não são", async () => {
    const store = new InfraStore(api as never);
    store.snapshot = snap();
    render(InfraAnnouncerHost, { store });
    await tick();
    expect(polite()).toBe("");
    store.snapshot = snap({ embedWorker: worker({ state: "starting" }) });
    await tick();
    expect(polite()).toBe(embedWorkerAnnouncement("starting"));
    // Nova leitura com o mesmo estado: o texto não muda (nada é reanunciado a cada consulta).
    const before = polite();
    store.snapshot = snap({ embedWorker: worker({ state: "starting", checkedAt: "2026-12-10T12:00:03Z" }) });
    await tick();
    expect(polite()).toBe(before);
    store.snapshot = snap({ embedWorker: worker({ state: "running" }) });
    await tick();
    expect(polite()).toBe("Worker de embeddings em execução.");
    expect(alert()).toBe("");
  });

  it("queda inesperada vai à região de alerta, com o motivo em português", async () => {
    const store = new InfraStore(api as never);
    store.snapshot = snap({ embedWorker: worker({ state: "running" }) });
    render(InfraAnnouncerHost, { store });
    await tick();
    store.snapshot = snap({ embedWorker: worker({ state: "crashed", exitReason: "credentials", exitCode: 4 }) });
    await tick();
    expect(alert()).toContain("parado de forma inesperada");
    expect(alert()).toContain(embedExitReasonMessages.credentials);
    expect(polite()).toBe("");
  });

  it("função pura: sem retrato anterior não há anúncio", () => {
    expect(infraAnnouncements(null, snap())).toEqual({ polite: [], alert: [] });
  });
});

describe("nenhuma credencial no DOM (7.1.6, FR-009)", () => {
  it("o painel mostra só o que o retrato traz, já mascarado, e nenhum campo de credencial", () => {
    const lines = ["amqp://***@127.0.0.1:5672 conectado", "modelos carregados"];
    mountPanel(snap({ embedWorker: worker({ state: "running", lines }) }));
    const html = target.innerHTML;
    expect(html).not.toMatch(/senha-sentinela|password=|RABBITMQ_|ARTIGO2MD_/i);
    expect(target.querySelector('input[type="password"]')).toBeNull();
    expect(section().querySelector(".embed-lines")!.textContent).toContain("***");
  });
});
