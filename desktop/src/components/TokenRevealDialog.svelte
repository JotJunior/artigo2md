<script lang="ts">
  // Janela do valor do token emitido (feature desktop-sharing, tarefa 6.2; FR-020, SC-004, US1-2). O valor aparece uma
  // única vez, só aqui: nada o grava e fechar a janela o descarta. Fechar (botão, Esc, clique fora ou "X") SEM ter
  // copiado pede antes uma escolha explícita; com o valor já copiado fecha direto. Esta é a exceção declarada de
  // FR-042 (fechar sem escolher não é "Cancelar" aqui: descarta o valor). O app não limpa a área de transferência
  // (risco residual aceito pelo dono do produto, block-002 item 3); por isso nenhum texto promete isso.
  import { onMount } from "svelte";
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import Icon from "./Icon.svelte";

  interface Props {
    /** O valor do token. Vive só enquanto a janela existe; quem a abriu o descarta no `onClose`. */
    value: string;
    onClose: () => void;
  }

  let { value, onClose }: Props = $props();

  let copied = $state(false);
  let copyFailed = $state(false);
  let confirming = $state(false);
  let copyButton = $state<HTMLButtonElement | null>(null);

  // O foco inicial vai para "Copiar valor": é a ação que o usuário precisa fazer antes de fechar.
  onMount(() => copyButton?.focus());

  async function copy(): Promise<void> {
    copyFailed = false;
    try {
      await navigator.clipboard.writeText(value);
      copied = true;
    } catch {
      copyFailed = true;
    }
  }

  /** Qualquer pedido de fechar: com o valor copiado fecha; sem copiar pede a escolha explícita. */
  function requestClose(): void {
    if (copied) onClose();
    else confirming = true;
  }

  function backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) requestClose();
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="dialog-backdrop" onclick={backdropClick}>
  <div
    class="dialog token-reveal"
    role="dialog"
    aria-modal="true"
    aria-labelledby="token-reveal-title"
    aria-describedby="token-reveal-warning"
    use:dialogFocus={{ onClose: requestClose }}
  >
    <div class="dialog-heading">
      <h2 id="token-reveal-title">{messages.tokenRevealTitle}</h2>
      <button type="button" class="icon-button icon-button-small dialog-close" aria-label={messages.close} title={messages.close} onclick={requestClose}>
        <Icon name="close" small />
      </button>
    </div>
    <p id="token-reveal-warning" class="notice notice-warning">{messages.tokenRevealWarning}</p>

    <p class="field-hint" id="token-reveal-value-label">{messages.tokenRevealValueLabel}</p>
    <p class="token-value" aria-labelledby="token-reveal-value-label"><code>{value}</code></p>
    <div class="token-reveal-copy">
      <button type="button" class="button button-primary" bind:this={copyButton} onclick={() => void copy()}>{messages.tokenRevealCopy}</button>
      <span role="status">{#if copied}{messages.tokenRevealCopied}{/if}</span>
    </div>
    {#if copyFailed}
      <p class="notice notice-error" role="alert">{messages.tokenRevealCopyFailed}</p>
    {/if}

    {#if confirming}
      <div class="notice notice-warning token-reveal-confirm" role="alertdialog" aria-labelledby="token-reveal-confirm-title" aria-describedby="token-reveal-confirm-text">
        <p id="token-reveal-confirm-title"><strong>{messages.tokenRevealUncopiedTitle}</strong></p>
        <p id="token-reveal-confirm-text">{messages.tokenRevealUncopiedText}</p>
        <div class="dialog-actions">
          <button type="button" class="button button-primary" onclick={() => (confirming = false)}>{messages.tokenRevealBack}</button>
          <button type="button" class="button" onclick={onClose}>{messages.tokenRevealCloseAnyway}</button>
        </div>
      </div>
    {:else}
      <div class="dialog-actions">
        <button type="button" class="button" onclick={requestClose}>{messages.tokenRevealClose}</button>
      </div>
    {/if}
  </div>
</div>
