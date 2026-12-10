<script lang="ts">
  // Registro de acessos de um token (feature desktop-sharing, tarefa 6.4; FR-025 a FR-027, FR-041b, FR-042, FR-044, SC-009;
  // US4). Só mostra acessos de tokens que o app conhece: os registros sem token reconhecido ficam fora (o contrato não os
  // lista nem os apaga) e a tela diz isso. O aviso de que o registro guarda o IP de quem acessa fica sempre visível (FR-027).
  // Resultado, método e canal fora do conjunto conhecido aparecem pelo valor original, nunca omitidos (SC-009). Todo texto
  // do servidor (rota, IP) é texto puro.
  import { untrack } from "svelte";
  import { describeSharingError } from "../lib/token-errors";
  import {
    accessMethodLabel,
    accessOutcomeLabel,
    accessSourceLabel,
    formatDateTime,
    messages,
  } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import type { AccessRecordsStore } from "../lib/sharing-records.svelte";
  import type { SharingStore } from "../lib/sharing.svelte";
  import type { AppError } from "../lib/types";
  import SharingConfirmDialog from "./SharingConfirmDialog.svelte";

  interface Props {
    /** Tokens conhecidos (para o seletor). */
    store: SharingStore;
    records: AccessRecordsStore;
    /** Token escolhido; `null` até escolher. */
    tokenId: number | null;
    onSelect: (tokenId: number) => void;
  }

  let { store, records, tokenId, onSelect }: Props = $props();

  let confirming = $state(false);
  let clearedNote = $state(false);
  let clearError = $state<string | null>(null);

  // Lê o registro sempre que o token escolhido muda (e na primeira vez).
  $effect(() => {
    const id = tokenId;
    untrack(() => {
      clearedNote = false;
      clearError = null;
      if (id !== records.tokenId || (id !== null && !records.loaded && !records.loading)) void records.select(id);
    });
  });

  let known = $derived(tokenId !== null && store.tokens.some((token) => token.id === tokenId));

  async function clearRecords(): Promise<void> {
    confirming = false;
    clearError = null;
    clearedNote = false;
    const outcome = await records.clear();
    if (outcome.ok) clearedNote = true;
    else clearError = describeSharingError(outcome.error as AppError);
  }

  function pick(event: Event): void {
    const value = Number((event.currentTarget as HTMLSelectElement).value);
    if (Number.isInteger(value) && value > 0) onSelect(value);
  }
</script>

<section class="access-records" aria-labelledby="records-title">
  <h2 id="records-title" class="sharing-panel-title">{messages.recordsTitle}</h2>

  <p class="notice notice-warning records-ip-notice">{messages.recordsIpNotice}</p>

  {#if store.tokens.length === 0}
    <p class="field-hint">{messages.recordsNoTokens}</p>
  {:else}
    <div class="field-row">
      <label for="records-token">{messages.recordsTokenLabel}</label>
      <select id="records-token" class="select" value={tokenId === null ? "" : String(tokenId)} onchange={pick}>
        {#if tokenId === null || !known}
          <option value="" disabled>{messages.recordsPickToken}</option>
        {/if}
        {#each store.tokens as token (token.id)}
          <option value={String(token.id)}>{plainText(token.label, TEXT_LIMITS.label)}</option>
        {/each}
      </select>
      {#if tokenId !== null}
        <button type="button" class="button button-small" disabled={records.loading} onclick={() => void records.reload()}>{messages.recordsRefresh}</button>
        <button type="button" class="button button-small" disabled={records.clearing || records.loading} onclick={() => (confirming = true)}>
          {records.clearing ? messages.recordsClearing : messages.recordsClear}
        </button>
      {/if}
    </div>
    {#if tokenId === null}
      <p class="field-hint">{messages.recordsPickToken}</p>
    {/if}
  {/if}

  <p class="field-hint">{messages.recordsUnrecognizedNote}</p>

  {#if clearedNote}
    <p class="notice notice-info records-cleared" role="status">{messages.recordsCleared}</p>
  {/if}
  {#if clearError !== null}
    <p class="notice notice-error" role="alert">{clearError}</p>
  {/if}

  {#if tokenId !== null}
    {#if records.loading}
      <p class="field-hint" role="status">{messages.recordsLoading}</p>
    {/if}
    {#if records.error !== null}
      <div class="notice notice-error" role="alert">
        <p>{messages.recordsLoadFailed} {describeSharingError(records.error)}</p>
        {#if !records.loaded}
          <button type="button" class="button button-small" onclick={() => void records.reload()}>{messages.recordsRetry}</button>
        {/if}
      </div>
    {/if}

    {#if records.loaded && records.records.length === 0 && records.error === null}
      <p class="records-empty">{messages.sharingEmptyRecords}</p>
    {:else if records.records.length > 0}
      <div class="token-table-wrap" aria-busy={records.loadingMore}>
        <table class="token-table records-table" aria-label={messages.recordsTitle}>
          <thead>
            <tr>
              <th scope="col">{messages.recordsColWhen}</th>
              <th scope="col">{messages.recordsColMethod}</th>
              <th scope="col">{messages.recordsColRoute}</th>
              <th scope="col">{messages.recordsColStatus}</th>
              <th scope="col">{messages.recordsColOutcome}</th>
              <th scope="col">{messages.recordsColOrigin}</th>
              <th scope="col">{messages.recordsColRepeats}</th>
              <th scope="col">{messages.recordsColSource}</th>
            </tr>
          </thead>
          <tbody>
            {#each records.records as record (record.id)}
              <tr data-record-id={record.id}>
                <td>{formatDateTime(record.occurred_at, true)}</td>
                <td>{accessMethodLabel(record.method)}</td>
                <td class="records-route">{plainText(record.route, TEXT_LIMITS.label)}</td>
                <td>{record.status}</td>
                <td>{accessOutcomeLabel(record.outcome)}</td>
                <td>{record.origin === null ? messages.recordsNoOrigin : plainText(record.origin, TEXT_LIMITS.label)}</td>
                <td>{record.occurrences}</td>
                <td>{accessSourceLabel(record.source)}</td>
              </tr>
            {/each}
          </tbody>
        </table>
      </div>
      {#if records.hasMore}
        <div class="token-more">
          <button type="button" class="button" disabled={records.loadingMore} onclick={() => void records.loadMore()}>
            {records.loadingMore ? messages.recordsLoadingMore : messages.recordsLoadMore}
          </button>
        </div>
      {/if}
    {/if}
  {/if}
</section>

{#if confirming}
  <SharingConfirmDialog
    title={messages.recordsClearTitle}
    paragraphs={[messages.recordsClearIpWarning, messages.recordsClearPermanent, messages.recordsClearUnaffected, messages.recordsUnrecognizedNote]}
    confirmLabel={messages.recordsClearConfirm}
    onConfirm={() => void clearRecords()}
    onCancel={() => (confirming = false)}
  />
{/if}
