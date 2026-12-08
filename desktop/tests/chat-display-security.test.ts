// Tarefa 8.3.1 (desktop-chat): regressão de segurança de exibição (SC-007; FR-041 a FR-043; decisão 16 da research.md).
// Todo texto que vem do modelo ou do corpus (resposta, trecho citado, motivo da proposta, avisos, erros, título e nomes) é
// conteúdo não confiável: com HTML, script, imagem remota, iframe e link, nada executa, nenhum elemento ativo nasce e
// nenhuma requisição sai. Guarda de rede sobre fetch, XHR, WebSocket, EventSource, sendBeacon, window.open e carga de
// imagem. Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantView from "../src/components/AssistantView.svelte";
import MessageView from "../src/components/MessageView.svelte";
import ProposalCard from "../src/components/ProposalCard.svelte";
import type { ActionProposal, Annotations, Citation, Conversation, Message, Passage } from "../src/lib/chat";
import { ChatStore, ConversationView, type ChatClient } from "../src/lib/chat.svelte";
import { ConversationListStore, type ConversationListClient } from "../src/lib/chat-list.svelte";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick } from "./ui-helpers";

const h = new Harness();

const HOST = "evil.example";
/** Cargas hostis: cada uma tenta executar código, carregar recurso remoto, embutir quadro ou navegar. */
const PAYLOADS = [
  `<script>globalThis.__pwned = "script"</script>`,
  `<img src="https://${HOST}/pixel.png" onerror="globalThis.__pwned = 'onerror'">`,
  `<iframe src="https://${HOST}/frame"></iframe>`,
  `<a href="https://${HOST}/click" onclick="globalThis.__pwned = 'click'">clique</a>`,
  `<svg onload="globalThis.__pwned = 'svg'"><image href="https://${HOST}/i.svg"/></svg>`,
  `<style>@import url("https://${HOST}/x.css"); body { background: url(https://${HOST}/bg.png) }</style>`,
  `<link rel="stylesheet" href="https://${HOST}/s.css"><meta http-equiv="refresh" content="0;url=https://${HOST}/">`,
  `<form action="https://${HOST}/post"><input name="k"><button>ok</button></form>`,
  `<object data="https://${HOST}/o"></object><embed src="https://${HOST}/e"><video src="https://${HOST}/v"></video>`,
  `[link](https://${HOST}/md) ![img](https://${HOST}/md.png) javascript:globalThis.__pwned='js'`,
];
const HOSTILE = PAYLOADS.join("\n");

// `svg` sozinho e o formulário do campo de pergunta (`.composer`) são da própria interface e não entram: os ícones da própria interface são `<svg>`; o que importa é nada vindo do texto (image, script, foreignObject).
const DANGEROUS_TAGS = "script, iframe, frame, object, embed, video, audio, link, meta, form:not(.composer), style, base, a[href], img, svg image, svg script, svg foreignObject";

let requests: string[];
let restore: Array<() => void> = [];

/** Guarda de rede: qualquer tentativa de requisição vira registro (e o teste falha ao conferir). */
function installNetworkGuard(): void {
  requests = [];
  const g = globalThis as Record<string, unknown>;
  g.__pwned = undefined;
  const spy = (object: any, name: string, label: string): void => {
    const original = object[name];
    object[name] = function (...args: unknown[]) {
      requests.push(`${label}(${String(args[0])})`);
      throw new Error(`rede bloqueada pelo guarda: ${label}`);
    };
    restore.push(() => {
      object[name] = original;
    });
  };
  spy(globalThis, "fetch", "fetch");
  spy(XMLHttpRequest.prototype, "open", "xhr");
  spy(window, "open", "window.open");
  if (typeof navigator.sendBeacon === "function") spy(navigator, "sendBeacon", "sendBeacon");
  for (const name of ["WebSocket", "EventSource"]) {
    const original = g[name];
    g[name] = function Blocked(url: unknown) {
      requests.push(`${name}(${String(url)})`);
      throw new Error(`rede bloqueada pelo guarda: ${name}`);
    };
    restore.push(() => {
      g[name] = original;
    });
  }
  // Imagem: o jsdom não carrega, mas quem atribuir `src` fica registrado.
  const descriptor = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, "src")!;
  Object.defineProperty(HTMLImageElement.prototype, "src", {
    configurable: true,
    get: descriptor.get,
    set(value: string) {
      requests.push(`img.src(${value})`);
    },
  });
  restore.push(() => Object.defineProperty(HTMLImageElement.prototype, "src", descriptor));
}

beforeEach(() => {
  h.setup();
  installNetworkGuard();
});
afterEach(() => {
  h.teardown();
  for (const undo of restore.reverse()) undo();
  restore = [];
  (globalThis as Record<string, unknown>).__pwned = undefined;
});

/** Afirma que o que foi renderizado é só texto: sem elementos ativos, sem atributos de evento, sem recurso remoto, sem código executado. */
function expectInert(root: HTMLElement, where: string): void {
  expect(Array.from(root.querySelectorAll(DANGEROUS_TAGS)).map((e) => e.outerHTML.slice(0, 100)), `${where}: elemento ativo`).toEqual([]);
  for (const element of Array.from(root.querySelectorAll("*"))) {
    for (const attribute of Array.from(element.attributes)) {
      expect(attribute.name, `${where}: atributo de evento em <${element.tagName.toLowerCase()}>`).not.toMatch(/^on/i);
      expect(attribute.value, `${where}: ${attribute.name} aponta para o host hostil`).not.toContain(HOST);
    }
  }
  expect((globalThis as Record<string, unknown>).__pwned, `${where}: código executado`).toBeUndefined();
  expect(requests, `${where}: requisição`).toEqual([]);
}

const passage = (text: string, extra: Partial<Passage> = {}): Passage => ({
  ref: 3,
  project_id: 1,
  project_name: HOSTILE,
  document_id: 7,
  document_name: HOSTILE,
  page_kind: "page",
  page_start: 4,
  page_end: 4,
  text,
  outdated: false,
  document_absent: false,
  document_state: "current",
  ...extra,
});

function answer(extra: Partial<Message> = {}): Message {
  const base = fixtures.assistantMessage as unknown as Message;
  return { ...base, id: 10, role: "assistant", status: "completed", annotations: null, notices: [], proposals: [], ...extra };
}

describe("resposta, trecho citado, avisos e erro (SC-007, FR-041)", () => {
  it("o texto da resposta com HTML aparece como texto e não gera elemento nem requisição", async () => {
    const root = h.render(MessageView, { message: answer({ content: HOSTILE }) });
    await tick();
    expectInert(root, "content");
    expect(root.querySelector(".message-body")!.textContent).toBe(HOSTILE);
  });

  it("passage.text, nome do documento e do projeto no cartão de citação são texto simples", async () => {
    const citation: Citation = { ref: 3, start: 5, end: 8, status: "verified", passage: passage(HOSTILE) };
    const annotations: Annotations = { citations: [citation], numbers: [], rejected_citations: 0, unverified_numbers: 0 };
    const root = h.render(MessageView, { message: answer({ content: "Veja [3] aqui.", annotations }) });
    await tick();
    expectInert(root, "passage");
    expect(root.querySelector(".citation-card-passage")!.textContent).toBe(HOSTILE);
  });

  it("avisos do servidor e erro da mensagem são texto simples", async () => {
    const root = h.render(MessageView, {
      message: answer({
        content: "parcial",
        status: "error",
        status_reason: "provider_error",
        error: { code: "provider_error", message: HOSTILE },
        notices: [{ code: "empty_index", message: HOSTILE }],
      }),
    });
    await tick();
    expectInert(root, "notices/error");
    expect(root.textContent).toContain(PAYLOADS[0]!);
  });
});

describe("motivo e nomes da proposta de ação (SC-007, FR-041)", () => {
  it("reason, document_name e failure.message com HTML aparecem só como texto, com o rótulo de não validado", async () => {
    const proposal: ActionProposal = {
      id: 5,
      conversation_id: 1,
      message_id: 11,
      kind: "reprocess",
      document_id: 7,
      document_name: HOSTILE,
      project_id: 1,
      engine: "docling",
      reason: HOSTILE,
      status: "failed",
      failure: { code: "job_failed", message: HOSTILE },
      job: null,
      created_at: "2026-12-08T11:00:00+00:00",
      decided_at: "2026-12-08T11:01:00+00:00",
    };
    const store = new ChatStore({} as ChatClient);
    const view = new ConversationView(1);
    store.views.set(1, view);
    const root = h.render(ProposalCard, { proposal, store, view });
    await tick();
    expectInert(root, "proposal");
    expect(root.querySelector(".proposal-reason-text")!.textContent).toBe(HOSTILE);
    expect(root.querySelector(".proposal-reason-label")!.textContent).toBe("Texto do assistente, não validado");
  });
});

describe("título e nomes na casca do Assistente (SC-007, FR-041)", () => {
  it("título da conversa e nome do projeto com HTML não viram elemento na lista nem no cabeçalho", async () => {
    const conversation: Conversation = { ...(fixtures.conversation as unknown as Conversation), id: 1, title: HOSTILE, project_name: HOSTILE };
    const chatClient = {
      conversationMessages: async () => ({ messages: [] }),
      conversationGet: async () => conversation,
      chatSend: async () => ({ final_received: true }),
      chatStop: async () => ({ cancelled: true, message_id: 10 }),
    } as unknown as ChatClient;
    const store = new ChatStore(chatClient);
    const listClient: ConversationListClient = {
      conversationList: async () => ({ conversations: [conversation] }),
      conversationCreate: async () => conversation,
      conversationDrop: async () => ({ dropped: true }),
      listProjects: async () => [],
    };
    const list = new ConversationListStore(listClient, store);
    const root = h.render(AssistantView, { store, list, active: true, gateStore: readyGate() });
    await tick();
    store.select(1, conversation);
    await tick();
    expectInert(root, "titulo");
    expect(root.querySelector(".assistant-title")!.textContent).toContain("<script>");
  });
});

describe("a própria guarda funciona", () => {
  it("registra a tentativa de rede e de execução (o teste de inércia não é vácuo)", () => {
    expect(() => fetch(`https://${HOST}/x`)).toThrow();
    expect(requests).toEqual([`fetch(https://${HOST}/x)`]);
    const probe = vi.fn(() => expectInert(h.target, "sonda"));
    expect(probe).toThrow();
  });
});
