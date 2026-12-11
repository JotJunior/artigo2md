<script lang="ts">
  import "../styles/processing.css";
  import { untrack } from "svelte";
  import { indexMessages } from "../lib/index-messages";
  import { messages } from "../lib/messages";
  import { processingMessages as t } from "../lib/processing-messages";
  import { exportState, historyState, processingState } from "../lib/processing.svelte";
  import { projectsState } from "../lib/projects.svelte";
  import { tabKeyTarget } from "../lib/tabs";
  import type { TreeNode as Node } from "../lib/types";
  import DocumentHistory from "./DocumentHistory.svelte";
  import ExportButton from "./ExportButton.svelte";
  import Icon from "./Icon.svelte";
  import IndexPanel from "./IndexPanel.svelte";
  import QueueMonitor from "./QueueMonitor.svelte";

  interface Props {
    /** Documento selecionado na árvore herdada (nome e status conhecidos da árvore), ou `null`. */
    selectedNode: Node | null;
    selectedDocumentId: number | null;
    onSelect: (documentId: number) => void;
    /** Volta à aba "Arquivos" com o documento selecionado, para o `Viewer` herdado abri-lo. */
    onOpenMarkdown: (documentId: number) => void;
    /** Pede à tela do projeto que releia a árvore (os status mudaram). */
    onRefreshTree: () => void;
    /** Recolhe o painel (o acompanhamento ao vivo para); ausente quando o painel não é recolhível. */
    onCollapse?: () => void;
    onGone: () => void;
    port?: number;
  }

  /** Espera antes de reler árvore e monitor depois que jobs terminam (junta rajadas de finais). */
  const SETTLE_MS = 1000;

  let { selectedNode, selectedDocumentId, onSelect, onOpenMarkdown, onRefreshTree, onCollapse, onGone, port }: Props = $props();

  /** Abas do painel: a fila do projeto, o histórico do documento selecionado, a exportação e o índice (desktop-index). */
  const TABS = [
    { id: "queue", label: messages.queueTab },
    { id: "history", label: t.historyTitle },
    { id: "export", label: messages.exportTab },
    { id: "index", label: indexMessages.tabIndex },
  ] as const;
  type PanelTab = (typeof TABS)[number]["id"];
  const TAB_IDS = TABS.map((item) => item.id);

  let tab = $state<PanelTab>("queue");

  function handleTabKey(event: KeyboardEvent): void {
    const next = tabKeyTarget(TAB_IDS, tab, event.key);
    if (next === null) return;
    event.preventDefault();
    tab = next;
    document.getElementById(`processing-tab-${next}`)?.focus();
  }

  let project = $derived(projectsState.openProject!);
  let writable = $derived(projectsState.isWritable);

  // Monitor e exportação pertencem ao projeto aberto e à aba visível: abrir limpa o estado anterior; sair encerra o fluxo.
  $effect(() => {
    const projectId = project.id;
    untrack(() => {
      exportState.reset();
      processingState.open(projectId);
    });
    return () => {
      processingState.close();
      historyState.clear();
      exportState.reset();
    };
  });

  $effect(() => {
    const documentId = selectedDocumentId;
    untrack(() => (documentId === null ? historyState.clear() : historyState.select(documentId)));
  });

  // Quando jobs terminam, a árvore e o `hasAnyResult` do monitor ficam velhos: reconsulta uma vez, após a rajada.
  $effect(() => {
    if (processingState.finishedTotal === 0) return;
    const timer = setTimeout(() => {
      void processingState.refresh();
      onRefreshTree();
    }, SETTLE_MS);
    return () => clearTimeout(timer);
  });

  /** Status mais recente conhecido do documento selecionado: monitor (ao vivo) antes da árvore. */
  let liveRow = $derived.by(() => {
    if (selectedDocumentId === null) return null;
    return (
      processingState.rows.get(selectedDocumentId) ??
      processingState.finished.find((row) => row.documentId === selectedDocumentId) ??
      null
    );
  });
</script>

<div class="processing-panel" id="project-tabpanel-processing">
  <div class="bottom-panel-header">
    {#if onCollapse}
      <button
        type="button"
        class="bottom-panel-toggle"
        id="project-tab-processing"
        aria-expanded="true"
        aria-controls="processing-panels"
        title={messages.collapseProcessing}
        onclick={onCollapse}
      ><Icon name="activity" />{t.tabProcessing}</button>
    {/if}
    <div class="tabs" role="tablist" aria-label={messages.processingTabsLabel}>
      {#each TABS as item (item.id)}
        <button
          type="button"
          class="tab"
          role="tab"
          id={`processing-tab-${item.id}`}
          aria-selected={tab === item.id}
          aria-controls={`processing-panel-${item.id}`}
          tabindex={tab === item.id ? 0 : -1}
          onclick={() => (tab = item.id)}
          onkeydown={handleTabKey}
        >{item.label}{#if item.id === "queue" && processingState.rows.size > 0}<span class="tab-count">{processingState.rows.size}</span>{/if}</button>
      {/each}
    </div>
    {#if onCollapse}
      <span class="bottom-panel-tools">
        <button type="button" class="icon-button" aria-label={messages.collapseProcessing} title={messages.collapseProcessing} onclick={onCollapse}>
          <Icon name="chevronDown" />
        </button>
      </span>
    {/if}
  </div>

  <div class="bottom-panel-body" id="processing-panels">
    <div class="processing-tabpanel" role="tabpanel" id="processing-panel-queue" aria-labelledby="processing-tab-queue" hidden={tab !== "queue"}>
      <QueueMonitor {selectedDocumentId} {onSelect} {onGone} {port} />
    </div>
    <div class="processing-tabpanel" role="tabpanel" id="processing-panel-history" aria-labelledby="processing-tab-history" hidden={tab !== "history"}>
      {#if selectedDocumentId !== null}
        {#key selectedDocumentId}
          <DocumentHistory
            projectId={project.id}
            documentId={selectedDocumentId}
            name={liveRow?.name ?? selectedNode?.name ?? null}
            status={liveRow?.status ?? selectedNode?.status}
            {writable}
            {onOpenMarkdown}
            onRequeued={onRefreshTree}
            {port}
          />
        {/key}
      {:else}
        <p class="tree-empty">{messages.historyNoSelection}</p>
      {/if}
    </div>
    <div class="processing-tabpanel" role="tabpanel" id="processing-panel-export" aria-labelledby="processing-tab-export" hidden={tab !== "export"}>
      <ExportButton projectId={project.id} {port} />
    </div>
    <div class="processing-tabpanel" role="tabpanel" id="processing-panel-index" aria-labelledby="processing-tab-index" hidden={tab !== "index"}>
      <IndexPanel visible={tab === "index"} {onGone} />
    </div>
  </div>
</div>
