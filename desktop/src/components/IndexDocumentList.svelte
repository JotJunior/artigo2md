<script lang="ts">
  // Lista de documentos do índice e nova tentativa dos que falharam (desktop-index, FR-019, FR-029; US1-4, US1-6, US6).
  // Filtro por estado e paginação por `offset` (100 por página; nunca carrega todos de uma vez). Os números e estados
  // vêm da API como estão: não aptos e ausentes aparecem com a explicação e nunca são somados aos aptos. O caminho do
  // documento só é mostrado na tela: não vai a registro, log nem armazenamento (FR-036).
  import * as api from "../lib/api";
  import { describeIndexError } from "../lib/index-errors";
  import { workerNeedsWarning } from "../lib/index-actions";
  import {
    indexActionAnnouncement,
    indexDocumentStateLabel,
    indexMessages,
    indexNotEligibleReasonLabel,
    indexPageRangeText,
    indexSelectedText,
  } from "../lib/index-messages";
  import type { IndexStore } from "../lib/index.svelte";
  import { formatDateTime } from "../lib/processing-messages";
  import { INDEX_DOCUMENT_STATES, type AppError, type EmbedWorkerState, type IndexDocument } from "../lib/types";
  import ConfirmDialog from "./ConfirmDialog.svelte";

  interface Props {
    store: IndexStore;
    workerState: EmbedWorkerState | null;
    onAnnounce: (text: string) => void;
  }

  let { store, workerState, onAnnounce }: Props = $props();

  /** Tamanho da página: o padrão da API (FR-019; máximo 500). */
  const PAGE_SIZE = 100;
  /** Limite de documentos num pedido de nova tentativa por lista (FR-029). */
  const RETRY_LIMIT = 100;

  let filter = $state<string>("");
  let offset = $state(0);
  let documents = $state<IndexDocument[]>([]);
  let total = $state(0);
  let loading = $state(false);
  let listError = $state<string | null>(null);
  let selected = $state<number[]>([]);
  let notice = $state<string | null>(null);
  let pending = $state<(() => Promise<void>) | null>(null);
  let ticket = 0;

  let status = $derived(store.status);
  let failedCount = $derived(status?.counts.failed ?? 0);
  /** Muda quando contagens ou pedido mudam: é o sinal para reler a página (motivo atual de cada documento, US6-5). */
  let signature = $derived(status === null ? "" : `${JSON.stringify(status.counts)}|${status.currentRequest?.id ?? ""}|${status.currentRequest?.done ?? ""}`);

  let retryDisabledReason = $derived.by((): string | null => {
    if (store.archived) return indexMessages.disabledArchived;
    if (store.busy) return indexMessages.disabledBusy;
    if (failedCount === 0) return indexMessages.disabledNoFailed;
    if (status?.currentRequest != null) return indexMessages.disabledRequestRunning;
    return null;
  });
  let retrySelectedDisabled = $derived(retryDisabledReason !== null || selected.length === 0);

  async function load(): Promise<void> {
    const projectId = store.projectId;
    if (projectId === null) return;
    const mine = ++ticket;
    loading = true;
    try {
      const page = await api.listIndexDocuments(projectId, { ...(filter === "" ? {} : { state: filter }), limit: PAGE_SIZE, offset });
      if (mine !== ticket) return;
      documents = page.documents;
      total = page.total;
      listError = null;
    } catch (raw) {
      if (mine !== ticket) return;
      listError = describeIndexError(raw as AppError);
    } finally {
      if (mine === ticket) loading = false;
    }
  }

  // Lê a página ao abrir, ao mudar filtro/página e quando as contagens ou o pedido mudam.
  $effect(() => {
    void filter;
    void offset;
    void signature;
    if (signature === "") return;
    void load();
  });

  function setFilter(value: string): void {
    filter = value;
    offset = 0;
    selected = [];
  }

  function toggle(documentId: number): void {
    notice = null;
    selected = selected.includes(documentId) ? selected.filter((id) => id !== documentId) : [...selected, documentId];
  }

  function gate(run: () => Promise<void>): void {
    if (workerNeedsWarning(workerState)) {
      pending = run;
      return;
    }
    void run();
  }

  async function confirmAnyway(): Promise<void> {
    const run = pending;
    pending = null;
    if (run !== null) await run();
  }

  async function retry(ids: number[] | null): Promise<void> {
    const projectId = store.projectId;
    if (projectId === null) return;
    const result = await store.perform(() => api.retryIndexDocuments(projectId, ids ?? undefined), "generic");
    if (result.ok) {
      selected = [];
      onAnnounce(indexActionAnnouncement("retry", result.value.documentCount));
    }
  }

  function retryAll(): void {
    if (retryDisabledReason !== null) return;
    notice = null;
    gate(() => retry(null));
  }

  function retrySelected(): void {
    if (retrySelectedDisabled) return;
    if (selected.length > RETRY_LIMIT) {
      notice = `${indexMessages.selectionTooLarge} ${indexMessages.selectionTooLargeHint}`;
      return;
    }
    notice = null;
    const ids = [...selected];
    gate(() => retry(ids));
  }

  /** Explicação por documento: `message` da API; sem ela, o motivo conhecido de um não apto. */
  function explanation(document: IndexDocument): string {
    if (document.message !== null && document.message !== "") return document.message;
    return document.state === "not_eligible" ? indexNotEligibleReasonLabel(document.reason) : "";
  }
</script>

<section class="index-documents" aria-labelledby="index-documents-title" data-index-documents>
  <h3 id="index-documents-title">{indexMessages.documentsTitle}</h3>

  <div class="index-documents-tools">
    <label>
      {indexMessages.filterLabel}
      <select value={filter} onchange={(event) => setFilter(event.currentTarget.value)} data-index-filter>
        <option value="">{indexMessages.filterAll}</option>
        {#each INDEX_DOCUMENT_STATES as state (state)}
          <option value={state}>{indexDocumentStateLabel(state)}</option>
        {/each}
      </select>
    </label>
    <button type="button" class="button" data-index-retry-all disabled={retryDisabledReason !== null} onclick={retryAll}>
      {indexMessages.retryAll}{failedCount > 0 ? ` (${failedCount})` : ""}
    </button>
    <button type="button" class="button" data-index-retry-selected disabled={retrySelectedDisabled} onclick={retrySelected}>
      {indexMessages.retrySelected}
    </button>
  </div>
  {#if retryDisabledReason !== null}
    <p class="field-hint" data-index-retry-reason>{retryDisabledReason}</p>
  {/if}
  {#if selected.length > 0}
    <p class="field-hint" data-index-selected aria-label={indexMessages.selectionLabel}>{indexSelectedText(selected.length)}</p>
  {:else if retryDisabledReason === null}
    <p class="field-hint" data-index-select-hint>{indexMessages.retrySelectedNone}</p>
  {/if}
  {#if notice !== null}
    <p class="notice notice-warning" data-index-list-notice>{notice}</p>
  {/if}
  {#if listError !== null}
    <p class="notice notice-error" role="alert" data-index-list-error>{indexMessages.listError} {listError}</p>
  {/if}

  {#if loading && documents.length === 0}
    <p class="tree-empty">{indexMessages.listLoading}</p>
  {:else if documents.length === 0}
    <p class="tree-empty" data-index-empty>{indexMessages.emptyList}</p>
  {:else}
    <ul class="index-document-list" data-index-document-list>
      {#each documents as document (document.documentId)}
        <li class="index-document" data-document-id={document.documentId} data-document-state={document.state}>
          {#if document.state === "failed"}
            <input
              type="checkbox"
              aria-label={`${indexMessages.selectDocument}: ${document.path}`}
              checked={selected.includes(document.documentId)}
              onchange={() => toggle(document.documentId)}
            />
          {/if}
          <span class="index-document-path">{document.path}</span>
          <span class="index-document-state"><strong>{indexDocumentStateLabel(document.state)}</strong></span>
          {#if document.state === "failed"}
            <span class="index-document-meta">{indexMessages.attemptsLabel}: {document.attempts}</span>
            {#if document.failedAt !== null}
              <span class="index-document-meta">{indexMessages.failedAtLabel}: {formatDateTime(document.failedAt)}</span>
            {/if}
          {/if}
          {#if explanation(document) !== ""}
            <span class="index-document-message">{explanation(document)}</span>
          {/if}
        </li>
      {/each}
    </ul>
  {/if}

  <div class="index-pagination">
    <span data-index-page-range>{indexPageRangeText(offset, documents.length, total)}</span>
    <button type="button" class="button" disabled={offset === 0} onclick={() => (offset = Math.max(0, offset - PAGE_SIZE))}>{indexMessages.previousPage}</button>
    <button type="button" class="button" disabled={offset + documents.length >= total} onclick={() => (offset += PAGE_SIZE)}>{indexMessages.nextPage}</button>
  </div>
</section>

{#if pending !== null}
  <ConfirmDialog
    title={indexMessages.noConsumerTitle}
    message={indexMessages.noConsumerBody}
    confirmLabel={indexMessages.indexAnyway}
    onConfirm={() => void confirmAnyway()}
    onCancel={() => (pending = null)}
  />
{/if}
