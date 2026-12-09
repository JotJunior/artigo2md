// Tarefas 7.1.4 e 7.2.3 (desktop-chat): cartão de proposta de ação (US5.1 a US5.6; FR-030 a FR-032; SC-010) com cliente falso:
// confirmar, recusar, conversa `read_only` sem botão, clique repetido, falha da proposta, status do job rotulado com a hora da
// leitura, ida ao processamento e ausência de polling. Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ChatAnnouncer from "../src/components/ChatAnnouncer.svelte";
import MessageList from "../src/components/MessageList.svelte";
import MessageView from "../src/components/MessageView.svelte";
import ProposalCard from "../src/components/ProposalCard.svelte";
import type { ActionProposal, Message, ProposalJob } from "../src/lib/chat";
import { ChatStore, ConversationView, type ChatClient } from "../src/lib/chat.svelte";
import { messages } from "../src/lib/messages";
import { ProjectsStore } from "../src/lib/projects.svelte";
import type { AppError } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

const JOB: ProposalJob = {
  id: 40,
  project_id: 1,
  document_id: 7,
  requested_engine: "docling",
  status: "pending",
  requested_at: "2026-12-08T12:00:00+00:00",
  started_at: null,
  finished_at: null,
  error_summary: null,
};

function proposal(extra: Partial<ActionProposal> = {}): ActionProposal {
  return {
    id: 5,
    conversation_id: 1,
    message_id: 11,
    kind: "reprocess",
    document_id: 7,
    document_name: "artigo.pdf",
    project_id: 1,
    engine: "docling",
    reason: "O texto extraído parece incompleto.",
    status: "pending",
    failure: null,
    job: null,
    created_at: "2026-12-08T11:00:00+00:00",
    decided_at: null,
    ...extra,
  };
}

function apiError(status: number, code: string, text: string): AppError {
  return { code: "apiError", detail: null, api: { status, code, message: text } };
}

function setup(options: { confirm?: (p: number) => Promise<ActionProposal>; decline?: (p: number) => Promise<ActionProposal> } = {}) {
  const confirm = vi.fn(async (_conversation: number, id: number) =>
    options.confirm ? options.confirm(id) : proposal({ id, status: "confirmed", job: JOB, decided_at: "2026-12-08T12:00:00+00:00" }),
  );
  const decline = vi.fn(async (_conversation: number, id: number) =>
    options.decline ? options.decline(id) : proposal({ id, status: "declined", decided_at: "2026-12-08T12:00:00+00:00" }),
  );
  const client = { proposalConfirm: confirm, proposalDecline: decline } as unknown as ChatClient;
  const store = new ChatStore(client);
  const view = store.views.get(1) ?? new ConversationView(1);
  store.views.set(1, view);
  return { store, view, confirm, decline };
}

function card(base: ActionProposal, extra: Record<string, unknown> = {}, options: Parameters<typeof setup>[0] = {}) {
  const fake = setup(options);
  const root = h.render(ProposalCard, { proposal: base, store: fake.store, view: fake.view, ...extra });
  return { ...fake, root };
}

const q = (root: HTMLElement, selector: string) => root.querySelector<HTMLElement>(selector);

describe("conteúdo do cartão (7.1.1)", () => {
  it("mostra tipo, documento, motor, estado em português e o motivo num bloco rotulado como não validado", () => {
    const { root } = card(proposal());
    expect(q(root, ".proposal-kind")!.textContent).toBe(messages.chatProposalKind_reprocess);
    expect(q(root, ".proposal-document")!.textContent).toBe("artigo.pdf");
    expect(q(root, ".proposal-engine")!.textContent).toBe("docling");
    expect(q(root, ".proposal-state")!.textContent).toBe(messages.chatProposalState_pending);
    expect(q(root, ".proposal-reason-label")!.textContent).toBe("Texto do assistente, não validado");
    expect(q(root, ".proposal-reason-text")!.textContent).toBe("O texto extraído parece incompleto.");
  });

  it("o motivo e o nome do documento são texto simples: HTML do modelo não vira elemento nem recurso", () => {
    const { root } = card(proposal({ reason: '<img src="https://externo.example/x.png"><script>1</script>', document_name: "<b>x</b>.pdf" }));
    expect(root.querySelector("img, script, b, a, iframe")).toBeNull();
    expect(q(root, ".proposal-reason-text")!.textContent).toContain("<img");
    expect(q(root, ".proposal-document")!.textContent).toBe("<b>x</b>.pdf");
  });

  it("tipo e estado que o app não conhece não quebram: texto genérico", () => {
    const { root } = card(proposal({ kind: "outro", status: "novo" }));
    expect(q(root, ".proposal-kind")!.textContent).toBe(messages.chatProposalKindUnknown);
    expect(q(root, ".proposal-state")!.textContent).toBe(messages.chatProposalState_unknown);
    expect(q(root, ".proposal-confirm")).toBeNull();
  });
});

describe("Confirmar e Recusar (7.1.2)", () => {
  it("só `pending` em conversa `full` tem os dois botões, e nada executa sem o clique", () => {
    const pending = card(proposal());
    expect(pending.root.querySelectorAll(".proposal-actions button")).toHaveLength(2);
    expect(pending.confirm).not.toHaveBeenCalled();
    expect(pending.decline).not.toHaveBeenCalled();
    h.teardown();
    h.setup();
    for (const status of ["confirmed", "declined", "failed"]) {
      const { root } = card(proposal({ status }));
      expect(q(root, ".proposal-actions")).toBeNull();
      h.teardown();
      h.setup();
    }
  });

  it("conversa read_only (ou projeto arquivado): sem botão e com a explicação", () => {
    const { root } = card(proposal(), { readOnly: true });
    expect(q(root, ".proposal-actions")).toBeNull();
    expect(q(root, ".proposal-readonly")!.textContent).toBe(messages.chatProposalReadOnly);
  });

  it("confirmar chama a API uma vez, mostra o estado novo e o status do job rotulado com a hora da leitura", async () => {
    const { root, confirm, view } = card(proposal());
    q(root, ".proposal-confirm")!.click();
    await until(() => view.decided[5] !== undefined);
    await tick();
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm).toHaveBeenCalledWith(1, 5);
    expect(q(root, ".proposal-state")!.textContent).toBe(messages.chatProposalState_confirmed);
    expect(q(root, ".proposal-job-status")!.textContent).toBe(messages.statusPending);
    expect(q(root, ".proposal-job-read")!.textContent).toContain(messages.chatProposalJobRead);
    expect(q(root, ".proposal-actions")).toBeNull();
  });

  it("recusar chama só o comando de recusa", async () => {
    const { root, confirm, decline, view } = card(proposal());
    q(root, ".proposal-decline")!.click();
    await until(() => view.decided[5] !== undefined);
    await tick();
    expect(decline).toHaveBeenCalledWith(1, 5);
    expect(confirm).not.toHaveBeenCalled();
    expect(q(root, ".proposal-state")!.textContent).toBe(messages.chatProposalState_declined);
    expect(q(root, ".proposal-job")).toBeNull();
  });

  it("clique repetido durante a decisão é ignorado: uma chamada só (SC-010)", async () => {
    let release!: (value: ActionProposal) => void;
    const waiting = new Promise<ActionProposal>((resolve) => (release = resolve));
    const { root, confirm, store, view } = card(proposal(), {}, { confirm: () => waiting });
    q(root, ".proposal-confirm")!.click();
    await tick();
    expect(q(root, ".proposal-confirm") as HTMLButtonElement).toHaveProperty("disabled", true);
    q(root, ".proposal-confirm")!.click();
    await store.decideProposal(1, 5, "confirm");
    expect(confirm).toHaveBeenCalledTimes(1);
    release(proposal({ status: "confirmed", job: JOB }));
    await until(() => view.decided[5] !== undefined);
    expect(confirm).toHaveBeenCalledTimes(1);
  });

  it("proposta já decidida em outro lugar (409): mostra a mensagem da API e mantém o cartão como estava", async () => {
    const { root, view } = card(proposal(), {}, {
      confirm: async () => {
        throw apiError(409, "invalid_transition", "Esta proposta já foi recusada.");
      },
    });
    q(root, ".proposal-confirm")!.click();
    await until(() => view.proposalErrors[5] !== undefined);
    await tick();
    expect(q(root, ".proposal-error")!.textContent).toBe("Esta proposta já foi recusada.");
    expect(q(root, ".proposal-confirm")).not.toBeNull();
  });
});

describe("falha e anúncios (7.1.3)", () => {
  it("proposta `failed` mostra failure.message em português", () => {
    const { root } = card(proposal({ status: "failed", failure: { code: "active_job_exists", message: "Já existe um job ativo para este documento." } }));
    expect(q(root, ".proposal-state")!.textContent).toBe(messages.chatProposalState_failed);
    expect(q(root, ".proposal-failure")!.textContent).toContain("Já existe um job ativo para este documento.");
  });

  it("a mudança de estado é anunciada uma vez na região aria-live, sem anunciar de novo ao trocar de conversa", async () => {
    const { store, view } = setup();
    const announcer = h.render(ChatAnnouncer, { view });
    await tick();
    const region = () => announcer.querySelector("[role=status]")!.textContent;
    expect(region()).toBe("");
    await store.decideProposal(1, 5, "confirm");
    await tick();
    expect(region()).toBe(messages.chatProposalAnnounce_confirmed);
    await store.decideProposal(1, 6, "decline");
    await tick();
    expect(region()).toBe(messages.chatProposalAnnounce_declined);
  });
});

describe("status do job sem polling e ida ao processamento (7.2)", () => {
  it("o status vem da proposta da mensagem e é rotulado com a hora da última leitura da conversa", () => {
    const fake = setup();
    fake.view.readAt = "2026-12-08T15:04:05+00:00";
    const root = h.render(ProposalCard, { proposal: proposal({ status: "confirmed", job: { ...JOB, status: "running" } }), store: fake.store, view: fake.view });
    expect(q(root, ".proposal-job-status")!.textContent).toBe(messages.statusRunning);
    expect(q(root, ".proposal-job-read")!.textContent).toMatch(/status lido às \d{2}:\d{2}:\d{2}/);
  });

  it("job falho mostra o resumo do erro", () => {
    const { root } = card(proposal({ status: "confirmed", job: { ...JOB, status: "failed", error_summary: "A fila estava fora do ar." } }));
    expect(q(root, ".proposal-job-status")!.textContent).toBe(messages.statusFailed);
    expect(q(root, ".proposal-job")!.textContent).toContain("A fila estava fora do ar.");
  });

  it("não há polling nem assinatura de eventos por causa do cartão", async () => {
    vi.useFakeTimers();
    const setIntervalSpy = vi.spyOn(globalThis, "setInterval");
    const setTimeoutSpy = vi.spyOn(globalThis, "setTimeout");
    try {
      const { root } = card(proposal({ status: "confirmed", job: { ...JOB, status: "running" } }));
      await vi.advanceTimersByTimeAsync(120_000);
      expect(setIntervalSpy).not.toHaveBeenCalled();
      expect(setTimeoutSpy).not.toHaveBeenCalled();
      expect(q(root, ".proposal-job-status")!.textContent).toBe(messages.statusRunning);
    } finally {
      // Primeiro os espiões (restauram o `setTimeout` falso que embrulharam), depois os temporizadores reais.
      vi.restoreAllMocks();
      vi.useRealTimers();
    }
    const sources = import.meta.glob("../src/components/ProposalCard.svelte", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
    const source = Object.values(sources).join("\n");
    expect(source).not.toMatch(/setInterval|setTimeout|EventSource|requestAnimationFrame|\blisten\(|subscribe|\$effect/);
  });

  it("'Abrir o processamento' leva ao projeto e ao documento da proposta", () => {
    const onOpenProcessing = vi.fn();
    const { root } = card(proposal({ status: "confirmed", job: JOB, project_id: 3, document_id: 9 }), { onOpenProcessing });
    q(root, ".proposal-open")!.click();
    expect(onOpenProcessing).toHaveBeenCalledWith(3, 9);
  });

  it("sem job (recusada) não há atalho ao processamento", () => {
    const { root } = card(proposal({ status: "declined" }), { onOpenProcessing: vi.fn() });
    expect(q(root, ".proposal-open")).toBeNull();
  });

  it("o painel de processamento fica no store e o pedido do assistente é guardado até o projeto carregar", () => {
    const projects = new ProjectsStore({ discardSelection: async () => undefined });
    expect(projects.panelOpen).toBe(false);
    projects.requestProcessing(9);
    expect(projects.panelOpen).toBe(true);
    expect(projects.focusDocumentId).toBe(9);
    projects.open({ id: 1 } as never);
    expect(projects.panelOpen).toBe(false);
    expect(projects.focusDocumentId).toBeNull();
  });
});

describe("integração com a mensagem", () => {
  it("MessageView mostra um cartão por proposta da mensagem e respeita read_only", () => {
    const fake = setup();
    const base = fixtures.assistantMessage as unknown as Message;
    const message: Message = { ...base, proposals: [proposal({ id: 5 }), proposal({ id: 6, status: "declined" })] };
    const root = h.render(MessageView, { message, store: fake.store, view: fake.view, readOnly: false });
    expect(root.querySelectorAll(".proposal-card")).toHaveLength(2);
    expect(root.querySelectorAll(".proposal-confirm")).toHaveLength(1);
    h.teardown();
    h.setup();
    const readOnly = h.render(MessageView, { message, store: fake.store, view: fake.view, readOnly: true });
    expect(readOnly.querySelectorAll(".proposal-confirm")).toHaveLength(0);
  });

  it("MessageView mostra o cartão da proposta durante a geração, antes de message_final", () => {
    const fake = setup();
    const live = { text: "Posso converter.", tool_round: null, proposals: [proposal({ id: 7 })] };
    const root = h.render(MessageView, { live, store: fake.store, view: fake.view, readOnly: false });
    expect(root.querySelector(".message-assistant")!.getAttribute("data-status")).toBe("generating");
    expect(root.querySelectorAll(".proposal-card")).toHaveLength(1);
    expect(root.querySelectorAll(".proposal-confirm")).toHaveLength(1);
  });
});

describe("tarefa 12.1.1: a MessageList monta o cartão da proposta ao vivo (FR-030)", () => {
  it("com view.live.proposals, o cartão aparece pela MessageList antes de message_final e com botões", async () => {
    const fake = setup();
    fake.view.live = { message_id: 11, text: "Posso converter.", tool_round: null, proposals: [proposal({ id: 7 })] } as never;
    const root = h.render(MessageList, { store: fake.store, view: fake.view });
    await tick();
    expect(root.querySelector(".message-assistant")!.getAttribute("data-status")).toBe("generating");
    expect(root.querySelectorAll(".proposal-card")).toHaveLength(1);
    expect(root.querySelectorAll(".proposal-confirm")).toHaveLength(1);
  });

  it("conversa read_only: o cartão ao vivo aparece sem botões", async () => {
    const fake = setup();
    fake.view.readOnly = true;
    fake.view.live = { message_id: 11, text: "", tool_round: null, proposals: [proposal({ id: 7 })] } as never;
    const root = h.render(MessageList, { store: fake.store, view: fake.view });
    await tick();
    expect(root.querySelectorAll(".proposal-card")).toHaveLength(1);
    expect(root.querySelectorAll(".proposal-confirm")).toHaveLength(0);
  });
});

describe("tarefa 11.2.1: reabrir a conversa relê o job da proposta decidida (FR-032)", () => {
  const confirmed = (jobStatus: string) => proposal({ status: "confirmed", job: { ...JOB, status: jobStatus }, decided_at: "2026-12-08T12:00:00+00:00" });

  function reopenable(serverJobStatus: { current: string }) {
    const base = fixtures.assistantMessage as unknown as Message;
    const conversationMessages = vi.fn(async () => ({ messages: [{ ...base, id: 11, conversation_id: 1, proposals: [confirmed(serverJobStatus.current)] }] }));
    const client = { conversationMessages, conversationGet: vi.fn(), chatSend: vi.fn(), chatStop: vi.fn() } as unknown as ChatClient;
    return { store: new ChatStore(client), conversationMessages };
  }

  it("a proposta relida, com o job atual, prevalece sobre a decisão feita antes neste app, sem polling", async () => {
    const server = { current: "pending" };
    const { store, conversationMessages } = reopenable(server);
    store.select(1);
    await until(() => store.view(1).loaded);
    const view = store.view(1);
    // a decisão deste app: confirmada, job `pending`, lida há um tempo
    view.decided = { 5: { proposal: confirmed("pending"), readAt: "2026-12-08T12:00:00+00:00" } };
    const root = h.render(MessageView, { message: view.messages[0]!, store, view, readOnly: false });
    await tick();
    expect(q(root, ".proposal-job-status")!.textContent).toBe(messages.statusPending);
    expect(conversationMessages).toHaveBeenCalledTimes(1);
    // o job termina fora do app; a pessoa troca de conversa e volta
    server.current = "succeeded";
    store.select(2);
    store.select(1);
    await until(() => view.decided[5] === undefined);
    await tick();
    expect(view.messages[0]!.proposals![0]!.job!.status).toBe("succeeded");
    h.teardown();
    h.setup();
    const reopened = h.render(MessageView, { message: view.messages[0]!, store, view, readOnly: false });
    await tick();
    expect(q(reopened, ".proposal-job-status")!.textContent).toBe(messages.statusSucceeded);
    // uma releitura só ao reabrir: nada de polling
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(conversationMessages.mock.calls.filter(([id]) => id === 1)).toHaveLength(2);
  });

  it("decisão feita depois do início da leitura, ou ainda em andamento, não é descartada", async () => {
    const { store } = reopenable({ current: "pending" });
    store.select(1);
    await until(() => store.view(1).loaded);
    const view = store.view(1);
    view.decided = { 5: { proposal: confirmed("pending"), readAt: new Date(Date.now() + 60_000).toISOString() } };
    await store.refresh(1, { full: true });
    expect(view.decided[5]).toBeDefined();
    view.decided = { 5: { proposal: confirmed("pending"), readAt: "2026-12-08T12:00:00+00:00" } };
    view.proposalBusy = [5];
    await store.refresh(1, { full: true });
    expect(view.decided[5]).toBeDefined();
  });
});
