// Etapa "Modelos de indexação" da lista da primeira execução (desktop-index, tarefa 7.2): estados, confirmação,
// progresso sem barra nem percentual, falhas traduzidas, "preparados" e anúncios ao vivo. Nenhum download, Docker ou
// IPC reais: o módulo `api` é simulado e o relógio do store é injetado.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getInfraSnapshot: vi.fn(),
  refreshInfra: vi.fn(),
  prepareImages: vi.fn(),
  prepareModels: vi.fn(),
  prepareIndexModels: vi.fn(),
  getOperationLog: vi.fn(),
  setGuideOpen: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import FirstRunList from "../src/components/FirstRunList.svelte";
import { infraAnnouncements } from "../src/lib/infra-announce";
import { InfraStore, STALL_MS } from "../src/lib/infra.svelte";
import { DOWNLOAD_FAILURES, type DownloadFailure, type FirstRunStep, type InfraSnapshot, type OperationResult } from "../src/lib/types";
import { downloadFailureMessages, indexModelsMessages, stepStateLabel } from "../src/lib/messages";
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

function indexStep(over: Partial<FirstRunStep> = {}): FirstRunStep {
  return {
    step: "indexModels",
    state: "pending",
    downloadedBytes: null,
    totalBytes: null,
    itemsDone: 0,
    itemsTotal: 2,
    updatedAt: null,
    failure: null,
    approxSize: "cerca de 2,1 GB",
    location: "~/.cache/huggingface/hub",
    ...over,
  };
}

function snap(steps: FirstRunStep[], operations: InfraSnapshot["operations"] = []): InfraSnapshot {
  return {
    readOnly: false,
    runtime: { runtimes: [], inUse: null, overall: "ready", dockerPath: null, checkedAt: "2026-12-10T12:00:00Z" },
    repo: { status: "ok", uvPath: "/opt/homebrew/bin/uv", missing: [] },
    dataDir: { path: "/Users/x/dados", status: "ok", canonicalPath: "/Users/x/dados" },
    services: [],
    pool: { state: "stopped", workers: 4, minFreeMemoryMb: 4822, exitCode: null, reason: null, lines: [], memoryWarning: false, adopted: false },
    firstRun: steps,
    operations,
    summary: "stopped",
    consumerConnected: null,
    tunnel: {
      state: "off",
      reason: null,
      containerState: null,
      gatewayHealthy: null,
      checkedAt: null,
      config: { tokenFile: null, status: "notConfigured", wideMode: false },
    },
    embedWorker: { state: "stopped", checkedAt: "2026-12-10T12:00:00Z", startedAt: null, device: null, exitReason: null, exitCode: null, memoryWarning: false, lines: [] },
  } as InfraSnapshot;
}

function mountList(step: FirstRunStep, operations: InfraSnapshot["operations"] = [], clock: () => number = () => 0): InfraStore {
  const store = new InfraStore(api as never, clock);
  store.snapshot = snap([step], operations);
  render(FirstRunList, { store, steps: store.snapshot.firstRun, readOnly: false });
  return store;
}

const failedOperation = (failure: DownloadFailure, shortfallBytes: number | null): InfraSnapshot["operations"] => [
  {
    kind: "prepareIndexModels",
    stage: "downloadingModels",
    startedAt: "2026-12-10T12:00:00Z",
    result: {
      ok: false,
      code: "downloadFailed",
      service: null,
      port: null,
      failure,
      shortfallBytes,
      alreadyInState: null,
    } as OperationResult,
  },
];

beforeEach(() => {
  target = document.createElement("div");
  document.body.append(target);
  for (const fn of Object.values(api)) fn.mockReset();
  api.setGuideOpen.mockResolvedValue(undefined);
});

afterEach(() => {
  for (const instance of mounted) void unmount(instance);
  mounted = [];
  target.remove();
});

describe("etapa pendente (7.2.1)", () => {
  it("mostra nome, estado, tamanho do registro, local e o aviso de internet só nesta etapa", () => {
    mountList(indexStep());
    const item = target.querySelector<HTMLElement>('.first-run-step[data-step="indexModels"]')!;
    expect(item.textContent).toContain("Modelos de indexação");
    expect(item.textContent).toContain("pendente");
    expect(item.textContent).toContain("cerca de 2,1 GB");
    expect(item.textContent).toContain("~/.cache/huggingface/hub");
    expect(item.textContent).toContain("A internet é necessária só nesta etapa.");
    expect(item.querySelector("progress")).toBeNull();
  });

  it("sem tamanho no registro, não inventa um valor: diz que está indisponível", () => {
    mountList(indexStep({ approxSize: "" }));
    expect(text()).toContain("tamanho aproximado indisponível");
    expect(text()).not.toMatch(/GB|MB/);
  });
});

describe("confirmação antes do download (7.2.2, FR-010, FR-014)", () => {
  it("sem confirmar nada é baixado; o texto cita internet, tamanho, local e o significado de 'preparados'", () => {
    mountList(indexStep());
    button("Preparar modelos de indexação").click();
    flushSync();
    const box = target.querySelector<HTMLElement>(".confirm-box")!;
    expect(box.textContent).toContain("conectado à internet, só nesta etapa");
    expect(box.textContent).toContain("Tamanho aproximado: cerca de 2,1 GB");
    expect(box.textContent).toContain("Onde ficam os arquivos: ~/.cache/huggingface/hub");
    expect(box.textContent).toContain("“preparados” é o estado do último download que ele concluiu");
    expect(api.prepareIndexModels).not.toHaveBeenCalled();
    button("Cancelar").click();
    flushSync();
    expect(api.prepareIndexModels).not.toHaveBeenCalled();
    expect(hasButton("Preparar modelos de indexação")).toBe(true);
  });

  it("só 'Baixar agora' chama prepare_index_models, com confirmed = true", async () => {
    api.prepareIndexModels.mockResolvedValue({});
    api.getInfraSnapshot.mockResolvedValue(snap([indexStep({ state: "downloading" })]));
    mountList(indexStep());
    button("Preparar modelos de indexação").click();
    flushSync();
    button("Baixar agora").click();
    await tick();
    expect(api.prepareIndexModels).toHaveBeenCalledTimes(1);
    expect(api.prepareIndexModels).toHaveBeenCalledWith(true);
    expect(api.prepareModels).not.toHaveBeenCalled();
  });

  it("após falha, 'Tentar de novo' pede a confirmação outra vez", async () => {
    api.prepareIndexModels.mockResolvedValue({});
    api.getInfraSnapshot.mockResolvedValue(snap([indexStep()]));
    mountList(indexStep({ state: "failed", failure: "noNetwork" }));
    button("Tentar de novo").click();
    flushSync();
    expect(api.prepareIndexModels).not.toHaveBeenCalled();
    button("Baixar agora").click();
    await tick();
    expect(api.prepareIndexModels).toHaveBeenCalledWith(true);
  });
});

describe("durante o download (7.2.3, FR-012, FR-032)", () => {
  const downloading = (over: Partial<FirstRunStep> = {}): FirstRunStep =>
    indexStep({ state: "downloading", currentModel: "org/reranker", verifiedModels: ["org/embedder"], itemsDone: 1, updatedAt: "2026-12-10T12:03:00Z", ...over });

  it("mostra o modelo em download, os conferidos ('1 de 2') e a hora da última mensagem, sem barra nem percentual", () => {
    mountList(downloading());
    const item = target.querySelector<HTMLElement>('.first-run-step[data-step="indexModels"]')!;
    expect(item.querySelector("progress")).toBeNull();
    expect(item.textContent).not.toContain("%");
    expect(item.textContent).toContain("Baixando o modelo org/reranker…");
    expect(item.textContent).toContain("Modelo org/embedder conferido.");
    expect(item.textContent).toContain("1 de 2 modelos conferidos");
    expect(item.textContent).toContain("Última mensagem do download às");
    expect(item.getAttribute("aria-busy")).toBe("true");
    // Enquanto baixa, a ação de preparar não é oferecida de novo.
    expect(hasButton("Preparar modelos de indexação")).toBe(false);
  });

  it("antes do primeiro modelo informado, mostra a frase genérica de download", () => {
    mountList(downloading({ currentModel: undefined, verifiedModels: undefined, itemsDone: 0, updatedAt: null }));
    expect(text()).toContain("Baixando os modelos de indexação…");
    expect(text()).toContain("0 de 2 modelos conferidos");
  });

  it("sem nenhuma mudança por mais de 5 s aparece 'sem resposta'; com progresso novo a marca some", () => {
    let now = 0;
    const store = new InfraStore(api as never, () => now);
    const first = snap([downloading()]);
    store.snapshot = first;
    (store as unknown as { noteProgress(s: InfraSnapshot): void }).noteProgress(first);
    now = STALL_MS + 1;
    expect(store.isStalled("indexModels")).toBe(true);
    const next = snap([downloading({ currentModel: "org/other" })]);
    (store as unknown as { noteProgress(s: InfraSnapshot): void }).noteProgress(next);
    expect(store.isStalled("indexModels")).toBe(false);
  });
});

describe("falhas traduzidas (7.2.4, FR-013, FR-015)", () => {
  it.each(DOWNLOAD_FAILURES.filter((failure) => failure !== "diskFull"))("falha %s tem o texto em português", (failure) => {
    mountList(indexStep({ state: "failed", failure }));
    expect(target.querySelector(".notice-error")!.textContent).toContain(downloadFailureMessages[failure]);
    expect(text()).toContain("“preparados” é o estado do último download que ele concluiu");
  });

  it("diskFull cita quanto falta quando a operação traz o valor", () => {
    mountList(indexStep({ state: "failed", failure: "diskFull" }), failedOperation("diskFull", 1_500_000_000));
    expect(target.querySelector(".notice-error")!.textContent).toMatch(/Faltam cerca de .*GB.* de espaço livre/);
  });

  it("diskFull sem o valor cai no texto genérico, sem número inventado", () => {
    mountList(indexStep({ state: "failed", failure: "diskFull" }));
    expect(target.querySelector(".notice-error")!.textContent).toContain(downloadFailureMessages.diskFull);
  });

  it("registryUnavailable: o download não é oferecido, mas 'Tentar de novo' existe para as demais falhas", () => {
    mountList(indexStep({ state: "failed", failure: "registryUnavailable", approxSize: "" }));
    expect(hasButton("Tentar de novo")).toBe(false);
    expect(hasButton("Preparar modelos de indexação")).toBe(false);
    expect(text()).toContain("o download não foi oferecido");
    target.innerHTML = "";
    mountList(indexStep({ state: "failed", failure: "integrity" }));
    expect(hasButton("Tentar de novo")).toBe(true);
  });
});

describe("preparados (7.2.1, FR-013)", () => {
  it("concluída: mostra 'preparados' como o último download concluído pelo app e nenhuma ação", () => {
    mountList(indexStep({ state: "done", itemsDone: 2 }));
    const pill = target.querySelector('[data-step="indexModels"] .state-pill')!;
    expect(pill.textContent!.trim()).toBe(indexModelsMessages.doneLabel);
    expect(pill.textContent).not.toContain("concluída");
    expect(text()).toContain(indexModelsMessages.done);
    expect(text()).toContain("“preparados” é o estado do último download que ele concluiu");
    expect(hasButton("Preparar modelos de indexação")).toBe(false);
    expect(hasButton("Tentar de novo")).toBe(false);
  });

  it("só a etapa de modelos de indexação concluída diz 'preparados'; as outras seguem 'concluída'", () => {
    expect(stepStateLabel({ step: "indexModels", state: "done" })).toBe("preparados");
    expect(stepStateLabel({ step: "indexModels", state: "downloading" })).toBe("baixando");
    expect(stepStateLabel({ step: "images", state: "done" })).toBe("concluída");
    expect(stepStateLabel({ step: "models", state: "done" })).toBe("concluída");
  });

  it("baixando sem nenhuma linha lida não mostra 'última mensagem' (10.3)", () => {
    mountList(indexStep({ state: "downloading", updatedAt: null }));
    expect(text()).not.toContain(indexModelsMessages.lastMessage);
    target.innerHTML = "";
    mountList(indexStep({ state: "downloading", updatedAt: "2026-12-10T10:00:00Z" }));
    expect(text()).toContain(indexModelsMessages.lastMessage);
  });
});

describe("anúncio ao leitor de tela (7.2.5, FR-035, política de 1.2)", () => {
  const polite = (): string => target.querySelector('[data-announcer="polite"]')!.textContent!;
  const alert = (): string => target.querySelector('[data-announcer="alert"]')!.textContent!;

  it("modelo em download, modelo conferido e concluído vão à região educada, cada um uma vez", async () => {
    const store = new InfraStore(api as never);
    store.snapshot = snap([indexStep()]);
    render(InfraAnnouncerHost, { store });
    await tick();
    expect(polite()).toBe("");

    store.snapshot = snap([indexStep({ state: "downloading", currentModel: "org/embedder", updatedAt: "2026-12-10T12:00:01Z" })]);
    await tick();
    expect(polite()).toBe("Baixando o modelo org/embedder…");

    // Mesma situação em nova leitura: nada novo a anunciar.
    store.snapshot = snap([indexStep({ state: "downloading", currentModel: "org/embedder", updatedAt: "2026-12-10T12:00:02Z" })]);
    await tick();
    expect(polite()).toBe("Baixando o modelo org/embedder…");

    store.snapshot = snap([
      indexStep({ state: "downloading", currentModel: "org/reranker", verifiedModels: ["org/embedder"], itemsDone: 1 }),
    ]);
    await tick();
    expect(polite()).toBe("Baixando o modelo org/reranker… Modelo org/embedder conferido.");

    store.snapshot = snap([indexStep({ state: "done", itemsDone: 2, verifiedModels: ["org/embedder", "org/reranker"] })]);
    await tick();
    expect(polite()).toBe("Modelo org/reranker conferido. Modelos de indexação preparados.");
    expect(alert()).toBe("");
  });

  it("falha vai à região de alerta com o motivo em português", async () => {
    const store = new InfraStore(api as never);
    store.snapshot = snap([indexStep({ state: "downloading", currentModel: "org/embedder" })]);
    render(InfraAnnouncerHost, { store });
    await tick();
    store.snapshot = snap([indexStep({ state: "failed", failure: "noNetwork" })]);
    await tick();
    expect(alert()).toContain("O download dos modelos de indexação falhou.");
    expect(alert()).toContain(downloadFailureMessages.noNetwork);
  });

  it("função pura: o estado inicial não é anunciado e a etapa concluída na abertura também não", () => {
    expect(infraAnnouncements(null, snap([indexStep({ state: "done" })]))).toEqual({ polite: [], alert: [] });
    const same = snap([indexStep({ state: "done" })]);
    expect(infraAnnouncements(same, same)).toEqual({ polite: [], alert: [] });
  });
});
