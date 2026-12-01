// Erros da área de processamento → texto em português (FR-004, research Decision 14). Envoltório sobre
// `describeError`: trata antes o que o mapeamento herdado não conhece (`too_many_streams`, `export_in_progress`,
// o `operationInProgress` da exportação e o `invalidParams` de uma ação sobre documento cujo status mudou) e delega
// o resto, sem alterar `api-errors.ts`. A `message` da API continua sendo exibida como texto puro.

import { describeError, type ApiContext, type DescribeOptions } from "./api-errors";
import { messages } from "./messages";
import { processingMessages } from "./processing-messages";
import type { AppError } from "./types";

/** Códigos da project-api desta feature que `KNOWN_API_CODES` não lista (fonte: `api/errors.py:46,50`). */
export const PROCESSING_API_CODES = ["too_many_streams", "export_in_progress"] as const;

/** Contextos herdados mais os desta feature: ação sobre documento (tentar de novo/reprocessar) e exportação. */
export type ProcessingErrorContext = ApiContext | "document-action" | "export";

export interface ProcessingDescribeOptions {
  context?: ProcessingErrorContext;
  /** Porta em uso, citada em `apiUnavailable`. */
  port?: number;
}

function hasText(value: string | undefined): value is string {
  return value !== undefined && value.trim() !== "";
}

export function describeProcessingError(error: AppError, options: ProcessingDescribeOptions = {}): string {
  const context = options.context ?? "generic";
  // Na exportação, `operationInProgress` é a exportação já em andamento (o herdado a trata como "adicionar").
  if (error.code === "operationInProgress") return processingMessages.exportInProgress;
  // O núcleo recusa tentar de novo/reprocessar quando o status relido não permite (contracts/commands.md).
  if (error.code === "invalidParams" && context === "document-action") {
    return processingMessages.documentStatusChanged;
  }
  if (error.code === "apiError" && error.api !== undefined && hasText(error.api.message)) {
    switch (error.api.code) {
      case "too_many_streams":
        return `${error.api.message} ${processingMessages.tooManyStreamsHint}`;
      case "export_in_progress":
        return `${error.api.message} ${processingMessages.exportInProgressHint}`;
      case "data_dir_unavailable":
        // Mesma orientação do visualizador (`describeError`, contexto `markdown`).
        if (context === "export") return `${error.api.message} ${messages.apiDataDirUnavailableHint}`;
        break;
    }
  }
  const delegated: DescribeOptions = {
    context: context === "document-action" || context === "export" ? "generic" : context,
    ...(options.port === undefined ? {} : { port: options.port }),
  };
  return describeError(error, delegated);
}
