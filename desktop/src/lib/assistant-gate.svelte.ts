// Disponibilidade, aviso e chave do assistente (feature desktop-chat, tarefas 6.4 e 6.5; FR-019, FR-038, FR-039, FR-044).
// O store só lê (disponibilidade, aviso, estado da chave) e registra o aceite do aviso com a `version` exibida; o texto do
// aviso vem da API e nunca é redefinido aqui. Perguntas ao Claude Haiku ficam bloqueadas sem chave entregue e aviso aceito;
// o resto do app não depende deste store. Uma falha de leitura da disponibilidade (stack fora do ar, token, banco) bloqueia
// a lista e o campo de pergunta com a mensagem da infraestrutura (Edge Case "Stack fora do ar"), sem perder o rascunho; a
// falha de leitura só do aviso ou da chave não bloqueia: a API recusa o envio e o erro aparece no campo.

import { assistantKeyStatus, toAssistantError, type KeyState } from "./assistant";
import {
  assistantAvailabilityGet,
  assistantNoticeAccept,
  assistantNoticeGet,
  chatErrorMessage,
  chatErrorShortcut,
  type Availability,
  type ChatErrorShortcut,
  type Notice,
} from "./chat";
import { messages } from "./messages";
import type { AppError } from "./types";

/** Recorte dos comandos que o store usa (permite um cliente falso nos testes). */
export interface GateClient {
  assistantAvailabilityGet(): Promise<Availability>;
  assistantNoticeGet(): Promise<Notice>;
  assistantNoticeAccept(version: number): Promise<Notice>;
  assistantKeyStatus(): Promise<KeyState>;
}

const defaultClient: GateClient = { assistantAvailabilityGet, assistantNoticeGet, assistantNoticeAccept, assistantKeyStatus };

/** Códigos de `missing` que o app conhece (contracts/assistant-http.md; data-model.md, Availability). */
export const MISSING_CODES = [
  "credential_not_delivered",
  "notice_not_accepted",
  "local_provider_not_ready",
  "local_provider_unreachable_from_runtime",
  "settings_unreadable",
] as const;
export type MissingCode = (typeof MISSING_CODES)[number];

/** Caminho de correção em português para um código de `missing`; um código desconhecido recebe o texto genérico. */
export function missingFix(code: string): string {
  switch (code) {
    case "credential_not_delivered":
      return messages.availabilityFix_credential_not_delivered;
    case "notice_not_accepted":
      return messages.availabilityFix_notice_not_accepted;
    case "local_provider_not_ready":
      return messages.availabilityFix_local_provider_not_ready;
    case "local_provider_unreachable_from_runtime":
      return messages.availabilityFix_local_provider_unreachable_from_runtime;
    case "settings_unreadable":
      return messages.availabilityFix_settings_unreadable;
    default:
      return messages.availabilityFix_unknown;
  }
}

/**
 * Para onde o código de `missing` leva: a chave e o guia local ficam nas Configurações, a leitura da configuração na
 * infraestrutura; o aviso se aceita ali mesmo, sem atalho.
 */
export function missingShortcut(code: string): ChatErrorShortcut | null {
  if (code === "notice_not_accepted") return null;
  return code === "settings_unreadable" ? "infra" : "settings";
}

/** Motivo do bloqueio de perguntas; `null` quando nada impede o envio. */
export type BlockReason = "infra" | "notice" | "key" | "unavailable";

export class AssistantGateStore {
  availability = $state<Availability | null>(null);
  notice = $state<Notice | null>(null);
  key = $state<KeyState | null>(null);
  loading = $state(false);
  accepting = $state(false);
  /** Falha de leitura da disponibilidade (stack fora do ar, token, banco...), já em português. */
  availabilityError = $state<string | null>(null);
  availabilityShortcut = $state<ChatErrorShortcut | null>(null);
  noticeError = $state<string | null>(null);

  /** Maior versão do aviso já vista como aceita nesta sessão; uma versão maior não aceita pede novo aceite (FR-038). */
  private acceptedVersion: number | null = null;
  private requests = 0;

  constructor(private readonly client: GateClient = defaultClient) {}

  /** Provedor da disponibilidade lida (`anthropic` ou `ollama`); `null` até a primeira leitura. */
  get provider(): string | null {
    return this.availability?.provider ?? null;
  }

  /** Há chave entregue à API: a leitura do Keychain/API do app vale mais que a da disponibilidade; sem nenhuma, `null`. */
  get credentialDelivered(): boolean | null {
    if (this.key !== null) return this.key.delivered;
    return this.availability?.remote.credential_present ?? null;
  }

  get noticeAccepted(): boolean | null {
    if (this.notice !== null) return this.notice.accepted;
    return this.availability?.remote.notice_accepted ?? null;
  }

  /** `true` quando o aviso existe, não está aceito e a pergunta seria ao Claude Haiku (o aceite é só da Exceção A). */
  get needsNotice(): boolean {
    return this.provider === "anthropic" && this.notice !== null && !this.notice.accepted;
  }

  /** `true` quando o aviso mudou de versão depois de um aceite visto nesta sessão. */
  get noticeVersionChanged(): boolean {
    return this.needsNotice && this.acceptedVersion !== null && this.notice !== null && this.notice.version > this.acceptedVersion;
  }

  /** Motivo do bloqueio, na ordem em que a pessoa corrige: infraestrutura, aviso, chave, indisponibilidade da API. */
  get blockReason(): BlockReason | null {
    if (this.availabilityError !== null) return "infra";
    if (this.provider === "anthropic") {
      if (this.noticeAccepted === false) return "notice";
      if (this.credentialDelivered === false) return "key";
    }
    return this.availability?.state === "unavailable" ? "unavailable" : null;
  }

  /** Texto que explica o bloqueio ao lado do campo de pergunta; `null` sem bloqueio. */
  get blockText(): string | null {
    switch (this.blockReason) {
      case "infra":
        return this.availabilityError;
      case "notice":
        return messages.chatBlockedNotice;
      case "key":
        return messages.chatBlockedKey;
      case "unavailable":
        return messages.chatBlockedUnavailable;
      default:
        return null;
    }
  }

  /** Lê disponibilidade, aviso e estado da chave. Falhas de uma leitura não apagam as outras nem o último valor. */
  async refresh(): Promise<void> {
    const request = ++this.requests;
    this.loading = true;
    const [availability, notice, key] = await Promise.allSettled([
      this.client.assistantAvailabilityGet(),
      this.client.assistantNoticeGet(),
      this.client.assistantKeyStatus(),
    ]);
    if (request !== this.requests) return;
    if (availability.status === "fulfilled") {
      this.availability = availability.value;
      this.availabilityError = null;
      this.availabilityShortcut = null;
    } else {
      const error: AppError = toAssistantError(availability.reason);
      this.availabilityError = chatErrorMessage(error);
      this.availabilityShortcut = chatErrorShortcut(error) ?? "infra";
    }
    if (notice.status === "fulfilled") {
      this.notice = notice.value;
      if (notice.value.accepted) this.acceptedVersion = Math.max(this.acceptedVersion ?? 0, notice.value.version);
      this.noticeError = null;
    } else {
      this.noticeError = messages.assistantNoticeLoadFailed;
    }
    if (key.status === "fulfilled") this.key = key.value;
    this.loading = false;
  }

  /** Registra o aceite com a `version` exibida; a API recusa (409) se o texto mudou, e então o aviso é relido. */
  async accept(): Promise<boolean> {
    const shown = this.notice;
    if (shown === null || this.accepting) return false;
    this.accepting = true;
    this.noticeError = null;
    try {
      this.notice = await this.client.assistantNoticeAccept(shown.version);
      await this.refresh();
      return true;
    } catch (raw) {
      const failure = chatErrorMessage(toAssistantError(raw));
      // Versão nova depois da leitura: mostra o texto atual e pede novo aceite (FR-038).
      await this.refresh();
      this.noticeError = failure;
      return false;
    } finally {
      this.accepting = false;
    }
  }
}

export const gate = new AssistantGateStore();
