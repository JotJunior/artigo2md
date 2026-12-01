// Erros do núcleo → texto em português (FR-005, SC-005). A `message` da API é exibida como texto puro
// (nunca como HTML) e só quando o código da API é conhecido; o resto cai numa mensagem genérica.

import { apiUnavailableAt, errorMessage, messages } from "./messages";
import type { AppError } from "./types";

/** Códigos da project-api (http-api.md, "Corpo de erro"). */
export const KNOWN_API_CODES = [
  "invalid_request",
  "origin_not_allowed",
  "path_not_allowed",
  "not_found",
  "no_result",
  "project_name_taken",
  "active_job_exists",
  "invalid_transition",
  "payload_too_large",
  "validation_failed",
  "database_unavailable",
  "broker_unavailable",
  "data_dir_unavailable",
  "data_dir_permission_denied",
  "internal_error",
] as const;

/** Onde o erro ocorreu: muda o acréscimo da interface (project-api-usage.md). */
export type ApiContext = "generic" | "project" | "markdown" | "register-copy" | "enqueue-document" | "source";

export interface DescribeOptions {
  context?: ApiContext;
  /** Porta em uso, citada em `apiUnavailable`. */
  port?: number;
}

function isKnownApiCode(code: string): boolean {
  return (KNOWN_API_CODES as readonly string[]).includes(code);
}

export function describeError(error: AppError, options: DescribeOptions = {}): string {
  const context = options.context ?? "generic";
  if (error.code === "apiUnavailable") {
    return apiUnavailableAt(options.port);
  }
  // `operationInProgress` também é código da infraestrutura; na área "Projetos" é a operação de adicionar.
  if (error.code === "operationInProgress") return messages.addOperationInProgress;
  // `source`: o erro é de uma fonte do projeto, então `folderUnavailable` fala da pasta dela, não da tela "Arquivos".
  if (error.code !== "apiError") return errorMessage(error.code, context === "source" ? "source" : "document");
  const api = error.api;
  if (api === undefined || !isKnownApiCode(api.code) || api.message.trim() === "") {
    return messages.apiGenericError;
  }
  switch (api.code) {
    case "origin_not_allowed":
      return `${messages.apiOriginNotAllowed} ${api.message}`;
    case "path_not_allowed":
      if (context === "markdown") return `${messages.apiPathNotAllowed} ${api.message}`;
      return context === "register-copy" ? `${messages.registerCopyFailedHint} ${api.message}` : api.message;
    case "not_found":
      return context === "project" ? `${messages.projectGone} ${api.message}` : api.message;
    case "no_result":
      return context === "markdown" ? `${messages.apiNoResult} ${api.message}` : api.message;
    case "data_dir_unavailable":
      return context === "markdown" ? `${api.message} ${messages.apiDataDirUnavailableHint}` : api.message;
    case "validation_failed":
      return context === "register-copy" ? `${messages.registerCopyFailedHint} ${api.message}` : api.message;
    case "broker_unavailable":
      return context === "enqueue-document"
        ? `${api.message} ${messages.processDocumentFailedToQueue}`
        : api.message;
    default:
      return api.message;
  }
}

/** `not_found` de um projeto aberto: a interface avisa e volta à lista (project-api-usage.md). */
export function isProjectGone(error: AppError): boolean {
  return error.code === "apiError" && error.api?.status === 404 && error.api.code === "not_found";
}
