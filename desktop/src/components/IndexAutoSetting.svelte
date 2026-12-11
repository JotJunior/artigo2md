<script lang="ts">
  // Opção "Indexar automaticamente os documentos novos" (desktop-index, FR-030, FR-020, FR-031; US7). Mostra o valor de
  // `auto_index` da API; ao alternar, grava pela API e passa a mostrar o valor DEVOLVIDO por ela. Erro (inclusive projeto
  // arquivado) volta ao valor anterior e mostra a `message`. Antes da carga completa confirmada, explica que a escolha só
  // passa a valer depois dela.
  import * as api from "../lib/api";
  import { indexActionAnnouncement, indexAutoStateText, indexMessages } from "../lib/index-messages";
  import type { IndexStore } from "../lib/index.svelte";

  interface Props {
    store: IndexStore;
    onAnnounce: (text: string) => void;
  }

  let { store, onAnnounce }: Props = $props();

  let status = $derived(store.status);
  let saveFailed = $state(false);
  let disabledReason = $derived(store.archived ? indexMessages.disabledArchived : store.busy ? indexMessages.disabledBusy : null);

  async function change(event: Event): Promise<void> {
    const input = event.currentTarget as HTMLInputElement;
    const projectId = store.projectId;
    if (projectId === null || status === null) {
      input.checked = status?.autoIndex ?? false;
      return;
    }
    const wanted = input.checked;
    saveFailed = false;
    const result = await store.perform(() => api.setIndexAuto(projectId, wanted), "generic");
    if (result.ok) {
      // O valor mostrado é o devolvido pela API, não o que a pessoa pediu.
      store.applyStatus(result.value);
      input.checked = result.value.autoIndex;
      onAnnounce(indexActionAnnouncement("auto", 0, result.value.autoIndex));
    } else {
      saveFailed = true;
      input.checked = store.status?.autoIndex ?? false;
    }
  }
</script>

{#if status !== null}
  <div class="index-auto" data-index-auto>
    <label>
      <input
        type="checkbox"
        data-index-auto-input
        checked={status.autoIndex}
        disabled={disabledReason !== null}
        aria-describedby="index-auto-hint"
        onchange={(event) => void change(event)}
      />
      {indexMessages.autoOption}: <strong data-index-auto-state>{indexAutoStateText(status.autoIndex)}</strong>
    </label>
    <p class="field-hint" id="index-auto-hint">
      {#if status.fullLoadConfirmedAt === null}{indexMessages.autoBeforeFullLoad}{/if}
      {#if disabledReason !== null}{disabledReason}{/if}
      {#if saveFailed}{indexMessages.autoSaveFailed}{/if}
    </p>
  </div>
{/if}
