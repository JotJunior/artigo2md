// Erros da aba "Índice" → texto em português (desktop-index, FR-027, FR-031, FR-021, US5-6; research Decision 9). No molde
// de `describeProcessingError`: para os códigos do contrato (`contracts/index-api-usage.md`) mostra a `message` em português
// da própria API (texto puro, nunca HTML) e cai no texto genérico para os demais, sem repassar texto bruto de rede ou de
// driver. Nenhum texto da API é inventado: o que a interface acrescenta é só orientação.

import { describeError, isProjectGone } from "./api-errors";
import { indexMessages } from "./index-messages";
import { messages } from "./messages";
import type { AppError } from "./types";

/** Códigos da API do índice que esta aba mostra pela `message` (index-api-usage.md, "Erros" de cada rota). */
export const INDEX_API_CODES = [
  "project_archived",
  "index_sample_required",
  "invalid_transition",
  "validation_failed",
  "not_found",
  "index_queue_unavailable",
  "index_test_scope",
  "database_unavailable",
] as const;

/** Onde o erro ocorreu: só a confirmação da carga completa trata o 422 como "a amostra mudou". */
export type IndexErrorContext = "generic" | "full-load";

export interface IndexDescribeOptions {
  context?: IndexErrorContext;
  /** Porta em uso, citada em `apiUnavailable`. */
  port?: number;
}

function apiInfo(error: AppError): { status: number; code: string; message: string } | null {
  if (error.code !== "apiError" || error.api === undefined) return null;
  return error.api;
}

function hasText(value: string): boolean {
  return value.trim() !== "";
}

/**
 * 422 `validation_failed` em resposta a `full-load`: a amostra confirmada deixou de ser a corrente (research Decision 9).
 * Sinal para recarregar `GET /index/sample` e reabrir a confirmação; qualquer outro 422 não é este caso.
 */
export function isSampleChanged(error: AppError, context: IndexErrorContext = "generic"): boolean {
  const api = apiInfo(error);
  return context === "full-load" && api !== null && api.status === 422 && api.code === "validation_failed";
}

/** 404 de `GET /index/sample`: nenhuma amostra pedida (o app só o lê depois de o status do mesmo projeto ter dado 200). */
export function isNoSample(error: AppError): boolean {
  const api = apiInfo(error);
  return api !== null && api.status === 404 && api.code === "not_found";
}

/** O projeto deixou de existir: a interface avisa e volta à lista (como `ProjectDetail`). */
export function isIndexProjectGone(error: AppError): boolean {
  return isProjectGone(error);
}

/**
 * Recusas por estado (409): a interface mostra o motivo e recarrega o status (FR-027). `project_archived` entra aqui
 * porque a fase do índice passa a `archived`.
 */
export function shouldReloadAfter(error: AppError): boolean {
  const api = apiInfo(error);
  if (api === null || api.status !== 409) return false;
  return api.code === "invalid_transition" || api.code === "index_sample_required" || api.code === "project_archived";
}

export function describeIndexError(error: AppError, options: IndexDescribeOptions = {}): string {
  const context = options.context ?? "generic";
  // `operationInProgress` é código da infraestrutura; nada do índice o devolve como ação de adicionar.
  if (error.code === "operationInProgress") return indexMessages.actionFailed;
  if (error.code !== "apiError") {
    return describeError(error, options.port === undefined ? {} : { port: options.port });
  }
  const api = apiInfo(error);
  if (api === null || !(INDEX_API_CODES as readonly string[]).includes(api.code) || !hasText(api.message)) {
    // 404 de projeto inexistente não depende da mensagem da API.
    return isProjectGone(error) ? messages.projectGone : messages.apiGenericError;
  }
  if (isProjectGone(error)) return messages.projectGone;
  if (isSampleChanged(error, context)) return `${indexMessages.sampleChanged} ${api.message}`;
  if (api.code === "index_queue_unavailable") return `${api.message} ${indexMessages.startInfra}`;
  return api.message;
}
