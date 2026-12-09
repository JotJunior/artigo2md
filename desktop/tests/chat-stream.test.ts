// Tarefa 3.3.4 (desktop-chat): o store do assistente recebe os eventos do canal na ordem, agrupa o texto por quadro de
// animação, mantém a geração com a aba oculta, preserva o rascunho em erro e relê as mensagens depois de
// `transport_lost`. Cliente e relógio falsos: nenhum IPC, nenhuma rede.

import { describe, expect, it, vi } from "vitest";
import { CHAT_PAGE_SIZE, type CancelResult, type ChatEvent, type ChatSendEnd, type Conversation, type Message } from "../src/lib/chat";
import { ChatStore, FOLLOW_THRESHOLD_PX, mergeMessages, type ChatClient } from "../src/lib/chat.svelte";
import type { Scheduler } from "../src/lib/processing.svelte";
import type { AppError } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";

const settle = () => new Promise<void>((resolve) => setTimeout(resolve, 0));

function message(id: number, role: "user" | "assistant", extra: Partial<Message> = {}): Message {
  const base = (role === "user" ? fixtures.userMessage : fixtures.assistantMessage) as unknown as Message;
  return { ...base, id, role, content: `${role} ${id}`, annotations: null, notices: [], proposals: [], ...extra };
}

function apiError(status: number, code: string, message = "Mensagem da API."): AppError {
  return { code: "apiError", detail: null, api: { status, code, message } };
}

function fakeScheduler() {
  const frames: Array<() => void> = [];
  const scheduler: Scheduler = {
    frame(callback) {
      frames.push(callback);
      return () => undefined;
    },
    delay(callback) {
      return () => void callback;
    },
  };
  return {
    scheduler,
    pending: () => frames.length,
    runFrame() {
      for (const callback of frames.splice(0)) callback();
    },
  };
}

/** Uma geração controlável: o teste emite eventos e decide como o envio termina. */
function fakeClient(initialMessages: Message[] = []) {
  const state = { messages: [...initialMessages] };
  const emitters = new Map<number, (event: ChatEvent) => void>();
  let lastId = 0;
  let finish: (end: ChatSendEnd) => void = () => undefined;
  let fail: (error: unknown) => void = () => undefined;
  const sendCalls: Array<{ id: number; content: string }> = [];
  const messageCalls: Array<{ id: number; offset: number | undefined }> = [];
  const client: ChatClient = {
    async conversationMessages(id, options) {
      messageCalls.push({ id, offset: options?.offset });
      const offset = options?.offset ?? 0;
      const limit = options?.limit ?? 100;
      return { messages: state.messages.slice(offset, offset + limit) };
    },
    conversationGet: vi.fn(async () => fixtures.conversation as unknown as Conversation),
    chatSend(id, content, onEvent) {
      sendCalls.push({ id, content });
      emitters.set(id, onEvent);
      lastId = id;
      return new Promise<ChatSendEnd>((resolve, reject) => {
        finish = resolve;
        fail = reject;
      });
    },
    chatStop: vi.fn(async (): Promise<CancelResult> => ({ cancelled: true, message_id: 10 })),
  };
  return {
    client,
    state,
    sendCalls,
    messageCalls,
    /** Emite no canal da conversa `id` (padrão: a do envio mais recente). */
    emit: (event: ChatEvent, id: number = lastId) => emitters.get(id)!(event),
    finish: (end: ChatSendEnd) => finish(end),
    fail: (error: unknown) => fail(error),
  };
}

const started = (messageId = 10, userMessageId = 9): ChatEvent => ({
  kind: "message_started",
  conversation_id: 1,
  user_message_id: userMessageId,
  message_id: messageId,
  provider: "anthropic",
  model: "claude-haiku",
});
const delta = (text: string, messageId = 10): ChatEvent => ({ kind: "text_delta", message_id: messageId, text });
const toolRound = (round: number, messageId = 10): ChatEvent => ({
  kind: "tool_round",
  message_id: messageId,
  round,
  calls: [{ name: "search_passages", outcome: "ok" }],
});
const final = (m: Message): ChatEvent => ({ kind: "message_final", message: m });

function setup(initial: Message[] = []) {
  const clock = fakeScheduler();
  const fake = fakeClient(initial);
  const store = new ChatStore(fake.client, clock.scheduler);
  return { clock, fake, store };
}

describe("ordem e agrupamento dos deltas (FR-010, Decision 10)", () => {
  it("acrescenta os text_delta na ordem recebida, um lote por quadro de animação", async () => {
    const { clock, fake, store } = setup();
    const view = store.view(1);
    const sending = store.send(1, "Pergunta");
    fake.emit(started());
    expect(view.phase).toBe("streaming");
    fake.emit(delta("Um "));
    fake.emit(delta("dois "));
    fake.emit(delta("três"));
    expect(view.live!.text).toBe(""); // retido até o quadro
    expect(clock.pending()).toBe(1); // um único quadro agendado para os três deltas
    clock.runFrame();
    expect(view.live!.text).toBe("Um dois três");
    fake.finish({ final_received: false });
    void sending;
  });

  it("evento que não é delta descarrega o texto retido antes, sem reordenar", async () => {
    const { clock, fake, store } = setup();
    const view = store.view(1);
    void store.send(1, "P");
    fake.emit(started());
    fake.emit(delta("antes"));
    fake.emit(toolRound(1));
    expect(view.live!.text).toBe("antes");
    expect(view.live!.tool_round).toBe(1);
    fake.emit(delta(" depois"));
    clock.runFrame();
    expect(view.live!.text).toBe("antes depois");
  });

  it("delta de outra mensagem é ignorado", () => {
    const { clock, fake, store } = setup();
    void store.send(1, "P");
    fake.emit(started(10));
    fake.emit(delta("intruso", 99));
    clock.runFrame();
    expect(store.view(1).live!.text).toBe("");
  });
});

describe("tool_round e message_final (FR-011, FR-014)", () => {
  it("a indicação da rodada some em message_final e a Message vira o estado definitivo", async () => {
    const { clock, fake, store } = setup([message(9, "user"), message(10, "assistant", { content: "Final." })]);
    const view = store.view(1);
    const sending = store.send(1, "P");
    fake.emit(started());
    fake.emit(delta("parcial"));
    fake.emit(toolRound(1));
    fake.emit(toolRound(2));
    expect(view.live!.tool_round).toBe(2);
    clock.runFrame();
    fake.emit(final(message(10, "assistant", { content: "Final." })));
    expect(view.live).toBeNull();
    expect(view.phase).toBe("idle");
    expect(view.messages.map((m) => m.id)).toContain(10);
    expect(view.messages.find((m) => m.id === 10)!.content).toBe("Final.");
    fake.finish({ final_received: true });
    await sending;
    await settle();
    expect(store.anyGenerating).toBe(false);
    // A pergunta do usuário veio da releitura da cauda, e `pending` saiu.
    expect(view.messages.map((m) => m.id)).toEqual([9, 10]);
    expect(view.pending).toBeNull();
  });

  it("proposal_created acumula sem duplicar", () => {
    const { fake, store } = setup();
    void store.send(1, "P");
    fake.emit(started());
    const proposal = fixtures.events.proposal_created.proposal as unknown as ChatEvent & never;
    fake.emit({ kind: "proposal_created", proposal: proposal as never });
    fake.emit({ kind: "proposal_created", proposal: proposal as never });
    expect(store.view(1).live!.proposals).toHaveLength(1);
  });
});

describe("geração com a aba oculta ou outra conversa (FR-002, FR-003, FR-012)", () => {
  it("trocar de conversa ou desselecionar não interrompe nem cancela a geração", async () => {
    const { clock, fake, store } = setup();
    store.select(1);
    void store.send(1, "P");
    fake.emit(started());
    store.select(2);
    store.deselect();
    fake.emit(delta("continua"));
    clock.runFrame();
    expect(store.view(1).live!.text).toBe("continua");
    expect(store.anyGenerating).toBe(true);
    expect(store.generatingCount).toBe(1);
    expect(fake.client.chatStop).not.toHaveBeenCalled();
  });

  it("duas conversas podem gerar ao mesmo tempo e anyGenerating só apaga quando as duas terminam", async () => {
    const clock = fakeScheduler();
    const a = fakeClient();
    const store = new ChatStore(a.client, clock.scheduler);
    void store.send(1, "A");
    a.emit(started(10, 9));
    void store.send(2, "B");
    expect(store.generatingCount).toBe(2);
    a.emit(final(message(10, "assistant")), 1);
    expect(store.view(1).generating).toBe(false);
    expect(store.anyGenerating).toBe(true); // a conversa 2 segue em `sending`
  });

  it("um segundo envio na mesma conversa é recusado localmente, sem chamar o núcleo", async () => {
    const { fake, store } = setup();
    void store.send(1, "P");
    const second = await store.send(1, "Outra");
    expect(second).toEqual({ ok: false, error: { code: "conversationBusy", detail: null } });
    expect(fake.sendCalls).toHaveLength(1);
  });
});

describe("rascunho preservado (FR-045, decisões 1.3.2)", () => {
  it("só é apagado quando a API aceita (message_started)", () => {
    const { fake, store } = setup();
    const view = store.view(1);
    view.draft = "Minha pergunta";
    void store.send(1, "Minha pergunta");
    expect(view.draft).toBe("Minha pergunta");
    fake.emit(started());
    expect(view.draft).toBe("");
  });

  it("422 antes do fluxo: mantém o rascunho, mostra o erro e não reenvia sozinho", async () => {
    const { fake, store } = setup();
    const view = store.view(1);
    view.draft = "Pergunta";
    const sending = store.send(1, "Pergunta");
    const error = apiError(422, "validation_failed");
    fake.fail(error);
    expect(await sending).toEqual({ ok: false, error });
    expect(view.draft).toBe("Pergunta");
    expect(view.lastError).toEqual(error);
    expect(view.phase).toBe("error");
    expect(view.pending).toBeNull();
    expect(fake.sendCalls).toHaveLength(1);
  });

  it("depois de um erro dá para enviar de novo", async () => {
    const { fake, store } = setup();
    const first = store.send(1, "P");
    fake.fail(apiError(503, "assistant_unavailable"));
    await first;
    void store.send(1, "P");
    expect(store.view(1).phase).toBe("sending");
    expect(store.view(1).lastError).toBeNull();
    expect(fake.sendCalls).toHaveLength(2);
  });

  it("409 project_archived deixa a conversa só para leitura", async () => {
    const { fake, store } = setup();
    const sending = store.send(1, "P");
    fake.fail(apiError(409, "project_archived"));
    await sending;
    expect(store.view(1).readOnly).toBe(true);
  });

  it("404 na conversa remove do store e avisa (decisão 1.3.3)", async () => {
    const { fake, store } = setup();
    store.select(1);
    await settle();
    const sending = store.send(1, "P");
    fake.fail(apiError(404, "not_found"));
    await sending;
    expect(store.views.has(1)).toBe(false);
    expect(store.selectedId).toBeNull();
    expect(store.goneNotice).toBe(true);
    store.dismissGone();
    expect(store.goneNotice).toBe(false);
  });
});

describe("transport_lost: parcial visível e releitura (decisão 1.3.4)", () => {
  it("mantém o texto parcial até a releitura e depois mostra a mensagem como a API gravou", async () => {
    const stored = message(10, "assistant", { status: "interrupted", content: "Parcial gravado." });
    const { clock, fake, store } = setup([message(9, "user"), stored]);
    const view = store.view(1);
    const sending = store.send(1, "P");
    fake.emit(started());
    fake.emit(delta("Parcial"));
    clock.runFrame();
    fake.emit({ kind: "transport_lost", reason: "connection_lost" });
    expect(view.connectionLost).toBe(true);
    expect(view.live!.text).toBe("Parcial"); // visível enquanto relê
    expect(view.phase).toBe("finishing");
    fake.finish({ final_received: false });
    await sending;
    await settle();
    expect(view.live).toBeNull();
    expect(view.phase).toBe("idle");
    expect(view.connectionLost).toBe(false);
    expect(view.messages.find((m) => m.id === 10)!.status).toBe("interrupted");
    expect(fake.messageCalls.length).toBeGreaterThan(0);
  });

  it("se a releitura falha, o parcial fica e a conversa pede 'Tentar atualizar' sem reenviar", async () => {
    const { clock, fake, store } = setup();
    const view = store.view(1);
    fake.client.conversationMessages = async () => {
      throw apiError(503, "database_unavailable");
    };
    const sending = store.send(1, "P");
    fake.emit(started());
    fake.emit(delta("Parcial"));
    clock.runFrame();
    fake.emit({ kind: "transport_lost", reason: "connection_lost" });
    fake.finish({ final_received: false });
    await sending;
    await settle();
    expect(view.live!.text).toBe("Parcial");
    expect(view.phase).toBe("error");
    expect(view.needsRefresh).toBe(true);
    expect(fake.sendCalls).toHaveLength(1);
  });

  it("fim do fluxo sem transport_lost nem message_final também relê", async () => {
    const stored = message(10, "assistant", { status: "interrupted" });
    const { fake, store } = setup([message(9, "user"), stored]);
    const sending = store.send(1, "P");
    fake.emit(started());
    fake.finish({ final_received: false });
    await sending;
    await settle();
    expect(store.view(1).phase).toBe("idle");
    expect(store.view(1).messages.map((m) => m.id)).toEqual([9, 10]);
  });

  it("a releitura que ainda mostra a mensagem 'generating' não encerra: pede atualização", async () => {
    const { fake, store } = setup([message(9, "user"), message(10, "assistant", { status: "generating" })]);
    const sending = store.send(1, "P");
    fake.emit(started());
    fake.emit({ kind: "transport_lost", reason: "connection_lost" });
    fake.finish({ final_received: false });
    await sending;
    await settle();
    expect(store.view(1).needsRefresh).toBe(true);
  });
});

describe("parar (FR-012)", () => {
  it("chama chat_stop só por ação explícita e a mensagem interrompida chega em message_final", async () => {
    const { fake, store } = setup();
    const view = store.view(1);
    void store.send(1, "P");
    fake.emit(started());
    await store.stop(1);
    expect(fake.client.chatStop).toHaveBeenCalledWith(1);
    expect(view.phase).toBe("streaming"); // aguarda message_final
    fake.emit(final(message(10, "assistant", { status: "interrupted", content: "Parcial." })));
    expect(view.phase).toBe("idle");
    expect(view.messages.find((m) => m.id === 10)!.status).toBe("interrupted");
  });

  it("sem geração, parar não chama nada", async () => {
    const { fake, store } = setup();
    store.view(1);
    await store.stop(1);
    expect(fake.client.chatStop).not.toHaveBeenCalled();
  });
});

describe("leitura de mensagens (Decision 13)", () => {
  it("lê páginas de 100 até uma página curta, mostra só as últimas 100 e revela mais sem nova requisição", async () => {
    const all: Message[] = [];
    for (let i = 1; i <= 230; i += 1) all.push(message(i, i % 2 ? "user" : "assistant"));
    const { fake, store } = setup(all);
    store.select(1);
    await settle();
    const view = store.view(1);
    expect(view.messages).toHaveLength(230);
    expect(fake.messageCalls.map((c) => c.offset)).toEqual([0, 100, 200]);
    expect(view.visibleMessages).toHaveLength(CHAT_PAGE_SIZE);
    expect(view.visibleMessages[0].id).toBe(131);
    expect(view.hiddenCount).toBe(130);
    store.showEarlier(1);
    expect(view.visibleMessages).toHaveLength(200);
    expect(fake.messageCalls).toHaveLength(3);
  });

  it("voltar a uma conversa já lida relê tudo uma vez (FR-032); durante a geração local não relê", async () => {
    const { fake, store } = setup([message(1, "user")]);
    store.select(1);
    await settle();
    const calls = fake.messageCalls.length;
    store.select(2);
    store.select(1);
    await settle();
    const again = fake.messageCalls.filter((c) => c.id === 1);
    expect(again).toHaveLength(calls + 1);
    expect(again[again.length - 1]!.offset).toBe(0);
    // geração local em curso: a releitura espera o fim da geração (que já relê)
    store.view(1).phase = "streaming";
    store.select(1);
    await settle();
    expect(fake.messageCalls.filter((c) => c.id === 1)).toHaveLength(calls + 1);
  });

  it("404 na leitura remove a conversa", async () => {
    const { fake, store } = setup();
    fake.client.conversationMessages = async () => {
      throw apiError(404, "not_found");
    };
    store.select(1);
    await settle();
    expect(store.views.has(1)).toBe(false);
    expect(store.goneNotice).toBe(true);
  });

  it("mergeMessages substitui por id e ordena", () => {
    const merged = mergeMessages([message(2, "assistant", { status: "generating" }), message(1, "user")], [message(2, "assistant")]);
    expect(merged.map((m) => m.id)).toEqual([1, 2]);
    expect(merged[1].status).toBe("completed");
  });
});

describe("rolagem (Decision 13)", () => {
  it("acompanha o fim até 24 px e para ao rolar para cima; 'Ir para o fim' reativa", () => {
    const { store } = setup();
    const view = store.view(1);
    store.setScroll(1, 500, FOLLOW_THRESHOLD_PX);
    expect(view.follow).toBe(true);
    store.setScroll(1, 300, FOLLOW_THRESHOLD_PX + 1);
    expect(view.follow).toBe(false);
    expect(view.scrollTop).toBe(300);
    store.followEnd(1);
    expect(view.follow).toBe(true);
  });
});
