// Tarefa 5.5.4 (desktop-chat): integração cartão-painel (US2.4 a US2.7; FR-024, FR-027, FR-033, FR-034; decisões 1.1.5 e
// 1.2.1). "Abrir PDF" só com o arquivo no disco; o painel abre ao lado da conversa, na página de `page` e `range` e na
// primeira para `unknown`; abrir outro cartão troca o documento sem acumular painéis; trocar de conversa fecha o painel
// quando o documento não é citado nela. Nenhum IPC e nenhum PDF real: sonda, leitura e `pdfjs-dist` são simulados.

import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const pdf = vi.hoisted(() => ({
  probes: [] as number[],
  reads: [] as number[],
  loaded: 0,
  destroyed: 0,
  rendered: [] as number[],
  missing: new Set<number>(),
}));

vi.mock("../src/lib/chat", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/lib/chat")>()),
  documentPdfProbe: async (documentId: number) => {
    pdf.probes.push(documentId);
    return pdf.missing.has(documentId) ? { available: false, reason: "missing" } : { available: true, reason: null };
  },
  documentPdfRead: async (documentId: number) => {
    pdf.reads.push(documentId);
    return new ArrayBuffer(8);
  },
}));
vi.mock("../src/lib/pdf", async (importOriginal) => ({
  ...(await importOriginal<typeof import("../src/lib/pdf")>()),
  loadPdf: async () => {
    pdf.loaded += 1;
    return {
      numPages: 10,
      pageSize: async () => ({ width: 600, height: 800 }),
      render: async (page: number) => {
        pdf.rendered.push(page);
        return { scale: 1, clamped: false };
      },
      destroy: async () => {
        pdf.destroyed += 1;
      },
    };
  },
}));

import AssistantView from "../src/components/AssistantView.svelte";
import type { Annotations, Conversation, Message, Passage } from "../src/lib/chat";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { ConversationListStore, type ConversationListClient } from "../src/lib/chat-list.svelte";
import { messages } from "../src/lib/messages";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const harness = new Harness();
beforeEach(() => {
  harness.setup();
  pdf.probes.length = 0;
  pdf.reads.length = 0;
  pdf.rendered.length = 0;
  pdf.loaded = 0;
  pdf.destroyed = 0;
  pdf.missing.clear();
});
afterEach(() => harness.teardown());

const conversation = fixtures.conversation as unknown as Conversation;

function passage(ref: number, documentId: number, extra: Partial<Passage> = {}): Passage {
  return {
    ref,
    project_id: 3,
    project_name: "Artigos",
    document_id: documentId,
    document_name: `doc-${documentId}.pdf`,
    page_kind: "page",
    page_start: 4,
    page_end: 4,
    text: `Trecho ${ref} do documento ${documentId}.`,
    outdated: false,
    document_absent: false,
    document_state: "current",
    ...extra,
  };
}

/** Resposta com uma citação `verified` por trecho, cada uma sobre um pedaço do texto. */
function answer(id: number, passages: Passage[]): Message {
  const content = passages.map((_, index) => `Afirmação ${index + 1}.`).join(" ");
  let cursor = 0;
  const citations = passages.map((p, index) => {
    const text = `Afirmação ${index + 1}.`;
    const start = cursor;
    cursor += text.length + 1;
    return { ref: p.ref, start, end: start + text.length, status: "verified", passage: p };
  });
  const annotations = { citations, numbers: [] } as unknown as Annotations;
  const base = fixtures.assistantMessage as unknown as Message;
  return { ...base, id, role: "assistant", status: "completed", content, annotations, notices: [], proposals: [] };
}

interface Rig {
  store: ChatStore;
  list: ConversationListStore;
}

function rig(byConversation: Record<number, Message[]>): Rig {
  const client: ChatClient = {
    conversationMessages: async (id) => ({ messages: byConversation[id] ?? [] }),
    conversationGet: async (id) => ({ ...conversation, id }),
    chatSend: () => new Promise(() => undefined),
    chatStop: async () => ({ cancelled: true, message_id: 1 }),
  };
  const store = new ChatStore(client);
  const listClient: ConversationListClient = {
    conversationList: async () => ({ conversations: [conversation] }),
    conversationCreate: async () => conversation,
    conversationDrop: async () => ({ dropped: true }),
    listProjects: async () => [],
  };
  return { store, list: new ConversationListStore(listClient, store) };
}

async function show(r: Rig, id: number): Promise<HTMLElement> {
  if (harness.target.querySelector(".assistant-view") === null) {
    harness.render(AssistantView, { store: r.store, list: r.list, gateStore: readyGate() });
  }
  r.store.select(id, { ...conversation, id });
  await until(() => r.store.views.get(id)?.loaded === true);
  await tick(4);
  return harness.target;
}

const openButtons = (root: HTMLElement): HTMLButtonElement[] =>
  Array.from(root.querySelectorAll<HTMLButtonElement>("button")).filter((b) => b.textContent!.trim() === messages.chatCitationOpenPdf);

const pageText = (root: HTMLElement): string => root.querySelector(".pdf-panel-page")?.textContent?.trim() ?? "";

describe("Abrir PDF só com o arquivo no disco", () => {
  it("oferece o botão quando a sonda diz que o arquivo existe e esconde quando não existe", async () => {
    pdf.missing.add(8);
    const r = rig({ 1: [answer(10, [passage(1, 7), passage(2, 8)])] });
    const root = await show(r, 1);
    expect(pdf.probes.sort()).toEqual([7, 8]);
    expect(openButtons(root)).toHaveLength(1);
    expect(root.querySelector(".assistant-pdf")).toBeNull();
  });

  it("citação sem trecho (unverified) não consulta nem oferece o botão", async () => {
    const msg = answer(10, []);
    msg.content = "Texto.";
    msg.annotations = { citations: [{ ref: 1, start: 0, end: 5, status: "unverified", passage: null }], numbers: [] } as unknown as Annotations;
    const root = await show(rig({ 1: [msg] }), 1);
    expect(pdf.probes).toEqual([]);
    expect(openButtons(root)).toHaveLength(0);
  });
});

describe("painel ao lado da conversa", () => {
  it("page abre na página citada, com o trecho ao lado e a conversa ainda visível", async () => {
    const root = await show(rig({ 1: [answer(10, [passage(1, 7, { page_kind: "page", page_start: 4, page_end: 4 })])] }), 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    expect(pageText(root)).toBe("Página 4 de 10");
    expect(pdf.reads).toEqual([7]);
    const side = root.querySelector(".assistant-pdf")!;
    expect(side.querySelector(".assistant-pdf-passage")!.textContent).toContain("Trecho 1 do documento 7.");
    expect(root.querySelector(".assistant-conversation .message-list")).not.toBeNull();
    // Nada de nova aba nem janela: só o painel dentro da aba.
    expect(root.querySelectorAll("iframe, embed, object, a[target]")).toHaveLength(0);
  });

  it("range abre em page_start", async () => {
    const root = await show(rig({ 1: [answer(10, [passage(1, 7, { page_kind: "range", page_start: 6, page_end: 8 })])] }), 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    expect(pageText(root)).toBe("Página 6 de 10");
  });

  it("unknown abre na primeira página, sem inventar página", async () => {
    const root = await show(
      rig({ 1: [answer(10, [passage(1, 7, { page_kind: "unknown", page_start: null, page_end: null })])] }),
      1,
    );
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    expect(pageText(root)).toBe("Página 1 de 10");
  });

  it("abrir outro cartão troca o documento e a página sem acumular painéis", async () => {
    const root = await show(rig({ 1: [answer(10, [passage(1, 7), passage(2, 9, { page_start: 2, page_end: 2 })])] }), 1);
    await until(() => openButtons(root).length === 2);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) === "Página 4 de 10");
    openButtons(root)[1]!.click();
    await until(() => pageText(root) === "Página 2 de 10");
    expect(root.querySelectorAll(".assistant-pdf")).toHaveLength(1);
    expect(root.querySelectorAll(".pdf-panel")).toHaveLength(1);
    expect(pdf.reads).toEqual([7, 9]);
    expect(pdf.destroyed).toBeGreaterThanOrEqual(1);
    expect(root.querySelector(".assistant-pdf-passage")!.textContent).toContain("Trecho 2 do documento 9.");
  });

  it("fechar o painel o remove e não mexe na conversa", async () => {
    const r = rig({ 1: [answer(10, [passage(1, 7)])] });
    const root = await show(r, 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    root.querySelector<HTMLButtonElement>(".pdf-panel-close")!.click();
    await tick(3);
    expect(root.querySelector(".assistant-pdf")).toBeNull();
    expect(r.store.selectedId).toBe(1);
  });
});

describe("troca de conversa com o PDF aberto (decisão 1.2.1)", () => {
  it("fecha o painel quando o documento não é citado na conversa que fica visível", async () => {
    const r = rig({ 1: [answer(10, [passage(1, 7)])], 2: [answer(20, [passage(1, 99)])] });
    const root = await show(r, 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    await show(r, 2);
    expect(root.querySelector(".assistant-pdf")).toBeNull();
    expect(r.store.pdf).toBeNull();
  });

  it("mantém o painel quando o documento aberto é citado na conversa que fica visível", async () => {
    const r = rig({ 1: [answer(10, [passage(1, 7)])], 2: [answer(20, [passage(1, 7, { page_start: 5, page_end: 5 })])] });
    const root = await show(r, 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    await show(r, 2);
    expect(root.querySelector(".assistant-pdf")).not.toBeNull();
    expect(r.store.pdf?.documentId).toBe(7);
  });

  it("não decide antes de as mensagens da nova conversa carregarem e fecha ao carregar sem a citação", async () => {
    const r = rig({ 1: [answer(10, [passage(1, 7)])], 2: [] });
    const root = await show(r, 1);
    await until(() => openButtons(root).length === 1);
    openButtons(root)[0]!.click();
    await until(() => pageText(root) !== "");
    r.store.select(2, { ...conversation, id: 2 });
    expect(r.store.pdf).not.toBeNull();
    await until(() => r.store.views.get(2)?.loaded === true);
    flushSync();
    expect(r.store.pdf).toBeNull();
  });
});
