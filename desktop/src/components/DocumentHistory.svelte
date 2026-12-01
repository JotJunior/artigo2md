<script lang="ts">
  import { reprocessDocument, retryDocument } from "../lib/api";
  import { describeProcessingError } from "../lib/processing-errors";
  import {
    eventTypeLabel,
    formatDateTime,
    formatScore,
    processingMessages as t,
  } from "../lib/processing-messages";
  import { asAppError, historyState as history, processingState } from "../lib/processing.svelte";
  import { statusDisplay } from "../lib/project-status";
  import type { AppError } from "../lib/types";
  import Icon from "./Icon.svelte";
  import EngineDialog from "./EngineDialog.svelte";
  import JobAttempts from "./JobAttempts.svelte";

  interface Props {
    projectId: number;
    documentId: number;
    /** `null` quando o nome não é conhecido: a tela mostra o id, nunca um nome suposto. */
    name: string | null;
    /** Status mais recente que a tela conhece (monitor ou árvore); o núcleo relê o do servidor antes de agir. */
    status: string | undefined;
    /** Projeto ativo: só nele as ações que criam job existem (FR-024). */
    writable: boolean;
    onOpenMarkdown: (documentId: number) => void;
    /** Depois de pedir um job novo (ou de a ação falhar): o painel reconsulta a árvore. */
    onRequeued: () => void;
    port?: number;
  }

  let { projectId, documentId, name, status, writable, onOpenMarkdown, onRequeued, port }: Props = $props();

  let titleEl = $state<HTMLElement | null>(null);
  let busy = $state(false);
  let notice = $state<{ text: string; error: boolean } | null>(null);
  let engineOpen = $state(false);
  let expanded = $state<ReadonlySet<number>>(new Set());

  let displayName = $derived(name ?? `${t.documentFallbackName} ${documentId}`);
  let canRetry = $derived(writable && (status === "failed" || status === "cancelled"));
  let canReprocess = $derived(writable && (status === "succeeded" || status === "failed" || status === "cancelled"));
  let current = $derived(history.current);
  let unprocessed = $derived(
    history.eventsLoaded &&
      history.currentLoaded &&
      history.jobIds.length === 0 &&
      history.partErrors.events === null &&
      history.partErrors.result === null,
  );

  function partMessage(prefix: string, error: AppError | null): string | null {
    return error === null ? null : `${prefix} ${describeProcessingError(error, { port })}`;
  }
  let eventsError = $derived(partMessage(t.eventsPartError, history.partErrors.events));
  let resultError = $derived(partMessage(t.resultPartError, history.partErrors.result));
  let jobsError = $derived(partMessage(t.jobsPartError, history.partErrors.jobs));

  function toggleJob(jobId: number): void {
    const next = new Set(expanded);
    if (next.has(jobId)) {
      next.delete(jobId);
    } else {
      next.add(jobId);
      void history.loadJob(jobId);
    }
    expanded = next;
  }

  // O controle que abriu a ação pode ter saído da tela (o status mudou): o foco vai para o título (Decision 17).
  function focusTitleIfLost(): void {
    queueMicrotask(() => {
      if (document.activeElement === null || document.activeElement === document.body) titleEl?.focus();
    });
  }

  /** Pede um job novo (tentar de novo ou reprocessar); um pedido por vez (FR-020, FR-022). */
  async function requeue(request: () => ReturnType<typeof retryDocument>): Promise<void> {
    if (busy) return;
    busy = true;
    notice = null;
    try {
      const outcome = await request();
      notice = { text: outcome.failedToQueue ? t.requeueFailedToQueue : t.requeued, error: outcome.failedToQueue };
    } catch (raw) {
      notice = { text: describeProcessingError(asAppError(raw), { context: "document-action", port }), error: true };
    } finally {
      busy = false;
    }
    history.reload();
    void processingState.refresh();
    onRequeued();
    focusTitleIfLost();
  }

  function onRetry(event: MouseEvent): void {
    (event.currentTarget as HTMLElement).focus();
    void requeue(() => retryDocument(projectId, documentId));
  }

  function onReprocessClick(event: MouseEvent): void {
    (event.currentTarget as HTMLElement).focus();
    engineOpen = true;
  }

  function closeEngine(): void {
    engineOpen = false;
    focusTitleIfLost();
  }

  function confirmEngine(engine: string): void {
    engineOpen = false;
    void requeue(() => reprocessDocument(projectId, documentId, engine));
  }
</script>

<section class="document-history" aria-labelledby="document-history-title">
  <h2 id="document-history-title" tabindex="-1" bind:this={titleEl}>{t.historyTitle}: {displayName}</h2>

  {#if canRetry || canReprocess}
    <div class="history-actions">
      {#if canRetry}
        <button type="button" class="button button-small" disabled={busy} onclick={onRetry}>{t.retry}</button>
      {/if}
      {#if canReprocess}
        <button type="button" class="button button-small" disabled={busy} onclick={onReprocessClick}>
          {t.reprocessWithOtherEngine}
        </button>
      {/if}
    </div>
  {/if}
  {#if notice}
    <p class="notice {notice.error ? 'notice-error' : 'notice-info'}" role={notice.error ? "alert" : "status"}>{notice.text}</p>
  {/if}

  {#if unprocessed}<p class="tree-empty">{t.notProcessedYet}</p>{/if}
  {#if resultError}<p class="notice notice-error" role="alert">{resultError}</p>{/if}
  {#if jobsError}<p class="notice notice-error" role="alert">{jobsError}</p>{/if}

  {#if current}
    <section class="current-result" aria-labelledby="current-result-title">
      <h3 id="current-result-title">{t.currentResult}</h3>
      <p>
        Job {current.jobId} · {t.engineUsedLabel}: {current.engine} ·
        <span title={current.createdAt}>{formatDateTime(current.createdAt)}</span>
      </p>
      {#if current.quality}
        <p>
          {t.scoreLabel}: <span title={String(current.quality.score)}>{formatScore(current.quality.score)}</span>
          · {current.quality.accepted ? t.accepted : t.notAccepted}
        </p>
      {/if}
      {#if current.warnings.length > 0}
        <ul class="monitor-warnings" aria-label={t.warningsLabel}>
          {#each current.warnings as warning, index (index)}
            <li><Icon name="warning" />{warning}</li>
          {/each}
        </ul>
      {/if}
      <button type="button" class="button button-small" onclick={() => onOpenMarkdown(documentId)}>{t.openMarkdown}</button>
      <JobAttempts attempts={current.attempts} />
    </section>
  {/if}

  {#if history.jobIds.length > 0}
    <section aria-labelledby="history-jobs-title">
      <h3 id="history-jobs-title">{t.jobsTitle}</h3>
      <ul class="job-list">
        {#each history.jobIds as jobId (jobId)}
          {@const summary = history.summaries.get(jobId)}
          {@const detail = history.details.get(jobId)}
          {@const open = expanded.has(jobId)}
          <li class="job-item" data-job-id={jobId}>
            <div class="monitor-line">
              <strong>Job {jobId}</strong>
              {#if summary}
                {@const display = statusDisplay(summary.status)}
                <span class="status-badge status-{display.tone}" data-status={summary.status}>
                  <Icon name={display.icon} />{display.label}
                </span>
              {/if}
              {#if current?.jobId === jobId}<span class="status-badge status-success">{t.currentResult}</span>{/if}
              <button type="button" class="button button-small" aria-expanded={open} onclick={() => toggleJob(jobId)}>
                {open ? t.hideAttempts : t.showAttempts}
              </button>
            </div>
            {#if summary}
              <p class="field-hint">
                {t.engineRequestedLabel}: {summary.requestedEngine} · {t.requestedAtLabel}:
                <span title={summary.requestedAt}>{formatDateTime(summary.requestedAt)}</span> ·
                {t.startedAtLabel}: <span title={summary.startedAt ?? undefined}>{formatDateTime(summary.startedAt)}</span> ·
                {t.finishedAtLabel}: <span title={summary.finishedAt ?? undefined}>{formatDateTime(summary.finishedAt)}</span>
              </p>
              {#if summary.errorSummary}<p class="attempt-error">{t.errorLabel}: {summary.errorSummary}</p>{/if}
            {/if}
            {#if open}
              {#if detail === undefined || detail.state === "loading"}
                <p class="field-hint" role="status">{t.loading}</p>
              {:else if detail.state === "error"}
                <p class="notice notice-error" role="alert">
                  {t.jobDetailsError} {describeProcessingError(detail.error, { port })}
                </p>
              {:else}
                <JobAttempts attempts={detail.details.attempts} />
              {/if}
            {/if}
          </li>
        {/each}
      </ul>
    </section>
  {/if}

  <section aria-labelledby="history-timeline-title">
    <h3 id="history-timeline-title">{t.timelineTitle}</h3>
    {#if eventsError}<p class="notice notice-error" role="alert">{eventsError}</p>{/if}
    {#if history.loadingEvents && !history.eventsLoaded}
      <p class="field-hint" role="status">{t.loading}</p>
    {:else if history.eventsLoaded && history.events.length === 0}
      <p class="field-hint">{t.noEvents}</p>
    {/if}
    {#if history.events.length > 0}
      <ol class="timeline">
        {#each history.events as event (event.id)}
          <li>
            <span class="tree-note" title={event.occurredAt}>{formatDateTime(event.occurredAt)}</span>
            <strong>{eventTypeLabel(event.eventType)}</strong>{#if event.message}: {event.message}{/if}
          </li>
        {/each}
      </ol>
    {/if}
    {#if history.nextOffset !== null}
      <button type="button" class="button button-small" disabled={history.loadingEvents} onclick={() => void history.loadMore()}>
        {t.loadMore}
      </button>
    {/if}
  </section>
</section>

{#if engineOpen}
  <EngineDialog documentName={displayName} onConfirm={confirmEngine} onCancel={closeEngine} />
{/if}
