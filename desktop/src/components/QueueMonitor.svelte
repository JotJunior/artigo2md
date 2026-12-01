<script lang="ts">
  import { messages } from "../lib/messages";
  import { describeProcessingError } from "../lib/processing-errors";
  import { formatDateTime, hiddenCountText, mostRecentText, processingMessages as t } from "../lib/processing-messages";
  import { FINAL_STATUSES, processingState as store, type MonitorRow } from "../lib/processing.svelte";
  import { statusDisplay } from "../lib/project-status";
  import ConfirmDialog from "./ConfirmDialog.svelte";
  import Icon from "./Icon.svelte";

  interface Props {
    selectedDocumentId: number | null;
    /** Seleciona o documento (abre o histórico dele). */
    onSelect: (documentId: number) => void;
    /** O projeto não existe mais (404): a lista avisa e volta (FR-008). */
    onGone: () => void;
    /** Porta da API em uso, citada na mensagem de API indisponível. */
    port?: number;
  }

  let { selectedDocumentId, onSelect, onGone, port }: Props = $props();

  let root = $state<HTMLElement | null>(null);
  let titleEl = $state<HTMLElement | null>(null);
  /** Documento cujo "Cancelar" aguarda confirmação. */
  let confirming = $state<number | null>(null);
  let notice = $state<string | null>(null);

  let rows = $derived(store.visibleRows);
  let ids = $derived(rows.map((row) => row.documentId));
  let confirmingRow = $derived(confirming === null ? null : (store.rows.get(confirming) ?? null));
  let streamMessage = $derived(store.streamError === null ? null : describeProcessingError(store.streamError, { port }));
  let loadMessage = $derived(store.loadError === null ? null : describeProcessingError(store.loadError, { port }));
  let showFinished = $derived(store.finishedTotal > 0);

  function displayName(row: MonitorRow): string {
    return row.name ?? `${t.documentFallbackName} ${row.documentId}`;
  }

  // Projeto removido por outro cliente: avisa a lista, que mostra a mensagem e volta (FR-008).
  $effect(() => {
    if (store.stream === "gone") onGone();
  });

  // Gestão de foco (research Decision 17): se a linha que tinha o foco sai do monitor, o foco vai para a próxima
  // linha, ou a anterior, ou o título. O `pre` guarda onde o foco estava antes de o DOM mudar.
  let focusedRow: { id: number; index: number } | null = null;
  $effect.pre(() => {
    void ids;
    focusedRow = null;
    const active = document.activeElement;
    const item = active instanceof HTMLElement ? active.closest<HTMLElement>("[data-active-row]") : null;
    if (item === null || root === null || !root.contains(item)) return;
    const all = Array.from(root.querySelectorAll<HTMLElement>("[data-active-row]"));
    focusedRow = { id: Number(item.dataset.activeRow), index: all.indexOf(item) };
  });
  $effect(() => {
    void ids;
    const lost = focusedRow;
    focusedRow = null;
    if (lost === null || root === null || root.querySelector(`[data-active-row="${lost.id}"]`) !== null) return;
    const buttons = Array.from(root.querySelectorAll<HTMLElement>("[data-active-row] .monitor-select"));
    (buttons[Math.min(lost.index, buttons.length - 1)] ?? titleEl)?.focus();
  });

  function askCancel(event: MouseEvent, documentId: number): void {
    // O foco volta a este botão ao fechar a confirmação (a WebKit não foca botões no clique).
    (event.currentTarget as HTMLElement).focus();
    notice = null;
    confirming = documentId;
  }

  function closeConfirm(): void {
    confirming = null;
    // O botão que abriu a confirmação pode ter saído da lista (job finalizado): o foco vai para o título.
    queueMicrotask(() => {
      if (document.activeElement === null || document.activeElement === document.body) titleEl?.focus();
    });
  }

  async function confirmCancel(): Promise<void> {
    const documentId = confirming;
    closeConfirm();
    if (documentId === null) return;
    const outcome = await store.cancel(documentId);
    if (outcome.ok) return;
    notice = outcome.reason === "error" ? describeProcessingError(outcome.error, { port }) : t.cancelUnavailable;
  }
</script>

<section class="queue-monitor" bind:this={root} aria-labelledby="queue-monitor-title">
  <div class="monitor-header">
    <h2 id="queue-monitor-title" tabindex="-1" bind:this={titleEl}>{t.monitorTitle}</h2>
    <button type="button" class="button button-small" onclick={() => void store.refresh()}><Icon name="refresh" small />{t.refresh}</button>
  </div>

  {#if store.stream === "connecting"}
    <p class="field-hint" role="status">{t.streamConnecting}</p>
  {:else if store.stream === "interrupted"}
    <!-- A reconexão é automática; o botão refaz a tentativa na hora (spec, edge case "API indisponível"). -->
    <div class="notice notice-warning" role="status">
      <p>{t.streamInterrupted}</p>
      <button type="button" class="button button-small" onclick={() => store.retryStream()}>{t.retryStream}</button>
    </div>
  {:else if store.stream === "refused"}
    <div class="notice notice-warning" role="alert">
      <p>{t.streamInterrupted}{streamMessage ? `: ${streamMessage}` : ""}</p>
      <button type="button" class="button button-small" onclick={() => store.retryStream()}>{t.retryStream}</button>
    </div>
  {:else if store.stream === "gone"}
    <p class="notice notice-error" role="alert">{messages.projectGone}</p>
  {/if}

  {#if store.consumerWarning}
    <p class="notice notice-warning" role="status">{t.processingStalled}. {t.processingStalledHint}</p>
  {/if}
  {#if loadMessage}<p class="notice notice-error" role="alert">{loadMessage}</p>{/if}
  {#if notice}<p class="notice notice-error" role="alert">{notice}</p>{/if}

  {#if !store.loaded && store.stream !== "gone"}
    <p class="field-hint" role="status">{t.loadingSnapshot}</p>
  {:else if rows.length === 0 && store.loadError === null && store.stream !== "gone"}
    <p class="tree-empty">{t.emptyQueue}</p>
  {/if}

  {#if rows.length > 0}
    <ul class="monitor-list">
      {#each rows as row (row.documentId)}
        {@const status = statusDisplay(row.status)}
        {@const name = displayName(row)}
        <li class="monitor-row" class:selected={row.documentId === selectedDocumentId} data-active-row={row.documentId}>
          <div class="monitor-line">
            <button
              type="button"
              class="link-button monitor-select"
              aria-pressed={row.documentId === selectedDocumentId}
              onclick={() => onSelect(row.documentId)}
            >
              {name}
            </button>
            <span class="status-badge status-{status.tone}" data-status={row.status}>
              <Icon name={status.icon} />{status.label}
            </span>
            {#if row.attempt !== null}<span class="tree-note">{t.attemptLabel} {row.attempt}</span>{/if}
            {#if row.status === "pending" || row.status === "running"}
              <button
                type="button"
                class="button button-small"
                aria-label={`${t.cancel}: ${name}`}
                disabled={row.cancelPending}
                onclick={(event) => askCancel(event, row.documentId)}
              >
                {row.cancelPending ? t.cancelling : t.cancel}
              </button>
            {/if}
          </div>
          <p class="field-hint">
            {t.engineRequestedLabel}: {row.requestedEngine ?? "—"} · {t.requestedAtLabel}:
            <span title={row.requestedAt ?? undefined}>{formatDateTime(row.requestedAt)}</span>
          </p>
          {#if row.lastMessage}<p class="monitor-message">{t.lastMessageLabel}: {row.lastMessage}</p>{/if}
          {#if row.warnings.length > 0}
            <ul class="monitor-warnings" aria-label={t.warningsLabel}>
              {#each row.warnings as warning, index (index)}
                <li><Icon name="warning" />{warning}</li>
              {/each}
            </ul>
          {/if}
        </li>
      {/each}
    </ul>
    {#if store.hiddenActiveCount > 0}
      <div class="monitor-more">
        <button type="button" class="button button-small" onclick={() => store.showMore()}>{t.showMore}</button>
        <span class="field-hint">{hiddenCountText(store.hiddenActiveCount)}</span>
      </div>
    {/if}
  {/if}

  {#if showFinished}
    <section class="monitor-finished" aria-labelledby="queue-finished-title">
      <h3 id="queue-finished-title">{t.finishedThisSession}</h3>
      <p class="field-hint">
        {#each FINAL_STATUSES as final, index (final)}{index > 0 ? " · " : ""}{statusDisplay(final).label}: {store.finishedCounts[final]}{/each}
        {#if store.finishedTruncated} ({mostRecentText(store.finished.length)}){/if}
      </p>
      <ul class="monitor-list">
        {#each store.visibleFinished as row (row.jobId ?? row.documentId)}
          {@const status = statusDisplay(row.status)}
          <li class="monitor-row" class:selected={row.documentId === selectedDocumentId} data-finished-row={row.documentId}>
            <div class="monitor-line">
              <button
                type="button"
                class="link-button monitor-select"
                aria-pressed={row.documentId === selectedDocumentId}
                onclick={() => onSelect(row.documentId)}
              >
                {displayName(row)}
              </button>
              <span class="status-badge status-{status.tone}" data-status={row.status}>
                <Icon name={status.icon} />{status.label}
              </span>
            </div>
            {#if row.lastMessage}<p class="monitor-message">{row.lastMessage}</p>{/if}
          </li>
        {/each}
      </ul>
      {#if store.hiddenFinishedCount > 0}
        <div class="monitor-more">
          <button type="button" class="button button-small" onclick={() => store.showMoreFinished()}>{t.showMore}</button>
          <span class="field-hint">{hiddenCountText(store.hiddenFinishedCount)}</span>
        </div>
      {/if}
    </section>
  {/if}
</section>

{#if confirming !== null}
  <ConfirmDialog
    title={t.cancelConfirmTitle}
    message={confirmingRow ? `${displayName(confirmingRow)}: ${t.cancelConfirmMessage}` : t.cancelConfirmMessage}
    confirmLabel={t.cancelConfirmAction}
    onConfirm={() => void confirmCancel()}
    onCancel={closeConfirm}
  />
{/if}
