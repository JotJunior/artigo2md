<script lang="ts">
  import { describeError } from "../lib/api-errors";
  import { messages } from "../lib/messages";
  import type { AddedSource } from "../lib/types";

  interface Props {
    sources: AddedSource[];
    /** Itens ignorados por não serem pasta nem PDF (soltar ou escolher). */
    ignored?: string[];
    /** A pessoa cancelou a operação (FR-047). */
    cancelled?: boolean;
    onDismiss: () => void;
  }

  let { sources, ignored = [], cancelled = false, onDismiss }: Props = $props();

  const copyReasons: Record<string, string> = {
    permissionDenied: messages.copyReasonPermissionDenied,
    noSpace: messages.copyReasonNoSpace,
    notFound: messages.copyReasonNotFound,
    outsideFolder: messages.copyReasonOutsideFolder,
    io: messages.copyReasonIo,
  };
  const reasonText = (reason: string): string => copyReasons[reason] ?? messages.copyReasonIo;
</script>

<section class="operation-report notice" aria-label={messages.operationReport}>
  <header class="operation-report-header">
    <strong>{messages.operationReport}</strong>
    <button type="button" class="button button-small" onclick={onDismiss}>{messages.close}</button>
  </header>

  {#if cancelled}<p class="notice notice-warning" role="status">{messages.reportCancelled}</p>{/if}

  {#each sources as source, index (index)}
    <div class="report-source">
      <h3>{source.displayName}</h3>
      {#if source.error}
        <p class="notice notice-error" role="alert">
          {describeError(source.error, { context: source.copiedUnregistered ? "register-copy" : "generic" })}
        </p>
      {/if}
      {#if source.cancelled}<p>{messages.reportCancelledItem}</p>{:else if !source.registered}<p>{messages.reportNotRegistered}</p>{/if}
      {#if source.noPdf}<p>{messages.reportNoPdf}</p>{/if}
      <ul>
        <li>{source.created} {messages.reportCreated}</li>
        <li>{source.existing} {messages.reportExisting}</li>
        {#if source.nonUtf8Skipped > 0}<li>{source.nonUtf8Skipped} {messages.reportNonUtf8}</li>{/if}
        {#if source.symlinksIgnored > 0}<li>{source.symlinksIgnored} {messages.reportSymlinks}</li>{/if}
      </ul>
      {#if source.rejected.length > 0}
        <p>{source.rejected.length} {messages.reportRejected}:</p>
        <ul>
          {#each source.rejected as item, i (i)}
            <li>{item.relativePath}: {item.message}</li>
          {/each}
        </ul>
      {/if}
      {#if source.inaccessible.length > 0}
        <p>{source.inaccessible.length} {messages.reportInaccessible}:</p>
        <ul>
          {#each source.inaccessible as name, i (i)}<li>{name}</li>{/each}
        </ul>
      {/if}
      {#if source.copyFailures.length > 0}
        <p>{source.copyFailures.length} {messages.reportCopyFailures}:</p>
        <ul>
          {#each source.copyFailures as failure, i (i)}
            <li>{failure.relativePath}: {reasonText(failure.reason)}</li>
          {/each}
        </ul>
      {/if}
      {#if source.copiedUnregistered}
        <!-- Fonte registrada sem erro: só as cópias dos recusados ficaram sem registro (FR-016). -->
        <p class="notice notice-warning">
          {source.registered && !source.error && source.rejected.length > 0
            ? messages.reportRejectedCopiesUnregistered
            : messages.reportCopiedUnregistered}
        </p>
      {/if}
    </div>
  {/each}

  {#if ignored.length > 0}
    <p>{ignored.length} {messages.reportIgnored}:</p>
    <ul>
      {#each ignored as name, i (i)}<li>{name}</li>{/each}
    </ul>
  {/if}
</section>
