// Tarefa 8.1 (desktop-chat): parte automatizável da acessibilidade do Assistente (FR-046; decisões 1.5.x e Decision 17 da
// research.md). Ordem de foco, rótulos, anúncios `aria-live` só em início, fim e rodada, retorno de foco ao fechar o
// diálogo, contraste (4,5:1 texto e 3:1 componentes), dependência de cor e "reduzir movimento". A leitura com VoiceOver e o
// nível de conformidade ficam para a FASE 9 (humano). Nenhum IPC, nenhuma rede.

import { readFileSync } from "node:fs";
import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import AssistantView from "../src/components/AssistantView.svelte";
import type { ChatEvent, ChatSendEnd, Conversation, Message } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { ConversationListStore, type ConversationListClient } from "../src/lib/chat-list.svelte";
import { chatToolRoundText, messages } from "../src/lib/messages";
import type { Scheduler } from "../src/lib/processing.svelte";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick } from "./ui-helpers";

const conversation = fixtures.conversation as unknown as Conversation;
const css = readFileSync("src/styles/app.css", "utf8");

function message(id: number, role: "user" | "assistant", extra: Partial<Message> = {}): Message {
  const base = (role === "user" ? fixtures.userMessage : fixtures.assistantMessage) as unknown as Message;
  return { ...base, id, role, content: `${role} ${id}`, annotations: null, notices: [], proposals: [], ...extra };
}

const started: ChatEvent = {
  kind: "message_started",
  conversation_id: 1,
  user_message_id: 9,
  message_id: 10,
  provider: "anthropic",
  model: "claude-haiku",
};
const delta = (text: string): ChatEvent => ({ kind: "text_delta", message_id: 10, text });
const round = (n: number): ChatEvent => ({ kind: "tool_round", message_id: 10, round: n, calls: [{ name: "search_passages", outcome: "ok" }] });

function world() {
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
  let emitter: (event: ChatEvent) => void = () => undefined;
  let finish: (end: ChatSendEnd) => void = () => undefined;
  const server = { messages: [] as Message[] };
  const client: ChatClient = {
    conversationMessages: async () => ({ messages: server.messages }),
    conversationGet: async () => conversation,
    chatSend(_id, _content, onEvent) {
      emitter = onEvent;
      return new Promise<ChatSendEnd>((resolve) => (finish = resolve));
    },
    chatStop: async () => ({ cancelled: true, message_id: 10 }),
  };
  const store = new ChatStore(client, scheduler);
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
    server,
    emit: (event: ChatEvent) => emitter(event),
    finish: (end: ChatSendEnd) => finish(end),
    runFrame: () => frames.splice(0).forEach((callback) => callback()),
  };
}

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

async function open(initial: Message[] = []) {
  const w = world();
  w.server.messages = initial;
  h.render(AssistantView, { store: w.store, list: w.list, active: true, gateStore: readyGate() });
  await tick();
  w.store.select(1, conversation);
  await tick();
  return w;
}

const announcer = (): string => h.target.querySelector('[data-testid="chat-announcer"]')!.textContent!;

/** Nome acessível simplificado: aria-label, aria-labelledby, <label for>, label envolvente ou texto. */
function accessibleName(element: HTMLElement): string {
  const label = element.getAttribute("aria-label");
  if (label !== null && label.trim() !== "") return label.trim();
  const by = element.getAttribute("aria-labelledby");
  if (by !== null) {
    const text = by
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent ?? "")
      .join(" ")
      .trim();
    if (text !== "") return text;
  }
  const id = element.getAttribute("id");
  if (id !== null) {
    const forLabel = document.querySelector(`label[for="${id}"]`);
    if (forLabel !== null && forLabel.textContent!.trim() !== "") return forLabel.textContent!.trim();
  }
  const wrapping = element.closest("label");
  if (wrapping !== null && wrapping.textContent!.trim() !== "") return wrapping.textContent!.trim();
  return element.textContent!.trim();
}

const INTERACTIVE = "button, textarea, input, select, [role=button], [role=dialog], [role=region], aside";

describe("ordem de foco e rótulos (FR-046)", () => {
  it("todo controle e região do Assistente tem nome acessível, e nenhum tabindex positivo distorce a ordem", async () => {
    await open([message(9, "user"), message(10, "assistant", { status: "completed", error: null })]);
    const items = Array.from(h.target.querySelectorAll<HTMLElement>(INTERACTIVE));
    expect(items.length).toBeGreaterThan(3);
    for (const item of items) expect(accessibleName(item), item.outerHTML.slice(0, 120)).not.toBe("");
    for (const item of Array.from(h.target.querySelectorAll<HTMLElement>("[tabindex]"))) {
      expect(Number(item.getAttribute("tabindex")), item.outerHTML.slice(0, 120)).toBeLessThanOrEqual(0);
    }
  });

  it("a ordem do DOM é a ordem de foco: lista de conversas, provedor, mensagens e campo de pergunta", async () => {
    await open([message(9, "user"), message(10, "assistant", { status: "completed", error: null })]);
    const list = h.target.querySelector(".assistant-list")!;
    const region = h.target.querySelector(".assistant-conversation")!;
    const provider = h.target.querySelector(".provider-bar")!;
    const messageList = h.target.querySelector(".message-list")!;
    const field = h.target.querySelector(".composer-field")!;
    const before = (a: Element, b: Element): boolean => (a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING) !== 0;
    expect(before(list, region)).toBe(true);
    expect(before(provider, messageList)).toBe(true);
    expect(before(messageList, field)).toBe(true);
    expect(messageList.getAttribute("tabindex")).toBe("0"); // rolável pelo teclado
    // o campo de pergunta é o último controle da região da conversa
    const controls = Array.from(region.querySelectorAll<HTMLElement>("button:not([disabled]), textarea:not([disabled]), select:not([disabled])"));
    const lastTextArea = controls.lastIndexOf(field as HTMLElement);
    expect(lastTextArea).toBeGreaterThan(-1);
    const afterField = controls.slice(lastTextArea + 1);
    expect(afterField.every((el) => el.closest(".composer") !== null)).toBe(true);
  });
});

describe("anúncios aria-live (decisão 1.5.5)", () => {
  it("há uma única região aria-live no Assistente; o resto usa role=status/alert sem repetir texto de resposta", async () => {
    await open();
    const live = Array.from(h.target.querySelectorAll("[aria-live]"));
    expect(live).toHaveLength(1);
    expect(live[0]!.getAttribute("data-testid")).toBe("chat-announcer");
    expect(live[0]!.getAttribute("aria-live")).toBe("polite");
    // o texto da resposta nunca fica dentro de uma região viva
    expect(h.target.querySelector("[aria-live] .message-body, [role=log], [role=alert] .message-body, [role=status] .message-body")).toBeNull();
  });

  it("anuncia início, rodada e fim; os text_delta não mudam o anúncio", async () => {
    const w = await open();
    const field = h.target.querySelector<HTMLTextAreaElement>(".composer-field")!;
    field.value = "Pergunta";
    field.dispatchEvent(new Event("input", { bubbles: true }));
    flushSync();
    h.submit(h.target.querySelector(".composer")!);
    await tick();
    w.emit(started);
    flushSync();
    expect(announcer()).toBe(messages.chatAnnouncementStarted);
    for (const piece of ["Primeiro ", "trecho ", "do texto."]) {
      w.emit(delta(piece));
      w.runFrame();
      flushSync();
      expect(announcer()).toBe(messages.chatAnnouncementStarted);
    }
    expect(h.target.querySelector(".message-assistant .message-body")!.textContent).toBe("Primeiro trecho do texto.");
    w.emit(round(2));
    flushSync();
    expect(announcer()).toBe(chatToolRoundText(2));
    const done = message(10, "assistant", { content: "Primeiro trecho do texto.", status: "completed", error: null });
    w.server.messages = [message(9, "user", { content: "Pergunta" }), done];
    w.emit({ kind: "message_final", message: done });
    w.finish({ final_received: true });
    await tick(10);
    expect(announcer()).toBe(messages.chatAnnouncementFinished);
    expect(announcer()).not.toContain("Primeiro trecho");
  });
});

describe("foco do diálogo de apagar (decisão 1.5.2)", () => {
  const openDialog = async () => {
    await open();
    const trigger = h.button(messages.chatDeleteAction)!;
    trigger.focus();
    trigger.click();
    await tick();
    return trigger;
  };

  it("abre com o foco dentro do diálogo modal rotulado e prende o Tab", async () => {
    await openDialog();
    const dialog = document.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    expect(accessibleName(dialog)).toBe(messages.chatDeleteTitle);
    expect(dialog.contains(document.activeElement)).toBe(true);
    const buttons = Array.from(dialog.querySelectorAll<HTMLButtonElement>("button"));
    buttons.at(-1)!.focus();
    dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }));
    expect(document.activeElement).toBe(buttons[0]);
    dialog.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", shiftKey: true, bubbles: true, cancelable: true }));
    expect(document.activeElement).toBe(buttons.at(-1));
  });

  it("Esc fecha e o foco volta ao botão que abriu o diálogo", async () => {
    const trigger = await openDialog();
    document.querySelector('[role="dialog"]')!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await tick();
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });

  it("Cancelar também devolve o foco ao botão de origem", async () => {
    const trigger = await openDialog();
    Array.from(document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')).find((b) => b.textContent!.trim() === messages.cancel)!.click();
    await tick();
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(trigger);
  });
});

// ---- Contraste e cor (decisões 1.5.6 e 1.2.3) ----

function tokens(selector: string): Record<string, string> {
  const start = css.indexOf(selector);
  const body = css.slice(start, css.indexOf("}", start));
  return Object.fromEntries(Array.from(body.matchAll(/--([a-z-]+):\s*(#[0-9a-fA-F]{6})/g)).map((m) => [m[1]!, m[2]!]));
}

function luminance(hex: string): number {
  const channels = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
  const [r, g, b] = channels.map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrast(a: string, b: string): number {
  const [hi, lo] = [luminance(a), luminance(b)].sort((x, y) => y - x) as [number, number];
  return (hi + 0.05) / (lo + 0.05);
}

const THEMES: Array<[string, Record<string, string>]> = [
  ["claro", tokens(":root {")],
  ["escuro", tokens(':root[data-theme="dark"] {')],
];
const SURFACES = ["bg", "panel", "raised", "bg-sidebar", "code-bg"];

describe("contraste nos dois temas (Decision 17: 4,5:1 texto, 3:1 componentes)", () => {
  for (const [theme, t] of THEMES) {
    it(`tema ${theme}: texto normal tem ao menos 4,5:1 sobre as superfícies`, () => {
      for (const surface of SURFACES) {
        for (const ink of ["fg", "fg-muted", "accent"]) {
          expect(contrast(t[ink]!, t[surface]!), `${ink} sobre ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
      }
      for (const state of ["state-ok", "state-warn", "state-stop", "state-bad"]) {
        for (const surface of ["bg", "panel", "raised"]) {
          expect(contrast(t[state]!, t[surface]!), `${state} sobre ${surface}`).toBeGreaterThanOrEqual(4.5);
        }
      }
      expect(contrast(t["on-accent"]!, t["accent"]!)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(t["notice-warning-fg"]!, t["notice-warning-bg"]!)).toBeGreaterThanOrEqual(4.5);
      expect(contrast(t["notice-error-fg"]!, t["notice-error-bg"]!)).toBeGreaterThanOrEqual(4.5);
      for (const hover of ["bg-hover", "bg-active"]) {
        expect(contrast(t["fg"]!, t[hover]!), `fg sobre ${hover}`).toBeGreaterThanOrEqual(4.5);
        expect(contrast(t["fg-muted"]!, t[hover]!), `fg-muted sobre ${hover}`).toBeGreaterThanOrEqual(4.5);
      }
    });

    it(`tema ${theme}: contornos de campos e marcas de estado têm ao menos 3:1`, () => {
      for (const surface of ["bg", "panel", "raised"]) {
        expect(contrast(t["border-control"]!, t[surface]!), `contorno de campo sobre ${surface}`).toBeGreaterThanOrEqual(3);
        expect(contrast(t["accent"]!, t[surface]!), `foco/marca sobre ${surface}`).toBeGreaterThanOrEqual(3);
        expect(contrast(t["fg-muted"]!, t[surface]!), `marca de não verificado sobre ${surface}`).toBeGreaterThanOrEqual(3);
      }
    });
  }

  it("os campos do Assistente usam o contorno de controle, não o separador decorativo", () => {
    for (const selector of [".composer-field {", ".select {", ".field input {", ".assistant-settings select {", ".assistant-copy input {"]) {
      const rule = css.slice(css.indexOf(selector), css.indexOf("}", css.indexOf(selector)));
      expect(rule, selector).toContain("border: 1px solid var(--border-control)");
    }
  });
});

describe("estado nunca só por cor (decisão 1.2.3)", () => {
  it("citação não verificada tem forma própria (tracejado) além da cor, na marca e no cartão", () => {
    expect(css).toMatch(/\.citation-mark\[data-status="unverified"\][^}]*dashed/);
    expect(css).toMatch(/\.citation-card\[data-status="unverified"\][^}]*dashed/);
  });

  it("o foco visível dos controles do chat é um contorno de 2px, não só mudança de cor", () => {
    expect(css).toMatch(/\.composer-field:focus-visible\s*\{[^}]*outline: 2px solid/);
    expect(css).toMatch(/\.citation-mark:focus-visible[^{]*\{[^}]*outline: 2px solid/);
  });

  it("o texto da conversa usa unidades relativas (rem/em), sem px fixo nas regras de mensagem", () => {
    const rules = css.split("\n").filter((line) => /^\.(message|citation|composer|proposal)[a-z-]*\b[^{]*\{/.test(line));
    expect(rules.length).toBeGreaterThan(5);
    for (const rule of rules) expect(rule, rule.slice(0, 80)).not.toMatch(/font-size:\s*\d+(\.\d+)?px/);
  });
});

describe("reduzir movimento (Decision 17)", () => {
  it("o CSS neutraliza animações, transições e rolagem suave com prefers-reduced-motion: reduce", () => {
    const start = css.indexOf("@media (prefers-reduced-motion: reduce)");
    expect(start).toBeGreaterThan(-1);
    const block = css.slice(start);
    expect(block).toMatch(/animation:\s*none\s*!important/);
    expect(block).toMatch(/transition:\s*none\s*!important/);
    expect(block).toMatch(/scroll-behavior:\s*auto\s*!important/);
  });

  it("nenhum componente do Assistente pede rolagem animada", () => {
    for (const file of ["MessageList", "Composer", "AssistantView", "ConversationList", "CitationCard", "ProposalCard"]) {
      const source = readFileSync(`src/components/${file}.svelte`, "utf8");
      expect(source, file).not.toMatch(/behavior:\s*["']smooth["']/);
      expect(source, file).not.toMatch(/\btransition:|\banimate:|\bin:fly|\bin:fade|\bout:fade/);
    }
  });
});

// ---- Barra da lista de conversas: nenhum botão cortado na lista estreita ----

describe("barra da lista de conversas na largura estreita", () => {
  it("quebra a linha em vez de cortar os botões, e os botões não encolhem", () => {
    // A lista tem 240 px (`.assistant-list`); título + "Atualizar" + "Nova conversa" não cabem numa linha só.
    expect(css).toMatch(/^\.conversation-list-toolbar\s*\{[^}]*flex-wrap: wrap/m);
    expect(css).toMatch(/^\.conversation-list-toolbar \.button\s*\{[^}]*flex: 0 0 auto/m);
  });
});
