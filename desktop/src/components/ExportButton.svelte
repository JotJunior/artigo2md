<script lang="ts">
  import { describeProcessingError } from "../lib/processing-errors";
  import { formatBytes, processingMessages as t } from "../lib/processing-messages";
  import { exportState, processingState } from "../lib/processing.svelte";

  interface Props {
    projectId: number;
    /** Porta da API em uso, citada na mensagem de API indisponível. */
    port?: number;
  }

  let { projectId, port }: Props = $props();

  let canExport = $derived(processingState.hasAnyResult && !exportState.running);
  let errorText = $derived(exportState.error === null ? null : describeProcessingError(exportState.error, { context: "export", port }));
  /** `saved: false` é o diálogo de salvar cancelado: nenhuma mensagem (FR-026). */
  let saved = $derived(exportState.lastOutcome !== null && exportState.lastOutcome.saved);
</script>

<div class="export-box">
  <button type="button" class="button" disabled={!canExport} onclick={() => void exportState.start(projectId)}>
    {exportState.running ? t.exporting : t.exportMarkdown}
  </button>
  {#if !processingState.hasAnyResult && processingState.loaded}
    <span class="field-hint">{t.nothingToExport}</span>
  {/if}
  {#if !exportState.running && saved}
    <p class="notice notice-info" role="status">
      {t.exportDone}{#if exportState.lastOutcome?.sizeBytes != null}: {t.exportSavedSize} {formatBytes(exportState.lastOutcome.sizeBytes)}{/if}.
      {t.exportReadmeNote}
    </p>
  {/if}
  {#if errorText}<p class="notice notice-error" role="alert">{errorText}</p>{/if}
</div>
