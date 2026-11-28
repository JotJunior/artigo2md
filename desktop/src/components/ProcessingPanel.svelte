<script lang="ts">
  import "../styles/processing.css";
  import { untrack } from "svelte";
  import { exportState, historyState, processingState } from "../lib/processing.svelte";
  import { projectsState } from "../lib/projects.svelte";
  import type { TreeNode as Node } from "../lib/types";
  import DocumentHistory from "./DocumentHistory.svelte";
  import ExportButton from "./ExportButton.svelte";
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
    onGone: () => void;
    port?: number;
  }

  /** Espera antes de reler árvore e monitor depois que jobs terminam (junta rajadas de finais). */
  const SETTLE_MS = 1000;

  let { selectedNode, selectedDocumentId, onSelect, onOpenMarkdown, onRefreshTree, onGone, port }: Props = $props();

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

<div class="processing-panel" role="tabpanel" id="project-tabpanel-processing" aria-labelledby="project-tab-processing">
  <ExportButton projectId={project.id} {port} />
  <QueueMonitor {selectedDocumentId} {onSelect} {onGone} {port} />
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
  {/if}
</div>
