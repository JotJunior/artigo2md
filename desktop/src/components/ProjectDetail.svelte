<script lang="ts">
  import { untrack } from "svelte";
  import {
    addSelection,
    cancelOperation,
    discardSelection,
    enqueueDocument,
    enqueueProject,
    getProjectTree,
    pickSource,
    refreshSource,
  } from "../lib/api";
  import { describeError, isProjectGone } from "../lib/api-errors";
  import { addProgressText, messages } from "../lib/messages";
  import { statusDisplay } from "../lib/project-status";
  import { projectsState } from "../lib/projects.svelte";
    import type {
    AddMode,
    AddedSource,
    AppError,
    EnqueueProjectOutcome,
    OperationProgress,
    ProjectTree as Tree,
    SelectionInfo,
    SelectionKind,
    TreeNode as Node,
  } from "../lib/types";
  import ModeDialog from "./ModeDialog.svelte";
  import OperationReport from "./OperationReport.svelte";
  import ProjectTree from "./ProjectTree.svelte";
  import Viewer from "./Viewer.svelte";
  import ProcessingPanel from "./ProcessingPanel.svelte";
  import { PROJECT_TABS, handleTabKey, processingMessages, type ProjectTab } from "../lib/processing-messages";

  interface Props {
    onBack: () => void;
    onOpenSettings: () => void;
    /** Porta da API em uso (devolvida por `check_api`), citada na mensagem de API indisponível. */
    port?: number;
    /** O projeto não existe mais (404 `not_found`): a lista avisa e volta (project-api-usage.md). */
    onGone?: () => void;
  }

  /** Mais que isto em `skipped`/`failed`: só os primeiros são listados e o resto vira "e mais N" (FR-042). */
  const LIST_LIMIT = 20;

  let { onBack, onOpenSettings, onGone, port }: Props = $props();

  let project = $derived(projectsState.openProject!);
  let writable = $derived(projectsState.isWritable);

  let tree = $state<Tree | null>(null);
  let treeLoading = $state(false);
  let treeError = $state<string | null>(null);
  let selectedId = $state<number | null>(null);
  let selection = $state<SelectionInfo | null>(null);
  let progress = $state<OperationProgress | null>(null);
  let report = $state<{ sources: AddedSource[]; ignored: string[]; cancelled: boolean } | null>(null);
  /** A operação em andamento é de adicionar ou atualizar (a única que dá para cancelar, FR-047). */
  let cancellable = $state(false);
  let cancelRequested = $state(false);
  let notice = $state<string | null>(null);
  let needsDataDir = $state(false);
  let processOutcome = $state<EnqueueProjectOutcome | null>(null);
  let documentNotice = $state<string | null>(null);
  /** Aba visível: "Arquivos" (a tela de sempre) ou "Processamento" (desktop-processing, Decision 15). */
  let tab = $state<ProjectTab>("files");
  const selectTab = (next: ProjectTab): void => {
    tab = next;
    document.getElementById(`project-tab-${next}`)?.focus();
  };

  function findDocument(nodes: Node[], id: number): Node | null {
    for (const node of nodes) {
      if (node.type === "document" && node.documentId === id) return node;
      const found = node.children ? findDocument(node.children, id) : null;
      if (found) return found;
    }
    return null;
  }

  let selectedNode = $derived.by(() => {
    if (selectedId === null || tree === null) return null;
    for (const source of tree.sources) {
      const found = findDocument(source.children, selectedId);
      if (found) return found;
    }
    return null;
  });

  let hasSources = $derived((tree?.sources.length ?? 0) > 0);
  let notProcessed = $derived(tree?.notProcessedCount ?? 0);
  let busy = $derived(projectsState.pending);

  /** Erro de uma chamada: projeto removido vira aviso e saída; o resto vira texto na tela. */
  function handleError(error: unknown, context: "generic" | "register-copy" | "enqueue-document" = "generic"): string | null {
    const appError = error as AppError;
    if (isProjectGone(appError)) {
      onGone?.();
      return null;
    }
    if (appError.code === "dataDirUnavailable") needsDataDir = true;
    return describeError(appError, { context, port });
  }

  async function loadTree(): Promise<void> {
    const ticket = projectsState.newTicket();
    treeLoading = true;
    treeError = null;
    try {
      const next = await getProjectTree(project.id);
      if (!projectsState.isCurrent(ticket)) return; // outro projeto ou geração antiga: descartada (FR-022)
      tree = next;
    } catch (error) {
      if (!projectsState.isCurrent(ticket)) return;
      treeError = handleError(error);
    } finally {
      if (projectsState.isCurrent(ticket)) treeLoading = false;
    }
  }

  $effect(() => {
    void project.id;
    tree = null;
    selectedId = null;
    report = null;
    processOutcome = null;
    documentNotice = null;
    notice = null;
    untrack(() => void loadTree());
  });

  // Soltar itens (FR-018): só um projeto ativo aberto aceita; o resto é descartado pelo store (FR-019).
  $effect(() => {
    if (!writable) return;
    projectsState.setDropHandler((dropped) => {
      selection = dropped;
    });
    return () => projectsState.setDropHandler(null);
  });

  async function choose(kind: SelectionKind): Promise<void> {
    if (busy || !writable) return;
    notice = null;
    try {
      const picked = await pickSource(kind);
      if (picked !== null) selection = picked;
    } catch (error) {
      notice = handleError(error);
    }
  }

  async function cancelSelection(): Promise<void> {
    const current = selection;
    selection = null;
    if (current) await discardSelection(current.selectionId).catch(() => undefined);
  }

  async function runAdd(mode: AddMode): Promise<void> {
    const current = selection;
    selection = null;
    if (!current || busy) return;
    needsDataDir = false;
    const projectId = project.id;
    projectsState.pending = true;
    cancellable = true;
    cancelRequested = false;
    report = null;
    progress = null;
    notice = null;
    try {
      const outcome = await addSelection(projectId, current.selectionId, mode, (p) => (progress = p));
      if (projectsState.openProject?.id === projectId) {
        report = { sources: outcome.sources, ignored: outcome.ignored, cancelled: outcome.cancelled };
      }
    } catch (error) {
      if (projectsState.openProject?.id === projectId) notice = handleError(error, mode === "copied" ? "register-copy" : "generic");
    } finally {
      progress = null;
      cancellable = false;
      projectsState.pending = false;
    }
    if (projectsState.openProject?.id === projectId) await loadTree();
  }

  async function refresh(sourceId: number): Promise<void> {
    if (busy || !writable) return;
    const projectId = project.id;
    projectsState.pending = true;
    cancellable = true;
    cancelRequested = false;
    report = null;
    notice = null;
    try {
      const added = await refreshSource(projectId, sourceId, (p) => (progress = p));
      if (projectsState.openProject?.id === projectId) {
        report = { sources: [added], ignored: [], cancelled: added.cancelled };
      }
    } catch (error) {
      if (projectsState.openProject?.id === projectId) notice = handleError(error);
    } finally {
      progress = null;
      cancellable = false;
      projectsState.pending = false;
    }
    if (projectsState.openProject?.id === projectId) await loadTree();
  }

  /** Pede o cancelamento (FR-047); a operação termina sozinha e o relatório avisa. */
  async function requestCancel(): Promise<void> {
    if (!cancellable || cancelRequested) return;
    cancelRequested = true;
    await cancelOperation().catch(() => undefined);
  }

  async function processProject(): Promise<void> {
    if (busy || !writable || notProcessed === 0) return;
    const projectId = project.id;
    projectsState.pending = true;
    processOutcome = null;
    notice = null;
    try {
      const outcome = await enqueueProject(projectId);
      if (projectsState.openProject?.id === projectId) processOutcome = outcome;
    } catch (error) {
      if (projectsState.openProject?.id === projectId) notice = handleError(error);
    } finally {
      projectsState.pending = false;
    }
    if (projectsState.openProject?.id === projectId) await loadTree();
  }

  async function processDocument(documentId: number): Promise<void> {
    if (busy || !writable) return;
    const projectId = project.id;
    projectsState.pending = true;
    documentNotice = null;
    try {
      const outcome = await enqueueDocument(documentId);
      if (projectsState.openProject?.id === projectId) {
        documentNotice = outcome.failedToQueue
          ? messages.processDocumentFailedToQueue
          : `${messages.processDocumentJob}: ${statusDisplay(outcome.jobStatus).label}`;
      }
    } catch (error) {
      if (projectsState.openProject?.id === projectId) documentNotice = handleError(error, "enqueue-document");
    } finally {
      projectsState.pending = false;
    }
    if (projectsState.openProject?.id === projectId) await loadTree();
  }
</script>

<section class="project-detail" class:drop-active={projectsState.dragActive} aria-label={project.name}>
  <header class="project-header">
    <button type="button" class="button" onclick={onBack}>{messages.back}</button>
    <h1 class="project-title">{project.name}</h1>
    {#if !writable}<span class="status-badge status-muted">{messages.archivedMark}</span>{/if}
    <button type="button" class="button" onclick={() => void loadTree()} disabled={treeLoading}>{messages.refresh}</button>
  </header>

  {#if !writable}
    <p class="notice notice-warning" role="status">{messages.archivedProjectNote}</p>
  {:else}
    <div class="project-actions">
      <button type="button" class="button" disabled={busy} onclick={() => void choose("folder")}>{messages.addFolder}</button>
      <button type="button" class="button" disabled={busy} onclick={() => void choose("file")}>{messages.addFile}</button>
      <button type="button" class="button" disabled={busy || notProcessed === 0} onclick={() => void processProject()}>
        {busy ? messages.processing : messages.process}
      </button>
      {#if notProcessed === 0}<span class="field-hint">{messages.nothingToProcess}</span>{/if}
    </div>
    {#if projectsState.dragActive}
      <p class="drop-zone" role="status">{messages.dropZoneActive}</p>
    {/if}
  {/if}

  {#if busy}
    <p class="viewer-status" role="status">
      {messages.operationRunning}{#if progress}: {addProgressText(progress.phase, progress.done, progress.total)}{/if}
    </p>
    <!-- FR-047: só enquanto lista ou copia; o registro, uma vez iniciado, termina. -->
    {#if cancellable && progress?.phase !== "registering"}
      <button type="button" class="button button-small" disabled={cancelRequested} onclick={() => void requestCancel()}>
        {cancelRequested ? messages.cancelling : messages.cancelOperation}
      </button>
    {/if}
  {/if}
  {#if notice}<p class="notice notice-error" role="alert">{notice}</p>{/if}
  {#if needsDataDir}
    <p class="notice notice-warning" role="alert">
      {messages.dataDirGone}
      <button type="button" class="button button-small" onclick={onOpenSettings}>{messages.goToSettings}</button>
    </p>
  {/if}
  {#if report}
    <OperationReport sources={report.sources} ignored={report.ignored} cancelled={report.cancelled} onDismiss={() => (report = null)} />
  {/if}
  {#if processOutcome}
    <section class="notice" aria-label={messages.process}>
      <p>
        {processOutcome.enqueued} {messages.processEnqueued}; {processOutcome.skipped.length} {messages.processSkipped};
        {processOutcome.failed.length} {messages.processFailed}.
      </p>
      {#if processOutcome.skipped.length > 0}
        <ul>
          {#each processOutcome.skipped.slice(0, LIST_LIMIT) as item (item.documentId)}<li>{item.message}</li>{/each}
        </ul>
        {#if processOutcome.skipped.length > LIST_LIMIT}
          <p>{messages.processManySkipped} {processOutcome.skipped.length - LIST_LIMIT}.</p>
        {/if}
      {/if}
      {#if processOutcome.failed.length > 0}
        <ul>
          {#each processOutcome.failed.slice(0, LIST_LIMIT) as item (item.documentId)}
            <li>{item.errorSummary ?? messages.statusFailed}</li>
          {/each}
        </ul>
        {#if processOutcome.failed.length > LIST_LIMIT}
          <p>{messages.processManySkipped} {processOutcome.failed.length - LIST_LIMIT}.</p>
        {/if}
      {/if}
    </section>
  {/if}
  {#if documentNotice}<p class="notice" role="status">{documentNotice}</p>{/if}

  {#if tree && !hasSources && !treeLoading}
    <p class="tree-empty">{writable ? messages.projectEmpty : messages.projectEmptyArchived}</p>
  {/if}

  {#if tree && writable}
    <ul class="source-actions">
      {#each tree.sources as source (source.sourceId)}
        {#if source.kind === "folder"}
          <li>
            {#if source.canRefresh && source.mode === "in_place"}
              <button
                type="button"
                class="button button-small"
                aria-label={`${messages.refreshFolder}: ${source.displayName}`}
                disabled={busy}
                onclick={() => void refresh(source.sourceId)}
              >
                {messages.refreshFolder}
              </button>
              <span class="field-hint">{source.displayName}</span>
            {:else if source.mode === "copied"}
              <span class="field-hint">{source.displayName}: {messages.copiedSourceNoRefresh}</span>
            {/if}
          </li>
        {/if}
      {/each}
    </ul>
  {/if}

  <div class="project-tabs" role="tablist" aria-label={processingMessages.tabsLabel}>
    {#each PROJECT_TABS as item (item.id)}
      <button type="button" class="button tab" role="tab" id={`project-tab-${item.id}`} aria-selected={tab === item.id}
        tabindex={tab === item.id ? 0 : -1} onclick={() => selectTab(item.id)} onkeydown={(e) => handleTabKey(e, tab, selectTab)}>
        {item.label}
      </button>
    {/each}
  </div>

  <div class="project-body">
    <div class="project-tree-pane">
      <ProjectTree
        {tree}
        loading={treeLoading}
        error={treeError}
        selectedDocumentId={selectedId}
        canProcess={writable && !busy}
        expanded={projectsState.expanded}
        onToggle={(key) => projectsState.toggleExpanded(key)}
        onSelect={(node) => {
          if (node.documentId !== undefined) selectedId = node.documentId;
        }}
        onProcess={processDocument}
      />
    </div>
    <div class="project-viewer-pane">
<div class="tab-files" role="tabpanel" id="project-tabpanel-files" aria-labelledby="project-tab-files" class:hidden={tab !== "files"}>
      {#if selectedNode && selectedNode.documentId !== undefined}
        <Viewer
          path={null}
          source={{
            kind: "projectResult",
            documentId: selectedNode.documentId,
            name: selectedNode.name,
            status: selectedNode.status ?? "",
            hasResult: selectedNode.hasResult === true,
          }}
          onNavigate={() => undefined}
          canProcess={writable && !busy}
          onProcess={(id) => void processDocument(id)}
        />
      {:else}
        <p class="viewer-empty">{messages.noSelection}</p>
      {/if}
</div>
      {#if tab === "processing"}
        <ProcessingPanel {selectedNode} selectedDocumentId={selectedId} onSelect={(id) => (selectedId = id)}
          onOpenMarkdown={(id) => { selectedId = id; selectTab("files"); }} onRefreshTree={() => void loadTree()} {onGone} {port} />
      {/if}
    </div>
  </div>
</section>

{#if selection}
  <ModeDialog {selection} onChoose={(mode) => void runAdd(mode)} onCancel={() => void cancelSelection()} />
{/if}
