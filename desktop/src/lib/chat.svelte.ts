// Store do assistente do acervo (feature desktop-chat; data-model.md, Parte 2; research Decision 5, 10, 13 e 15).
// Estado SÓ em memória, por conversa: conversa selecionada, rascunho, rolagem, `phase`, mensagem ao vivo e último
// erro. Os callbacks do `Channel` de `chat_send` escrevem aqui (nunca em componente), então a geração continua quando
// a aba ou a conversa mudam (FR-002, FR-003, FR-012) e a barra de status lê `anyGenerating`. O texto acumulado dos
// `text_delta` é agrupado por quadro de animação (um lote por quadro, Decision 10) sem mudar a ordem recebida: qualquer
// evento que não seja `text_delta` descarrega antes o que está retido. O estado definitivo de uma resposta é sempre o
// da `Message` de `message_final` (FR-014); depois de `transport_lost` o app relê `GET .../messages` e mostra a
// mensagem como a API a gravou, mantendo o texto parcial até a releitura chegar (decisão 1.3.4).

import { SvelteMap } from "svelte/reactivity";
import * as chatApi from "./chat";
import { messages } from "./messages";
import {
  CHAT_PAGE_SIZE,
  chatErrorMessage,
  isChatNotFound,
  isProjectArchived,
  type ActionProposal,
  type CancelResult,
  type ChatEvent,
  type ChatSendEnd,
  type Conversation,
  type Message,
  type MessageList,
  toChatError,
} from "./chat";
import { asAppError, browserScheduler, type Scheduler } from "./processing.svelte";
import type { AppError } from "./types";

/** Fase de uma conversa (data-model.md, "State transitions"). */
export type ChatPhase = "idle" | "sending" | "streaming" | "finishing" | "error";

/** Recorte de `chat.ts` que o store usa (permite um cliente falso nos testes). */
export interface ChatClient {
  conversationMessages(conversationId: number, options?: { limit?: number; offset?: number }): Promise<MessageList>;
  conversationGet(conversationId: number): Promise<Conversation>;
  chatSend(conversationId: number, content: string, onEvent: (event: ChatEvent) => void): Promise<ChatSendEnd>;
  chatStop(conversationId: number): Promise<CancelResult>;
  /** Decisão de proposta (7.1); a API é idempotente. Opcionais para os clientes falsos que não as usam. */
  proposalConfirm?(conversationId: number, proposalId: number): Promise<ActionProposal>;
  proposalDecline?(conversationId: number, proposalId: number): Promise<ActionProposal>;
}

/** Proposta como a API a devolveu na última decisão, com o momento dessa leitura (7.2.1). */
export interface DecidedProposal {
  proposal: ActionProposal;
  /** Instante ISO da leitura que trouxe esta representação. */
  readAt: string;
}

/** Mensagem do assistente em geração (data-model.md, `LiveMessage`). */
export interface LiveMessage {
  message_id: number;
  /** Concatenação dos `text_delta` na ordem recebida (FR-010). */
  text: string;
  /** Última rodada de ferramenta vista; some em `message_final` (FR-011). */
  tool_round: number | null;
  proposals: ActionProposal[];
  provider: string;
  model: string;
  user_message_id: number;
}

/** Pergunta enviada que ainda não voltou da API como `Message`; some quando a releitura a traz. */
export interface PendingQuestion {
  text: string;
  /** `null` até `message_started`. */
  userMessageId: number | null;
}

/** Resultado de `send`: o erro (se houve) também fica em `view.lastError`. */
export type SendOutcome = { ok: true } | { ok: false; error: AppError };

/** Distância máxima (px) do fim do conteúdo em que a rolagem acompanha o streaming (Decision 13). */
export const FOLLOW_THRESHOLD_PX = 24;

/** Junta duas listas de mensagens por `id` (a de `incoming` prevalece) e ordena por `id` crescente. */
export function mergeMessages(existing: readonly Message[], incoming: readonly Message[]): Message[] {
  const byId = new Map<number, Message>();
  for (const message of existing) byId.set(message.id, message);
  for (const message of incoming) byId.set(message.id, message);
  return [...byId.values()].sort((a, b) => a.id - b.id);
}

/** `candidate` tem `updated_at` estritamente anterior ao de `current` (instante não legível: não é mais antiga). */
export function isOlderConversation(candidate: Conversation, current: Conversation | null): boolean {
  if (current === null) return false;
  const delta = Date.parse(candidate.updated_at) - Date.parse(current.updated_at);
  return !Number.isNaN(delta) && delta < 0;
}

/** Estado de uma conversa. Os campos reativos são lidos pelos componentes; a lógica fica no `ChatStore`. */
export class ConversationView {
  conversation = $state.raw<Conversation | null>(null);
  /** Todas as mensagens lidas, por `id` crescente; a tela mostra só as últimas `visibleCount`. */
  messages = $state.raw<Message[]>([]);
  draft = $state("");
  scrollTop = $state(0);
  /** A rolagem acompanha o fim enquanto a pessoa está no fim (Decision 13). */
  follow = $state(true);
  phase = $state<ChatPhase>("idle");
  live = $state<LiveMessage | null>(null);
  pending = $state<PendingQuestion | null>(null);
  lastError = $state<AppError | null>(null);
  /** O fluxo acabou sem `message_final`: o texto parcial fica visível até a releitura chegar (decisão 1.3.4). */
  connectionLost = $state(false);
  /** A releitura falhou ou veio incompleta: oferece "Tentar atualizar". */
  needsRefresh = $state(false);
  loaded = $state(false);
  loading = $state(false);
  loadError = $state<AppError | null>(null);
  visibleCount = $state(CHAT_PAGE_SIZE);
  stopping = $state(false);
  /** Projeto arquivado (409 `project_archived`): a conversa fica só para leitura. */
  readOnly = $state(false);
  /** Instante ISO da última leitura das mensagens (rotula o status do job das propostas, 7.2.1). */
  readAt = $state<string | null>(null);
  /** Última representação conhecida de cada proposta decidida neste app, por `id` (prevalece sobre a da mensagem). */
  decided = $state.raw<Record<number, DecidedProposal>>({});
  /** Propostas com decisão em andamento: cliques repetidos são ignorados. */
  proposalBusy = $state.raw<readonly number[]>([]);
  /** Falha da última decisão, por `id` da proposta (texto já em português). */
  proposalErrors = $state.raw<Record<number, string>>({});
  /** Texto para a região `aria-live` quando o estado de uma proposta muda (decisão 1.5.5); `serial` força o anúncio. */
  proposalAnnouncement = $state.raw<{ phrase: string; serial: number } | null>(null);

  /** Texto de `text_delta` retido até o próximo quadro. */
  bufferedText = "";
  /** Marca cada envio: callbacks de um envio antigo não escrevem no seguinte. */
  sendSerial = 0;
  loadSerial = 0;

  constructor(readonly id: number) {}

  get generating(): boolean {
    return this.phase === "sending" || this.phase === "streaming";
  }

  get visibleMessages(): Message[] {
    return this.messages.length <= this.visibleCount ? this.messages : this.messages.slice(-this.visibleCount);
  }

  get hiddenCount(): number {
    return Math.max(0, this.messages.length - this.visibleCount);
  }
}

/** Documento aberto no painel de PDF ao lado da conversa (US2.4; decisões 1.2.1 e 1.1.5). Só um por vez. */
export interface PdfTarget {
  documentId: number;
  documentName: string;
  /** Página pedida pela citação; `null` para `unknown` ou intervalo sem início (abre na primeira). */
  page: number | null;
  /** Trecho citado, mostrado ao lado do painel. */
  passageText: string;
  /** Conversa em que o cartão foi acionado. */
  conversationId: number;
  /** Cada abertura recebe um número novo: reabrir o mesmo cartão reposiciona o painel. */
  serial: number;
}

export class ChatStore {
  selectedId = $state<number | null>(null);
  /** Painel de PDF aberto (ou `null`); sobrevive à troca de aba como o resto do estado do chat. */
  pdf = $state.raw<PdfTarget | null>(null);
  private pdfSerial = 0;
  /** A conversa selecionada não existe mais (404): a tela mostra `chatConversationGone` e some ao dispensar. */
  goneNotice = $state(false);
  readonly views = new SvelteMap<number, ConversationView>();

  private frameScheduled = false;
  /** Avisado quando uma conversa some por 404 (a lista de conversas a tira da tela). */
  onGone: ((id: number) => void) | null = null;
  /** Avisado quando o cabeçalho de uma conversa é relido (custo, `updated_at`, `generating`): a lista acompanha. */
  onConversationRefreshed: ((conversation: Conversation) => void) | null = null;

  constructor(
    private readonly client: ChatClient = chatApi,
    private readonly scheduler: Scheduler = browserScheduler,
  ) {}

  /** A conversa selecionada, se houver. */
  get selected(): ConversationView | null {
    return this.selectedId === null ? null : (this.views.get(this.selectedId) ?? null);
  }

  /** Há resposta sendo gerada em alguma conversa (barra de status, FR-003). */
  get anyGenerating(): boolean {
    for (const view of this.views.values()) if (view.generating) return true;
    return false;
  }

  get generatingCount(): number {
    let count = 0;
    for (const view of this.views.values()) if (view.generating) count += 1;
    return count;
  }

  /** O estado da conversa; cria o vazio na primeira vez. */
  view(id: number): ConversationView {
    let view = this.views.get(id);
    if (view === undefined) {
      view = new ConversationView(id);
      this.views.set(id, view);
    }
    return view;
  }

  /**
   * Seleciona a conversa e lê as mensagens: na primeira vez ou se a última releitura falhou; numa conversa já carregada
   * e sem geração local, relê tudo para trazer o estado atual das propostas e do `job` (FR-032), sem polling. A conversa
   * recebida (da lista) não substitui a que a view já tem quando esta é mais recente (`updated_at`).
   */
  select(id: number, conversation?: Conversation): void {
    const view = this.view(id);
    if (conversation && !isOlderConversation(conversation, view.conversation)) view.conversation = conversation;
    this.selectedId = id;
    this.goneNotice = false;
    this.reconcilePdf();
    if (!view.loaded || view.needsRefresh) void this.refresh(id);
    else if (!view.generating && !view.loading) void this.refresh(id, { full: true });
  }

  deselect(): void {
    this.selectedId = null;
    this.pdf = null;
  }

  /** Abre (ou troca) o documento do painel: um só painel, sem acumular. */
  openPdf(target: Omit<PdfTarget, "serial">): void {
    this.pdfSerial += 1;
    this.pdf = { ...target, serial: this.pdfSerial };
  }

  /** Fechar o painel nunca cancela uma geração (FR-012). */
  closePdf(): void {
    this.pdf = null;
  }

  /**
   * Decisão 1.2.1: o painel só permanece se o documento aberto é citado (`annotations.citations[].passage`) nas mensagens
   * da conversa visível. Sem conversa visível, fecha. Com as mensagens ainda sem carregar, mantém e reavalia ao carregar.
   */
  reconcilePdf(): void {
    const open = this.pdf;
    if (open === null) return;
    const view = this.selected;
    if (view === null) {
      this.pdf = null;
      return;
    }
    if (view.id === open.conversationId) return;
    if (!view.loaded) return;
    const cited = view.messages.some((message) =>
      (message.annotations?.citations ?? []).some((citation) => citation.passage?.document_id === open.documentId),
    );
    if (!cited) this.pdf = null;
  }

  dismissGone(): void {
    this.goneNotice = false;
  }

  /** Esquece a conversa (apagada aqui ou fora do app). A geração local dela, se houver, deixa de escrever. */
  forget(id: number): void {
    const view = this.views.get(id);
    if (view !== undefined) {
      view.sendSerial += 1;
      view.loadSerial += 1;
      view.bufferedText = "";
    }
    this.views.delete(id);
    if (this.selectedId === id) this.selectedId = null;
    this.reconcilePdf();
  }

  /** Reage a um 404 da API: tira a conversa do store e avisa (decisão 1.3.3). */
  private gone(id: number): void {
    const wasSelected = this.selectedId === id;
    this.forget(id);
    if (wasSelected) this.goneNotice = true;
    this.onGone?.(id);
  }

  // ---- Propostas de ação (7.1) ----

  /**
   * Confirma ou recusa uma proposta, só depois de ação explícita da pessoa. Uma decisão em andamento da mesma proposta
   * ignora novos cliques; a API também é idempotente. O estado devolvido substitui o da mensagem e é anunciado.
   */
  async decideProposal(id: number, proposalId: number, action: "confirm" | "decline"): Promise<SendOutcome> {
    const view = this.views.get(id);
    const call = action === "confirm" ? this.client.proposalConfirm : this.client.proposalDecline;
    if (view === undefined || call === undefined) return { ok: false, error: { code: "io", detail: null } };
    if (view.proposalBusy.includes(proposalId)) return { ok: true };
    view.proposalBusy = [...view.proposalBusy, proposalId];
    const { [proposalId]: _dropped, ...otherErrors } = view.proposalErrors;
    view.proposalErrors = otherErrors;
    try {
      const proposal = await call.call(this.client, id, proposalId);
      view.decided = { ...view.decided, [proposalId]: { proposal, readAt: new Date().toISOString() } };
      const phrase =
        proposal.status === "confirmed"
          ? messages.chatProposalAnnounce_confirmed
          : proposal.status === "declined"
            ? messages.chatProposalAnnounce_declined
            : proposal.status === "failed"
              ? messages.chatProposalAnnounce_failed
              : messages.chatProposalAnnounceError;
      view.proposalAnnouncement = { phrase, serial: (view.proposalAnnouncement?.serial ?? 0) + 1 };
      return { ok: true };
    } catch (raw) {
      const error = toChatError(raw);
      view.proposalErrors = { ...view.proposalErrors, [proposalId]: chatErrorMessage(error) };
      view.proposalAnnouncement = { phrase: messages.chatProposalAnnounceError, serial: (view.proposalAnnouncement?.serial ?? 0) + 1 };
      return { ok: false, error };
    } finally {
      view.proposalBusy = view.proposalBusy.filter((candidate) => candidate !== proposalId);
    }
  }

  // ---- Leitura de mensagens ----

  /** Páginas de `CHAT_PAGE_SIZE` a partir de `offset` até uma página curta (a API não informa total, Decision 13). */
  private async fetchFrom(id: number, offset: number): Promise<Message[]> {
    const out: Message[] = [];
    let next = offset;
    for (;;) {
      const page = await this.client.conversationMessages(id, { limit: CHAT_PAGE_SIZE, offset: next });
      out.push(...page.messages);
      if (page.messages.length < CHAT_PAGE_SIZE) return out;
      next += page.messages.length;
    }
  }

  /**
   * Relê as mensagens: tudo na primeira vez (ou com `full`); depois só a cauda (a partir da última já lida, para pegar a mudança de
   * `status` dela). Devolve `true` se leu. 404 remove a conversa; outro erro fica em `loadError` e `needsRefresh`.
   */
  async refresh(id: number, options: { full?: boolean } = {}): Promise<boolean> {
    const view = this.views.get(id);
    if (view === undefined) return false;
    const serial = (view.loadSerial += 1);
    view.loading = true;
    const startedAt = Date.now();
    const offset = view.loaded && !options.full ? Math.max(0, view.messages.length - 1) : 0;
    try {
      const fetched = await this.fetchFrom(id, offset);
      if (view.loadSerial !== serial || this.views.get(id) !== view) return false;
      view.messages = mergeMessages(view.messages, fetched);
      this.dropStaleDecisions(view, fetched, startedAt);
      view.loaded = true;
      view.readAt = new Date().toISOString();
      view.loadError = null;
      view.needsRefresh = false;
      this.dropAnsweredPending(view);
      this.settleAfterLoss(view);
      this.reconcilePdf();
      return true;
    } catch (raw) {
      if (view.loadSerial !== serial || this.views.get(id) !== view) return false;
      const error = asAppError(raw);
      if (isChatNotFound(error)) {
        this.gone(id);
        return false;
      }
      view.loadError = error;
      view.needsRefresh = true;
      return false;
    } finally {
      if (view.loadSerial === serial) view.loading = false;
    }
  }

  /**
   * A proposta relida prevalece sobre a última decisão feita neste app: o `job` dela é o estado atual (FR-032). Só
   * descarta a decisão anterior ao início da leitura e sem nova decisão em andamento.
   */
  private dropStaleDecisions(view: ConversationView, fetched: readonly Message[], startedAt: number): void {
    let next: Record<number, DecidedProposal> | null = null;
    for (const message of fetched) {
      for (const proposal of message.proposals ?? []) {
        const known = (next ?? view.decided)[proposal.id];
        if (known === undefined || view.proposalBusy.includes(proposal.id)) continue;
        if (Date.parse(known.readAt) > startedAt) continue;
        next = { ...(next ?? view.decided) };
        delete next[proposal.id];
      }
    }
    if (next !== null) view.decided = next;
  }

  /**
   * "Tentar atualizar": relê as mensagens e, se leu, o cabeçalho (custo, `generating`, ordem na lista), como depois de
   * `message_final` (FR-004, FR-020). Uma releitura que falha não mexe na conversa.
   */
  async retry(id: number): Promise<boolean> {
    const ok = await this.refresh(id);
    if (ok) await this.refreshConversation(id);
    return ok;
  }

  /** Atualiza o cabeçalho da conversa (custo, `generating`, título); falha silenciosa fora do 404. */
  async refreshConversation(id: number): Promise<void> {
    const view = this.views.get(id);
    if (view === undefined) return;
    try {
      const conversation = await this.client.conversationGet(id);
      if (this.views.get(id) === view) {
        view.conversation = conversation;
        this.onConversationRefreshed?.(conversation);
      }
    } catch (raw) {
      if (isChatNotFound(asAppError(raw))) this.gone(id);
    }
  }

  /** Mostra mais 100 mensagens já lidas, sem nova requisição (Decision 13). */
  showEarlier(id: number): void {
    const view = this.views.get(id);
    if (view !== undefined) view.visibleCount += CHAT_PAGE_SIZE;
  }

  /**
   * Depois de `transport_lost`, a releitura que traz a resposta gravada (a do `live`, já fora de `generating`) troca o
   * texto parcial pela mensagem da API e encerra o estado de conexão perdida (decisão 1.3.4), inclusive quando a pessoa
   * aciona "Tentar atualizar".
   */
  private settleAfterLoss(view: ConversationView): void {
    if (view.live === null || !(view.connectionLost || view.phase === "error" || view.phase === "finishing")) return;
    const stored = view.messages.find((m) => m.id === view.live!.message_id);
    if (stored === undefined || stored.status === "generating") return;
    view.live = null;
    view.phase = "idle";
    view.connectionLost = false;
    view.needsRefresh = false;
    view.stopping = false;
  }

  private dropAnsweredPending(view: ConversationView): void {
    const pending = view.pending;
    if (pending !== null && pending.userMessageId !== null && view.messages.some((m) => m.id === pending.userMessageId)) {
      view.pending = null;
    }
  }

  // ---- Envio e parada ----

  /**
   * Envia a pergunta. A validação do FR-009 é do campo de pergunta (antes de chamar); aqui só se recusa um segundo
   * envio na mesma conversa. O rascunho só é apagado quando a API aceita (`message_started`) e é mantido em qualquer
   * erro (FR-045).
   */
  async send(id: number, content: string): Promise<SendOutcome> {
    const view = this.view(id);
    if (view.generating || view.phase === "finishing") {
      const error: AppError = { code: "conversationBusy", detail: null };
      view.lastError = error;
      return { ok: false, error };
    }
    const serial = (view.sendSerial += 1);
    view.phase = "sending";
    view.lastError = null;
    view.connectionLost = false;
    view.live = null;
    view.bufferedText = "";
    view.pending = { text: content, userMessageId: null };
    view.follow = true;
    const onEvent = (event: ChatEvent): void => {
      if (view.sendSerial === serial) this.apply(view, event, content);
    };
    let end: ChatSendEnd;
    try {
      end = await this.client.chatSend(id, content, onEvent);
    } catch (raw) {
      if (view.sendSerial !== serial) return { ok: false, error: asAppError(raw) };
      return { ok: false, error: await this.failed(view, asAppError(raw)) };
    }
    // `phase` mudou pelos callbacks durante o `await`: relê o valor atual, sem o estreitamento do TypeScript.
    const phase = this.phaseOf(view);
    if (view.sendSerial === serial && !end.final_received && phase !== "idle" && phase !== "finishing") {
      // O núcleo já emite `transport_lost` antes de resolver; isto cobre um fim sem o evento.
      await this.lost(view);
    }
    return { ok: true };
  }

  private phaseOf(view: ConversationView): ChatPhase {
    return view.phase;
  }

  /** Pede a parada da geração (`POST .../cancel`); a mensagem resultante chega em `message_final` como interrompida. */
  async stop(id: number): Promise<void> {
    const view = this.views.get(id);
    if (view === undefined || !view.generating || view.stopping) return;
    view.stopping = true;
    try {
      await this.client.chatStop(id);
    } catch (raw) {
      const error = asAppError(raw);
      if (isChatNotFound(error)) this.gone(id);
      else view.lastError = error;
    } finally {
      view.stopping = false;
    }
  }

  // ---- Eventos do canal ----

  private apply(view: ConversationView, event: ChatEvent, content: string): void {
    if (event.kind === "text_delta") {
      if (view.live === null || view.live.message_id !== event.message_id) return;
      view.bufferedText += event.text;
      this.scheduleFlush();
      return;
    }
    this.flush(view);
    switch (event.kind) {
      case "message_started":
        view.live = {
          message_id: event.message_id,
          text: "",
          tool_round: null,
          proposals: [],
          provider: event.provider,
          model: event.model,
          user_message_id: event.user_message_id,
        };
        if (view.pending !== null) view.pending.userMessageId = event.user_message_id;
        view.phase = "streaming";
        if (view.draft.trim() === content.trim()) view.draft = "";
        break;
      case "tool_round":
        if (view.live !== null && view.live.message_id === event.message_id) view.live.tool_round = event.round;
        break;
      case "proposal_created":
        if (view.live !== null && !view.live.proposals.some((p) => p.id === event.proposal.id)) {
          view.live.proposals = [...view.live.proposals, event.proposal];
        }
        break;
      case "message_final":
        view.messages = mergeMessages(view.messages, [event.message]);
        view.live = null;
        view.phase = "idle";
        view.lastError = null;
        view.connectionLost = false;
        view.needsRefresh = false;
        view.stopping = false;
        // A pergunta do usuário vem da releitura da cauda; até lá `pending` a mostra.
        void this.refresh(view.id).then(() => void this.refreshConversation(view.id));
        break;
      case "transport_lost":
        void this.lost(view);
        break;
    }
  }

  /** Acrescenta o texto retido ao `live` (um lote por quadro de animação). */
  private flush(view: ConversationView): void {
    if (view.bufferedText === "") return;
    if (view.live !== null) view.live.text += view.bufferedText;
    view.bufferedText = "";
  }

  private scheduleFlush(): void {
    if (this.frameScheduled) return;
    this.frameScheduled = true;
    this.scheduler.frame(() => {
      this.frameScheduled = false;
      for (const view of this.views.values()) this.flush(view);
    });
  }

  /** O fluxo acabou sem `message_final`: mantém o parcial, relê a cauda e mostra a mensagem como a API a gravou. */
  private async lost(view: ConversationView): Promise<void> {
    if (view.connectionLost && view.phase === "finishing") return;
    this.flush(view);
    view.connectionLost = true;
    view.phase = "finishing";
    view.stopping = false;
    const serial = view.sendSerial;
    const ok = await this.refresh(view.id);
    if (view.sendSerial !== serial || this.views.get(view.id) !== view) return;
    // Conexão perdida ou erro de envio: o custo e o indicador de geração da conversa também mudaram no servidor.
    if (ok) void this.refreshConversation(view.id);
    const last = view.messages[view.messages.length - 1];
    const settled = ok && last !== undefined && last.role === "assistant" && last.status !== "generating";
    if (settled) {
      view.live = null;
      view.phase = "idle";
      view.needsRefresh = false;
      view.connectionLost = false;
    } else {
      // Releitura falhou ou a API ainda não gravou o desfecho: parcial visível e "Tentar atualizar".
      view.phase = "error";
      view.needsRefresh = true;
    }
  }

  /** Erro de `chat_send`: mantém o rascunho (FR-045); 404 remove a conversa; 409 de projeto arquivado a deixa só leitura. */
  private async failed(view: ConversationView, error: AppError): Promise<AppError> {
    this.flush(view);
    if (isChatNotFound(error)) {
      this.gone(view.id);
      return error;
    }
    if (isProjectArchived(error)) view.readOnly = true;
    view.lastError = error;
    view.pending = null;
    if (view.live !== null) {
      // Falha depois de o fluxo abrir: o parcial continua visível e a releitura traz o que a API gravou.
      await this.lost(view);
      view.lastError = error;
    } else {
      view.phase = "error";
    }
    return error;
  }

  // ---- Rolagem ----

  /** Guarda a posição e reativa ou pausa o acompanhamento do fim (Decision 13). */
  setScroll(id: number, scrollTop: number, distanceFromEnd: number): void {
    const view = this.views.get(id);
    if (view === undefined) return;
    view.scrollTop = scrollTop;
    view.follow = distanceFromEnd <= FOLLOW_THRESHOLD_PX;
  }

  /** "Ir para o fim": reativa o acompanhamento. */
  followEnd(id: number): void {
    const view = this.views.get(id);
    if (view !== undefined) view.follow = true;
  }

  /** Só para testes: descarta todo o estado. */
  reset(): void {
    for (const view of this.views.values()) view.sendSerial += 1;
    this.views.clear();
    this.selectedId = null;
    this.pdf = null;
    this.goneNotice = false;
  }
}

export const chat = new ChatStore();
