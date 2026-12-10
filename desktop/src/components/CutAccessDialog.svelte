<script lang="ts">
  // Corte de todo acesso externo (feature desktop-sharing, tarefa 6.5; FR-014 a FR-017, FR-042; US3). Fluxo: confirmação
  // curta (diz que a revogação não se desfaz), andamento e resultado POR PARTE (túnel, tokens e gerações), com os números
  // devolvidos pela API, nunca estimados. O corte só é marcado como completo quando as duas partes deram certo; se uma
  // falhar o diálogo diz o que ficou por fazer e o próximo passo, e nada é religado nem repetido sozinho: nova tentativa
  // só por clique. Fechar sem escolher (Esc, clique fora, botão de fechar) na confirmação vale "Cancelar" e nada é cortado.
  import { onMount } from "svelte";
    import { dialogFocus } from "../lib/dialog-focus";
  import { cutTokensRevokedText, messages, operationStageMessages } from "../lib/messages";
  import * as sharingApi from "../lib/sharing";
  import { describeSharingError } from "../lib/token-errors";
  import type { AppError, CutResult, InfraSnapshot } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    /** Executa o corte (`confirmed` só é `true` depois da confirmação). */
    cut?: (confirmed: boolean) => Promise<CutResult>;
    onClose: () => void;
    /** Recebe cada resultado (o chamador relê o retrato da infraestrutura e a lista de tokens). */
    onResult?: (result: CutResult) => void;
    /** Último retrato da infraestrutura: dá a etapa atual da parte do túnel durante o corte (FR-034). */
    snapshot?: InfraSnapshot | null;
  }

  let { cut = sharingApi.sharingCutAll, onClose, onResult, snapshot = null }: Props = $props();

  type Phase = "confirm" | "running" | "result" | "error";

  let phase = $state<Phase>("confirm");
  let result = $state<CutResult | null>(null);
  let failure = $state<string | null>(null);
  let cancelButton = $state<HTMLButtonElement | null>(null);
  let resultHeading = $state<HTMLElement | null>(null);
  let copyFailed = $state(false);

  onMount(() => cancelButton?.focus());

  /** Etapa da operação `cutAccess` em andamento (só o que o retrato informa; nada é estimado). */
  let tunnelStage = $derived.by(() => {
    const operation = snapshot?.operations.find((item) => item.kind === "cutAccess" && item.result === null);
    return operation === undefined ? messages.cutTunnelWaiting : operationStageMessages[operation.stage];
  });
  let tunnelDone = $derived(result !== null && (result.tunnel === "stopped" || result.tunnel === "alreadyOff"));
  let tokensDone = $derived(result !== null && result.tokens === "revoked");
  /** Completo só quando as duas partes deram certo, qualquer que seja a bandeira do resultado. */
  let complete = $derived(result !== null && result.complete && tunnelDone && tokensDone);

  function tunnelText(value: CutResult["tunnel"]): string {
    switch (value) {
      case "stopped":
        return messages.cutTunnelStopped;
      case "alreadyOff":
        return messages.cutTunnelAlreadyOff;
      case "failed":
        return messages.cutTunnelFailed;
      case "busy":
        return messages.cutTunnelBusy;
      default:
        return String(value);
    }
  }

  function tokensText(value: CutResult): string {
    if (value.tokens === "failed") return messages.cutTokensFailed;
    if (value.revokedTokens === 0 && (value.cancelledGenerations ?? 0) === 0) return messages.cutTokensNone;
    return cutTokensRevokedText(value.revokedTokens, value.cancelledGenerations);
  }

  async function run(): Promise<void> {
    phase = "running";
    failure = null;
    copyFailed = false;
    try {
      const outcome = await cut(true);
      result = outcome;
      phase = "result";
      onResult?.(outcome);
    } catch (raw) {
      failure = describeSharingError(sharingApi.toSharingError(raw) as AppError);
      phase = "error";
    }
  }

  // Ao chegar o resultado (ou o erro) o foco vai para o título dele, que o leitor de tela anuncia.
  $effect(() => {
    if ((phase === "result" || phase === "error") && resultHeading) resultHeading.focus();
  });

  /** Fechar sem escolher: na confirmação vale "Cancelar"; durante o corte não fecha (a operação já está em curso). */
  function requestClose(): void {
    if (phase === "running") return;
    onClose();
  }

  function backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) requestClose();
  }

  async function copy(value: string): Promise<void> {
    copyFailed = false;
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      copyFailed = true;
    }
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="dialog-backdrop" onclick={backdropClick}>
  <div
    class="dialog cut-dialog"
    role="dialog"
    aria-modal="true"
    aria-labelledby="cut-title"
    aria-busy={phase === "running"}
    use:dialogFocus={{ onClose: requestClose }}
  >
    <div class="dialog-heading">
      <h2 id="cut-title">{messages.cutTitle}</h2>
      <button type="button" class="icon-button icon-button-small dialog-close" aria-label={messages.close} title={messages.close} onclick={requestClose}>
        <Icon name="close" small />
      </button>
    </div>

    {#if phase === "confirm"}
      <p>{messages.cutConfirmText}</p>
      <p><strong>{messages.cutIrreversible}</strong></p>
      <div class="dialog-actions">
        <button type="button" class="button" bind:this={cancelButton} onclick={onClose}>{messages.cancel}</button>
        <button type="button" class="button button-primary" onclick={() => void run()}>{messages.cutConfirm}</button>
      </div>
    {:else if phase === "running"}
      <p role="status">{messages.cutRunning}</p>
      <ul class="cut-parts">
        <li class="cut-part"><strong>{messages.cutPartTunnel}:</strong> {tunnelStage}</li>
        <li class="cut-part"><strong>{messages.cutPartTokens}:</strong> {messages.cutTokensRevoking}</li>
      </ul>
    {:else if phase === "error"}
      <h3 class="cut-result-title" tabindex="-1" bind:this={resultHeading}>{messages.cutFailedGeneric}</h3>
      <p class="notice notice-error" role="alert">{failure}</p>
      <div class="dialog-actions">
        <button type="button" class="button" onclick={onClose}>{messages.cutClose}</button>
        <button type="button" class="button button-primary" onclick={() => void run()}>{messages.cutRetry}</button>
      </div>
    {:else if result !== null}
      <div role="status" class="cut-result">
        <h3 class="cut-result-title" tabindex="-1" bind:this={resultHeading}>
          {#if complete && result.nothingToCut}
            {messages.cutNothingToCut}
          {:else if complete}
            {messages.cutCompleteTitle}
          {:else}
            {messages.cutIncompleteTitle}
          {/if}
        </h3>
        <ul class="cut-parts">
          <li class="cut-part" data-ok={tunnelDone}>
            <strong>{messages.cutPartTunnel}:</strong> {tunnelText(result.tunnel)}
            {#if result.tunnel === "failed"}
              {#if result.tunnelManualCommand !== null}
                <code class="manual-command">{result.tunnelManualCommand}</code>
                <button type="button" class="button button-small" onclick={() => void copy(result?.tunnelManualCommand ?? "")}>{messages.sharingCopy}</button>
                {#if copyFailed}<span class="field-error">{messages.tokenRevealCopyFailed}</span>{/if}
              {/if}
              <span class="field-hint">{messages.cutTunnelFailedNote}</span>
            {/if}
          </li>
          <li class="cut-part" data-ok={tokensDone}>
            <strong>{messages.cutPartTokens}:</strong> {tokensText(result)}
          </li>
        </ul>
        <p class="field-hint">{messages.cutNotRelit}</p>
        <p class="field-hint">{messages.cutCloudflareNote}</p>
      </div>
      <div class="dialog-actions">
        <button type="button" class="button" onclick={onClose}>{messages.cutClose}</button>
        {#if !complete}
          <button type="button" class="button button-primary" onclick={() => void run()}>{messages.cutRetry}</button>
        {/if}
      </div>
    {/if}
  </div>
</div>
