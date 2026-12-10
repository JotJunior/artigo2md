<script lang="ts">
  // Confirmação dos diálogos da área "Compartilhamento" (revogar token, apagar registro de acessos; FR-022, FR-026).
  // Fechar sem escolher (Esc, clique fora ou botão de fechar) vale o mesmo que "Cancelar": nada é executado (FR-042).
  // O foco inicial vai para "Cancelar"; confirmar exige um gesto deliberado.
  import { onMount } from "svelte";
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import Icon from "./Icon.svelte";

  interface Props {
    title: string;
    /** Parágrafos do texto, mostrados como texto puro. */
    paragraphs: string[];
    confirmLabel: string;
    onConfirm: () => void;
    onCancel: () => void;
  }

  let { title, paragraphs, confirmLabel, onConfirm, onCancel }: Props = $props();

  let cancelButton = $state<HTMLButtonElement | null>(null);
  onMount(() => cancelButton?.focus());

  function backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) onCancel();
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="dialog-backdrop" onclick={backdropClick}>
  <div
    class="dialog sharing-confirm"
    role="dialog"
    aria-modal="true"
    aria-labelledby="sharing-confirm-title"
    aria-describedby="sharing-confirm-text"
    use:dialogFocus={{ onClose: onCancel }}
  >
    <div class="dialog-heading">
      <h2 id="sharing-confirm-title">{title}</h2>
      <button type="button" class="icon-button icon-button-small dialog-close" aria-label={messages.close} title={messages.close} onclick={onCancel}>
        <Icon name="close" small />
      </button>
    </div>
    <div id="sharing-confirm-text">
      {#each paragraphs as paragraph, index (index)}
        <p>{paragraph}</p>
      {/each}
    </div>
    <div class="dialog-actions">
      <button type="button" class="button" bind:this={cancelButton} onclick={onCancel}>{messages.cancel}</button>
      <button type="button" class="button button-primary" onclick={onConfirm}>{confirmLabel}</button>
    </div>
  </div>
</div>
