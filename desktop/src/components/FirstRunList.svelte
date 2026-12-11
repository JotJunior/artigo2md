<script lang="ts">
  import type { InfraStore } from "../lib/infra.svelte";
  import {
    downloadConfirmText,
    formatTime,
    indexModelsCurrentText,
    indexModelsMessages,
    indexModelsProgressText,
    indexModelsVerifiedText,
    messages,
    progressText,
    stepNames,
    stepStateLabel,
  } from "../lib/messages";
  import { stepFailureText } from "../lib/infra-announce";
  import { TONE_ICONS, stepTone } from "../lib/infra-tones";
  import type { FirstRunStep, StepKind } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    store: InfraStore;
    steps: FirstRunStep[];
    /** Outra instância controla a infraestrutura: nenhuma ação. */
    readOnly: boolean;
  }

  let { store, steps, readOnly }: Props = $props();

  // Etapa cujo pedido de confirmação está aberto: nada é baixado sem o "Baixar agora" (FR-031).
  let confirming = $state<StepKind | null>(null);

  let allDone = $derived(steps.length > 0 && steps.every((step) => step.state === "done"));
  let locked = $derived(readOnly || store.pending !== null);

  function actionLabel(step: FirstRunStep): string {
    if (step.step === "indexModels") return step.state === "failed" ? indexModelsMessages.retry : indexModelsMessages.prepare;
    if (step.state === "failed") return step.failure === "interrupted" ? messages.resumeDownload : messages.retryDownload;
    if (step.failure === "interrupted") return messages.resumeDownload;
    return step.step === "images" ? messages.prepareImages : messages.prepareModels;
  }

  function confirmDownload(kind: StepKind): void {
    confirming = null;
    void store.prepare(kind);
  }

  function percent(step: FirstRunStep): number | null {
    // A etapa de modelos de indexação nunca mostra barra nem percentual (FR-012): só o modelo, a contagem e a hora.
    if (step.step === "indexModels") return null;
    if (step.totalBytes === null || step.totalBytes <= 0 || step.downloadedBytes === null) return null;
    return Math.min(100, Math.floor((step.downloadedBytes / step.totalBytes) * 100));
  }
</script>

<section class="infra-section" aria-labelledby="first-run-title">
  <h2 id="first-run-title">{messages.firstRunTitle}</h2>
  <p class="infra-muted">{allDone ? messages.firstRunAllDone : messages.firstRunIntro}</p>

  <ul class="first-run-list plain-list">
    {#each steps as step (step.step)}
      <li
        class="first-run-step"
        class:step-attention={store.attention === step.step}
        data-step={step.step}
        aria-busy={step.state === "downloading"}
      >
        <div class="infra-row">
          <strong>{stepNames[step.step]}</strong>
          <span class="state-pill" data-state={step.state} role="status"><Icon name={TONE_ICONS[stepTone(step.state)]} />{stepStateLabel(step)}</span>
        </div>
        <div class="infra-muted">
          {#if step.approxSize !== ""}
            {messages.approxSizeLabel}: {step.approxSize}
          {:else if step.step === "indexModels"}
            {indexModelsMessages.sizeUnknown}
          {/if}
          · {messages.locationLabel}: {step.location}
        </div>
        {#if step.step === "indexModels" && step.state === "pending"}
          <p class="infra-muted index-models-note">{indexModelsMessages.pending} {messages.internetOnlyHere}</p>
        {/if}

        {#if step.state === "downloading"}
          {@const known = percent(step)}
          {#if known !== null}
            <progress class="download" value={known} max="100" aria-label={`${stepNames[step.step]}: ${known}%`}></progress>
          {/if}
          {#if step.step === "indexModels"}
            <div class="download-progress index-models-progress">
              <p>{step.currentModel !== undefined ? indexModelsCurrentText(step.currentModel) : indexModelsMessages.downloading}</p>
              {#each step.verifiedModels ?? [] as model (model)}
                <p>{indexModelsVerifiedText(model)}</p>
              {/each}
              <p>
                {indexModelsProgressText(step)}{#if step.updatedAt} · {indexModelsMessages.lastMessage} {formatTime(step.updatedAt)}{/if}
              </p>
            </div>
          {:else}
            <p class="download-progress">{progressText(step)}</p>
          {/if}
          {#if store.isStalled(step.step)}
            <p class="notice notice-warning" role="status">{messages.progressNoResponse}</p>
          {/if}
        {/if}

        {#if step.state === "failed" && step.failure}
          <p class="notice notice-error" role="status">{stepFailureText(step, store.snapshot)}</p>
        {/if}

        {#if step.step === "indexModels" && step.state === "done"}
          <p class="index-models-note">{indexModelsMessages.done}</p>
        {/if}
        {#if step.step === "indexModels" && (step.state === "done" || step.state === "failed")}
          <p class="infra-muted index-models-note">{indexModelsMessages.doneNote}</p>
        {/if}

        {#if (step.state === "pending" || step.state === "failed") && !(step.step === "indexModels" && step.failure === "registryUnavailable")}
          {#if confirming === step.step}
            <div class="confirm-box" role="group" aria-label={messages.confirmTitle}>
              <p>{downloadConfirmText(step)}</p>
              <div class="infra-actions">
                <button type="button" class="button" onclick={() => confirmDownload(step.step)}>
                  {messages.confirmDownload}
                </button>
                <button type="button" class="button" onclick={() => (confirming = null)}>
                  {messages.cancelDownload}
                </button>
              </div>
            </div>
          {:else}
            <div class="infra-actions">
              <button type="button" class="button" disabled={locked} onclick={() => (confirming = step.step)}>
                {actionLabel(step)}
              </button>
            </div>
          {/if}
        {/if}
      </li>
    {/each}
  </ul>
</section>
