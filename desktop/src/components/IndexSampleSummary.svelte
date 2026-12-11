<script lang="ts">
  // Resultado da amostra e estimativa da carga completa (desktop-index, FR-025; US4-3). Mostra os números como a API os
  // devolveu e a estimativa com o `label` da própria API seguido de "estimativa, não garantia". Amostra em curso
  // (`finished = false`) aparece como em andamento, sem resultado final. Reusado pelo diálogo de confirmação (8.3).
  import {
    formatDurationSeconds,
    formatFailureRate,
    indexBytesText,
    indexChunksText,
    indexEstimateHeading,
    indexMessages,
  } from "../lib/index-messages";
  import type { SampleResult } from "../lib/types";

  interface Props {
    sample: SampleResult;
  }

  let { sample }: Props = $props();
</script>

{#if !sample.finished}
  <p class="index-sample-running" data-index-sample-running>{indexMessages.sampleRunning}</p>
{:else}
  <div class="index-sample" data-index-sample>
    <h3>{indexMessages.sampleResultTitle}</h3>
    <dl class="index-counts">
      <div class="index-count"><dt>{indexMessages.sampleDocuments}</dt><dd data-sample="documents">{sample.documents}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleIndexed}</dt><dd data-sample="indexed">{sample.indexed}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleFailed}</dt><dd data-sample="failed">{sample.failed}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleFailureRate}</dt><dd data-sample="failureRate">{formatFailureRate(sample.failureRate)}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleTime}</dt><dd data-sample="seconds">{formatDurationSeconds(sample.measured.seconds)}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleBytes}</dt><dd data-sample="bytes">{indexBytesText(sample.measured.bytes)}</dd></div>
      <div class="index-count"><dt>{indexMessages.sampleChunks}</dt><dd data-sample="chunks">{indexChunksText(sample.measured.chunks)}</dd></div>
    </dl>
    <h3 data-index-estimate-heading>{indexEstimateHeading(sample.fullLoadEstimate.label)}</h3>
    <dl class="index-counts" data-index-estimate>
      <div class="index-count"><dt>{indexMessages.estimateDocuments}</dt><dd>{sample.fullLoadEstimate.documents}</dd></div>
      <div class="index-count"><dt>{indexMessages.estimateTime}</dt><dd>{formatDurationSeconds(sample.fullLoadEstimate.seconds)}</dd></div>
      <div class="index-count"><dt>{indexMessages.estimateBytes}</dt><dd>{indexBytesText(sample.fullLoadEstimate.bytes)}</dd></div>
    </dl>
  </div>
{/if}
