<script lang="ts">
  // Ação principal única da aba "Índice" (desktop-index, FR-022 a FR-025, FR-027, FR-031; US4): reflete a fase, vem
  // desabilitada com a explicação em português e, antes de qualquer pedido que dependa do worker de embeddings, avisa
  // "Indexar mesmo assim" quando o worker do app não está em execução. Recusar o aviso não chama a API.
  import * as api from "../lib/api";
  import { mainAction, workerNeedsWarning } from "../lib/index-actions";
  import { indexActionAnnouncement, indexMessages, indexSampleProposalText } from "../lib/index-messages";
  import type { IndexStore } from "../lib/index.svelte";
  import type { EmbedWorkerState } from "../lib/types";
  import ConfirmDialog from "./ConfirmDialog.svelte";
  import IndexSampleSummary from "./IndexSampleSummary.svelte";

  interface Props {
    store: IndexStore;
    /** Estado do worker de embeddings do app; `null` = retrato da infraestrutura indisponível. */
    workerState: EmbedWorkerState | null;
    /** Abre a confirmação da carga completa (8.3); só chamada depois do aviso do worker, se houver. */
    onFullLoad: () => void;
    /** Resultado de cada ação ao leitor de tela (FR-035e). */
    onAnnounce: (text: string) => void;
  }

  let { store, workerState, onFullLoad, onAnnounce }: Props = $props();

  /** Ação aguardando o "Indexar mesmo assim"; `null` = nenhum aviso aberto. */
  let pending = $state<(() => Promise<void>) | null>(null);
  /** Frase da proposta da amostra, mostrada antes do pedido (FR-023/FR-024). */
  let proposalText = $state<string | null>(null);

  let action = $derived(
    mainAction({ archived: store.archived, status: store.status, sample: store.sample, busy: store.busy }),
  );
  let sample = $derived(store.sample !== null && store.sample !== "none" ? store.sample : null);

  /** Passa pelo aviso do worker (FR-022) e só então executa. */
  function gate(run: () => Promise<void>): void {
    if (workerNeedsWarning(workerState)) {
      pending = run;
      return;
    }
    void run();
  }

  async function confirmAnyway(): Promise<void> {
    const run = pending;
    pending = null;
    if (run !== null) await run();
  }

  async function requestSample(): Promise<void> {
    const projectId = store.projectId;
    if (projectId === null) return;
    proposalText = null;
    const result = await store.perform(async () => {
      // Consulta a proposta, informa e só então pede a amostra sem corpo (FR-023); `document_ids` não é usado.
      const proposal = await api.getIndexSampleProposal(projectId);
      proposalText = proposal.isFullLoad ? indexMessages.sampleFullLoadExplanation : indexSampleProposalText(proposal.size, proposal.eligible);
      return api.requestIndexSample(projectId);
    }, "generic");
    if (result.ok) onAnnounce(indexActionAnnouncement("sample", result.value.documentCount));
    else proposalText = null;
  }

  async function requestRetry(): Promise<void> {
    const projectId = store.projectId;
    if (projectId === null) return;
    const result = await store.perform(() => api.retryIndexDocuments(projectId), "generic");
    if (result.ok) onAnnounce(indexActionAnnouncement("retry", result.value.documentCount));
  }

  function trigger(): void {
    if (action.disabledReason !== null) return;
    if (action.kind === "sample") gate(requestSample);
    else if (action.kind === "retry") gate(requestRetry);
    else gate(async () => onFullLoad());
  }
</script>

<div class="index-actions" data-index-actions>
  <button
    type="button"
    class="button button-primary"
    data-index-main-action={action.kind}
    disabled={action.disabledReason !== null}
    aria-describedby={action.disabledReason !== null ? "index-action-reason" : undefined}
    onclick={trigger}
  >{action.label}</button>
  {#if action.disabledReason !== null}
    <p class="field-hint" id="index-action-reason" data-index-action-reason>{action.disabledReason}</p>
  {/if}
  {#if proposalText !== null}
    <p class="index-proposal" data-index-proposal>{proposalText}</p>
  {/if}
  {#if sample !== null}
    <IndexSampleSummary {sample} />
  {/if}
</div>

{#if pending !== null}
  <ConfirmDialog
    title={indexMessages.noConsumerTitle}
    message={indexMessages.noConsumerBody}
    confirmLabel={indexMessages.indexAnyway}
    onConfirm={() => void confirmAnyway()}
    onCancel={() => (pending = null)}
  />
{/if}
