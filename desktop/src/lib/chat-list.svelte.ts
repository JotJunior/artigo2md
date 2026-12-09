// Lista de conversas do assistente (FR-004 a FR-008; tarefa 3.5): leitura paginada, filtro por projeto, criação e
// exclusão. Estado só em memória. A conversa aberta e o texto das gerações vivem no `ChatStore`; aqui fica o que a lista
// precisa. Erros de API voltam em português pela `message` da própria API (FR-044).

import * as api from "./api";
import * as chatApi from "./chat";
import { CHAT_PAGE_SIZE, chatErrorMessage, isChatNotFound, isConversationBusy, isProjectArchived, type Conversation } from "./chat";
import { chat as defaultChat, isOlderConversation, type ChatStore } from "./chat.svelte";
import { checkTitle } from "./chat-format";
import { messages } from "./messages";
import { asAppError } from "./processing.svelte";
import { PROJECT_STATUS_ACTIVE, type ProjectSummary } from "./types";

/** Recorte de `chat.ts` e `api.ts` que a lista usa (permite um cliente falso nos testes). */
export interface ConversationListClient {
  conversationList(options?: { projectId?: number; limit?: number; offset?: number }): Promise<{ conversations: Conversation[] }>;
  conversationCreate(projectId: number | null, title?: string): Promise<Conversation>;
  conversationDrop(conversationId: number): Promise<{ dropped: boolean }>;
  listProjects(includeArchived: boolean): Promise<ProjectSummary[]>;
}

// Delegação tardia: o módulo `api` é resolvido só na chamada (os testes de outras telas o simulam sem `listProjects`).
const defaultClient: ConversationListClient = {
  conversationList: (options) => chatApi.conversationList(options),
  conversationCreate: (projectId, title) => chatApi.conversationCreate(projectId, title),
  conversationDrop: (conversationId) => chatApi.conversationDrop(conversationId),
  listProjects: (includeArchived) => api.listProjects(includeArchived),
};

export type DeleteOutcome = { ok: true } | { ok: false; detail: string; busy: boolean };
export type CreateOutcome = { ok: true; conversation: Conversation } | { ok: false; detail: string };

/** `updated_at` decrescente e, em empate, `id` decrescente (chat-http.md, "GET /v1/conversations"). */
export function sortConversations(items: readonly Conversation[]): Conversation[] {
  return [...items].sort((a, b) => {
    const delta = Date.parse(b.updated_at) - Date.parse(a.updated_at);
    return Number.isNaN(delta) || delta === 0 ? b.id - a.id : delta;
  });
}

export class ConversationListStore {
  items = $state.raw<Conversation[]>([]);
  loading = $state(false);
  loadingMore = $state(false);
  loaded = $state(false);
  /** Mensagem em português da última leitura que falhou. */
  error = $state<string | null>(null);
  /** A última página veio cheia: pode haver mais (a API não informa total). */
  hasMore = $state(false);
  /** Filtro por projeto (FR-006); `null` mostra todas. */
  filterProjectId = $state<number | null>(null);
  /** Todos os projetos, ativos e arquivados: o filtro cobre conversas de projeto arquivado. */
  projects = $state.raw<ProjectSummary[]>([]);
  projectsLoading = $state(false);
  projectsError = $state<string | null>(null);
  /** Aviso depois de apagar (US6.3) ou de a conversa sumir; dispensável. */
  notice = $state<string | null>(null);

  private offset = 0;
  private serial = 0;

  constructor(
    private readonly client: ConversationListClient = defaultClient,
    private readonly chat: ChatStore = defaultChat,
  ) {
    // Uma conversa que o `ChatStore` descobriu inexistente (404) sai da lista (decisão 1.3.3).
    const previous = this.chat.onGone;
    this.chat.onGone = (id) => {
      previous?.(id);
      this.items = this.items.filter((item) => item.id !== id);
    };
    // A conversa relida (custo, `updated_at`, `generating`) atualiza o item da lista e a ordem (FR-004, FR-020).
    const previousRefreshed = this.chat.onConversationRefreshed;
    this.chat.onConversationRefreshed = (conversation) => {
      previousRefreshed?.(conversation);
      this.refreshItem(conversation);
    };
  }

  /** Projetos ativos: só neles se cria conversa (FR-005). */
  get activeProjects(): ProjectSummary[] {
    return this.projects.filter((project) => project.status === PROJECT_STATUS_ACTIVE);
  }

  /** O projeto da conversa está arquivado: a conversa abre só para leitura (US6.6). */
  isArchived(conversation: Conversation): boolean {
    if (conversation.project_id === null) return false;
    const project = this.projects.find((candidate) => candidate.id === conversation.project_id);
    return project !== undefined && project.status !== PROJECT_STATUS_ACTIVE;
  }

  /** Há geração em andamento na conversa (campo da API ou geração local). */
  isGenerating(conversation: Conversation): boolean {
    return conversation.generating || (this.chat.views.get(conversation.id)?.generating ?? false);
  }

  private page(): { projectId?: number; limit: number; offset: number } {
    return {
      ...(this.filterProjectId === null ? {} : { projectId: this.filterProjectId }),
      limit: CHAT_PAGE_SIZE,
      offset: this.offset,
    };
  }

  /** Lê a primeira página (de novo): também serve a "Atualizar" e à troca de filtro. */
  async load(): Promise<void> {
    const serial = ++this.serial;
    this.loading = true;
    this.error = null;
    this.offset = 0;
    try {
      const result = await this.client.conversationList(this.page());
      if (serial !== this.serial) return;
      this.items = sortConversations(result.conversations);
      this.offset = result.conversations.length;
      this.hasMore = result.conversations.length >= CHAT_PAGE_SIZE;
      this.loaded = true;
    } catch (raw) {
      if (serial !== this.serial) return;
      this.error = chatErrorMessage(asAppError(raw));
    } finally {
      if (serial === this.serial) this.loading = false;
    }
  }

  /** Próxima página; deduplica por `id` (a ordem muda quando `updated_at` muda, Decision 13). */
  async loadMore(): Promise<void> {
    if (this.loadingMore || this.loading || !this.hasMore) return;
    const serial = this.serial;
    this.loadingMore = true;
    try {
      const result = await this.client.conversationList(this.page());
      if (serial !== this.serial) return;
      const known = new Set(this.items.map((item) => item.id));
      const fresh = result.conversations.filter((item) => !known.has(item.id));
      this.items = sortConversations([...this.items, ...fresh]);
      this.offset += result.conversations.length;
      this.hasMore = result.conversations.length >= CHAT_PAGE_SIZE;
    } catch (raw) {
      if (serial === this.serial) this.error = chatErrorMessage(asAppError(raw));
    } finally {
      this.loadingMore = false;
    }
  }

  async setFilter(projectId: number | null): Promise<void> {
    this.filterProjectId = projectId;
    await this.load();
  }

  async loadProjects(): Promise<void> {
    this.projectsLoading = true;
    this.projectsError = null;
    try {
      this.projects = await this.client.listProjects(true);
    } catch {
      this.projectsError = messages.chatProjectsError;
    } finally {
      this.projectsLoading = false;
    }
  }

  /**
   * Abre a conversa e recalcula o somente leitura a partir do estado atual do projeto (FR-008): marca se arquivado e
   * libera se não está mais. Projeto desconhecido (lista de projetos indisponível) deixa o estado como está. A lista de
   * projetos é relida em segundo plano, sem mexer nos indicadores de carga da criação de conversa.
   */
  open(conversation: Conversation): void {
    this.chat.select(conversation.id, conversation);
    this.syncReadOnly(conversation);
    void this.refreshProjectsQuietly().then((ok) => {
      if (ok) this.syncReadOnly(conversation);
    });
  }

  private syncReadOnly(conversation: Conversation): void {
    const view = this.chat.views.get(conversation.id);
    if (view === undefined) return;
    if (conversation.project_id === null) {
      view.readOnly = false;
      return;
    }
    const project = this.projects.find((candidate) => candidate.id === conversation.project_id);
    if (project !== undefined) view.readOnly = project.status !== PROJECT_STATUS_ACTIVE;
  }

  private async refreshProjectsQuietly(): Promise<boolean> {
    try {
      this.projects = await this.client.listProjects(true);
      return true;
    } catch {
      return false;
    }
  }

  /** Cria a conversa (sempre `mode = full`, FR-005) e a abre. O título é validado antes de chamar a API. */
  async create(projectId: number | null, rawTitle: string): Promise<CreateOutcome> {
    const checked = checkTitle(rawTitle);
    if (!checked.ok) return { ok: false, detail: checked.detail };
    try {
      const conversation = await this.client.conversationCreate(projectId, checked.title ?? undefined);
      // Aparece na lista só se o filtro atual a inclui.
      if (this.filterProjectId === null || this.filterProjectId === conversation.project_id) {
        this.items = sortConversations([conversation, ...this.items.filter((item) => item.id !== conversation.id)]);
      }
      this.notice = null;
      this.open(conversation);
      return { ok: true, conversation };
    } catch (raw) {
      return { ok: false, detail: chatErrorMessage(asAppError(raw)) };
    }
  }

  /** Apaga uma conversa (FR-007). 409 `conversation_busy`: explica e não apaga; 404: a conversa já não existe. */
  async remove(id: number): Promise<DeleteOutcome> {
    try {
      await this.client.conversationDrop(id);
    } catch (raw) {
      const error = asAppError(raw);
      if (isConversationBusy(error)) return { ok: false, detail: messages.chatDeleteBusy, busy: true };
      if (isChatNotFound(error)) {
        this.drop(id);
        this.notice = messages.chatConversationGone;
        return { ok: true };
      }
      return { ok: false, detail: isProjectArchived(error) ? messages.chatReadOnlyArchived : chatErrorMessage(error), busy: false };
    }
    this.drop(id);
    this.notice = messages.chatDeleted;
    return { ok: true };
  }

  /** Troca o item da lista pela conversa relida e reordena; conversa fora da lista (filtro, página) não entra. */
  private refreshItem(conversation: Conversation): void {
    const current = this.items.find((item) => item.id === conversation.id);
    if (current === undefined || isOlderConversation(conversation, current)) return;
    this.items = sortConversations(this.items.map((item) => (item.id === conversation.id ? conversation : item)));
  }

  private drop(id: number): void {
    this.items = this.items.filter((item) => item.id !== id);
    this.chat.forget(id);
  }

  dismissNotice(): void {
    this.notice = null;
  }

  /** Só para testes. */
  reset(): void {
    this.serial += 1;
    this.items = [];
    this.loading = false;
    this.loadingMore = false;
    this.loaded = false;
    this.error = null;
    this.hasMore = false;
    this.filterProjectId = null;
    this.notice = null;
    this.offset = 0;
  }
}

export const conversations = new ConversationListStore();
