// Store do registro de acessos de um token (feature desktop-sharing, tarefa 6.4; FR-025, FR-026, FR-044). Mesmo mecanismo
// de páginas da lista de tokens: páginas de 100 a partir do deslocamento 0, página curta ou vazia declara o fim, itens
// repetidos entre páginas são deduplicados por `id`. A ordem é a da API (do mais recente ao mais antigo). Estado só em
// memória; `outcome`, `method` e `source` ficam como a API os devolveu (a tradução é da interface).

import * as api from "./sharing";
import { SHARING_PAGE_SIZE } from "./sharing.svelte";
import type { AccessRecord, AccessRecordPage, AppError } from "./types";

/** Recorte de `sharing.ts` que o store usa (permite um cliente falso nos testes). */
export interface RecordsClient {
  list(tokenId: number, limit: number, offset: number): Promise<AccessRecordPage>;
  clear(tokenId: number): Promise<null>;
}

const defaultClient: RecordsClient = {
  list: (tokenId, limit, offset) => api.gatewayAccessRecordsList(tokenId, limit, offset),
  clear: (tokenId) => api.gatewayAccessRecordsClear(tokenId),
};

export type ClearOutcome = { ok: true } | { ok: false; error: AppError };

/** Junta páginas mantendo a ordem da API e sem repetir `id` (um registro novo desloca o `offset`). */
function mergeById(current: readonly AccessRecord[], incoming: readonly AccessRecord[]): AccessRecord[] {
  const seen = new Set(current.map((record) => record.id));
  const merged = [...current];
  for (const record of incoming) {
    if (seen.has(record.id)) continue;
    seen.add(record.id);
    merged.push(record);
  }
  return merged;
}

export class AccessRecordsStore {
  tokenId = $state<number | null>(null);
  records = $state.raw<AccessRecord[]>([]);
  loading = $state(false);
  loadingMore = $state(false);
  loaded = $state(false);
  clearing = $state(false);
  error = $state<AppError | null>(null);
  /** A última página veio cheia: "Carregar mais" fica oferecido (a API não informa total). */
  hasMore = $state(false);

  private offset = 0;
  private serial = 0;

  constructor(private readonly client: RecordsClient = defaultClient) {}

  /** Escolhe o token e lê a primeira página; trocar de token descarta respostas atrasadas do anterior. */
  async select(tokenId: number | null): Promise<void> {
    this.tokenId = tokenId;
    await this.reload();
  }

  /** Relê a primeira página do token escolhido. */
  async reload(): Promise<void> {
    const serial = ++this.serial;
    this.records = [];
    this.hasMore = false;
    this.loaded = false;
    this.error = null;
    this.offset = 0;
    this.loadingMore = false;
    const tokenId = this.tokenId;
    if (tokenId === null) {
      this.loading = false;
      return;
    }
    this.loading = true;
    try {
      const page = await this.client.list(tokenId, SHARING_PAGE_SIZE, 0);
      if (serial !== this.serial) return;
      this.records = mergeById([], page.access_records);
      this.offset = SHARING_PAGE_SIZE;
      this.hasMore = page.access_records.length >= SHARING_PAGE_SIZE;
      this.loaded = true;
    } catch (raw) {
      if (serial !== this.serial) return;
      this.error = api.toSharingError(raw);
    } finally {
      if (serial === this.serial) this.loading = false;
    }
  }

  /** Próxima página; uma página vazia declara o fim sem erro. */
  async loadMore(): Promise<void> {
    const tokenId = this.tokenId;
    if (tokenId === null || !this.hasMore || this.loading || this.loadingMore) return;
    const serial = this.serial;
    this.loadingMore = true;
    this.error = null;
    try {
      const page = await this.client.list(tokenId, SHARING_PAGE_SIZE, this.offset);
      if (serial !== this.serial) return;
      this.records = mergeById(this.records, page.access_records);
      this.offset += SHARING_PAGE_SIZE;
      this.hasMore = page.access_records.length >= SHARING_PAGE_SIZE;
    } catch (raw) {
      if (serial !== this.serial) return;
      this.error = api.toSharingError(raw);
    } finally {
      if (serial === this.serial) this.loadingMore = false;
    }
  }

  /** Apaga o registro do token escolhido; em sucesso a lista fica vazia (estado vazio, sem erro). */
  async clear(): Promise<ClearOutcome> {
    const tokenId = this.tokenId;
    if (tokenId === null || this.clearing) return { ok: false, error: { code: "invalidParams", detail: null } };
    this.clearing = true;
    try {
      await this.client.clear(tokenId);
      if (this.tokenId === tokenId) {
        this.serial += 1;
        this.records = [];
        this.hasMore = false;
        this.offset = 0;
        this.loaded = true;
        this.error = null;
      }
      return { ok: true };
    } catch (raw) {
      return { ok: false, error: api.toSharingError(raw) };
    } finally {
      this.clearing = false;
    }
  }
}
