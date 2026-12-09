// Chamadas dos comandos Tauri do assistente local (llm-providers, contracts/desktop-assistant.md).
// As saídas dos comandos chegam em snake_case; os argumentos seguem a conversão padrão do Tauri
// (`api_key` → `apiKey`). Nenhuma saída traz a chave: só `present`, `suffix` e `delivered`. Este módulo
// não guarda nem registra a chave, e as mensagens de erro vêm do catálogo em português.

import { invoke } from "@tauri-apps/api/core";
import { errorMessage, messages } from "./messages";
import { ERROR_CODES, type AppError, type ErrorCode, type RuntimeKind } from "./types";

export const OLLAMA_STATES = [
  "not_installed",
  "installed_stopped",
  "running_no_models",
  "ready",
  "unreachable",
] as const;
export type OllamaState = (typeof OLLAMA_STATES)[number];

export type ToolSupport = "supported" | "unsupported" | "unknown";

export interface LocalModel {
  name: string;
  tools: ToolSupport;
  streaming: "supported";
}

/** Porta do Ollama no Mac: inteiro de 1 a 65535. O host é sempre 127.0.0.1 (nunca é informado nem aceito). */
export const OLLAMA_PORT_MIN = 1;
export const OLLAMA_PORT_MAX = 65535;
export const DEFAULT_OLLAMA_PORT = 11434;

/** Valida o texto digitado: só dígitos, de 1 a 65535 (nada de endereço, sinal, espaço interno ou decimal). */
export function parseOllamaPort(text: string): number | null {
  const trimmed = text.trim();
  if (!/^[0-9]{1,5}$/.test(trimmed)) return null;
  const port = Number(trimmed);
  return port >= OLLAMA_PORT_MIN && port <= OLLAMA_PORT_MAX ? port : null;
}

export interface OllamaPort {
  port: number;
  default_port: number;
  /** `false` sem o arquivo de parâmetros da infraestrutura: a porta fica no padrão e não pode ser alterada. */
  editable: boolean;
}

export interface OllamaDiagnosis {
  state: OllamaState;
  /** Porta consultada em 127.0.0.1 (a configurada; padrão 11434). */
  port: number;
  models: LocalModel[];
  /** Runtime de containers em uso; `null` sem stack ou sem runtime identificado. */
  runtime: RuntimeKind | null;
  /** `null` quando a sonda do container não foi feita (stack fora do ar). */
  container_reachable: boolean | null;
  /** A consulta à stack falhou: o resultado local continua válido. */
  stack_query_failed: boolean;
}

export interface GuideStep {
  id: string;
  title: string;
  body: string;
  /** Endereços e comandos para copiar; o app nunca os abre nem executa. */
  copyable: string[];
  source_url: string;
}

export interface KeyState {
  present: boolean;
  suffix: string | null;
  delivered: boolean;
}

export interface AssistantSettings {
  provider: string;
  /** Modelo remoto gravado na API (`GET /v1/assistant/settings`); nunca um valor fixo do app. */
  remote_model: string;
  local_model: string | null;
  notice_accepted: boolean;
}

export interface LocalModelChoice {
  local_model: string;
}

/** Códigos da API do assistente cuja mensagem já vem em português do núcleo Rust (sem texto da API). */
const ASSISTANT_API_CODES = ["app_token_invalid", "assistant_not_configured", "credential_invalid"] as const;

/** Converte qualquer rejeição do `invoke` em `AppError` (código desconhecido vira `io`). */
export function toAssistantError(raw: unknown): AppError {
  if (typeof raw === "object" && raw !== null && "code" in raw) {
    const code = (raw as { code: unknown }).code;
    if (typeof code === "string" && (ERROR_CODES as readonly string[]).includes(code)) {
      if (code === "apiError") {
        const api = (raw as { api?: unknown }).api;
        if (typeof api === "object" && api !== null) {
          const { status, code: apiCode, message } = api as Record<string, unknown>;
          if (typeof status === "number" && typeof apiCode === "string" && typeof message === "string") {
            return { code: "apiError", detail: null, api: { status, code: apiCode, message } };
          }
        }
        return { code: "apiError", detail: null };
      }
      return { code: code as ErrorCode, detail: null };
    }
  }
  return { code: "io", detail: null };
}

/** Mensagem em português para um erro de comando do assistente. Nunca inclui a chave nem texto da API. */
export function assistantErrorMessage(error: AppError): string {
  if (
    error.code === "apiError" &&
    error.api &&
    (ASSISTANT_API_CODES as readonly string[]).includes(error.api.code)
  ) {
    return error.api.message;
  }
  if (error.code === "apiUnavailable") return messages.assistantStackQueryFailed;
  return errorMessage(error.code, "settings");
}

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(command, args);
  } catch (raw) {
    throw toAssistantError(raw);
  }
}

export function assistantKeySave(apiKey: string): Promise<KeyState> {
  return call<KeyState>("assistant_key_save", { apiKey });
}

export function assistantKeyRemove(): Promise<KeyState> {
  return call<KeyState>("assistant_key_remove");
}

export function assistantKeyStatus(): Promise<KeyState> {
  return call<KeyState>("assistant_key_status");
}

export function ollamaDiagnose(): Promise<OllamaDiagnosis> {
  return call<OllamaDiagnosis>("ollama_diagnose");
}

export function assistantOllamaPortGet(): Promise<OllamaPort> {
  return call<OllamaPort>("assistant_ollama_port_get");
}

/** Grava só a porta (validada aqui e no núcleo); o endereço nunca é um argumento. */
export function assistantOllamaPortSet(port: number): Promise<OllamaPort> {
  return call<OllamaPort>("assistant_ollama_port_set", { port });
}

/** Passos do guia; com `state` só os da situação (conteúdo embutido, sem rede). */
export function ollamaGuide(state?: OllamaState, containerReachable?: boolean | null): Promise<GuideStep[]> {
  const args: Record<string, unknown> = {};
  if (state !== undefined) args.state = state;
  if (containerReachable !== undefined && containerReachable !== null) args.containerReachable = containerReachable;
  return call<GuideStep[]>("ollama_guide", args);
}

export function assistantSettingsGet(): Promise<AssistantSettings> {
  return call<AssistantSettings>("assistant_settings_get");
}

export function assistantLocalModelSet(localModel: string): Promise<LocalModelChoice> {
  return call<LocalModelChoice>("assistant_local_model_set", { localModel });
}
