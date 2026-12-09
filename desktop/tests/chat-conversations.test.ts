// Tarefa 3.5.5 (desktop-chat): lista, criação e exclusão de conversas (US1.1, US6.1 a US6.6, FR-004 a FR-008) e os casos
// 404 (decisão 1.3.3). Cliente falso: nenhum IPC, nenhuma rede.

import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantView from "../src/components/AssistantView.svelte";
import { CHAT_PAGE_SIZE, DEFAULT_CHAT_TITLE, MAX_TITLE_CHARS, type Conversation } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { checkTitle, conversationDisplayTitle, hasDefaultTitle } from "../src/lib/chat-format";
import { ConversationListStore, sortConversations, type ConversationListClient } from "../src/lib/chat-list.svelte";
import { AssistantGateStore } from "../src/lib/assistant-gate.svelte";
import { messages } from "../src/lib/messages";
import { projectsState } from "../src/lib/projects.svelte";
import type { AppError, ProjectSummary } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const modelsPy = readFileSync("../src/artigo2md/store/models.py", "utf8");

function conv(id: number, extra: Partial<Conversation> = {}): Conversation {
  return { ...(fixtures.conversation as unknown as Conversation), id, title: `Conversa ${id}`, ...extra };
}

const project = (id: number, name: string, status = "active"): ProjectSummary => ({
  id,
  name,
  status,
  createdAt: "2026-12-01T10:00:00+00:00",
  updatedAt: "2026-12-01T10:00:00+00:00",
});

function apiError(status: number, code: string, message = "Mensagem da API."): AppError {
  return { code: "apiError", detail: null, api: { status, code, message } };
}

interface World {
  list: ConversationListStore;
  chat: ChatStore;
  client: { [K in keyof ConversationListClient]: ReturnType<typeof vi.fn> };
  chatClient: { [K in keyof ChatClient]: ReturnType<typeof vi.fn> };
  server: Conversation[];
}

function world(server: Conversation[], projects: ProjectSummary[] = [project(3, "Artigos"), project(4, "Tese", "archived")]): World {
  const chatClient = {
    conversationMessages: vi.fn(async () => ({ messages: [] })),
    conversationGet: vi.fn(async (id: number) => server.find((c) => c.id === id) ?? conv(id)),
    chatSend: vi.fn(),
    chatStop: vi.fn(),
  };
  const state: World = { server, chatClient, client: undefined as never, list: undefined as never, chat: undefined as never };
  state.client = {
    conversationList: vi.fn(async (options?: { projectId?: number; limit?: number; offset?: number }) => {
      const filtered = state.server.filter((c) => options?.projectId === undefined || c.project_id === options.projectId);
      const ordered = sortConversations(filtered);
      const offset = options?.offset ?? 0;
      return { conversations: ordered.slice(offset, offset + (options?.limit ?? 100)) };
    }),
    conversationCreate: vi.fn(async (projectId: number | null, title?: string) => {
      const created = conv(900 + state.server.length, {
        project_id: projectId,
        project_name: projectId === null ? null : (projects.find((p) => p.id === projectId)?.name ?? null),
        title: title ?? DEFAULT_CHAT_TITLE,
        mode: "full",
        updated_at: "2026-12-08T12:00:00+00:00",
      });
      state.server.push(created);
      return created;
    }),
    conversationDrop: vi.fn(async (id: number) => {
      state.server = state.server.filter((c) => c.id !== id);
      return { dropped: true };
    }),
    listProjects: vi.fn(async () => projects),
  };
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

async function open(w: World, extra: Record<string, unknown> = {}): Promise<HTMLElement> {
  const root = h.render(AssistantView, { store: w.chat, list: w.list, active: true, gateStore: readyGate(), onOpenProjects: vi.fn(), ...extra });
  await tick();
  return root;
}

const titles = (): string[] => Array.from(h.target.querySelectorAll(".conversation-item-title")).map((e) => e.textContent!.trim());
const item = (text: string): HTMLButtonElement =>
  Array.from(h.target.querySelectorAll<HTMLButtonElement>(".conversation-item")).find((b) => b.textContent!.includes(text))!;

describe("US6.1: lista (FR-004)", () => {
  it("mostra as conversas por updated_at decrescente, com escopo, custo e título padrão como escopo e data", async () => {
    const server = [
      conv(1, { updated_at: "2026-12-08T09:00:00+00:00" }),
      conv(2, { updated_at: "2026-12-08T11:00:00+00:00", title: DEFAULT_CHAT_TITLE, project_id: null, project_name: null, created_at: "2026-12-07T15:00:00+00:00" }),
      conv(3, { updated_at: "2026-12-08T10:00:00+00:00", cost: { computed_usd: "0.0123", computed_messages: 2, local_zero_messages: 0, unknown_messages: 1, unavailable_messages: 0 } }),
    ];
    const w = world(server);
    await open(w);
    expect(titles()).toEqual(["Todos os projetos · 07/12/2026", "Conversa 3", "Conversa 1"]);
    expect(item("Conversa 3").textContent).toContain("Artigos");
    expect(item("Conversa 3").textContent).toContain("US$ 0,0123");
    expect(item("Conversa 3").textContent).toContain("1 resposta não calculada");
    expect(item("Conversa 1").textContent).toContain("sem custo calculado");
    expect(item("Todos os projetos").textContent).toContain("Todos os projetos");
    expect(w.client.conversationList).toHaveBeenCalledWith({ limit: CHAT_PAGE_SIZE, offset: 0 });
  });

  it("a conversa que gera mostra forma, texto e rótulo, nunca só cor (CHK012)", async () => {
    const w = world([conv(1, { generating: true }), conv(2)]);
    await open(w);
    const badge = item("Conversa 1").querySelector<HTMLElement>(".conversation-item-generating")!;
    expect(badge.textContent!.trim()).toBe("gerando");
    expect(badge.getAttribute("aria-label")).toBe("Gerando resposta");
    expect(badge.querySelector("svg")).not.toBeNull();
    expect(item("Conversa 2").querySelector(".conversation-item-generating")).toBeNull();
    // geração local numa conversa que a API ainda não marcou
    w.chat.view(2).phase = "streaming";
    await tick();
    expect(item("Conversa 2").querySelector(".conversation-item-generating")).not.toBeNull();
  });

  it("texto da API vai como texto: título com HTML não vira elemento nem link", async () => {
    const w = world([conv(1, { title: '<img src=x onerror="alert(1)"><a href="http://x">link</a>' })]);
    await open(w);
    expect(h.target.querySelector(".conversation-items img, .conversation-items a")).toBeNull();
    expect(titles()[0]).toContain("<img");
  });

  it("estado vazio: texto em português e atalho para criar", async () => {
    const w = world([]);
    await open(w);
    expect(h.target.textContent).toContain("Nenhuma conversa ainda. Crie uma para perguntar sobre os seus documentos.");
    expect(h.target.querySelector(".conversation-empty button")!.textContent!.trim()).toBe("Nova conversa");
  });

  it("falha de leitura mostra o erro e oferece tentar de novo", async () => {
    const w = world([conv(1)]);
    w.client.conversationList.mockRejectedValueOnce(apiError(503, "database_unavailable", "Banco indisponível."));
    await open(w);
    expect(h.target.querySelector("[role=alert]")!.textContent).toContain(messages.chatErrorFallback_database_unavailable);
    h.button("Tentar atualizar")!.click();
    await tick();
    expect(titles()).toEqual(["Conversa 1"]);
  });

  it("Edge Case Stack fora do ar: a lista e 'Nova conversa' ficam desabilitadas e 'Tentar atualizar' continua", async () => {
    const w = world([conv(1)]);
    const down = new AssistantGateStore({
      assistantAvailabilityGet: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantNoticeGet: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantNoticeAccept: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantKeyStatus: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
    });
    await open(w, { gateStore: down });
    await tick();
    expect(down.blockReason).toBe("infra");
    expect(item("Conversa 1").disabled).toBe(true);
    expect(h.button("Nova conversa")!.disabled).toBe(true);
    expect(h.button("Atualizar")!.disabled).toBe(false);
  });

  it("pagina: página cheia oferece 'Carregar mais conversas' e deduplica por id", async () => {
    const server = Array.from({ length: CHAT_PAGE_SIZE + 5 }, (_, i) => conv(i + 1, { updated_at: new Date(Date.UTC(2026, 11, 8, 0, 0, 0) - i * 1000).toISOString() }));
    const w = world(server);
    await open(w);
    expect(titles()).toHaveLength(CHAT_PAGE_SIZE);
    // uma conversa da primeira página reaparece na segunda (updated_at mudou entre as páginas)
    w.client.conversationList.mockResolvedValueOnce({ conversations: [server[0]!, ...server.slice(CHAT_PAGE_SIZE)] });
    h.button("Carregar mais conversas")!.click();
    await tick();
    expect(titles()).toHaveLength(CHAT_PAGE_SIZE + 5);
    expect(new Set(titles()).size).toBe(CHAT_PAGE_SIZE + 5);
    expect(h.button("Carregar mais conversas")).toBeUndefined();
  });
});

describe("US6.2: filtro por projeto (FR-006)", () => {
  it("só as conversas do projeto aparecem e a API recebe project_id", async () => {
    const w = world([conv(1, { project_id: 3, project_name: "Artigos" }), conv(2, { project_id: 5, project_name: "Outro" }), conv(3, { project_id: null, project_name: null })]);
    await open(w);
    expect(titles()).toHaveLength(3);
    const select = h.target.querySelector<HTMLSelectElement>("#conversation-filter")!;
    expect(Array.from(select.options).map((o) => o.textContent)).toEqual(["Todos os projetos", "Artigos", "Tese"]);
    select.value = "3";
    select.dispatchEvent(new Event("change", { bubbles: true }));
    await tick();
    expect(w.client.conversationList).toHaveBeenLastCalledWith({ projectId: 3, limit: CHAT_PAGE_SIZE, offset: 0 });
    expect(titles()).toEqual(["Conversa 1"]);
  });
});

describe("US1.1 e FR-005: criar conversa", () => {
  async function openForm(w: World): Promise<void> {
    await open(w);
    h.button("Nova conversa")!.click();
    await tick();
  }

  it("cria no projeto ativo escolhido, sem título (a API dá o padrão), sempre em modo full", async () => {
    const w = world([conv(1)]);
    await openForm(w);
    const scope = h.target.querySelector<HTMLSelectElement>("#conversation-scope")!;
    expect(Array.from(scope.options).map((o) => o.textContent)).toEqual(["Todos os projetos", "Artigos"]); // arquivado fica fora
    scope.value = "3";
    scope.dispatchEvent(new Event("change", { bubbles: true }));
    h.submit(h.target.querySelector("form.conversation-create")!);
    await tick();
    expect(w.client.conversationCreate).toHaveBeenCalledWith(3, undefined);
    expect(w.chat.selectedId).toBe(w.server.at(-1)!.id);
    expect(w.server.at(-1)!.mode).toBe("full");
    expect(h.target.querySelector("form.conversation-create")).toBeNull();
    // título padrão da API: a lista mostra escopo e data
    expect(titles()[0]).toMatch(/^Artigos · \d{2}\/\d{2}\/\d{4}$/);
  });

  it("escopo 'todos os projetos' envia project_id nulo e o título digitado sem as pontas", async () => {
    const w = world([]);
    await openForm(w);
    h.type(h.target.querySelector<HTMLInputElement>("#conversation-title")!, "  Revisão  ");
    h.submit(h.target.querySelector("form.conversation-create")!);
    await tick();
    expect(w.client.conversationCreate).toHaveBeenCalledWith(null, "Revisão");
  });

  it("título com mais de 200 code points é recusado sem chamar a API; 200 passa; espaços só não contam", async () => {
    const w = world([]);
    await openForm(w);
    const input = h.target.querySelector<HTMLInputElement>("#conversation-title")!;
    h.type(input, "x".repeat(MAX_TITLE_CHARS + 1));
    await tick();
    expect(h.target.querySelector("#conversation-title-help")!.textContent).toContain("O título precisa ter de 1 a 200 caracteres.");
    expect(h.target.querySelector<HTMLButtonElement>("button[type=submit]")!.disabled).toBe(true);
    h.submit(h.target.querySelector("form.conversation-create")!);
    await tick();
    expect(w.client.conversationCreate).not.toHaveBeenCalled();
    h.type(input, "😀".repeat(MAX_TITLE_CHARS)); // 200 code points, 400 unidades UTF-16
    await tick();
    expect(h.target.querySelector<HTMLButtonElement>("button[type=submit]")!.disabled).toBe(false);
    h.type(input, "     ");
    expect(checkTitle("     ")).toEqual({ ok: true, title: null });
  });

  it("sem projeto ativo a criação fica desabilitada, com o texto e o atalho para Projetos", async () => {
    const w = world([], [project(4, "Tese", "archived")]);
    const onOpenProjects = vi.fn();
    await open(w, { onOpenProjects });
    h.button("Nova conversa")!.click();
    await tick();
    expect(h.target.textContent).toContain("Nenhum projeto ativo. Crie um projeto e adicione documentos para conversar com o acervo.");
    expect(h.target.querySelector<HTMLButtonElement>("button[type=submit]")!.disabled).toBe(true);
    h.button("Abrir Projetos")!.click();
    expect(onOpenProjects).toHaveBeenCalled();
  });

  it("422 da API aparece em português e nada é criado na lista", async () => {
    const w = world([]);
    w.client.conversationCreate.mockRejectedValueOnce(apiError(422, "validation_failed", "Título inválido."));
    await openForm(w);
    h.submit(h.target.querySelector("form.conversation-create")!);
    await tick();
    expect(h.target.querySelector("form .field-error")!.textContent).toContain("Título inválido.");
    expect(titles()).toEqual([]);
  });
});

describe("US6.3 a US6.5: apagar (FR-007)", () => {
  it("só apaga depois da confirmação e avisa que os jobs continuam; as outras conversas permanecem", async () => {
    const w = world([conv(1), conv(2), conv(3)]);
    await open(w);
    item("Conversa 2").click();
    await tick();
    h.button("Apagar conversa")!.click();
    await tick();
    expect(document.body.textContent).toContain("Os jobs já criados continuam.");
    expect(w.client.conversationDrop).not.toHaveBeenCalled();
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Apagar")!.click();
    await tick();
    expect(w.client.conversationDrop).toHaveBeenCalledWith(2);
    expect(titles().sort()).toEqual(["Conversa 1", "Conversa 3"]);
    expect(w.chat.selectedId).toBeNull();
    expect(h.target.textContent).toContain("as mensagens, os trechos e as propostas dela foram apagados");
    expect(h.target.textContent).toContain("Os jobs já criados continuam.");
    // não volta depois de reler a lista
    await w.list.load();
    expect(titles().sort()).toEqual(["Conversa 1", "Conversa 3"]);
  });

  it("não há apagar em massa: um único botão de apagar, só para a conversa selecionada", async () => {
    const w = world([conv(1), conv(2)]);
    await open(w);
    expect(h.button("Apagar conversa")).toBeUndefined();
    item("Conversa 1").click();
    await tick();
    expect(Array.from(h.target.querySelectorAll("button")).filter((b) => /apagar/i.test(b.textContent!))).toHaveLength(1);
  });

  it("US6.5: cancelar o diálogo não apaga nada", async () => {
    const w = world([conv(1), conv(2)]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    h.button("Apagar conversa")!.click();
    await tick();
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Cancelar")!.click();
    await tick();
    expect(document.querySelector(".dialog")).toBeNull();
    expect(w.client.conversationDrop).not.toHaveBeenCalled();
    expect(titles()).toHaveLength(2);
  });

  it("US6.4: 409 conversation_busy explica e não apaga", async () => {
    const w = world([conv(1, { generating: true })]);
    w.client.conversationDrop.mockRejectedValueOnce(apiError(409, "conversation_busy"));
    await open(w);
    item("Conversa 1").click();
    await tick();
    h.button("Apagar conversa")!.click();
    await tick();
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Apagar")!.click();
    await tick();
    expect(h.target.querySelector("[role=alert]")!.textContent).toContain("Pare a geração antes de apagar.");
    expect(titles()).toEqual(["Conversa 1"]);
    expect(w.chat.selectedId).toBe(1);
  });
});

describe("US6.6: projeto arquivado, somente leitura (FR-008)", () => {
  it("abrir conversa de projeto arquivado mostra o histórico e a explicação, e marca somente leitura", async () => {
    const w = world([conv(1, { project_id: 4, project_name: "Tese" }), conv(2)]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    expect(w.chat.view(1).readOnly).toBe(true);
    expect(h.target.textContent).toContain("Este projeto está arquivado: a conversa fica só para leitura.");
    expect(w.chatClient.conversationMessages).toHaveBeenCalled(); // o histórico é lido
    item("Conversa 2").click();
    await tick();
    expect(w.chat.view(2).readOnly).toBe(false);
    expect(h.target.textContent).not.toContain("a conversa fica só para leitura");
  });
});

describe("decisão 1.3.3: 404 não_found", () => {
  it("apagar conversa que já não existe a tira da lista com a mensagem em português", async () => {
    const w = world([conv(1), conv(2)]);
    w.client.conversationDrop.mockRejectedValueOnce(apiError(404, "not_found"));
    await open(w);
    item("Conversa 1").click();
    await tick();
    h.button("Apagar conversa")!.click();
    await tick();
    Array.from(document.querySelectorAll<HTMLButtonElement>(".dialog button")).find((b) => b.textContent!.trim() === "Apagar")!.click();
    await tick();
    expect(titles()).toEqual(["Conversa 2"]);
    expect(h.target.textContent).toContain("Esta conversa não existe mais.");
  });

  it("conversa apagada fora do app: a releitura das mensagens dá 404 e a lista a remove sem erro fatal", async () => {
    const w = world([conv(1), conv(2)]);
    w.chatClient.conversationMessages.mockRejectedValue(apiError(404, "not_found"));
    await open(w);
    item("Conversa 1").click();
    await tick(10);
    expect(titles()).toEqual(["Conversa 2"]);
    expect(w.chat.selectedId).toBeNull();
    expect(h.target.textContent).toContain("Esta conversa não existe mais.");
    h.button("Fechar")?.click();
  });
});

describe("regra do título padrão (decisão 1.2.4)", () => {
  it("a constante espelha DEFAULT_CHAT_TITLE e MAX_CHAT_TITLE_CHARS de src/artigo2md/store/models.py", () => {
    expect(modelsPy).toContain(`DEFAULT_CHAT_TITLE = "${DEFAULT_CHAT_TITLE}"`);
    expect(modelsPy).toContain(`MAX_CHAT_TITLE_CHARS = ${MAX_TITLE_CHARS}`);
  });

  it("só o título exatamente igual ao padrão vira escopo e data", () => {
    expect(hasDefaultTitle(conv(1, { title: DEFAULT_CHAT_TITLE }))).toBe(true);
    expect(hasDefaultTitle(conv(1, { title: "nova conversa" }))).toBe(false);
    expect(conversationDisplayTitle(conv(1, { title: "Meu título" }))).toBe("Meu título");
  });
});

describe("tarefa 11.1.1: a lista acompanha a conversa relida (FR-004, FR-020)", () => {
  const COST = { computed_usd: "0.0456", computed_messages: 3, local_zero_messages: 0, unknown_messages: 0, unavailable_messages: 0 };

  it("depois de uma resposta, custo, ordem e indicador de geração da lista vêm da conversa relida", async () => {
    const w = world([
      conv(1, { updated_at: "2026-12-08T09:00:00+00:00", generating: true }),
      conv(2, { updated_at: "2026-12-08T10:00:00+00:00" }),
    ]);
    await open(w);
    expect(titles()).toEqual(["Conversa 2", "Conversa 1"]);
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).not.toBeNull();
    // a API passa a devolver a conversa 1 respondida: mais recente, com custo e sem geração
    w.server[0] = conv(1, { updated_at: "2026-12-08T12:00:00+00:00", generating: false, cost: COST });
    w.chat.view(1);
    await w.chat.refreshConversation(1);
    await tick();
    expect(titles()).toEqual(["Conversa 1", "Conversa 2"]);
    expect(item("Conversa 1").textContent).toContain("US$ 0,0456");
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).toBeNull();
  });

  it("conversa relida que não está na lista (outro filtro ou página) não entra nela", async () => {
    const w = world([conv(1), conv(2, { project_id: 5, project_name: "Outro" })]);
    await open(w);
    await w.list.setFilter(3);
    expect(titles()).toEqual(["Conversa 1"]);
    w.chat.view(2);
    await w.chat.refreshConversation(2);
    await tick();
    expect(titles()).toEqual(["Conversa 1"]);
  });

  it("reabrir pela lista não devolve o cabeçalho ao custo antigo: a conversa mais recente prevalece", async () => {
    const w = world([conv(1, { updated_at: "2026-12-08T09:00:00+00:00" })]);
    const stale = w.server[0]!;
    const view = w.chat.view(1);
    view.conversation = conv(1, { updated_at: "2026-12-08T12:00:00+00:00", cost: COST });
    w.list.open(stale);
    expect(w.chat.view(1).conversation!.cost.computed_usd).toBe("0.0456");
    // uma conversa mais nova que a da view a substitui
    w.list.open(conv(1, { updated_at: "2026-12-08T13:00:00+00:00" }));
    expect(w.chat.view(1).conversation!.updated_at).toBe("2026-12-08T13:00:00+00:00");
  });
});

describe("tarefa 12.3.1: conexão perdida e \"Tentar atualizar\" também releem a conversa (FR-004, FR-020)", () => {
  const COST = { computed_usd: "0.0456", computed_messages: 3, local_zero_messages: 0, unknown_messages: 0, unavailable_messages: 0 };
  const answered = () => conv(1, { updated_at: "2026-12-08T12:00:00+00:00", generating: false, cost: COST });

  it("lost(): depois de conexão perdida, custo do cabeçalho e item da lista vêm da conversa relida", async () => {
    const w = world([conv(1, { updated_at: "2026-12-08T09:00:00+00:00", generating: true })]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).not.toBeNull();
    w.chatClient.chatSend.mockImplementation(async (_id: number, _text: string, onEvent: (event: unknown) => void) => {
      onEvent({ kind: "transport_lost", reason: "connection_lost" });
      return { final_received: false };
    });
    w.server[0] = answered();
    await w.chat.send(1, "Pergunta");
    await until(() => item("Conversa 1").textContent!.includes("US$ 0,0456"));
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).toBeNull();
    expect(h.target.textContent).toMatch(/Custo da conversa:\s+Calculado US\$ 0,0456/);
  });

  it("erro de envio depois de o fluxo abrir (failed -> lost) também relê a conversa", async () => {
    const w = world([conv(1, { updated_at: "2026-12-08T09:00:00+00:00", generating: true })]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    w.chatClient.chatSend.mockImplementation(async (_id: number, _text: string, onEvent: (event: unknown) => void) => {
      onEvent({ kind: "message_started", message_id: 10, provider: "anthropic", model: "m", user_message_id: 9 });
      throw apiError(503, "database_unavailable");
    });
    w.server[0] = answered();
    await w.chat.send(1, "Pergunta");
    await until(() => item("Conversa 1").textContent!.includes("US$ 0,0456"));
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).toBeNull();
  });

  it("\"Tentar atualizar\" da lista de mensagens, depois de falha de leitura, relê a conversa quando a leitura dá certo", async () => {
    const w = world([conv(1, { updated_at: "2026-12-08T09:00:00+00:00", generating: true })]);
    let failing = true;
    w.chatClient.conversationMessages.mockImplementation(async () => {
      if (failing) throw apiError(503, "database_unavailable");
      return { messages: [] };
    });
    await open(w);
    item("Conversa 1").click();
    await until(() => h.button("Tentar atualizar") !== undefined);
    // uma releitura que falha de novo não mexe na conversa
    w.server[0] = answered();
    h.button("Tentar atualizar")!.click();
    await tick(8);
    expect(item("Conversa 1").textContent).not.toContain("US$ 0,0456");
    failing = false;
    h.button("Tentar atualizar")!.click();
    await until(() => item("Conversa 1").textContent!.includes("US$ 0,0456"));
    expect(item("Conversa 1").querySelector(".conversation-item-generating")).toBeNull();
    expect(h.target.textContent).toMatch(/Custo da conversa:\s+Calculado US\$ 0,0456/);
  });
});

describe("tarefa 11.3.1: somente leitura recalculado a cada abertura (FR-008)", () => {
  it("projeto desarquivado com o app aberto libera a conversa na próxima abertura", async () => {
    const projects = [project(3, "Artigos"), project(4, "Tese", "archived")];
    const w = world([conv(1, { project_id: 4, project_name: "Tese" })], projects);
    w.client.listProjects.mockImplementation(async () => [...projects]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    expect(w.chat.view(1).readOnly).toBe(true);
    // o projeto é desarquivado enquanto o app continua aberto
    projects[1] = project(4, "Tese", "active");
    w.list.open(w.list.items[0]!);
    await tick(5);
    expect(w.chat.view(1).readOnly).toBe(false);
    expect(w.list.projects.find((p) => p.id === 4)!.status).toBe("active");
  });

  it("projeto arquivado com a lista de projetos desatualizada passa a só leitura após a releitura", async () => {
    const projects = [project(3, "Artigos"), project(4, "Tese")];
    const w = world([conv(1, { project_id: 4, project_name: "Tese" })], projects);
    w.client.listProjects.mockImplementation(async () => [...projects]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    expect(w.chat.view(1).readOnly).toBe(false);
    projects[1] = project(4, "Tese", "archived");
    w.list.open(w.list.items[0]!);
    await tick(5);
    expect(w.chat.view(1).readOnly).toBe(true);
  });

  it("falha ao ler os projetos não altera o estado: o bloqueio por 409 continua valendo", async () => {
    const w = world([conv(1, { project_id: 4, project_name: "Tese" })]);
    await open(w);
    item("Conversa 1").click();
    await tick();
    expect(w.chat.view(1).readOnly).toBe(true);
    w.client.listProjects.mockRejectedValue(apiError(503, "database_unavailable"));
    w.list.open(w.list.items[0]!);
    await tick(5);
    expect(w.chat.view(1).readOnly).toBe(true);
    expect(w.list.projectsError).toBeNull();
    // projeto desconhecido (a lista de projetos nunca carregou): o 409 do envio marcado antes permanece
    w.list.projects = [];
    w.chat.view(1).readOnly = true;
    w.list.open(w.list.items[0]!);
    await tick(5);
    expect(w.chat.view(1).readOnly).toBe(true);
  });

  it("conversa sem projeto nunca é só leitura", async () => {
    const w = world([conv(1, { project_id: null, project_name: null })]);
    await open(w);
    w.chat.view(1).readOnly = true;
    w.list.open(w.list.items[0]!);
    expect(w.chat.view(1).readOnly).toBe(false);
  });
});
