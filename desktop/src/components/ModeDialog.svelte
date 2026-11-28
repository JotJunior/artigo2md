<script lang="ts">
  import { dialogFocus } from "../lib/dialog-focus";
  import { messages } from "../lib/messages";
  import type { AddMode, SelectionInfo } from "../lib/types";

  interface Props {
    selection: SelectionInfo;
    /** Escolha explícita: nenhum modo vem pré-selecionado (FR-012). */
    onChoose: (mode: AddMode) => void;
    /** Cancelar descarta a seleção, sem mensagem de erro. */
    onCancel: () => void;
  }

  let { selection, onChoose, onCancel }: Props = $props();
</script>

<div class="dialog-backdrop">
  <div
    class="dialog"
    role="dialog"
    aria-modal="true"
    aria-labelledby="mode-title"
    use:dialogFocus={{ onClose: onCancel }}
  >
    <h2 id="mode-title">{messages.modeTitle}</h2>
    <p class="field-hint">{messages.selectionItems}</p>
    <ul class="selection-items">
      {#each selection.items as item, index (index)}
        <li>{item.displayName} <span class="tree-note">({item.kind === "folder" ? messages.kindFolder : messages.kindFile})</span></li>
      {/each}
    </ul>
    {#if selection.ignored.length > 0}
      <p class="field-hint">{messages.selectionIgnored}</p>
      <ul class="selection-items">
        {#each selection.ignored as name, index (index)}
          <li>{name}</li>
        {/each}
      </ul>
    {/if}
    <div class="dialog-actions dialog-actions-column">
      <button type="button" class="button" onclick={() => onChoose("in_place")}>{messages.modeInPlace}</button>
      <span class="field-hint">{messages.modeInPlaceHint}</span>
      <button type="button" class="button" onclick={() => onChoose("copied")}>{messages.modeCopied}</button>
      <span class="field-hint">{messages.modeCopiedHint}</span>
      <button type="button" class="button" onclick={onCancel}>{messages.cancel}</button>
    </div>
  </div>
</div>
