// Tarefa 3.6.5 (desktop-chat): campo de pergunta, mensagens, "Parar", anúncios e rolagem (US1, FR-009 a FR-016) com SSE
// falso, incluindo 422 (decisão 1.3.2) e `transport_lost` (decisão 1.3.4). Nenhum IPC, nenhuma rede.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantView from "../src/components/AssistantView.svelte";
import MessageView from "../src/components/MessageView.svelte";
import { CHAT_PAGE_SIZE, type CancelResult, type ChatEvent, type ChatSendEnd, type Conversation, type Message } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { checkQuestion } from "../src/lib/chat-compose";
import { ConversationListStore, type ConversationListClient } from "../src/lib/chat-list.svelte";
import { chatToolRoundText } from "../src/lib/messages";
import type { Scheduler } from "../src/lib/processing.svelte";
import type { AppError } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const conversation = fixtures.conversation as unknown as Conversation;

function message(id: number, role: "user" | "assistant", extra: Partial<Message> = {}): Message {
  const base = (role === "user" ? fixtures.userMessage : fixtures.assistantMessage) as unknown as Message;
  return { ...base, id, role, content: `${role} ${id}`, annotations: null, notices: [], proposals: [], ...extra };
}

function apiError(status: number, code: string, text = "Mensagem da API."): AppError {
  return { code: "apiError", detail: null, api: { status, code, message: text } };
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
  return { scheduler, runFrame: () => frames.splice(0).forEach((callback) => callback()) };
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
const round = (n: number, messageId = 10): ChatEvent => ({
  kind: "tool_round",
  message_id: messageId,
  round: n,
  calls: [{ name: "search_passages", outcome: "ok" }],
});
const final = (m: Message): ChatEvent => ({ kind: "message_final", message: m });

interface Setup {
  store: ChatStore;
  list: ConversationListStore;
  clock: ReturnType<typeof fakeScheduler>;
  server: { messages: Message[] };
  sends: string[];
  emit: (event: ChatEvent) => void;
  finish: (end: ChatSendEnd) => void;
  fail: (error: unknown) => void;
  stop: ReturnType<typeof vi.fn>;
  failNext: (error: unknown) => void;
}

function setup(initial: Message[] = [], options: { realClock?: boolean } = {}): Setup {
  const clock = fakeScheduler();
  const server = { messages: [...initial] };
  const sends: string[] = [];
  let emitter: (event: ChatEvent) => void = () => undefined;
  let finish: (end: ChatSendEnd) => void = () => undefined;
  let fail: (error: unknown) => void = () => undefined;
  let failNext: unknown = null;
  const stop = vi.fn(async (): Promise<CancelResult> => ({ cancelled: true, message_id: 10 }));
  const client: ChatClient = {
    conversationMessages: async (_id, o) => ({ messages: server.messages.slice(o?.offset ?? 0, (o?.offset ?? 0) + (o?.limit ?? 100)) }),
    conversationGet: async () => conversation,
    chatSend(_id, content, onEvent) {
      sends.push(content);
      emitter = onEvent;
      if (failNext !== null) {
        const error = failNext;
        failNext = null;
        return Promise.reject(error);
      }
      return new Promise<ChatSendEnd>((resolve, reject) => {
        finish = resolve;
        fail = reject;
      });
    },
    chatStop: stop,
  };
  const store = new ChatStore(client, options.realClock ? undefined : clock.scheduler);
  const listClient: ConversationListClient = {
    conversationList: async () => ({ conversations: [conversation] }),
    conversationCreate: async () => conversation,
    conversationDrop: async () => ({ dropped: true }),
    listProjects: async () => [],
  };
  const list = new ConversationListStore(listClient, store);
  return {
    store,
    list,
    clock,
    server,
    sends,
    emit: (event) => emitter(event),
    finish: (end) => finish(end),
    fail: (error) => fail(error),
    stop,
    failNext: (error) => (failNext = error),
  };
}

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

async function open(s: Setup, props: Record<string, unknown> = {}): Promise<HTMLElement> {
  h.render(AssistantView, { store: s.store, list: s.list, active: true, gateStore: readyGate(), ...props });
  await tick();
  s.store.select(1, conversation);
  await tick();
  return h.target;
}

const field = (): HTMLTextAreaElement => h.target.querySelector<HTMLTextAreaElement>(".composer-field")!;
const sendButton = (): HTMLButtonElement => h.target.querySelector<HTMLButtonElement>(".composer button[type=submit]")!;
const submit = (): void => h.submit(h.target.querySelector(".composer")!);
const typeAndSend = async (text: string): Promise<void> => {
  field().value = text;
  field().dispatchEvent(new Event("input", { bubbles: true }));
  flushSync();
  submit();
  await tick();
};
const announcer = (): string => h.target.querySelector('[data-testid="chat-announcer"]')!.textContent!;
const states = (): string[] => Array.from(h.target.querySelectorAll(".message")).map((m) => m.getAttribute("data-status") ?? m.className);

describe("FR-009: validação local da pergunta", () => {
  it("regras: vazia, só espaços, 4000 aceitos, 4001 recusados, NUL e controles recusados, tab/quebras aceitas", () => {
    expect(checkQuestion("").ok).toBe(false);
    expect(checkQuestion("   \n\t ").ok).toBe(false);
    expect(checkQuestion("a".repeat(4000)).ok).toBe(true);
    expect(checkQuestion(`  ${"a".repeat(4000)}  `).ok).toBe(true); // espaços das pontas não contam
    expect(checkQuestion("a".repeat(4001))).toMatchObject({ ok: false, reason: "tooLong" });
    expect(checkQuestion("😀".repeat(4000)).ok).toBe(true); // code points, não unidades UTF-16
    expect(checkQuestion("a\u0000b")).toMatchObject({ ok: false, reason: "controlChars" });
    expect(checkQuestion("a\u0007b")).toMatchObject({ ok: false, reason: "controlChars" });
    expect(checkQuestion("a\u0085b")).toMatchObject({ ok: false, reason: "controlChars" });
    expect(checkQuestion("a\ud800b")).toMatchObject({ ok: false, reason: "controlChars" });
    expect(checkQuestion("linha 1\r\nlinha 2\tcom tab").ok).toBe(true); // `\r` aceito, como no servidor
    expect(checkQuestion("  oi  ")).toEqual({ ok: true, content: "oi" });
  });

  it("pergunta inválida mostra a explicação em português, mantém o rascunho e não chama a API", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("   ");
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("Escreva uma pergunta antes de enviar.");
    await typeAndSend("a".repeat(4001));
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("passa de 4000 caracteres");
    expect(field().value).toBe("a".repeat(4001));
    await typeAndSend("oi\u0000");
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("caracteres de controle");
    expect(s.sends).toEqual([]);
    expect(s.store.view(1).draft).toBe("oi\u0000");
  });
});

describe("US1 e FR-010 a FR-012: perguntar, receber o texto e parar", () => {
  it("o texto cresce na ordem recebida; o rascunho some no início; a indicação de rodada some em message_final", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("O que diz o artigo?");
    expect(s.sends).toEqual(["O que diz o artigo?"]);
    expect(h.target.textContent).toContain("O que diz o artigo?"); // pergunta pendente aparece
    s.emit(started());
    s.emit(delta("Primeiro "));
    s.emit(delta("trecho. "));
    s.clock.runFrame();
    flushSync();
    expect(h.target.querySelector(".message-assistant .message-body")!.textContent).toBe("Primeiro trecho. ");
    expect(field().value).toBe("");
    s.emit(round(2));
    flushSync();
    expect(h.target.querySelector(".message-tool-round")!.textContent).toBe(chatToolRoundText(2));
    s.emit(delta("Segundo."));
    s.clock.runFrame();
    flushSync();
    expect(h.target.querySelector(".message-assistant .message-body")!.textContent).toBe("Primeiro trecho. Segundo.");

    const q = message(9, "user", { content: "O que diz o artigo?" });
    const a = message(10, "assistant", { content: "Primeiro trecho. Segundo.", status: "completed", error: null });
    s.server.messages = [q, a];
    s.emit(final(a));
    s.finish({ final_received: true });
    await tick(10);
    expect(h.target.querySelector(".message-tool-round")).toBeNull();
    expect(h.target.querySelectorAll(".message-user")).toHaveLength(1);
    expect(h.target.querySelector('.message-assistant[data-status="completed"]')).not.toBeNull();
  });

  it("FR-013: durante a geração não há segunda pergunta; só 'Parar' e a explicação", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("Primeira");
    s.emit(started());
    flushSync();
    expect(sendButton().disabled).toBe(true);
    expect(field().disabled).toBe(true); // US1.4: o campo também fica desabilitado
    expect(h.button("Parar")).toBeDefined();
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("Esta conversa está gerando uma resposta.");
    submit();
    await tick();
    expect(s.sends).toEqual(["Primeira"]);
  });

  it("US1.4: o campo volta a ficar habilitado e com foco ao fim da geração", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("Pergunta");
    s.emit(started());
    flushSync();
    expect(field().disabled).toBe(true);
    const a = message(10, "assistant", { content: "Pronto.", status: "completed", error: null });
    s.server.messages = [message(9, "user", { content: "Pergunta" }), a];
    s.emit(final(a));
    s.finish({ final_received: true });
    await tick(10);
    expect(field().disabled).toBe(false);
    expect(document.activeElement).toBe(field());
  });

  it("FR-012: 'Parar' chama o cancelamento; a mensagem fica interrompida com o texto parcial e o foco volta ao campo", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("Pergunta longa");
    s.emit(started());
    s.emit(delta("Texto parcial"));
    s.clock.runFrame();
    flushSync();
    const stop = h.button("Parar")!;
    stop.focus();
    stop.click();
    await tick();
    expect(s.stop).toHaveBeenCalledWith(1);
    const partial = message(10, "assistant", { content: "Texto parcial", status: "interrupted", status_reason: "cancelled", error: null });
    s.server.messages = [message(9, "user", { content: "Pergunta longa" }), partial];
    s.emit(final(partial));
    s.finish({ final_received: true });
    await tick(10);
    const card = h.target.querySelector('.message-assistant[data-status="interrupted"]')!;
    expect(card.textContent).toContain("Resposta interrompida: o texto abaixo é parcial.");
    expect(card.querySelector(".message-body")!.textContent).toBe("Texto parcial");
    expect(document.activeElement).toBe(field());
  });

  it("o foco não é roubado de outro controle que a pessoa escolheu depois", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("Pergunta");
    s.emit(started());
    flushSync();
    const other = document.createElement("button");
    h.target.append(other);
    other.focus();
    const a = message(10, "assistant", { status: "completed", error: null });
    s.server.messages = [message(9, "user"), a];
    s.emit(final(a));
    s.finish({ final_received: true });
    await tick(10);
    expect(document.activeElement).toBe(other);
  });
});

describe("erros de envio: rascunho preservado, sem repetir o envio", () => {
  it("409 conversation_busy: explicação em português da API e rascunho mantido", async () => {
    const s = setup();
    await open(s);
    s.failNext(apiError(409, "conversation_busy", "Esta conversa já está gerando uma resposta."));
    await typeAndSend("Quero perguntar");
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("Esta conversa já está gerando uma resposta.");
    expect(field().value).toBe("Quero perguntar");
    expect(s.sends).toHaveLength(1);
    expect(document.activeElement).toBe(field());
  });

  it("422 validation_failed: mostra a message da API, mantém o rascunho e não reenvia sozinho", async () => {
    const s = setup();
    await open(s);
    s.failNext(apiError(422, "validation_failed", "O campo content tem um caractere inválido."));
    await typeAndSend("Texto aceito localmente");
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("O campo content tem um caractere inválido.");
    expect(field().value).toBe("Texto aceito localmente");
    await tick(10);
    expect(s.sends).toHaveLength(1);
  });

  it("teto local de gerações: mensagem do catálogo, sem relação com custo", async () => {
    const s = setup();
    await open(s);
    s.failNext({ code: "generationLimit", detail: null });
    await typeAndSend("Mais uma");
    expect(h.target.querySelector(".composer-help")!.textContent).toContain("Há respostas demais sendo geradas ao mesmo tempo.");
    expect(field().value).toBe("Mais uma");
  });

  it("projeto arquivado: campo e envio desabilitados com a explicação", async () => {
    const s = setup();
    await open(s);
    s.store.view(1).readOnly = true;
    flushSync();
    expect(field().disabled).toBe(true);
    expect(sendButton().disabled).toBe(true);
    expect(h.target.querySelector(".composer-note")!.textContent).toContain("Este projeto está arquivado");
  });
});

describe("decisão 1.3.4: transport_lost", () => {
  it("mantém o texto parcial visível e 'Conexão interrompida' até a releitura; 'Tentar atualizar' traz a mensagem como a API a gravou", async () => {
    const s = setup();
    await open(s);
    await typeAndSend("Pergunta");
    s.emit(started());
    s.emit(delta("Parcial até aqui"));
    s.clock.runFrame();
    flushSync();
    // A API ainda não gravou o desfecho: a releitura não traz a resposta.
    s.server.messages = [message(9, "user", { content: "Pergunta" })];
    s.emit({ kind: "transport_lost", reason: "connection_lost" });
    s.finish({ final_received: false });
    await tick(8);
    const view = s.store.view(1);
    expect(view.connectionLost).toBe(true);
    expect(h.target.textContent).toContain("Conexão interrompida");
    expect(h.target.querySelector(".message-assistant .message-body")!.textContent).toBe("Parcial até aqui");
    // Depois o servidor grava o desfecho como `interrupted`: a releitura troca o parcial pela mensagem gravada.
    const stored = message(10, "assistant", { content: "Parcial até aqui", status: "interrupted", status_reason: "connection_lost", error: null });
    s.server.messages = [message(9, "user", { content: "Pergunta" }), stored];
    h.button("Tentar atualizar")!.click();
    await tick(8);
    expect(h.target.textContent).not.toContain("Conexão interrompida");
    expect(h.target.querySelector('.message-assistant[data-status="interrupted"] .message-body')!.textContent).toBe("Parcial até aqui");
    expect(h.target.querySelectorAll(".message-assistant")).toHaveLength(1);
  });
});

describe("FR-014 a FR-016: um estado visual por status, error.message e avisos", () => {
  const render = (msg: Message, extra: Record<string, unknown> = {}): HTMLElement => {
    h.target.innerHTML = "";
    return h.render(MessageView, { message: msg, ...extra });
  };

  it("cada status tem texto e ícone próprios; desconhecido nunca vira concluído", () => {
    const seen = new Map<string, string>();
    for (const status of ["generating", "completed", "interrupted", "error", "incomplete", "algo-novo"]) {
      const root = render(message(2, "assistant", { status, error: null }));
      const state = root.querySelector(".message-state")!;
      seen.set(status, `${state.textContent!.trim()}|${state.querySelector("path")!.getAttribute("d")}`);
    }
    expect(new Set(seen.values()).size).toBe(6);
    expect(seen.get("algo-novo")).toContain("Estado da resposta desconhecido.");
    expect(seen.get("completed")).toContain("Resposta concluída");
    expect(seen.get("incomplete")).toContain("Resposta incompleta");
  });

  it("mostra error.message da API como texto simples e cada aviso na mensagem correspondente", () => {
    const root = render(
      message(2, "assistant", {
        status: "error",
        error: { code: "max_tokens", message: "A resposta foi cortada <b>antes</b>." },
        notices: [
          { code: "empty_index", message: "O projeto ainda não tem documentos indexados." },
          { code: "outro", message: "Segundo aviso." },
        ],
      }),
    );
    expect(root.querySelector(".message-error")!.textContent).toBe("A resposta foi cortada <b>antes</b>.");
    expect(root.querySelector(".message-error b")).toBeNull();
    const notices = Array.from(root.querySelectorAll(".message-notice")).map((n) => n.textContent!.trim());
    expect(notices[0]).toContain("O projeto ainda não tem documentos indexados.");
    expect(notices[1]).toBe("Segundo aviso.");
  });

  it("empty_index em conversa de projeto traz o atalho 'Abrir o projeto'; sem projeto não traz", () => {
    const withNotice = message(2, "assistant", { status: "completed", error: null, notices: [{ code: "empty_index", message: "Sem índice." }] });
    const onOpenProject = vi.fn();
    const root = render(withNotice, { projectId: 3, onOpenProject });
    h.button("Abrir o projeto")!.click();
    expect(onOpenProject).toHaveBeenCalled();
    expect(root).toBeDefined();
    render(withNotice, { projectId: null, onOpenProject });
    expect(h.button("Abrir o projeto")).toBeUndefined();
  });

  it("a pergunta e a resposta do usuário são texto simples (sem HTML nem âncora)", () => {
    const root = render(message(1, "user", { content: '<a href="http://x">clique</a> <img src=x onerror=alert(1)>' }));
    expect(root.querySelector("a, img")).toBeNull();
    expect(root.querySelector(".message-body")!.textContent).toContain("<a href=");
  });
});

describe("decisão 1.5.5: região aria-live", () => {
  it("anuncia início, rodadas e fim; nunca a cada text_delta; avisos do servidor uma vez", async () => {
    const s = setup();
    await open(s);
    const log: string[] = [];
    const watcher = new MutationObserver(() => log.push(announcer()));
    watcher.observe(h.target.querySelector('[data-testid="chat-announcer"]')!, { childList: true, characterData: true, subtree: true });
    await typeAndSend("Pergunta");
    s.emit(started());
    await tick();
    for (const piece of ["a", "b", "c", "d", "e"]) {
      s.emit(delta(piece));
      s.clock.runFrame();
      flushSync();
    }
    await tick();
    expect(announcer()).toBe("O assistente começou a responder.");
    s.emit(round(1));
    await tick();
    expect(announcer()).toBe("Consultando o acervo, rodada 1");
    s.emit(round(2));
    await tick();
    expect(announcer()).toBe("Consultando o acervo, rodada 2");
    const a = message(10, "assistant", { content: "abcde", status: "completed", error: null, notices: [{ code: "empty_index", message: "Sem índice." }] });
    s.server.messages = [message(9, "user"), a];
    s.emit(final(a));
    s.finish({ final_received: true });
    await tick(10);
    expect(announcer()).toBe("O assistente terminou a resposta. Sem índice.");
    await tick();
    watcher.disconnect();
    expect(log.some((entry) => entry.includes("abcde") || entry === "a" || entry === "ab")).toBe(false);
    expect(log.filter((entry) => entry === "O assistente começou a responder.")).toHaveLength(1);
  });

  it("erro de envio é anunciado com a mensagem em português; a região é polida e atômica", async () => {
    const s = setup();
    await open(s);
    s.failNext(apiError(422, "validation_failed", "Pergunta recusada."));
    await typeAndSend("x");
    await tick();
    expect(announcer()).toBe("A resposta terminou com erro. Pergunta recusada.");
    const region = h.target.querySelector('[data-testid="chat-announcer"]')!;
    expect(region.getAttribute("aria-live")).toBe("polite");
    expect(region.getAttribute("aria-atomic")).toBe("true");
  });
});

describe("rolagem (decisão 1.1.1) e mensagens antigas (decisão 1.1.2)", () => {
  function geometry(el: HTMLElement, scrollHeight: number, clientHeight: number): void {
    Object.defineProperty(el, "scrollHeight", { configurable: true, value: scrollHeight });
    Object.defineProperty(el, "clientHeight", { configurable: true, value: clientHeight });
  }

  it("rolar para cima para de acompanhar e mostra 'Ir para o fim'; o botão reativa o acompanhamento", async () => {
    const s = setup();
    await open(s);
    const list = h.target.querySelector<HTMLElement>(".message-list")!;
    geometry(list, 1000, 400);
    list.scrollTop = 100;
    list.dispatchEvent(new Event("scroll"));
    flushSync();
    expect(s.store.view(1).follow).toBe(false);
    expect(s.store.view(1).scrollTop).toBe(100);
    const toEnd = h.button("Ir para o fim")!;
    expect(toEnd.getAttribute("aria-label")).toBe("Ir para o fim");
    toEnd.click();
    flushSync();
    expect(s.store.view(1).follow).toBe(true);
    expect(h.button("Ir para o fim")).toBeUndefined();
    list.scrollTop = 580; // a 20 px do fim: dentro do limite de 24 px
    list.dispatchEvent(new Event("scroll"));
    expect(s.store.view(1).follow).toBe(true);
  });

  it("com muitas mensagens mostra só as últimas 100 e 'Carregar anteriores' revela mais, sem nova requisição", async () => {
    const many = Array.from({ length: 130 }, (_, i) => message(i + 1, i % 2 === 0 ? "user" : "assistant", { status: "completed", error: null }));
    const s = setup(many);
    await open(s);
    await until(() => s.store.view(1).loaded && s.store.view(1).messages.length === 130);
    await tick();
    expect(h.target.querySelectorAll(".message")).toHaveLength(CHAT_PAGE_SIZE);
    expect(h.target.querySelector(".message-earlier")!.textContent).toContain("30 mensagens anteriores");
    h.button("Carregar anteriores")!.click();
    flushSync();
    expect(h.target.querySelectorAll(".message")).toHaveLength(130);
    expect(h.target.querySelector(".message-earlier")).toBeNull();
  });
});

describe("SC-001 e SC-002 com o MessageView real", () => {
  it("SC-001: o texto recebido aparece no DOM em muito menos de 1 s, na ordem recebida", async () => {
    const s = setup([], { realClock: true });
    await open(s);
    await typeAndSend("P");
    s.emit(started());
    flushSync();
    const delays: number[] = [];
    let expected = "";
    for (let i = 0; i < 10; i += 1) {
      const piece = `trecho ${i} `;
      expected += piece;
      const t0 = performance.now();
      s.emit(delta(piece));
      await until(() => h.target.querySelector(".message-assistant .message-body")?.textContent === expected);
      delays.push(performance.now() - t0);
    }
    expect(Math.max(...delays)).toBeLessThan(1000);
  });

  it("SC-002: toda resposta com tool_round mostra a rodada e a indicação some em message_final", async () => {
    const s = setup();
    await open(s);
    let shown = 0;
    const answers = 12;
    for (let n = 0; n < answers; n += 1) {
      const messageId = 10 + n * 2;
      await typeAndSend(`P${n}`);
      s.emit(started(messageId, messageId - 1));
      const r = (n % 3) + 1;
      s.emit(round(r, messageId));
      flushSync();
      if (h.target.querySelector(".message-tool-round")?.textContent === chatToolRoundText(r)) shown += 1;
      const a = message(messageId, "assistant", { status: "completed", error: null });
      s.server.messages = [...s.server.messages.filter((m) => m.id < messageId - 1), message(messageId - 1, "user"), a];
      s.emit(final(a));
      s.finish({ final_received: true });
      await tick(8);
      expect(h.target.querySelector(".message-tool-round")).toBeNull();
    }
    expect(shown).toBe(answers);
  });
});
