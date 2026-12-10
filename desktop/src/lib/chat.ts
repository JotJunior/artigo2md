// Chamadas dos comandos Tauri do chat do assistente do acervo (feature desktop-chat,
// docs/specs/desktop-chat/contracts/tauri-commands.md). Único módulo da interface que invoca esses comandos.
// As saídas chegam em snake_case, exatamente como as representações de
// docs/specs/chat-engine/contracts/chat-http.md; os argumentos seguem a conversão padrão do Tauri
// (`conversation_id` → `conversationId`). Nenhum comando devolve nem aceita o token do app, e as mensagens de
// erro vêm do catálogo em português ou da `message` pt-BR da API (nunca HTML).

import { Channel, invoke } from "@tauri-apps/api/core";
import { toAssistantError } from "./assistant";
import { errorMessage, messages } from "./messages";
import type { AppError } from "./types";

// ---- Representações da API (chat-http.md, "Representações"; serializador `api/chat/serialize.py`) ----

export interface ConversationCost {
  /** Decimal em texto; soma só as mensagens `computed`. */
  computed_usd: string;
  computed_messages: number;
  local_zero_messages: number;
  unknown_messages: number;
  unavailable_messages: number;
}

/** `project_id` e `project_name` nulos = escopo "todos os projetos". */
export interface Conversation {
  id: number;
  project_id: number | null;
  project_name: string | null;
  title: string;
  mode: string;
  created_at: string;
  updated_at: string;
  generating: boolean;
  cost: ConversationCost;
  /** Token do gateway que originou a conversa; `null` = conversa do app (`chat-http.md`, emenda de `chat-gateway`). */
  gateway_token_id: number | null;
}

export interface ChatErrorInfo {
  code: string | null;
  message: string;
}

export interface MessageNotice {
  code: string;
  message: string;
}

export interface TokenUsage {
  completeness: string;
  input_tokens?: number | null;
  output_tokens?: number | null;
  cache_read_input_tokens?: number | null;
  cache_creation_input_tokens?: number | null;
  cache_creation_5m_tokens?: number | null;
  cache_creation_1h_tokens?: number | null;
  service_tier?: string | null;
  speed?: string | null;
  inference_geo?: string | null;
}

export interface CostLine {
  category: string;
  tokens: number;
  usd_per_mtok: string;
  amount_usd: string;
}

export interface MessageCost {
  status: string;
  amount_usd?: string | null;
  breakdown?: CostLine[];
  price_source_url?: string | null;
  price_recorded_on?: string | null;
  price_tier?: string | null;
}

export interface MessageCostSummary {
  status: string;
  amount_usd?: string | null;
  calls?: MessageCost[];
}

/** Trecho recuperado citado; `text` e `document_name` são conteúdo não confiável (texto simples). */
export interface Passage {
  ref: number;
  project_id: number;
  project_name: string;
  document_id: number;
  document_name: string;
  page_kind: string;
  page_start?: number | null;
  page_end?: number | null;
  text: string;
  outdated: boolean;
  document_absent: boolean;
  document_state: string;
}

/** `start` e `end` são posições em code points no `content` da mensagem. */
export interface Citation {
  ref: number;
  start: number;
  end: number;
  status: string;
  passage?: Passage | null;
}

export interface NumberMark {
  start: number;
  end: number;
  text: string;
  status: string;
}

export interface Annotations {
  citations?: Citation[];
  numbers?: NumberMark[];
  rejected_citations?: number;
  unverified_numbers?: number;
}

export interface ProposalFailure {
  code: string | null;
  message: string | null;
}

/** Job lido na hora pela API (mesma forma de `Job` da project-api). */
export interface ProposalJob {
  id: number;
  project_id: number;
  document_id: number;
  requested_engine: string;
  status: string;
  requested_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_summary: string | null;
}

/** `reason` é texto do modelo (conteúdo não confiável). */
export interface ActionProposal {
  id: number;
  conversation_id: number;
  message_id: number;
  kind: string;
  document_id: number;
  document_name: string;
  project_id: number;
  engine: string;
  reason: string;
  status: string;
  failure?: ProposalFailure | null;
  job?: ProposalJob | null;
  created_at: string;
  decided_at?: string | null;
}

export interface Message {
  id: number;
  conversation_id: number;
  role: string;
  content: string;
  status: string;
  status_reason?: string | null;
  error?: ChatErrorInfo | null;
  provider?: string | null;
  model?: string | null;
  usage?: TokenUsage[] | null;
  cost?: MessageCostSummary | null;
  annotations?: Annotations | null;
  notices?: MessageNotice[];
  proposals?: ActionProposal[];
  created_at: string;
  finished_at?: string | null;
}

export interface ConversationList {
  conversations: Conversation[];
}

export interface MessageList {
  messages: Message[];
}

export interface CancelResult {
  cancelled: boolean;
  message_id: number | null;
}

export interface Dropped {
  dropped: boolean;
}

// ---- Assistente: disponibilidade, aviso e provedor (assistant-http.md) ----

export interface Availability {
  provider: string;
  /** `ready` ou `unavailable`. */
  state: string;
  missing: string[];
  message: string;
  remote: { credential_present: boolean; notice_accepted: boolean };
  local: { reachable: boolean | null; model_present: boolean | null };
}

export interface Notice {
  version: number;
  leaves_machine: string[];
  stays_local: string[];
  accepted: boolean;
  accepted_at: string | null;
}

export const PROVIDERS = ["anthropic", "ollama"] as const;
export type Provider = (typeof PROVIDERS)[number];

export interface ProviderChoice {
  provider: string;
  remote_model: string;
  local_model: string | null;
}

// ---- Eventos do canal de `chat_send` (tauri-commands.md, "Tipos da ponte") ----

export interface ToolCallInfo {
  name: string;
  outcome: string;
}

export type TransportLostReason = "connection_lost" | "app_closing";

export type ChatEvent =
  | { kind: "message_started"; conversation_id: number; user_message_id: number; message_id: number; provider: string; model: string }
  | { kind: "text_delta"; message_id: number; text: string }
  | { kind: "tool_round"; message_id: number; round: number; calls: ToolCallInfo[] }
  | { kind: "proposal_created"; proposal: ActionProposal }
  | { kind: "message_final"; message: Message }
  | { kind: "transport_lost"; reason: TransportLostReason };

export type ChatEventKind = ChatEvent["kind"];

/** Os seis `kind` do canal, na ordem do contrato. */
export const CHAT_EVENT_KINDS = [
  "message_started",
  "text_delta",
  "tool_round",
  "proposal_created",
  "message_final",
  "transport_lost",
] as const satisfies readonly ChatEventKind[];

export interface ChatSendEnd {
  final_received: boolean;
}

// ---- Limites de entrada (FR-009; o servidor é a autoridade, 422 `validation_failed`) ----

/** `MAX_CONTENT_CHARS` de `src/artigo2md/api/routes/conversations.py`. */
export const MAX_CONTENT_CHARS = 4000;
/** Tamanho de página do app para conversas e mensagens (Decision 13/15; dentro de 1..500 da API, padrão 100). */
export const CHAT_PAGE_SIZE = 100;
/** Limite do título (1 a 200), contrato `chat-http.md`; o servidor continua a autoridade. */
export const MAX_TITLE_CHARS = 200;
/**
 * Título que a API dá à conversa criada sem `title` (`DEFAULT_CHAT_TITLE`, `src/artigo2md/store/models.py`; decisão 1.2.4).
 * Acoplamento a um valor interno da API: um teste lê o arquivo e falha se divergir.
 */
export const DEFAULT_CHAT_TITLE = "Nova conversa";

// ---- Erros ----

/**
 * Códigos do contrato do chat cuja `message` em português vem da própria API (FR-044). As falhas de transporte
 * (`app_token_invalid`, `assistant_not_configured`, `database_unavailable`, `index_test_scope`) ficam de fora de
 * propósito: o FR-044 manda mapeá-las a mensagens do catálogo (`CHAT_ERROR_FALLBACKS`), com o atalho à infraestrutura.
 */
export const CHAT_API_CODES = [
  "conversation_busy",
  "assistant_unavailable",
  "project_archived",
  "invalid_transition",
  "validation_failed",
  "not_found",
] as const;

/** Converte qualquer rejeição do `invoke` em `AppError` (código desconhecido vira `io`). */
export function toChatError(raw: unknown): AppError {
  return toAssistantError(raw);
}

/** `true` quando o erro é o 404 `not_found` da API (conversa ou projeto sumiu fora do app). */
export function isChatNotFound(error: AppError): boolean {
  return error.code === "apiError" && error.api?.status === 404 && error.api.code === "not_found";
}

/** `true` para 409 `project_archived` (projeto arquivado: a conversa vira só leitura). */
export function isProjectArchived(error: AppError): boolean {
  return error.code === "projectArchived" || (error.code === "apiError" && error.api?.code === "project_archived");
}

/** `true` para a recusa de conversa ocupada, local (`conversationBusy`) ou da API (409 `conversation_busy`). */
export function isConversationBusy(error: AppError): boolean {
  return error.code === "conversationBusy" || (error.code === "apiError" && error.api?.code === "conversation_busy");
}

/** Mensagens do catálogo para os códigos da API que dependem da infraestrutura ou das Configurações. */
const CHAT_ERROR_FALLBACKS: Record<string, string> = {
  app_token_invalid: messages.chatErrorFallback_app_token_invalid,
  assistant_not_configured: messages.chatErrorFallback_assistant_not_configured,
  database_unavailable: messages.chatErrorFallback_database_unavailable,
  index_test_scope: messages.chatErrorFallback_index_test_scope,
  assistant_unavailable: messages.chatErrorFallback_assistant_unavailable,
};

/** Para onde levar a pessoa depois de um erro de envio: o painel de infraestrutura ou as Configurações do assistente. */
export type ChatErrorShortcut = "infra" | "settings";

/**
 * Atalho de correção de um erro de chat (tarefa 6.5.2): stack fora do ar, 401 `app_token_invalid`, 503
 * `assistant_not_configured`, `database_unavailable` e `index_test_scope` levam à infraestrutura; 503
 * `assistant_unavailable` (inclui `tools_not_supported`: escolher outro modelo) leva às Configurações.
 */
export function chatErrorShortcut(error: AppError): ChatErrorShortcut | null {
  if (error.code === "apiUnavailable") return "infra";
  if (error.code !== "apiError" || !error.api) return null;
  switch (error.api.code) {
    case "app_token_invalid":
    case "assistant_not_configured":
    case "database_unavailable":
    case "index_test_scope":
      return "infra";
    case "assistant_unavailable":
      return "settings";
    default:
      return null;
  }
}

/** Mensagem em português para um erro de comando do chat; a `message` da API só para códigos do contrato. */
export function chatErrorMessage(error: AppError): string {
  if (error.code === "apiError") {
    const api = error.api;
    if (api && (CHAT_API_CODES as readonly string[]).includes(api.code) && api.message.trim() !== "") {
      return api.message;
    }
    // Sem a `message` da API, o catálogo cobre os códigos de infraestrutura e de disponibilidade (tarefa 6.5.2).
    const fallback = api ? CHAT_ERROR_FALLBACKS[api.code] : undefined;
    return fallback ?? messages.apiGenericError;
  }
  if (error.code === "apiUnavailable") return messages.chatApiUnavailable;
  return errorMessage(error.code, "settings");
}

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(command, args);
  } catch (raw) {
    throw toChatError(raw);
  }
}

// ---- Conversas ----

export function conversationList(options: { projectId?: number; limit?: number; offset?: number } = {}): Promise<ConversationList> {
  const args: Record<string, unknown> = {};
  if (options.projectId !== undefined) args.projectId = options.projectId;
  if (options.limit !== undefined) args.limit = options.limit;
  if (options.offset !== undefined) args.offset = options.offset;
  return call<ConversationList>("conversation_list", args);
}

/** `projectId = null` cria no escopo "todos os projetos"; título em branco é omitido (a API dá o padrão). */
export function conversationCreate(projectId: number | null, title?: string): Promise<Conversation> {
  const args: Record<string, unknown> = { projectId };
  const trimmed = title?.trim();
  if (trimmed) args.title = trimmed;
  return call<Conversation>("conversation_create", args);
}

export function conversationGet(conversationId: number): Promise<Conversation> {
  return call<Conversation>("conversation_get", { conversationId });
}

export function conversationMessages(
  conversationId: number,
  options: { limit?: number; offset?: number } = {},
): Promise<MessageList> {
  const args: Record<string, unknown> = { conversationId };
  if (options.limit !== undefined) args.limit = options.limit;
  if (options.offset !== undefined) args.offset = options.offset;
  return call<MessageList>("conversation_messages", args);
}

/** Motivo de o PDF não estar disponível (`PdfReason` do contrato `document_pdf_probe`). */
export type PdfReason = "missing" | "unreadable" | "not_pdf" | "too_large" | "document_unknown";

export interface PdfProbe {
  available: boolean;
  reason: PdfReason | null;
}

/** Só o id do documento: o caminho do arquivo nunca chega à interface (FR-034, contrato). */
export function documentPdfProbe(documentId: number): Promise<PdfProbe> {
  return call<PdfProbe>("document_pdf_probe", { documentId });
}

/** Bytes do PDF. O `Response` do Tauri chega como `ArrayBuffer` (mesmo plano B de `readImage`). */
export async function documentPdfRead(documentId: number): Promise<ArrayBuffer> {
  const raw = await call<ArrayBuffer | number[]>("document_pdf_read", { documentId });
  return raw instanceof ArrayBuffer ? raw : new Uint8Array(raw).buffer;
}

export function conversationDrop(conversationId: number): Promise<Dropped> {
  return call<Dropped>("conversation_drop", { conversationId });
}

// ---- Envio e parada ----

/**
 * Envia a pergunta e entrega os eventos ao `onEvent`; resolve com `ChatSendEnd` só no fim do fluxo. Erros HTTP antes
 * de abrir o fluxo rejeitam com `AppError`, sem evento. O `Channel` é criado aqui para o chamador não depender do Tauri.
 */
export async function chatSend(
  conversationId: number,
  content: string,
  onEvent: (event: ChatEvent) => void,
): Promise<ChatSendEnd> {
  const channel = new Channel<ChatEvent>();
  channel.onmessage = onEvent;
  return call<ChatSendEnd>("chat_send", { conversationId, content, onEvent: channel });
}

export function chatStop(conversationId: number): Promise<CancelResult> {
  return call<CancelResult>("chat_stop", { conversationId });
}

// ---- Propostas de ação (confirmar e recusar são idempotentes na API) ----

export function proposalConfirm(conversationId: number, proposalId: number): Promise<ActionProposal> {
  return call<ActionProposal>("proposal_confirm", { conversationId, proposalId });
}

export function proposalDecline(conversationId: number, proposalId: number): Promise<ActionProposal> {
  return call<ActionProposal>("proposal_decline", { conversationId, proposalId });
}

// ---- Assistente ----

export function assistantAvailabilityGet(): Promise<Availability> {
  return call<Availability>("assistant_availability_get");
}

export function assistantNoticeGet(): Promise<Notice> {
  return call<Notice>("assistant_notice_get");
}

/** Envia a `version` exibida: se a API já mudou o texto, ela recusa (409 `invalid_transition`). */
export function assistantNoticeAccept(version: number): Promise<Notice> {
  return call<Notice>("assistant_notice_accept", { version });
}

export function assistantProviderSet(provider: Provider): Promise<ProviderChoice> {
  return call<ProviderChoice>("assistant_provider_set", { provider });
}
