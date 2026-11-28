<script lang="ts">
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import { ENGINE_CHOICES, processingMessages as t } from "../lib/processing-messages";

  interface Props {
    /** Nome do documento (ou o id), mostrado como texto puro. */
    documentName: string;
    /** Confirma com um dos cinco motores aceitos pela API. */
    onConfirm: (engine: string) => void;
    onCancel: () => void;
  }

  let { documentName, onConfirm, onCancel }: Props = $props();

  /** Nenhum motor vem pré-selecionado: a pessoa escolhe e confirma (FR-021). */
  let chosen = $state<string | null>(null);
</script>

<div class="dialog-backdrop">
  <div
    class="dialog"
    role="dialog"
    aria-modal="true"
    aria-labelledby="engine-dialog-title"
    aria-describedby="engine-dialog-hint"
    use:dialogFocus={{ onClose: onCancel }}
  >
    <h2 id="engine-dialog-title">{t.engineDialogTitle}</h2>
    <p class="field-hint">{documentName}</p>
    <p id="engine-dialog-hint">{t.engineDialogHint}</p>
    <fieldset class="setting-group">
      <legend>{t.engineDialogLabel}</legend>
      {#each ENGINE_CHOICES as choice (choice.value)}
        <label class="radio">
          <input type="radio" name="engine" value={choice.value} checked={chosen === choice.value} onchange={() => (chosen = choice.value)} />
          {choice.label}
        </label>
      {/each}
    </fieldset>
    <div class="dialog-actions">
      <button type="button" class="button" onclick={onCancel}>{messages.cancel}</button>
      <button type="button" class="button button-primary" disabled={chosen === null} onclick={() => chosen !== null && onConfirm(chosen)}>
        {t.engineDialogConfirm}
      </button>
    </div>
  </div>
</div>
