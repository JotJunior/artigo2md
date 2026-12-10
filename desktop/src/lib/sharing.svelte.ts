// Store da área "Compartilhamento" (feature desktop-sharing, tarefa 5.1): tokens paginados (FR-044), cache de rótulos
// para as conversas externas (research, Decision 11), configurações e o estado do túnel lido do retrato da
// infraestrutura (a sondagem é única: este store não abre outra). Estado só em memória. O valor de um token emitido
// nunca entra aqui: `issueToken` devolve a resposta a quem chamou e guarda só o `GatewayToken` sem valor (FR-020).
// Erros ficam como `AppError`; a tradução para português é do catálogo de mensagens.

import { infra } from "./infra.svelte";
import * as api from "./sharing";
import type { AppError, GatewayToken, InfraSnapshot, IssuedToken, IssueTokenInput, RevokeTokenResult, SharingSettings, TunnelStatus } from "./types";

/** Itens por página, tanto na tela quanto no carregamento completo (contracts/tauri-commands.md, FR-044). */
export const SHARING_PAGE_SIZE = 100;

/** Recorte de `sharing.ts` que o store usa (permite um cliente falso nos testes). */
export interface SharingClient {
  tokenList(limit: number, offset: number): Promise<{ tokens: GatewayToken[] }>;
  tokenIssue(input: IssueTokenInput): Promise<IssuedToken>;
  tokenRevoke(tokenId: number): Promise<RevokeTokenResult>;
  settingsGet(): Promise<SharingSettings>;
  settingsSave(settings: SharingSettings): Promise<SharingSettings>;
}

const defaultClient: SharingClient = {
  tokenList: (limit, offset) => api.gatewayTokenList(limit, offset),
  tokenIssue: (input) => api.gatewayTokenIssue(input),
  tokenRevoke: (tokenId) => api.gatewayTokenRevoke(tokenId),
  settingsGet: () => api.sharingSettingsGet(),
  settingsSave: (settings) => api.sharingSettingsSave(settings),
};

export type SaveOutcome = { ok: true } | { ok: false; error: AppError };

/** Mais recente primeiro (por `id` decrescente), como a API devolve (`gateway-local-http.md`). */
function byIdDescending(items: Iterable<GatewayToken>): GatewayToken[] {
  return [...items].sort((a, b) => b.id - a.id);
}

/** Junta páginas sem repetir `id`: um item novo desloca o `offset` e repete o último já lido. */
function mergeById(current: readonly GatewayToken[], incoming: readonly GatewayToken[]): GatewayToken[] {
  const merged = new Map<number, GatewayToken>(current.map((token) => [token.id, token]));
  for (const token of incoming) merged.set(token.id, token);
  return byIdDescending(merged.values());
}

function asError(raw: unknown): AppError {
  return api.toSharingError(raw);
}

export class SharingStore {
  tokens = $state.raw<GatewayToken[]>([]);
  loading = $state(false);
  loadingMore = $state(false);
  loaded = $state(false);
  /** Última leitura ou escrita que falhou; `null` depois de uma bem-sucedida da mesma natureza. */
  error = $state<AppError | null>(null);
  /** A última página veio cheia: "Carregar mais" fica oferecido (a API não informa total). */
  hasMore = $state(false);
  /** Rótulos de todos os tokens, por `id`: chave do cache da conversa externa (Decision 11). */
  private labels = $state.raw(new Map<number, string>());
  labelsLoading = $state(false);
  /** Todas as páginas foram lidas: um `id` ausente do cache é de token que a API não conhece. */
  labelsComplete = $state(false);
  settings = $state.raw<SharingSettings | null>(null);

  private offset = 0;
  private serial = 0;

  constructor(
    private readonly client: SharingClient = defaultClient,
    private readonly snapshotSource: () => InfraSnapshot | null = () => infra.snapshot,
  ) {}

  /** Estado do túnel do último retrato da infraestrutura; `null` antes da primeira leitura. */
  get tunnel(): TunnelStatus | null {
    return this.snapshotSource()?.tunnel ?? null;
  }

  private remember(items: readonly GatewayToken[]): void {
    const next = new Map(this.labels);
    for (const token of items) next.set(token.id, token.label);
    this.labels = next;
  }

  /** Rótulo do token da conversa externa; `null` sem token correspondente (a interface mostra só "externa"). */
  labelFor(tokenId: number | null): string | null {
    if (tokenId === null) return null;
    return this.labels.get(tokenId) ?? null;
  }

  /** Tokens conhecidos pelo cache, do mais recente ao mais antigo (opções do filtro por token, FR-029). */
  get knownLabels(): Array<{ id: number; label: string }> {
    return [...this.labels.entries()].map(([id, label]) => ({ id, label })).sort((a, b) => b.id - a.id);
  }

  /** Lê a primeira página (de novo): também serve a "Atualizar". */
  async loadTokens(): Promise<void> {
    const serial = ++this.serial;
    this.loading = true;
    this.error = null;
    try {
      const result = await this.client.tokenList(SHARING_PAGE_SIZE, 0);
      if (serial !== this.serial) return;
      this.tokens = byIdDescending(result.tokens);
      this.remember(result.tokens);
      this.offset = SHARING_PAGE_SIZE;
      this.hasMore = result.tokens.length >= SHARING_PAGE_SIZE;
      this.loaded = true;
    } catch (raw) {
      if (serial !== this.serial) return;
      this.error = asError(raw);
    } finally {
      if (serial === this.serial) this.loading = false;
    }
  }

  /** Próxima página; uma página vazia declara o fim sem erro. */
  async loadMoreTokens(): Promise<void> {
    if (!this.hasMore || this.loading || this.loadingMore) return;
    const serial = this.serial;
    this.loadingMore = true;
    this.error = null;
    try {
      const result = await this.client.tokenList(SHARING_PAGE_SIZE, this.offset);
      if (serial !== this.serial) return;
      this.tokens = mergeById(this.tokens, result.tokens);
      this.remember(result.tokens);
      this.offset += SHARING_PAGE_SIZE;
      this.hasMore = result.tokens.length >= SHARING_PAGE_SIZE;
    } catch (raw) {
      if (serial !== this.serial) return;
      this.error = asError(raw);
    } finally {
      if (serial === this.serial) this.loadingMore = false;
    }
  }

  /**
   * Carrega todas as páginas só para o cache de rótulos (não mexe na lista da tela). Para na primeira página
   * curta ou vazia; falha deixa o cache incompleto e registra o erro.
   */
  async loadAllLabels(): Promise<void> {
    if (this.labelsLoading) return;
    this.labelsLoading = true;
    this.labelsComplete = false;
    try {
      let offset = 0;
      for (;;) {
        const result = await this.client.tokenList(SHARING_PAGE_SIZE, offset);
        this.remember(result.tokens);
        if (result.tokens.length < SHARING_PAGE_SIZE) break;
        offset += SHARING_PAGE_SIZE;
      }
      this.labelsComplete = true;
    } catch (raw) {
      this.error = asError(raw);
    } finally {
      this.labelsLoading = false;
    }
  }

  /**
   * Emite um token. A resposta (com o valor) é devolvida a quem chamou e descartada daqui: o store guarda só o
   * `GatewayToken` sem valor. Falha propaga o `AppError` (a emissão não é repetida sozinha: o resultado de uma falha
   * de transporte é desconhecido).
   */
  async issueToken(input: IssueTokenInput): Promise<IssuedToken> {
    const issued = await this.client.tokenIssue(input);
    this.tokens = mergeById(this.tokens, [issued.gatewayToken]);
    this.remember([issued.gatewayToken]);
    return issued;
  }

  /** Revoga e atualiza o item da lista com o que a API devolveu. */
  async revokeToken(tokenId: number): Promise<RevokeTokenResult> {
    const result = await this.client.tokenRevoke(tokenId);
    this.tokens = this.tokens.map((token) => (token.id === result.token.id ? result.token : token));
    this.remember([result.token]);
    return result;
  }

  async loadSettings(): Promise<void> {
    try {
      this.settings = await this.client.settingsGet();
    } catch (raw) {
      this.error = asError(raw);
    }
  }

  /** Grava; em falha mantém as configurações anteriores e devolve o erro. */
  async saveSettings(next: SharingSettings): Promise<SaveOutcome> {
    try {
      this.settings = await this.client.settingsSave(next);
      return { ok: true };
    } catch (raw) {
      return { ok: false, error: asError(raw) };
    }
  }
}

export const sharing = new SharingStore();
