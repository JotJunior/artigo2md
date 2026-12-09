// Apresentação do custo (feature desktop-chat, tarefa 6.2; spec FR-020 a FR-022, SC-005; decisão dec-064). Funções puras.
// Regras: o valor em dólares é só `computed_usd` (mensagens `computed`); `unknown`, `unavailable` e `local_zero` aparecem em
// contagens à parte e nunca entram no valor; o app não calcula, estima, limita nem sugere custo.

import type { ConversationCost, MessageCostSummary } from "./chat";
import { messages } from "./messages";

/** Valor em dólares como a API devolveu (decimal em texto), só com vírgula decimal; nunca arredonda nem recalcula. */
export function usd(amount: string): string {
  return `US$ ${amount.replace(".", ",")}`;
}

export type CostKind = "computed" | "local_zero" | "unknown" | "unavailable";

/** Uma linha do custo da conversa: `count` respostas no estado `kind`; `amount` só existe na linha `computed`. */
export interface CostLineView {
  kind: CostKind;
  label: string;
  count: number;
  amount: string | null;
}

/** Linhas do custo acumulado: só as que têm respostas; vazio quando nenhuma resposta tem custo registrado. */
export function conversationCostLines(cost: ConversationCost): CostLineView[] {
  const lines: CostLineView[] = [];
  if (cost.computed_messages > 0) {
    lines.push({ kind: "computed", label: messages.chatCostComputedLabel, count: cost.computed_messages, amount: usd(cost.computed_usd) });
  }
  if (cost.local_zero_messages > 0) {
    lines.push({ kind: "local_zero", label: messages.chatCostLocalLabel, count: cost.local_zero_messages, amount: null });
  }
  if (cost.unknown_messages > 0) {
    lines.push({ kind: "unknown", label: messages.chatCostUnknownLabel, count: cost.unknown_messages, amount: null });
  }
  if (cost.unavailable_messages > 0) {
    lines.push({ kind: "unavailable", label: messages.chatCostUnavailableLabel, count: cost.unavailable_messages, amount: null });
  }
  return lines;
}

/** Custo de uma resposta (FR-021): o valor, "local, sem custo" ou "não calculado" com o motivo; `null` sem custo ainda. */
export function messageCostText(cost: MessageCostSummary | null | undefined): { kind: CostKind | "other"; detail: string } | null {
  if (cost === null || cost === undefined) return null;
  switch (cost.status) {
    case "computed":
      // `computed` sem valor seria resposta incoerente da API: não se inventa valor.
      return cost.amount_usd ? { kind: "computed", detail: usd(cost.amount_usd) } : { kind: "other", detail: messages.chatCostMessageOther };
    case "local_zero":
      return { kind: "local_zero", detail: messages.chatCostLocalZero };
    case "unknown":
      return { kind: "unknown", detail: messages.chatCostMessageUnknown };
    case "unavailable":
      return { kind: "unavailable", detail: messages.chatCostMessageUnavailable };
    default:
      return { kind: "other", detail: messages.chatCostMessageOther };
  }
}
