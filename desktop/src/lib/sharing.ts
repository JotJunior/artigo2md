// Chamadas dos comandos Tauri da área "Compartilhamento" (feature desktop-sharing,
// docs/specs/desktop-sharing/contracts/tauri-commands.md). Único módulo da interface que invoca esses comandos.
// Tipos próprios do app chegam em camelCase; os espelhos da API (`GatewayToken`, `AccessRecord`, respostas de
// revogação) chegam em snake_case, como o contrato publicado. Nenhum comando aceita nem devolve o token do app, o
// conteúdo do arquivo do token do túnel ou a credencial interna do gateway; o valor de um token emitido existe só na
// resposta de `gateway_token_issue` e quem chama é responsável por descartá-lo (FR-020).

import { Channel, invoke } from "@tauri-apps/api/core";
import { toAssistantError } from "./assistant";
import type {
  AccessRecordPage,
  AppError,
  CutResult,
  ExitChoice,
  ExitPrompt,
  IssuedToken,
  IssueTokenInput,
  LifecycleOutcome,
  RevokeTokenResult,
  SharingSettings,
  TokenList,
  TunnelConfig,
  TunnelTokenFilePick,
} from "./types";

/** Recorte das ações do túnel que a interface usa (permite ações falsas nos testes). */
export interface TunnelActions {
  tunnelStart(privacyNoticeConfirmed: boolean): Promise<LifecycleOutcome>;
  tunnelStop(): Promise<LifecycleOutcome>;
  tunnelManualStopCommand(): Promise<{ command: string }>;
}

/** Recorte das ações de indicar o arquivo do token do túnel. */
export interface TokenFileActions {
  tunnelTokenFilePick(): Promise<TunnelTokenFilePick>;
  tunnelTokenFileSave(path: string): Promise<TunnelConfig>;
}

/** Converte qualquer rejeição do `invoke` em `AppError` (código desconhecido vira `io`). */
export function toSharingError(raw: unknown): AppError {
  return toAssistantError(raw);
}

async function call<T>(command: string, args?: Record<string, unknown>): Promise<T> {
  try {
    return await invoke<T>(command, args);
  } catch (raw) {
    throw toSharingError(raw);
  }
}

// ---- Túnel ----

/** Só a confirmação do aviso de privacidade (FR-002) envia `true`; qualquer outro valor é recusado pelo núcleo. */
export function tunnelStart(privacyNoticeConfirmed: boolean): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("tunnel_start", { privacyNoticeConfirmed });
}

export function tunnelStop(): Promise<LifecycleOutcome> {
  return call<LifecycleOutcome>("tunnel_stop");
}

/** Texto do comando manual de desligar o túnel; não executa nada. */
export function tunnelManualStopCommand(): Promise<{ command: string }> {
  return call<{ command: string }>("tunnel_manual_stop_command");
}

/** Abre o seletor nativo e valida o caminho escolhido; não grava nada. */
export function tunnelTokenFilePick(): Promise<TunnelTokenFilePick> {
  return call<TunnelTokenFilePick>("tunnel_token_file_pick");
}

/** Revalida e registra o caminho em `stack/.env`; nunca envia nem recebe o conteúdo do arquivo. */
export function tunnelTokenFileSave(path: string): Promise<TunnelConfig> {
  return call<TunnelConfig>("tunnel_token_file_save", { path });
}

// ---- Configurações ----

export function sharingSettingsGet(): Promise<SharingSettings> {
  return call<SharingSettings>("sharing_settings_get");
}

export function sharingSettingsSave(settings: SharingSettings): Promise<SharingSettings> {
  return call<SharingSettings>("sharing_settings_save", { settings });
}

// ---- Tokens e registros (API local) ----

export function gatewayTokenIssue(input: IssueTokenInput): Promise<IssuedToken> {
  return call<IssuedToken>("gateway_token_issue", {
    label: input.label,
    projectIds: input.projectIds,
    expiresAt: input.expiresAt,
    costCapUsd: input.costCapUsd,
  });
}

export function gatewayTokenList(limit: number, offset: number): Promise<TokenList> {
  return call<TokenList>("gateway_token_list", { limit, offset });
}

export function gatewayTokenRevoke(tokenId: number): Promise<RevokeTokenResult> {
  return call<RevokeTokenResult>("gateway_token_revoke", { tokenId });
}

export function gatewayAccessRecordsList(tokenId: number, limit: number, offset: number): Promise<AccessRecordPage> {
  return call<AccessRecordPage>("gateway_access_records_list", { tokenId, limit, offset });
}

export function gatewayAccessRecordsClear(tokenId: number): Promise<null> {
  return call<null>("gateway_access_records_clear", { tokenId });
}

// ---- Corte e saída do app ----

/** `confirmed: true` só depois da confirmação explícita do usuário (FR-014). */
export function sharingCutAll(confirmed: boolean): Promise<CutResult> {
  return call<CutResult>("sharing_cut_all", { confirmed });
}

/** Registra o canal da pergunta de saída; substitui o canal anterior. */
export function sharingExitWatch(onPrompt: (prompt: ExitPrompt) => void): Promise<null> {
  const channel = new Channel<ExitPrompt>();
  channel.onmessage = onPrompt;
  return call<null>("sharing_exit_watch", { onPrompt: channel });
}

export function sharingExitDecide(choice: ExitChoice): Promise<null> {
  return call<null>("sharing_exit_decide", { choice });
}
