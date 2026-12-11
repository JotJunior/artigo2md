<script lang="ts">
  // Confirmação explícita da carga completa (desktop-index, FR-026, FR-028, SC-006; US5): resumo da amostra, estimativa
  // rotulada e, com falha na amostra, a taxa e os documentos falhos em destaque ANTES do botão de confirmar, sem bloquear
  // a decisão. Cancelar, fechar ou Esc não enviam nada. Só o botão de confirmar envia `confirm_index_full_load`, com o
  // `request_id` da amostra corrente (a que o diálogo mostra). A troca de amostra (422) recarrega e pede nova confirmação.
  import * as api from "../lib/api";
  import { dialogFocus } from "../lib/dialog-focus";
  import { indexActionAnnouncement, indexFailureWarningText, indexMessages } from "../lib/index-messages";
  import { shouldReloadAfter } from "../lib/index-errors";
  import type { IndexStore } from "../lib/index.svelte";
  import type { IndexDocument } from "../lib/types";
  import IndexSampleSummary from "./IndexSampleSummary.svelte";

  interface Props {
    store: IndexStore;
    onClose: () => void;
    /** Resultado da ação ao leitor de tela (FR-035e). */
    onAnnounce: (text: string) => void;
  }

  let { store, onClose, onAnnounce }: Props = $props();

  /** Quantos documentos falhos da amostra a lista em destaque traz (o restante está na lista de documentos). */
  const FAILED_PREVIEW = 20;

  /** Amostra corrente segundo o store; trocada por outra, o diálogo passa a mostrar a nova e pede nova confirmação. */
  let sample = $derived(store.sample !== null && store.sample !== "none" && store.sample.finished ? store.sample : null);
  let failed = $state<IndexDocument[]>([]);
  let confirmError = $state<string | null>(null);

  // A amostra deixou de estar concluída (outro pedido, carga já em curso): não há mais o que confirmar.
  $effect(() => {
    if (sample === null) onClose();
  });

  // Documentos falhos da amostra: lidos pela lista de documentos do índice (só para exibir; leitura que falha não bloqueia).
  $effect(() => {
    const projectId = store.projectId;
    const requestId = sample?.requestId;
    const hasFailures = (sample?.failed ?? 0) > 0;
    failed = [];
    if (projectId === null || requestId === undefined || !hasFailures) return;
    let alive = true;
    api
      .listIndexDocuments(projectId, { state: "failed", limit: FAILED_PREVIEW })
      .then((page) => {
        if (alive) failed = page.documents;
      })
      .catch(() => {
        if (alive) failed = [];
      });
    return () => {
      alive = false;
    };
  });

  async function confirm(): Promise<void> {
    const projectId = store.projectId;
    const current = sample;
    if (projectId === null || current === null) return;
    confirmError = null;
    const result = await store.perform(() => api.confirmIndexFullLoad(projectId, current.requestId, true), "full-load");
    if (result.ok) {
      onAnnounce(indexActionAnnouncement("fullLoad", result.value.documentCount));
      onClose();
      return;
    }
    // Recusa por estado (409): o status já foi recarregado e a fase mudou; o motivo fica no painel.
    if (shouldReloadAfter(result.error)) {
      onClose();
      return;
    }
    // 422 (amostra trocada) e demais erros: o diálogo continua aberto com o motivo; a amostra nova já foi recarregada.
    confirmError = store.error;
  }
</script>

{#if sample !== null}
  <div class="dialog-backdrop">
    <div
      class="dialog index-full-load-dialog"
      role="dialog"
      aria-modal="true"
      aria-labelledby="index-full-load-title"
      aria-describedby="index-full-load-body"
      use:dialogFocus={{ onClose }}
    >
      <h2 id="index-full-load-title">{indexMessages.confirmTitle}</h2>
      <p id="index-full-load-body">{indexMessages.confirmBody}</p>
      <IndexSampleSummary {sample} />
      {#if sample.failed > 0 || sample.failureRate > 0}
        <div class="notice notice-warning index-failure-warning" data-index-failure-warning>
          <p><strong>{indexFailureWarningText(sample.failureRate, sample.failed)}</strong></p>
          {#if failed.length > 0}
            <h3>{indexMessages.failedDocumentsHeading}</h3>
            <ul class="index-failed-list" data-index-failed-list>
              {#each failed as document (document.documentId)}
                <li>{document.path}{#if document.message !== null && document.message !== ""} — {document.message}{/if}</li>
              {/each}
            </ul>
          {/if}
        </div>
      {/if}
      {#if confirmError !== null}
        <p class="notice notice-error" data-index-confirm-error>{confirmError}</p>
      {/if}
      <div class="dialog-actions">
        <button type="button" class="button" onclick={onClose}>{indexMessages.cancel}</button>
        <button type="button" class="button button-primary" data-index-confirm disabled={store.busy} onclick={() => void confirm()}>{indexMessages.confirmButton}</button>
      </div>
    </div>
  </div>
{/if}
