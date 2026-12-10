// Tradução das recusas da emissão de token para português (feature desktop-sharing, tarefa 6.1; FR-018, FR-019).
// A recusa de domínio da API (`validation_failed`, 422, ou `invalid_request`, 400) cita só o NOME do campo
// (`gateway-local-http.md`, `POST /v1/gateway/tokens`); a interface repete esse nome em português e nunca o texto de
// detalhe da API, para não fixar nem repetir limites superiores (a API os define por configuração).

import { describeError } from "./api-errors";
import { messages, tokenFieldNames, tokenRefusedField } from "./messages";
import { apiFieldFromMessage, type IssueField } from "./token-input";
import type { AppError } from "./types";

export interface IssueRefusal {
  /** Campo do formulário que a API recusou, quando a mensagem o cita; `null` caso contrário. */
  field: IssueField | null;
  text: string;
}

const FIELD_REFUSAL_CODES = new Set(["validation_failed", "invalid_request"]);

/** Códigos de credencial interna cuja mensagem em português (com o próximo passo) o núcleo monta (FR-032). */
const CORE_MESSAGE_CODES = new Set(["app_token_invalid", "assistant_not_configured"]);

/**
 * Texto de um erro nas telas do compartilhamento: para as recusas de credencial (`app_token_invalid`,
 * `assistant_not_configured`) repete a mensagem do núcleo, que traz o próximo passo; o resto segue o `describeError`.
 */
export function describeSharingError(error: AppError): string {
  if (error.code === "apiError" && error.api !== undefined && CORE_MESSAGE_CODES.has(error.api.code) && error.api.message.trim() !== "") {
    return error.api.message;
  }
  return describeError(error);
}

export function issueRefusal(error: AppError): IssueRefusal {
  if (error.code === "apiUnavailable") return { field: null, text: messages.tokenIssueUnknown };
  if (error.code === "invalidParams") return { field: null, text: messages.tokenRefusedGeneric };
  if (error.code === "apiError" && error.api !== undefined && FIELD_REFUSAL_CODES.has(error.api.code)) {
    const field = apiFieldFromMessage(error.api.message);
    if (field === null) return { field: null, text: messages.tokenRefusedGeneric };
    return { field, text: tokenRefusedField(tokenFieldNames[field]) };
  }
  return { field: null, text: describeSharingError(error) };
}
