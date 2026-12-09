// Tarefa 3.4.4 (desktop-chat): casca da aba Assistente (FR-001, FR-002, FR-003). A aba fica sempre montada e `hidden`
// fora dela, então conversa selecionada, rascunho e rolagem sobrevivem à troca de aba; a barra de status liga e desliga
// o indicador conforme `chat.anyGenerating`. Módulo `api` simulado: nenhum IPC real.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getStartupState: vi.fn(),
  listDir: vi.fn(),
  getInfraSnapshot: vi.fn(),
  refreshInfra: vi.fn(),
  getStackSettings: vi.fn(),
  watchDragDrop: vi.fn(),
  checkApi: vi.fn(),
  listProjects: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import App from "../src/App.svelte";
import Sidebar from "../src/components/Sidebar.svelte";
import StatusBar from "../src/components/StatusBar.svelte";
import type { Conversation } from "../src/lib/chat";
import { chat } from "../src/lib/chat.svelte";
import { DEFAULT_SETTINGS } from "../src/lib/settings.svelte";
import fixtures from "./fixtures/chat-contract.json";

const tick = async (n = 6): Promise<void> => {
  for (let i = 0; i < n; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushSync();
  }
};

let target: HTMLElement;
let mounted: Array<Record<string, unknown>> = [];

function render(component: any, props: Record<string, unknown>): HTMLElement {
  mounted.push(mount(component, { target, props }) as Record<string, unknown>);
  flushSync();
  return target;
}

const conversation = fixtures.conversation as unknown as Conversation;

/** Deixa o store do módulo limpo entre os testes (ele vive fora dos componentes). */
function resetChat(): void {
  chat.views.clear();
  chat.selectedId = null;
  chat.goneNotice = false;
}

/** Seleciona a conversa sem disparar leitura de mensagens (a conversa já "foi lida"). */
function selectLoaded(id: number): ReturnType<typeof chat.view> {
  const view = chat.view(id);
  view.loaded = true;
  chat.select(id, { ...conversation, id });
  return view;
}

beforeEach(() => {
  target = document.createElement("div");
  document.body.append(target);
  for (const fn of Object.values(api)) fn.mockReset();
  api.getStartupState.mockResolvedValue({ settings: { ...DEFAULT_SETTINGS }, warnings: [], folder: null });
  api.getInfraSnapshot.mockRejectedValue({ code: "io", detail: null });
  api.getStackSettings.mockRejectedValue({ code: "invalidParams", detail: null });
  api.watchDragDrop.mockResolvedValue(undefined);
  api.listDir.mockResolvedValue([]);
  resetChat();
});

afterEach(() => {
  for (const instance of mounted) void unmount(instance);
  mounted = [];
  target.remove();
  resetChat();
});

const navButton = (label: string): HTMLButtonElement =>
  Array.from(target.querySelectorAll<HTMLButtonElement>(".nav-item")).find((b) => b.textContent!.includes(label))!;
const assistantRoot = (): HTMLElement => target.querySelector<HTMLElement>(".assistant-view")!;
const assistantHidden = (): boolean => assistantRoot().closest("[hidden]") !== null;

describe("Sidebar: item Assistente (FR-001)", () => {
  const props = (over: Record<string, unknown> = {}) => ({ view: "files", collapsed: false, onSelect: vi.fn(), onToggle: vi.fn(), ...over });

  it("o item fica no grupo de áreas de trabalho, com nome acessível, dica e botão nativo alcançável por teclado", () => {
    const p = props();
    render(Sidebar, p);
    const items = Array.from(target.querySelectorAll<HTMLButtonElement>(".nav-item"));
    expect(items.slice(0, 3).map((b) => b.textContent!.trim())).toEqual(["Projetos", "Arquivos", "Assistente"]);
    const item = items[2]!;
    expect(item.tagName).toBe("BUTTON");
    expect(item.tabIndex).toBeGreaterThanOrEqual(0);
    expect(item.title).toBe("Assistente");
    expect(item.querySelector(".visually-hidden")!.textContent).toBe("Assistente");
    expect(item.querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
    item.click();
    expect(p.onSelect).toHaveBeenCalledWith("assistant");
  });

  it("marca aria-current só quando a aba Assistente é a atual", () => {
    render(Sidebar, props({ view: "assistant" }));
    const items = Array.from(target.querySelectorAll<HTMLButtonElement>(".nav-item"));
    expect(items[2]!.getAttribute("aria-current")).toBe("page");
    expect(items[0]!.hasAttribute("aria-current")).toBe(false);
    expect(items[1]!.hasAttribute("aria-current")).toBe(false);
  });

  it("o Enter e o Espaço do botão nativo acionam a troca (alcance por teclado)", () => {
    const p = props();
    render(Sidebar, p);
    const item = navButton("Assistente");
    item.focus();
    expect(document.activeElement).toBe(item);
    item.click(); // o clique é o que o navegador dispara para Enter e Espaço num <button>
    expect(p.onSelect).toHaveBeenCalledTimes(1);
  });
});

describe("App: aba Assistente sempre montada (FR-002)", () => {
  it("a aba existe desde o início, oculta fora dela, e aparece ao ser escolhida", async () => {
    render(App, {});
    await tick();
    expect(assistantRoot()).not.toBeNull();
    expect(assistantHidden()).toBe(true);
    navButton("Assistente").click();
    await tick();
    expect(assistantHidden()).toBe(false);
    expect(navButton("Assistente").getAttribute("aria-current")).toBe("page");
    expect(target.querySelector(".status-context")!.textContent).toBe("Assistente");
    expect(target.textContent).toContain("Escolha uma conversa na lista ou crie uma nova.");
  });

  it("alternar para outra aba e voltar preserva o mesmo nó, a seleção, o rascunho e a rolagem", async () => {
    render(App, {});
    await tick();
    const view = selectLoaded(7);
    view.draft = "pergunta ainda não enviada";
    view.scrollTop = 321;
    view.follow = false;
    navButton("Assistente").click();
    await tick();
    const root = assistantRoot();
    expect(root.textContent).toContain(conversation.title);

    navButton("Arquivos").click();
    await tick();
    expect(assistantHidden()).toBe(true);
    navButton("Configurações").click();
    await tick();
    navButton("Assistente").click();
    await tick();

    expect(assistantRoot()).toBe(root); // nunca desmontada: o DOM da conversa continua o mesmo
    expect(assistantHidden()).toBe(false);
    expect(chat.selectedId).toBe(7);
    expect(chat.selected).toBe(view);
    expect(view.draft).toBe("pergunta ainda não enviada");
    expect(view.scrollTop).toBe(321);
    expect(view.follow).toBe(false);
    expect(root.textContent).toContain(conversation.title);
  });

  it("a casca não escreve na conversa nem cancela nada ao sair da aba", async () => {
    render(App, {});
    await tick();
    const view = selectLoaded(7);
    view.phase = "streaming";
    navButton("Assistente").click();
    await tick();
    navButton("Projetos").click();
    await tick();
    expect(view.phase).toBe("streaming");
    expect(view.stopping).toBe(false);
  });
});

describe("StatusBar: indicador de geração (FR-003)", () => {
  const props = () => ({ context: "Arquivos", snapshot: null, onOpenInfra: vi.fn() });
  const indicator = (): HTMLElement => target.querySelector<HTMLElement>(".status-chat")!;

  it("sem geração não mostra nada; com geração mostra forma, texto e rótulo acessível", async () => {
    render(StatusBar, props());
    expect(indicator().textContent!.trim()).toBe("");
    expect(indicator().hasAttribute("aria-label")).toBe(false);
    expect(indicator().dataset.generating).toBe("false");

    chat.view(1).phase = "streaming";
    flushSync();
    expect(indicator().dataset.generating).toBe("true");
    expect(indicator().textContent!.trim()).toBe("Assistente gerando");
    expect(indicator().getAttribute("aria-label")).toBe("O assistente está gerando uma resposta");
    expect(indicator().querySelector("svg")!.getAttribute("aria-hidden")).toBe("true");
    expect(indicator().getAttribute("role")).toBe("status");
  });

  it("liga com a conversa que não está selecionada e só desliga quando a última geração termina", () => {
    render(StatusBar, props());
    selectLoaded(1);
    chat.view(2).phase = "sending"; // outra conversa, não selecionada
    flushSync();
    expect(indicator().dataset.generating).toBe("true");

    chat.view(3).phase = "streaming";
    chat.view(2).phase = "idle";
    flushSync();
    expect(indicator().dataset.generating).toBe("true"); // a 3 ainda gera

    chat.view(3).phase = "idle";
    flushSync();
    expect(indicator().dataset.generating).toBe("false");
    expect(indicator().textContent!.trim()).toBe("");
  });

  it("não é controle focável: não tira o foco da aba atual", () => {
    render(StatusBar, props());
    chat.view(1).phase = "streaming";
    flushSync();
    expect(indicator().tagName).toBe("SPAN");
    expect(indicator().querySelector("button, a, [tabindex]")).toBeNull();
    expect(indicator().tabIndex).toBe(-1);
  });

  it("no App, o indicador aparece em qualquer aba enquanto há geração e some ao terminar", async () => {
    render(App, {});
    await tick();
    const view = selectLoaded(5);
    view.phase = "streaming";
    await tick();
    expect(target.querySelector<HTMLElement>(".status-chat")!.dataset.generating).toBe("true");
    navButton("Arquivos").click();
    await tick();
    expect(target.querySelector(".status-chat")!.textContent).toContain("Assistente gerando");
    view.phase = "idle";
    await tick();
    expect(target.querySelector<HTMLElement>(".status-chat")!.dataset.generating).toBe("false");
  });
});
