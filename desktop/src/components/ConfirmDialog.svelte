<script lang="ts">
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";

  interface Props {
    title: string;
    /** Texto da pergunta, mostrado como texto puro. */
    message: string;
    confirmLabel?: string;
    onConfirm: () => void;
    onCancel: () => void;
  }

  let { title, message, confirmLabel = messages.confirm, onConfirm, onCancel }: Props = $props();
</script>

<div class="dialog-backdrop">
  <div
    class="dialog"
    role="dialog"
    aria-modal="true"
    aria-labelledby="confirm-title"
    aria-describedby="confirm-message"
    use:dialogFocus={{ onClose: onCancel }}
  >
    <h2 id="confirm-title">{title}</h2>
    <p id="confirm-message">{message}</p>
    <div class="dialog-actions">
      <button type="button" class="button" onclick={onCancel}>{messages.cancel}</button>
      <button type="button" class="button button-primary" onclick={onConfirm}>{confirmLabel}</button>
    </div>
  </div>
</div>
