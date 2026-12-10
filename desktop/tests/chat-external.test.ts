// Tarefa 7.1 (desktop-sharing): conversas externas na lista do assistente (FR-028 a FR-030, FR-041(c), US5).
// Cliente falso: nenhum IPC, nenhuma rede. O rótulo vem do cache de tokens do `SharingStore`; a marca é texto.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantView from "../src/components/AssistantView.svelte";
import { CHAT_PAGE_SIZE, type Conversation } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { ConversationListStore, sortConversations, type ConversationListClient } from "../src/lib/chat-list.svelte";
import { messages } from "../src/lib/messages";
import { projectsState } from "../src/lib/projects.svelte";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { GatewayToken } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick, until } from "./ui-helpers";

function conv(id: number, extra: Partial<Conversation> = {}): Conversation {
  return { ...(fixtures.conversation as unknown as Conversation), id, title: `Conversa ${id}`, gateway_token_id: null, ...extra };
}

function token(id: number, label: string): GatewayToken {
  return { id, label } as unknown as GatewayToken;
}

interface World {
  list: ConversationListStore;
  chat: ChatStore;
  sharing: SharingStore;
  client: { [K in keyof ConversationListClient]: ReturnType<typeof vi.fn> };
  tokenList: ReturnType<typeof vi.fn>;
  server: Conversation[];
}

function world(server: Conversation[], tokens: GatewayToken[] = [token(7, "Parceiro Alfa")]): World {
  const chatClient = {
    conversationMessages: vi.fn(async () => ({ messages: [] })),
    conversationGet: vi.fn(async (id: number) => server.find((c) => c.id === id) ?? conv(id)),
    chatSend: vi.fn(),
    chatStop: vi.fn(),
  };
  const state = { server } as World;
  state.client = {
    conversationList: vi.fn(async (options?: { projectId?: number; limit?: number; offset?: number }) => {
      const ordered = sortConversations(state.server);
      const offset = options?.offset ?? 0;
      return { conversations: ordered.slice(offset, offset + (options?.limit ?? 100)) };
    }),
    conversationCreate: vi.fn(),
    conversationDrop: vi.fn(async (id: number) => {
      state.server = state.server.filter((c) => c.id !== id);
      return { dropped: true };
    }),
    listProjects: vi.fn(async () => []),
  };
  state.tokenList = vi.fn(async (limit: number, offset: number) => ({ tokens: tokens.slice(offset, offset + limit) }));
  state.sharing = new SharingStore({ tokenList: state.tokenList } as unknown as SharingClient, () => null);
  state.chat = new ChatStore(chatClient as unknown as ChatClient);
  state.list = new ConversationListStore(state.client as unknown as ConversationListClient, state.chat);
  return state;
}

const h = new Harness();
beforeEach(() => {
  h.setup();
  projectsState.close();
});
afterEach(() => h.teardown());

async function open(w: World): Promise<HTMLElement> {
  const root = h.render(AssistantView, {
    store: w.chat,
    list: w.list,
    sharingStore: w.sharing,
    active: true,
    gateStore: readyGate(),
    onOpenProjects: vi.fn(),
  });
  await tick();
  return root;
}

const items = (): HTMLElement[] => Array.from(h.target.querySelectorAll<HTMLElement>(".conversation-item"));
const titles = (): string[] => Array.from(h.target.querySelectorAll(".conversation-item-title")).map((e) => e.textContent!.trim());
const item = (text: string): HTMLElement => items().find((b) => b.textContent!.includes(text))!;
const origin = (text: string): HTMLElement | null => item(text).querySelector<HTMLElement>(".conversation-item-origin");

const threeConversations = (): Conversation[] => [
  conv(1, { updated_at: "2026-12-08T12:00:00+00:00" }),
  conv(2, { updated_at: "2026-12-08T11:00:00+00:00", gateway_token_id: 7 }),
  conv(3, { updated_at: "2026-12-08T10:00:00+00:00", gateway_token_id: 8 }),
];

async function pick(value: string): Promise<void> {
  const select = h.target.querySelector<HTMLSelectElement>("#conversation-origin-filter")!;
  select.value = value;
  select.dispatchEvent(new Event("change", { bubbles: true }));
  await tick();
}

describe("7.1.1: marca e rótulo (FR-028)", () => {
  it("marca 'externa' só nas conversas com token; rótulo só quando o token é conhecido", async () => {
    const w = world(threeConversations());
    await open(w);
    await until(() => w.sharing.labelFor(7) !== null);
    await tick();
    expect(origin("Conversa 1")).toBeNull();
    expect(origin("Conversa 2")!.textContent).toContain("externa");
    expect(origin("Conversa 2")!.textContent).toContain("Parceiro Alfa");
    expect(origin("Conversa 3")!.textContent!.trim()).toBe("externa");
  });

  it("id sem token correspondente: só a marca, sem rótulo inventado nem o número do id", async () => {
    const w = world(threeConversations(), []);
    await open(w);
    await until(() => w.sharing.labelsComplete);
    await tick();
    expect(origin("Conversa 3")!.textContent!.trim()).toBe("externa");
    expect(origin("Conversa 2")!.textContent!.trim()).toBe("externa");
    expect(item("Conversa 3").textContent).not.toContain("8");
  });

  it("o rótulo vem como texto: HTML no rótulo não vira elemento", async () => {
    const w = world(threeConversations(), [token(7, '<img src=x onerror="alert(1)">')]);
    await open(w);
    await until(() => w.sharing.labelFor(7) !== null);
    await tick();
    expect(item("Conversa 2").querySelector("img")).toBeNull();
    expect(origin("Conversa 2")!.textContent).toContain("<img");
  });

  it("sem conversa externa na lista, não consulta a lista de tokens", async () => {
    const w = world([conv(1), conv(2)]);
    await open(w);
    await tick();
    expect(w.tokenList).not.toHaveBeenCalled();
  });

  it("falha ao ler os tokens deixa só a marca e não tenta de novo em laço", async () => {
    const w = world(threeConversations());
    w.tokenList.mockRejectedValue({ code: "apiUnavailable", detail: null });
    await open(w);
    await tick(12);
    expect(origin("Conversa 2")!.textContent!.trim()).toBe("externa");
    expect(w.tokenList.mock.calls.length).toBeLessThanOrEqual(1);
  });
});

describe("7.1.2: filtro por origem (FR-029)", () => {
  it("todas / só do app / só externas / por token, com os tokens conhecidos como opções", async () => {
    const w = world(threeConversations(), [token(7, "Parceiro Alfa"), token(9, "Sem conversa")]);
    await open(w);
    await until(() => w.sharing.labelsComplete);
    await tick();
    const select = h.target.querySelector<HTMLSelectElement>("#conversation-origin-filter")!;
    const labels = Array.from(select.options).map((o) => o.textContent!.trim());
    expect(labels.slice(0, 3)).toEqual([messages.chatOriginAll, messages.chatOriginApp, messages.chatOriginExternal]);
    expect(labels).toContain("Parceiro Alfa");
    expect(labels).toContain("Sem conversa");
    expect(select.value).toBe("all");

    await pick("app");
    expect(titles()).toEqual(["Conversa 1"]);
    await pick("external");
    expect(titles()).toEqual(["Conversa 2", "Conversa 3"]);
    await pick("token:7");
    expect(titles()).toEqual(["Conversa 2"]);
    await pick("all");
    expect(titles()).toHaveLength(3);
  });

  it("token só conhecido pelo id da conversa entra como opção sem rótulo inventado", async () => {
    const w = world(threeConversations());
    await open(w);
    await until(() => w.sharing.labelsComplete);
    await tick();
    const select = h.target.querySelector<HTMLSelectElement>("#conversation-origin-filter")!;
    const unknown = Array.from(select.options).find((o) => o.value === "token:8")!;
    expect(unknown.textContent!.trim()).toBe(messages.chatOriginUnknownToken);
    await pick("token:8");
    expect(titles()).toEqual(["Conversa 3"]);
  });

  it("considera todas as conversas: carrega as páginas restantes, mostra o andamento e só então o resultado", async () => {
    const server = Array.from({ length: CHAT_PAGE_SIZE + 5 }, (_, i) =>
      conv(i + 1, { updated_at: new Date(Date.UTC(2026, 11, 8, 0, 0, 0) - i * 1000).toISOString() }),
    );
    server[CHAT_PAGE_SIZE + 2] = { ...server[CHAT_PAGE_SIZE + 2]!, gateway_token_id: 7 };
    const w = world(server);
    await open(w);
    expect(items()).toHaveLength(CHAT_PAGE_SIZE);

    // A segunda página fica pendente: o andamento aparece e nenhum resultado parcial é mostrado.
    let release!: () => void;
    const gate = new Promise<void>((resolve) => (release = resolve));
    const original = w.client.conversationList.getMockImplementation()! as (options?: unknown) => Promise<unknown>;
    w.client.conversationList.mockImplementation(async (options) => {
      if ((options as { offset?: number }).offset === CHAT_PAGE_SIZE) await gate;
      return original(options);
    });
    await pick("external");
    const progress = h.target.querySelector<HTMLElement>("[role=status].conversation-origin-progress");
    expect(progress).not.toBeNull();
    expect(progress!.textContent).toContain(messages.chatOriginLoadingAll);
    expect(items()).toHaveLength(0);

    release();
    await until(() => !w.list.loadingAll);
    await tick();
    expect(h.target.querySelector(".conversation-origin-progress")).toBeNull();
    expect(titles()).toEqual([`Conversa ${CHAT_PAGE_SIZE + 3}`]);
    expect(w.client.conversationList).toHaveBeenCalledWith({ limit: CHAT_PAGE_SIZE, offset: CHAT_PAGE_SIZE });
  });

  it("'Todas' não carrega as páginas restantes", async () => {
    const server = Array.from({ length: CHAT_PAGE_SIZE + 5 }, (_, i) => conv(i + 1));
    const w = world(server);
    await open(w);
    expect(w.client.conversationList).toHaveBeenCalledTimes(1);
    expect(h.button(messages.chatLoadMoreConversations)).toBeDefined();
  });

  it("'Atualizar' com o filtro ativo relê e carrega tudo de novo", async () => {
    const server = Array.from({ length: CHAT_PAGE_SIZE + 5 }, (_, i) => conv(i + 1, { gateway_token_id: i === CHAT_PAGE_SIZE + 1 ? 7 : null }));
    const w = world(server);
    await open(w);
    await pick("external");
    await until(() => !w.list.loadingAll);
    expect(w.list.hasMore).toBe(false);
    h.button("Atualizar")!.click();
    await until(() => !w.list.loadingAll && w.list.loaded);
    await tick();
    expect(w.list.hasMore).toBe(false);
    expect(titles()).toHaveLength(1);
  });

  it("falha ao carregar o restante avisa que o resultado é parcial e não entra em laço", async () => {
    const server = Array.from({ length: CHAT_PAGE_SIZE + 5 }, (_, i) => conv(i + 1, { gateway_token_id: i === CHAT_PAGE_SIZE + 4 ? 7 : null }));
    const w = world(server);
    await open(w);
    const original = w.client.conversationList.getMockImplementation()! as (options?: unknown) => Promise<unknown>;
    w.client.conversationList.mockImplementation(async (options) => {
      if ((options as { offset?: number }).offset === CHAT_PAGE_SIZE) throw { code: "apiUnavailable", detail: null };
      return original(options);
    });
    await pick("external");
    await until(() => !w.list.loadingAll);
    await tick();
    expect(h.target.textContent).toContain(messages.chatOriginPartial);
    expect(titles()).toHaveLength(1);
    expect(w.client.conversationList.mock.calls.filter(([o]) => (o as { offset?: number }).offset === CHAT_PAGE_SIZE)).toHaveLength(1);
  });
});

describe("7.1.4: estado vazio (FR-041(c))", () => {
  it("'só externas' sem correspondência: texto e ação 'Mostrar todas'", async () => {
    const w = world([conv(1), conv(2)]);
    await open(w);
    await pick("external");
    expect(h.target.textContent).toContain("Nenhuma conversa externa.");
    expect(items()).toHaveLength(0);
    h.button("Mostrar todas")!.click();
    await tick();
    expect(titles()).toHaveLength(2);
    expect(h.target.querySelector<HTMLSelectElement>("#conversation-origin-filter")!.value).toBe("all");
  });

  it("por token sem correspondência também mostra o estado vazio", async () => {
    const w = world([conv(1), conv(2, { gateway_token_id: 7 })], [token(7, "Parceiro Alfa"), token(9, "Outro")]);
    await open(w);
    await until(() => w.sharing.labelsComplete);
    await tick();
    await pick("token:9");
    expect(h.target.textContent).toContain("Nenhuma conversa externa.");
    expect(h.button("Mostrar todas")).toBeDefined();
  });

  it("'só do app' sem conversas do app diz isso e oferece mostrar todas", async () => {
    const w = world([conv(2, { gateway_token_id: 7 })]);
    await open(w);
    await pick("app");
    expect(h.target.textContent).toContain(messages.chatNoAppConversations);
    expect(h.button("Mostrar todas")).toBeDefined();
  });
});

describe("7.1.3: apagar conversa externa (FR-030)", () => {
  async function askDelete(w: World, text: string): Promise<string> {
    item(text).click();
    await tick();
    h.button("Apagar conversa")!.click();
    await tick();
    return document.querySelector(".dialog")!.textContent!;
  }

  it("a confirmação de uma conversa externa avisa da devolução de orçamento ao token", async () => {
    const w = world(threeConversations());
    await open(w);
    const dialog = await askDelete(w, "Conversa 2");
    expect(dialog).toContain(messages.tokenBudgetReturnNote);
    expect(dialog).toContain(messages.chatDeleteBody);
  });

  it("a confirmação de uma conversa do app não traz o aviso", async () => {
    const w = world(threeConversations());
    await open(w);
    const dialog = await askDelete(w, "Conversa 1");
    expect(dialog).not.toContain(messages.tokenBudgetReturnNote);
  });

  it("cancelar não apaga; confirmar apaga só aquela conversa", async () => {
    const w = world(threeConversations());
    await open(w);
    await askDelete(w, "Conversa 2");
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Cancelar")!.click();
    await tick();
    expect(w.client.conversationDrop).not.toHaveBeenCalled();
    h.button("Apagar conversa")!.click();
    await tick();
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Apagar")!.click();
    await tick();
    expect(w.client.conversationDrop).toHaveBeenCalledWith(2);
  });
});
