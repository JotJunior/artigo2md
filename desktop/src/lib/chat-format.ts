// Apresentação das conversas na lista (FR-004, FR-005; decisão 1.2.4): título padrão, nome do escopo e validação do
// título digitado. Funções puras, sem estado nem rede.

import { DEFAULT_CHAT_TITLE, MAX_TITLE_CHARS, type Conversation, type NumberMark, type Passage } from "./chat";
import type { IconName } from "./icons";
import { messages } from "./messages";

const dateFormat = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short" });

/** Data curta no fuso local; ilegível vira "—" (nunca inventa data). */
export function conversationDate(value: string): string {
  const time = Date.parse(value);
  return Number.isNaN(time) ? "—" : dateFormat.format(new Date(time));
}

/** Nome do escopo: o do projeto, ou "Todos os projetos" quando `project_id` é nulo. */
export function conversationScope(conversation: Conversation): string {
  if (conversation.project_id === null) return messages.chatScopeAll;
  return conversation.project_name ?? "";
}

/** `true` quando o título é o que a API dá a quem não digitou nenhum (decisão 1.2.4). */
export function hasDefaultTitle(conversation: Conversation): boolean {
  return conversation.title === DEFAULT_CHAT_TITLE;
}

/** Título mostrado: o da conversa, ou "escopo · data" quando ela foi criada sem título. */
export function conversationDisplayTitle(conversation: Conversation): string {
  if (!hasDefaultTitle(conversation)) return conversation.title;
  return `${conversationScope(conversation)} · ${conversationDate(conversation.created_at)}`;
}

/** Comprimento em code points (não em unidades UTF-16), como o servidor conta. */
export function codePointLength(text: string): number {
  let count = 0;
  for (const _ of text) count += 1;
  return count;
}

export type TitleCheck = { ok: true; title: string | null } | { ok: false; detail: string };

/**
 * Valida o título opcional (FR-005): em branco não é enviado (`title: null`); preenchido vale de 1 a 200 code points
 * depois de tirar os espaços das pontas. O servidor continua a autoridade (422).
 */
export function checkTitle(raw: string): TitleCheck {
  const trimmed = raw.trim();
  if (trimmed === "") return { ok: true, title: null };
  if (codePointLength(trimmed) > MAX_TITLE_CHARS) return { ok: false, detail: messages.chatTitleInvalid };
  return { ok: true, title: trimmed };
}

/** Estado visual de uma mensagem do assistente por `status` (FR-015): ícone de forma própria e texto, nunca só cor. */
export interface StatusInfo {
  status: string;
  icon: IconName;
  label: string;
}

export function messageStatusInfo(status: string): StatusInfo {
  switch (status) {
    case "generating":
      return { status, icon: "pulse", label: messages.chatMessageGenerating };
    case "completed":
      return { status, icon: "statusOk", label: messages.chatMessageCompleted };
    case "interrupted":
      return { status, icon: "statusIdle", label: messages.chatMessageInterrupted };
    case "error":
      return { status, icon: "statusFailed", label: messages.chatMessageError };
    case "incomplete":
      return { status, icon: "warning", label: messages.chatMessageIncomplete };
    default:
      // Estado que o app não conhece: nunca é tratado como concluído (FR-014: ignora o que não conhece).
      return { status: "unknown", icon: "statusPending", label: messages.chatMessageUnknownStatus };
  }
}

/** `id` do cartão de uma referência dentro da mensagem (alvo do foco da marca inline, decisão 1.5.4). */
export function citationCardId(messageId: number, ref: number): string {
  return `chat-ref-${messageId}-${ref}`;
}

/** `id` da marca inline que começa na posição `start` (alvo do "Voltar ao texto"). */
export function citationMarkId(messageId: number, start: number): string {
  return `chat-mark-${messageId}-${start}`;
}

/** Rótulo acessível da marca inline: "Referência N, ir ao trecho" ou, sem trecho, que ela não foi encontrada. */
export function citationMarkLabel(ref: number, verified: boolean): string {
  return verified ? `Referência ${ref}, ir ao trecho` : `Referência ${ref} não encontrada no que foi recuperado, ir ao cartão`;
}

const isPage = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value >= 1;

/** Página(s) do cartão (FR-027): nunca inventa; sem página utilizável vira "página desconhecida". */
export function passagePageLabel(passage: Pick<Passage, "page_kind" | "page_start" | "page_end">): string {
  const start = passage.page_start;
  const end = passage.page_end;
  if (passage.page_kind === "page" && isPage(start)) return `página ${start}`;
  if (passage.page_kind === "range" && isPage(start) && isPage(end) && end >= start) {
    return end === start ? `página ${start}` : `páginas ${start}–${end}`;
  }
  return messages.chatPageUnknown;
}

/** Página em que o PDF abre (FR-027, SC-003): `page` e `range` abrem em `page_start`; `unknown` não inventa página. */
export function passageOpenPage(passage: Pick<Passage, "page_kind" | "page_start">): number | null {
  const start = passage.page_start;
  if ((passage.page_kind === "page" || passage.page_kind === "range") && isPage(start)) return start;
  return null;
}

/** Alvo do painel de PDF para o trecho de um cartão (o texto só é lido aqui, nunca nos componentes). */
export function pdfTargetFromPassage(
  passage: Pick<Passage, "document_id" | "document_name" | "page_kind" | "page_start" | "text">,
  conversationId: number,
): { documentId: number; documentName: string; page: number | null; passageText: string; conversationId: number } {
  return {
    documentId: passage.document_id,
    documentName: passage.document_name,
    page: passageOpenPage(passage),
    passageText: passage.text,
    conversationId,
  };
}

/** Avisos do cartão sobre o documento (FR-028), sem repetição; estado desconhecido não gera aviso nem some com os demais. */
export function passageWarnings(passage: Pick<Passage, "outdated" | "document_absent" | "document_state">): string[] {
  const found: string[] = [];
  if (passage.document_state === "changed") found.push(messages.chatDocumentChanged);
  if (passage.document_state === "absent") found.push(messages.chatDocumentAbsent);
  if (passage.document_state === "deleted") found.push(messages.chatDocumentDeleted);
  if (passage.outdated) found.push(messages.chatPassageOutdated);
  if (passage.document_absent) found.push(messages.chatDocumentAbsent);
  return Array.from(new Set(found));
}

/** Motivo do "não conferido" de um numeral (FR-029); qualquer estado, conhecido ou não, continua "não conferido". */
export function numberDetail(mark: Pick<NumberMark, "status">): string {
  return mark.status === "passage_text_only" ? messages.chatNumberUncheckedPassageOnly : messages.chatNumberUncheckedUnverified;
}
