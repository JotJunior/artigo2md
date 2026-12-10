<script lang="ts">
  // Lista de tokens (feature desktop-sharing, tarefa 6.3; FR-021 a FR-024, FR-030, FR-041a, FR-044; US1-4 a US1-7, US1-9).
  // Do mais recente ao mais antigo, com "Carregar mais" (páginas de 100; o fim é uma página curta ou vazia) e sem nunca
  // mostrar o valor de um token. O estado (ativo, expirado, revogado) é o que a API disse na última leitura: o app não
  // o calcula pelo relógio (6.3.4). Custo e contagens aparecem como texto exatamente como a API os devolveu (FR-023).
  // Todo texto do servidor ou do usuário (rótulo, nome de projeto) é texto puro (FR-024).
  import { describeSharingError } from "../lib/token-errors";
  import {
    blockedReasonMessage,
    formatDateTime,
    messages,
    tokenCostText,
    tokenLocalZeroText,
    tokenProjectUnavailableText,
    tokenRevokedText,
    tokenStateLabel,
    tokenUnpricedText,
  } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import type { SharingStore } from "../lib/sharing.svelte";
  import type { AppError, GatewayToken } from "../lib/types";
  import SharingConfirmDialog from "./SharingConfirmDialog.svelte";

  interface Props {
    store: SharingStore;
    /** Nomes dos projetos por `id` (inclui arquivados); `null` quando a leitura dos projetos falhou. */
    projectNames: ReadonlyMap<number, string> | null;
    /** Abre o formulário de emissão (ação do estado vazio). */
    onNew: () => void;
    /** Leva ao registro de acessos do token. */
    onShowRecords: (tokenId: number) => void;
  }

  let { store, projectNames, onNew, onShowRecords }: Props = $props();

  let confirming = $state<GatewayToken | null>(null);
  let revokingId = $state<number | null>(null);
  let resultText = $state<string | null>(null);
  let revokeError = $state<string | null>(null);

  let isEmpty = $derived(store.loaded && store.tokens.length === 0 && store.error === null);
  let initialFailure = $derived(!store.loaded && store.error !== null);

  function label(token: GatewayToken): string {
    return plainText(token.label, TEXT_LIMITS.label);
  }

  function projectLabel(id: number): string {
    const name = projectNames?.get(id);
    return name === undefined ? tokenProjectUnavailableText(id) : plainText(name, TEXT_LIMITS.label);
  }

  async function revoke(token: GatewayToken): Promise<void> {
    confirming = null;
    revokingId = token.id;
    resultText = null;
    revokeError = null;
    try {
      const result = await store.revokeToken(token.id);
      resultText = tokenRevokedText(plainText(result.token.label, TEXT_LIMITS.label), result.cancelled_generations);
    } catch (raw) {
      revokeError = describeSharingError(raw as AppError);
    } finally {
      revokingId = null;
    }
  }
</script>

<section class="token-list" aria-labelledby="token-list-title">
  <div class="token-list-toolbar">
    <h3 id="token-list-title">{messages.tokenListLabel}</h3>
    <button type="button" class="button button-small" disabled={store.loading} onclick={() => void store.loadTokens()}>{messages.tokenListRefresh}</button>
  </div>

  <p class="field-hint">{messages.tokenCostNote}</p>
  <p class="field-hint">{messages.tokenBudgetReturnNote}</p>

  {#if resultText !== null}
    <p class="notice notice-info token-revoke-result" role="status">{resultText}</p>
  {/if}
  {#if revokeError !== null}
    <p class="notice notice-error" role="alert">{revokeError}</p>
  {/if}

  {#if !store.loaded && store.error === null}
    <p class="field-hint" role="status">{messages.tokenListLoading}</p>
  {/if}

  {#if store.error !== null}
    <div class="notice notice-error" role="alert">
      <p>{messages.tokenListLoadFailed} {describeSharingError(store.error)}</p>
      {#if initialFailure}
        <button type="button" class="button button-small" onclick={() => void store.loadTokens()}>{messages.tokenListRetry}</button>
      {/if}
    </div>
  {/if}

  {#if isEmpty}
    <div class="token-empty">
      <p>{messages.sharingEmptyTokens}</p>
      <button type="button" class="button button-primary" onclick={onNew}>{messages.sharingEmptyTokensAction}</button>
    </div>
  {:else if store.tokens.length > 0}
    <div class="token-table-wrap" aria-busy={store.loadingMore}>
      <table class="token-table" aria-label={messages.tokenListLabel}>
        <thead>
          <tr>
            <th scope="col">{messages.tokenColLabel}</th>
            <th scope="col">{messages.tokenColState}</th>
            <th scope="col">{messages.tokenColProjects}</th>
            <th scope="col">{messages.tokenColExpires}</th>
            <th scope="col">{messages.tokenColLastUsed}</th>
            <th scope="col">{messages.tokenColCost}</th>
            <th scope="col">{messages.tokenColActions}</th>
          </tr>
        </thead>
        <tbody>
          {#each store.tokens as token (token.id)}
            <tr>
              <th scope="row" class="token-label">
                <span class="token-label-text">{label(token)}</span>
                <span class="field-hint">{messages.tokenCreatedAt} {formatDateTime(token.created_at)}</span>
              </th>
              <td>
                <span class="token-state" data-state={token.state}>{tokenStateLabel(token.state)}</span>
                {#if token.revoked_at !== null}
                  <span class="field-hint">{messages.tokenRevokedAt} {formatDateTime(token.revoked_at)}</span>
                {/if}
                {#if token.blocked_reason !== null}
                  <p class="notice notice-warning token-blocked">{blockedReasonMessage(token.blocked_reason)}</p>
                {/if}
              </td>
              <td>
                {#if token.project_ids.length === 0}
                  {messages.tokenNoProjects}
                {:else}
                  <ul class="token-projects-cell">
                    {#each token.project_ids as id (id)}
                      <li>{projectLabel(id)}</li>
                    {/each}
                  </ul>
                {/if}
              </td>
              <td>{formatDateTime(token.expires_at)}</td>
              <td>{token.last_used_at === null ? messages.tokenNeverUsed : formatDateTime(token.last_used_at)}</td>
              <td>
                <span class="token-cost">{tokenCostText(token.computed_usd, token.cost_cap_usd)}</span>
                <span class="field-hint">{tokenUnpricedText(token.unpriced_responses, token.unpriced_limit)}</span>
                <span class="field-hint">{tokenLocalZeroText(token.local_zero_responses)}</span>
              </td>
              <td class="token-actions">
                <button type="button" class="button button-small" onclick={() => onShowRecords(token.id)}>{messages.tokenShowRecords}</button>
                {#if token.state === "active"}
                  <button type="button" class="button button-small" disabled={revokingId !== null} onclick={() => (confirming = token)}>
                    {revokingId === token.id ? messages.tokenRevoking : messages.tokenRevoke}
                  </button>
                {/if}
              </td>
            </tr>
          {/each}
        </tbody>
      </table>
    </div>
    {#if store.hasMore}
      <div class="token-more">
        <button type="button" class="button" disabled={store.loadingMore} onclick={() => void store.loadMoreTokens()}>
          {store.loadingMore ? messages.tokenLoadingMore : messages.tokenLoadMore}
        </button>
      </div>
    {/if}
  {/if}
</section>

{#if confirming !== null}
  {@const target = confirming}
  <SharingConfirmDialog
    title={messages.tokenRevokeTitle}
    paragraphs={[`“${label(target)}”`, messages.tokenRevokeText]}
    confirmLabel={messages.tokenRevokeConfirm}
    onConfirm={() => void revoke(target)}
    onCancel={() => (confirming = null)}
  />
{/if}
