<script lang="ts">
  // Aviso de privacidade mostrado antes de CADA vez que o túnel é ligado (FR-002). Sem opção de nunca mais mostrar.
  // Cancelar, Esc, clique fora e o botão de fechar valem o mesmo: nada é ligado (FR-042).
  import { onMount } from "svelte";
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import Icon from "./Icon.svelte";

  interface Props {
    onConfirm: () => void;
    onCancel: () => void;
  }

  let { onConfirm, onCancel }: Props = $props();

  let cancelButton = $state<HTMLButtonElement | null>(null);

  // O foco inicial vai para "Cancelar": confirmar exige um gesto deliberado (Tab até "Ligar túnel").
  onMount(() => cancelButton?.focus());

  function backdropClick(event: MouseEvent): void {
    if (event.target === event.currentTarget) onCancel();
  }
</script>

<!-- svelte-ignore a11y_click_events_have_key_events, a11y_no_static_element_interactions -->
<div class="dialog-backdrop" onclick={backdropClick}>
  <div
    class="dialog privacy-notice"
    role="dialog"
    aria-modal="true"
    aria-labelledby="privacy-title"
    aria-describedby="privacy-intro"
    use:dialogFocus={{ onClose: onCancel }}
  >
    <div class="dialog-heading">
      <h2 id="privacy-title">{messages.sharingPrivacyTitle}</h2>
      <button type="button" class="icon-button icon-button-small dialog-close" aria-label={messages.close} title={messages.close} onclick={onCancel}>
        <Icon name="close" small />
      </button>
    </div>
    <p id="privacy-intro">{messages.sharingPrivacyIntro}</p>
    <ul class="privacy-points">
      <li>{messages.sharingPrivacyPointOperator}</li>
      <li>{messages.sharingPrivacyPointTransit}</li>
      <li>{messages.sharingPrivacyPointTokenFile}</li>
    </ul>
    <div class="dialog-actions">
      <button type="button" class="button" bind:this={cancelButton} onclick={onCancel}>{messages.cancel}</button>
      <button type="button" class="button button-primary" onclick={onConfirm}>{messages.sharingPrivacyConfirm}</button>
    </div>
  </div>
</div>
