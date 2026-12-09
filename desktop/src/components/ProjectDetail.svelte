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
  import { projectHue, projectInitials } from "../lib/avatar";
  import { addProgressText, messages, notProcessedText } from "../lib/messages";
  import { statusDisplay } from "../lib/project-status";
  import { projectsState } from "../lib/projects.svelte";
  import { settings } from "../lib/settings.svelte";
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
  import Icon from "./Icon.svelte";
  import ModeDialog from "./ModeDialog.svelte";
  import OperationReport from "./OperationReport.svelte";
  import ProjectTree from "./ProjectTree.svelte";
  import SidePane from "./SidePane.svelte";
  import Viewer from "./Viewer.svelte";
  import ProcessingPanel from "./ProcessingPanel.svelte";
  import { processingMessages } from "../lib/processing-messages";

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
  /** Documentos abertos em abas, na ordem em que foram abertos; `selectedId` é a aba ativa. */
  let openTabs = $state<number[]>([]);
  // O painel "Processamento" (aberto embaixo do documento; fechado, o acompanhamento ao vivo não roda) vive em
  // `projectsState.panelOpen`: o assistente pode abri-lo ao levar a pessoa a um documento (7.2.2).

  function selectDocument(documentId: number): void {
    selectedId = documentId;
    if (!openTabs.includes(documentId)) openTabs = [...openTabs, documentId];
  }

  /** Fecha a aba; se era a ativa, a vizinha (a seguinte, senão a anterior) assume. */
  function closeTab(documentId: number): void {
    const index = openTabs.indexOf(documentId);
    if (index < 0) return;
    const rest = openTabs.filter((id) => id !== documentId);
    openTabs = rest;
    if (selectedId === documentId) selectedId = rest[Math.min(index, rest.length - 1)] ?? null;
  }

  function togglePanel(): void {
    projectsState.panelOpen = !projectsState.panelOpen;
    if (!projectsState.panelOpen) queueMicrotask(() => document.getElementById("project-tab-processing")?.focus());
  }

  function findDocument(nodes: Node[], id: number): Node | null {
    for (const node of nodes) {
      if (node.type === "document" && node.documentId === id) return node;
      const found = node.children ? findDocument(node.children, id) : null;
      if (found) return found;
    }
    return null;
  }

  function documentNode(id: number): Node | null {
    for (const source of tree?.sources ?? []) {
      const found = findDocument(source.children, id);
      if (found) return found;
    }
    return null;
  }

  let selectedNode = $derived(selectedId === null ? null : documentNode(selectedId));
  let tabItems = $derived(
    openTabs.map((id) => ({ id, name: documentNode(id)?.name ?? `${processingMessages.documentFallbackName} ${id}` })),
  );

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
    openTabs = [];
    report = null;
    processOutcome = null;
    documentNotice = null;
    notice = null;
    untrack(() => void loadTree());
  });

  // Pedido do assistente (7.2.2): com a árvore carregada, abre o documento e deixa o painel de processamento à vista.
  $effect(() => {
    const wanted = projectsState.focusDocumentId;
    if (wanted === null || tree === null) return;
    untrack(() => {
      selectDocument(wanted);
      projectsState.panelOpen = true;
      projectsState.focusDocumentId = null;
    });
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
  <header class="view-toolbar project-header">
    <button type="button" class="icon-button" title={messages.back} onclick={onBack}>
      <Icon name="chevronLeft" /><span class="visually-hidden">{messages.back}</span>
    </button>
    <span class="project-avatar project-avatar-small" data-hue={projectHue(project.name)} aria-hidden="true">{projectInitials(project.name)}</span>
    <h1 class="project-title">{project.name}</h1>
    {#if !writable}<span class="status-badge status-muted"><Icon name="archive" />{messages.archivedMark}</span>{/if}
    <span class="toolbar-spacer"></span>
    {#if writable}
      <div class="project-actions">
        {#if notProcessed === 0}<span class="field-hint">{messages.nothingToProcess}</span>{/if}
        <button type="button" class="button" disabled={busy} onclick={() => void choose("folder")}><Icon name="plus" />{messages.addFolder}</button>
        <button type="button" class="button" disabled={busy} onclick={() => void choose("file")}><Icon name="plus" />{messages.addFile}</button>
        <button
          type="button"
          class="button button-primary"
          disabled={busy || notProcessed === 0}
          data-count={notProcessed > 0 ? notProcessed : undefined}
          onclick={() => void processProject()}
        ><Icon name="play" filled />{busy ? messages.processing : messages.process}</button>
      </div>
    {/if}
    <button type="button" class="icon-button" title={messages.refresh} onclick={() => void loadTree()} disabled={treeLoading}>
      <Icon name="refresh" /><span class="visually-hidden">{messages.refresh}</span>
    </button>
  </header>

  {#if !writable}
    <p class="notice notice-warning" role="status">{messages.archivedProjectNote}</p>
  {:else if projectsState.dragActive}
    <p class="drop-zone" role="status">{messages.dropZoneActive}</p>
  {/if}

  <div class="project-body">
    <SidePane
      label={messages.projectPaneTitle}
      collapsed={settings.current.sidebarCollapsed}
      width={settings.current.sidebarWidth}
      onResize={(width) => void settings.update({ sidebarWidth: width })}
    >
      <div class="project-tree-pane">
        <div class="pane-header"><span class="pane-title">{messages.projectPaneTitle}</span></div>
        {#if tree && !hasSources && !treeLoading}
          <p class="tree-empty">{writable ? messages.projectEmpty : messages.projectEmptyArchived}</p>
        {/if}
        <ProjectTree
          {tree}
          loading={treeLoading}
          error={treeError}
          selectedDocumentId={selectedId}
          canProcess={writable && !busy}
          expanded={projectsState.expanded}
          onToggle={(key) => projectsState.toggleExpanded(key)}
          onSelect={(node) => {
            if (node.documentId !== undefined) selectDocument(node.documentId);
          }}
          onProcess={processDocument}
          onRefresh={writable ? (sourceId) => void refresh(sourceId) : undefined}
          refreshDisabled={busy}
        />
        {#if tree && hasSources}
          <div class="pane-footer"><Icon name="statusIdle" />{notProcessedText(notProcessed)}</div>
        {/if}
      </div>
    </SidePane>

    <div class="project-center">
      <div class="project-document">
        {#if tabItems.length > 0}
          <div class="doc-tabs" role="tablist" aria-label={messages.openDocumentsLabel}>
            {#each tabItems as item (item.id)}
              <div class="doc-tab" class:active={item.id === selectedId} data-document-id={item.id}>
                <button
                  type="button"
                  class="doc-tab-select"
                  role="tab"
                  aria-selected={item.id === selectedId}
                  onclick={() => (selectedId = item.id)}
                ><Icon name="fileText" />{item.name}</button>
                <button
                  type="button"
                  class="icon-button icon-button-small doc-tab-close"
                  aria-label={`${messages.closeTab}: ${item.name}`}
                  title={messages.closeTab}
                  onclick={() => closeTab(item.id)}
                ><Icon name="close" small /></button>
              </div>
            {/each}
          </div>
        {/if}

        <div class="project-viewer-pane" id="project-tabpanel-files">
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

        <!-- Resultado das ações: flutua sobre o documento, sem empurrar a tela. -->
        <div class="toast-stack">
          {#if busy}
            <div class="notice toast operation-progress">
              <p class="viewer-status toast-body" role="status">
                {messages.operationRunning}{#if progress}: {addProgressText(progress.phase, progress.done, progress.total)}{/if}
              </p>
              <!-- FR-047: só enquanto lista ou copia; o registro, uma vez iniciado, termina. -->
              {#if cancellable && progress?.phase !== "registering"}
                <button type="button" class="button button-small" disabled={cancelRequested} onclick={() => void requestCancel()}>
                  {cancelRequested ? messages.cancelling : messages.cancelOperation}
                </button>
              {/if}
            </div>
          {/if}
          {#if notice}
            <div class="notice notice-error toast">
              <p class="toast-body" role="alert">{notice}</p>
              <button type="button" class="icon-button icon-button-small" aria-label={messages.dismissToast} title={messages.dismissToast} onclick={() => (notice = null)}>
                <Icon name="close" small />
              </button>
            </div>
          {/if}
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
            <section class="notice toast process-outcome" aria-label={messages.process}>
              <div class="toast-body">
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
              </div>
              <button type="button" class="icon-button icon-button-small" aria-label={messages.dismissToast} title={messages.dismissToast} onclick={() => (processOutcome = null)}>
                <Icon name="close" small />
              </button>
            </section>
          {/if}
          {#if documentNotice}
            <div class="notice toast">
              <p class="toast-body document-notice" role="status">{documentNotice}</p>
              <button type="button" class="icon-button icon-button-small" aria-label={messages.dismissToast} title={messages.dismissToast} onclick={() => (documentNotice = null)}>
                <Icon name="close" small />
              </button>
            </div>
          {/if}
        </div>
      </div>

      <section class="bottom-panel" class:open={projectsState.panelOpen} aria-label={processingMessages.tabProcessing}>
        {#if projectsState.panelOpen}
          <ProcessingPanel
            {selectedNode}
            selectedDocumentId={selectedId}
            onSelect={selectDocument}
            onOpenMarkdown={selectDocument}
            onRefreshTree={() => void loadTree()}
            onCollapse={togglePanel}
            {onGone}
            {port}
          />
        {:else}
          <div class="bottom-panel-header">
            <button
              type="button"
              class="bottom-panel-toggle"
              id="project-tab-processing"
              aria-expanded="false"
              title={messages.expandProcessing}
              onclick={togglePanel}
            ><Icon name="activity" />{processingMessages.tabProcessing}</button>
            <span class="bottom-panel-tools">
              <button type="button" class="icon-button" aria-label={messages.expandProcessing} title={messages.expandProcessing} onclick={togglePanel}>
                <Icon name="chevronUp" />
              </button>
            </span>
          </div>
        {/if}
      </section>
    </div>
  </div>
</section>

{#if selection}
  <ModeDialog {selection} onChoose={(mode) => void runAdd(mode)} onCancel={() => void cancelSelection()} />
{/if}
