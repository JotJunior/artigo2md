<script lang="ts">
  // Linha "Worker de embeddings" da aba Workers (desktop-index, FR-001, FR-004 a FR-009, FR-035). Estado em texto e
  // ícone próprio (nunca só cor), ações de iniciar, parar e reiniciar, oferta para o worker de sessão anterior, aviso
  // de pouca memória e últimas mensagens. O estado do worker nunca entra no indicador resumido: o resumo vem pronto
  // do núcleo (FR-001). O app nunca executa `uv sync --extra embeddings`: só mostra o comando como texto copiável.
  import type { InfraStore } from "../lib/infra.svelte";
  import { TONE_ICONS, embedWorkerTone } from "../lib/infra-tones";
  import {
    EMBEDDINGS_EXTRA_COMMAND,
    embedExitReasonMessages,
    embedWorkerAriaLabel,
    embedWorkerMessages,
    embedWorkerStateLabels,
    formatTime,
    messages,
  } from "../lib/messages";
  import type { EmbedWorker, FirstRunStep } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    store: InfraStore;
    worker: EmbedWorker;
    /** Outra instância controla a infraestrutura: nenhuma ação. */
    readOnly: boolean;
    /** Repositório válido (o núcleo confere de novo ao iniciar). */
    repoOk: boolean;
    /** Há operação de stack ou de download em andamento. */
    working: boolean;
    /** Etapa "modelos de indexação" da primeira execução, quando o retrato a traz. */
    modelsStep: FirstRunStep | undefined;
    onOpenFirstRun: () => void;
  }

  let { store, worker, readOnly, repoOk, working, modelsStep, onOpenFirstRun }: Props = $props();

  let canStart = $derived(!readOnly && !working && repoOk && (worker.state === "stopped" || worker.state === "crashed"));
  let canStop = $derived(
    !readOnly && !working && (worker.state === "starting" || worker.state === "running" || worker.state === "adopted"),
  );
  let modelsPending = $derived(modelsStep !== undefined && modelsStep.state !== "done");
  let showExit = $derived(worker.exitReason !== null && (worker.state === "crashed" || worker.state === "stopped"));
  let needsExtra = $derived(worker.exitReason === "embeddingsExtraMissing");

  let copyNote = $state<string | null>(null);

  async function copyCommand(): Promise<void> {
    try {
      await navigator.clipboard.writeText(EMBEDDINGS_EXTRA_COMMAND);
      copyNote = embedWorkerMessages.copied;
    } catch {
      copyNote = embedWorkerMessages.copyFailed;
    }
  }
</script>

<section class="infra-section embed-worker" aria-labelledby="sec-embed-worker" data-embed-state={worker.state}>
  <h2 id="sec-embed-worker">{embedWorkerMessages.title}</h2>
  <p class="infra-muted">{embedWorkerMessages.hint}</p>
  <div class="infra-row">
    <span
      class="state-pill embed-worker-state"
      data-state={worker.state}
      role="img"
      aria-label={embedWorkerAriaLabel(worker.state)}
    >
      <Icon name={TONE_ICONS[embedWorkerTone(worker.state)]} />{embedWorkerStateLabels[worker.state]}
    </span>
    <span class="infra-muted">{embedWorkerMessages.verifiedAt} {formatTime(worker.checkedAt)}</span>
    {#if worker.device !== null}
      <span class="infra-muted">{embedWorkerMessages.deviceLabel}: <code>{worker.device}</code></span>
    {/if}
  </div>

  {#if worker.state === "stopping"}
    <p class="embed-worker-closing" role="status">{embedWorkerMessages.closing}</p>
  {/if}
  {#if worker.state === "adopted"}
    <p class="infra-muted">{embedWorkerMessages.adoptedNote}</p>
  {/if}
  {#if worker.memoryWarning}
    <p class="notice notice-info embed-memory-warning" role="status">{embedWorkerMessages.memoryWarning}</p>
  {/if}

  {#if showExit && worker.exitReason}
    <p class={`notice ${worker.state === "crashed" ? "notice-error" : "notice-info"} embed-exit-reason`} role="status">
      {embedExitReasonMessages[worker.exitReason]}
    </p>
  {/if}

  {#if needsExtra}
    <div class="embed-command" role="group" aria-label={embedWorkerMessages.commandLabel}>
      <code class="embed-command-text">{EMBEDDINGS_EXTRA_COMMAND}</code>
      <button type="button" class="button button-small" onclick={() => void copyCommand()}>
        {embedWorkerMessages.copyCommand}
      </button>
      {#if copyNote !== null}
        <span class="infra-muted" role="status">{copyNote}</span>
      {/if}
    </div>
  {/if}

  {#if worker.state === "orphanFound"}
    <div class="notice notice-warning orphan-offer embed-orphan-offer" role="group" aria-label={embedWorkerMessages.orphanOfferLabel}>
      <p>{embedWorkerMessages.orphanFound}</p>
      <div class="infra-actions">
        <button type="button" class="button" disabled={readOnly || working} onclick={() => void store.resolvePreviousEmbedWorker("stop")}>
          {embedWorkerMessages.stopOrphan}
        </button>
        <button type="button" class="button" disabled={readOnly || working} onclick={() => void store.resolvePreviousEmbedWorker("keep")}>
          {embedWorkerMessages.keepOrphan}
        </button>
      </div>
    </div>
  {/if}

  {#if modelsPending && (worker.state === "stopped" || worker.state === "crashed")}
    <div class="infra-actions embed-models-hint">
      <span class="infra-muted">{embedWorkerMessages.modelsPendingHint}</span>
      <button type="button" class="button button-small" onclick={onOpenFirstRun}>{embedWorkerMessages.prepareModels}</button>
    </div>
  {/if}

  <div class="infra-actions">
    {#if worker.state === "crashed"}
      <button
        type="button"
        class="button action-restart-embed"
        aria-label={embedWorkerMessages.restartLabel}
        disabled={!canStart}
        onclick={() => void store.startEmbedWorker()}
      >
        <Icon name="play" filled class="tone-ok" />{embedWorkerMessages.restart}
      </button>
    {:else}
      <button type="button" class="button action-start-embed" disabled={!canStart} onclick={() => void store.startEmbedWorker()}>
        <Icon name="play" filled class="tone-ok" />{embedWorkerMessages.start}
      </button>
    {/if}
    <button type="button" class="button action-stop-embed" disabled={!canStop} onclick={() => void store.stopEmbedWorker()}>
      <Icon name="stop" filled class="tone-bad" />{embedWorkerMessages.stop}
    </button>
  </div>

  <details class="embed-details" open={worker.state === "crashed"}>
    <summary>{embedWorkerMessages.lastLines}</summary>
    {#if worker.lines.length > 0}
      <pre class="technical-log worker-lines embed-lines" aria-label={embedWorkerMessages.lastLines}>{worker.lines.join("\n")}</pre>
    {:else}
      <p class="infra-muted">{embedWorkerMessages.noLines}</p>
    {/if}
  </details>
</section>
