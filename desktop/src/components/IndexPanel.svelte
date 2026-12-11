<script lang="ts">
  // Aba "Índice" do projeto (desktop-index, US1; FR-016 a FR-021, FR-035): status honesto do índice, com os números como
  // a API os devolveu (nunca recalculados), pedido em curso, "sem resposta" sem apresentar o último valor como atual e
  // projeto arquivado com o status legível. Regiões ao vivo próprias (política de 1.2): o texto visível do progresso NÃO
  // é região ao vivo, para não ser reanunciado a cada consulta de 2 s.
  import { untrack } from "svelte";
  import { indexAnnouncements, initialAnnounceMemory, type IndexAnnounceMemory } from "../lib/index-announce";
  import {
    indexChunksText,
    indexCountLabels,
    indexMessages,
    indexModelText,
    indexNoResponseText,
    indexPhaseLabels,
    indexProgressText,
    indexRequestProgressText,
  } from "../lib/index-messages";
  import { IndexStore } from "../lib/index.svelte";
  import { infra } from "../lib/infra.svelte";
  import { formatDateTime } from "../lib/processing-messages";
  import { projectsState } from "../lib/projects.svelte";
  import type { IndexCounts, InfraSnapshot } from "../lib/types";
  import IndexActions from "./IndexActions.svelte";
  import IndexAutoSetting from "./IndexAutoSetting.svelte";
  import IndexDocumentList from "./IndexDocumentList.svelte";
  import IndexFullLoadDialog from "./IndexFullLoadDialog.svelte";

  interface Props {
    /** A aba "Índice" está selecionada com o painel aberto? Só então há consulta periódica (FR-018). */
    visible: boolean;
    /** O projeto não existe mais (404): a tela avisa e volta à lista. */
    onGone: () => void;
    /** Relógio injetável para os anúncios (teste). */
    clock?: () => number;
    /** Retrato da infraestrutura, de onde vem o estado do worker de embeddings (FR-022); injetável para teste. */
    infraStore?: { snapshot: InfraSnapshot | null };
  }

  let { visible, onGone, clock = () => Date.now(), infraStore = infra }: Props = $props();

  const store = new IndexStore({ onGone: () => onGone() });

  let project = $derived(projectsState.openProject!);
  let archived = $derived(!projectsState.isWritable);

  /** Contagens exibidas, na ordem de leitura: aptos e seus estados, depois não aptos, ausentes e total (FR-016). */
  const COUNT_ORDER: ReadonlyArray<keyof IndexCounts> = [
    "eligible",
    "indexed",
    "failed",
    "pending",
    "inProgress",
    "outdated",
    "notEligible",
    "absent",
    "total",
  ];

  let workerState = $derived(infraStore.snapshot?.embedWorker.state ?? null);
  /** Confirmação da carga completa aberta (8.3). */
  let fullLoadOpen = $state(false);

  let status = $derived(store.status);
  let request = $derived(status?.currentRequest ?? null);

  // Abre o projeto na primeira vez que a aba fica visível (sem leitura enquanto ninguém a vê); trocar de projeto reabre.
  $effect(() => {
    const id = project.id;
    const isVisible = visible;
    const isArchived = archived;
    untrack(() => {
      if (store.projectId !== null && store.projectId !== id) store.close();
      if (store.projectId === null) {
        if (!isVisible) return;
        void store.setVisible(true);
        void store.open(id, isArchived);
        return;
      }
      void store.setVisible(isVisible);
    });
  });

  // Projeto arquivado durante a sessão: a fase passa a `archived` sem nova leitura.
  $effect(() => {
    const isArchived = archived;
    untrack(() => store.setArchived(isArchived));
  });

  $effect(() => () => store.close());

  // Regiões ao vivo (FR-035): estado e progresso do pedido e "sem resposta" na educada; erros na de alerta.
  let polite = $state("");
  let alertText = $state("");
  let memory: IndexAnnounceMemory = initialAnnounceMemory();
  $effect(() => {
    const input = { status: store.status, noResponse: store.noResponse, error: store.error, now: clock() };
    // Só o resultado das leituras e das ações interessa: sem leitura nenhuma (projeto ainda fechado) não há o que anunciar.
    if (store.projectId === null) return;
    const found = untrack(() => indexAnnouncements(memory, input));
    memory = found.memory;
    if (found.polite.length > 0) polite = found.polite.join(" ");
    if (found.alert.length > 0) alertText = found.alert.join(" ");
  });

  let loading = $derived(status === null && !store.noResponse && store.error === null && store.projectId !== null);
  let phaseLabel = $derived(indexPhaseLabels[store.phase]);
</script>

<section class="index-panel" aria-labelledby="index-title">
  <div class="monitor-header">
    <h2 id="index-title">{indexMessages.sectionTitle}</h2>
    <button type="button" class="button" onclick={() => void store.refresh()} disabled={store.projectId === null}>{indexMessages.refresh}</button>
  </div>

  {#if archived}
    <p class="notice notice-warning index-archived" data-index-archived>
      <strong>{indexMessages.archived}.</strong> {indexMessages.archivedExplanation}
    </p>
  {/if}

  {#if store.error !== null && (status === null || !store.noResponse)}
    <!-- Sem número nenhum (API fora, banco indisponível, índice de teste) ou erro de ação: só a mensagem. -->
    <p class="notice notice-error index-error" data-index-error>{store.error}</p>
  {/if}

  {#if status !== null}
    {#if store.noResponse}
      <p class="notice notice-warning index-no-response" data-index-no-response>
        <strong>{indexNoResponseText(store.lastOkAt)}</strong>
        {indexMessages.staleValuesNote}
        {#if store.error !== null}{store.error}{/if}
      </p>
    {/if}

    <div class="index-status" data-index-stale={store.noResponse ? "true" : "false"}>
      <p class="index-phase" data-index-phase={store.phase}><strong>{phaseLabel}</strong></p>
      <p class="index-progress" data-index-progress>{indexProgressText(status.counts)}</p>
      {#if status.counts.indexed === 0}
        <p class="index-none" data-index-none>{indexMessages.noneIndexed}</p>
      {/if}
      <p class="index-chunks" data-index-chunks>{indexMessages.chunksLabel}: {indexChunksText(status.searchableChunks)}</p>
      <p class="index-model" data-index-model>{indexMessages.modelLabel}: {indexModelText(status.embeddingModel.name, status.embeddingModel.revision)}</p>

      <dl class="index-counts" aria-label={indexMessages.sectionTitle}>
        {#each COUNT_ORDER as key (key)}
          <div class="index-count" data-index-count={key}>
            <dt>{indexCountLabels[key]}</dt>
            <dd>{status.counts[key]}</dd>
          </div>
        {/each}
      </dl>

      {#if request !== null}
        <p class="index-request" data-index-request>
          <strong>{indexMessages.requestInProgress}.</strong>
          {indexRequestProgressText(request.kind, request.done, request.total)}
        </p>
      {/if}

      <p class="field-hint index-full-load" data-index-full-load>
        {#if status.fullLoadConfirmedAt !== null}
          {indexMessages.fullLoadConfirmedLabel} {formatDateTime(status.fullLoadConfirmedAt)}.
        {:else}
          {indexMessages.fullLoadNotConfirmed}
        {/if}
      </p>
    </div>
  {:else if loading}
    <p class="tree-empty" data-index-loading>{indexMessages.loading}</p>
  {/if}

  {#if status !== null || archived}
    <IndexActions {store} {workerState} onFullLoad={() => (fullLoadOpen = true)} onAnnounce={(text) => (polite = text)} />
  {/if}

  {#if status !== null}
    <IndexAutoSetting {store} onAnnounce={(text) => (polite = text)} />
    <IndexDocumentList {store} {workerState} onAnnounce={(text) => (polite = text)} />
  {/if}

  {#if fullLoadOpen}
    <IndexFullLoadDialog {store} onClose={() => (fullLoadOpen = false)} onAnnounce={(text) => (polite = text)} />
  {/if}

  <div class="visually-hidden index-announcer" data-announcer="polite" role="status" aria-live="polite" aria-atomic="true">{polite}</div>
  <!-- A região de alerta só entra no DOM com texto: `role="alert"` é anunciado na inserção, e uma região vazia sempre
       presente competiria com os alertas já existentes da área de processamento. -->
  {#if alertText !== ""}
    <div class="visually-hidden index-announcer" data-announcer="alert" role="alert" aria-atomic="true">{alertText}</div>
  {/if}
</section>
