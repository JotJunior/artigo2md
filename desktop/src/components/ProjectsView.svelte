<script lang="ts">
  import { onMount } from "svelte";
  import { archiveProject, checkApi, createProject, listProjects, renameProject, unarchiveProject } from "../lib/api";
  import { describeError } from "../lib/api-errors";
  import { projectHue, projectInitials } from "../lib/avatar";
  import { apiUnavailableAt, messages } from "../lib/messages";
  import { formatDateTime } from "../lib/processing-messages";
  import { projectsState } from "../lib/projects.svelte";
  import { PROJECT_STATUS_ACTIVE, type AppError, type ProjectSummary } from "../lib/types";
  import ConfirmDialog from "./ConfirmDialog.svelte";
  import Icon from "./Icon.svelte";
  import ProjectDetail from "./ProjectDetail.svelte";

  interface Props {
    onOpenSettings: () => void;
  }

  let { onOpenSettings }: Props = $props();

  let loading = $state(true);
  let available = $state(true);
  let port = $state(0);
  let projects = $state<ProjectSummary[]>([]);
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);
  let newName = $state("");
  let nameError = $state<string | null>(null);
  let renamingId = $state<number | null>(null);
  let renameText = $state("");
  let renameError = $state<string | null>(null);
  let archiving = $state<ProjectSummary | null>(null);
  /** O campo de nome do projeto novo só aparece depois de "Novo projeto". */
  let creating = $state(false);
  let createInput = $state<HTMLInputElement | null>(null);
  /** Texto da busca: filtra a lista já carregada pelo nome, sem consultar a API. */
  let query = $state("");
  let loadSeq = 0;

  const isActive = (p: ProjectSummary): boolean => p.status === PROJECT_STATUS_ACTIVE;

  /** Comparação da busca: sem acentos e sem diferença entre maiúsculas e minúsculas. */
  const fold = (text: string): string => text.normalize("NFD").replace(/\p{M}/gu, "").toLocaleLowerCase("pt-BR");

  // "Ativos" mostra só os ativos; "Arquivados" consulta a API com os arquivados e mostra só eles.
  let visible = $derived.by(() => {
    const wanted = fold(query.trim());
    return projects
      .filter((p) => (projectsState.showArchived ? !isActive(p) : isActive(p)))
      .filter((p) => wanted === "" || fold(p.name).includes(wanted));
  });

  $effect(() => {
    if (creating) createInput?.focus();
  });

  function startCreate(): void {
    creating = true;
    nameError = null;
  }

  function cancelCreate(): void {
    creating = false;
    newName = "";
    nameError = null;
  }

  /** Consulta a API e lista os projetos; só a última chamada vale. */
  async function load(): Promise<void> {
    const mine = (loadSeq += 1);
    loading = true;
    error = null;
    try {
      const status = await checkApi();
      if (mine !== loadSeq) return;
      port = status.port;
      available = status.reachable;
      if (!status.reachable) return;
      const list = await listProjects(projectsState.showArchived);
      if (mine !== loadSeq) return;
      projects = list;
    } catch (e) {
      if (mine !== loadSeq) return;
      const appError = e as AppError;
      if (appError.code === "apiUnavailable") available = false;
      else error = describeError(appError, { port });
    } finally {
      if (mine === loadSeq) loading = false;
    }
  }

  onMount(() => {
    void load();
  });

  function replace(updated: ProjectSummary): void {
    const keep = projectsState.showArchived || isActive(updated);
    projects = keep
      ? projects.map((p) => (p.id === updated.id ? updated : p))
      : projects.filter((p) => p.id !== updated.id);
    projectsState.update(updated);
  }

  async function create(event: Event): Promise<void> {
    event.preventDefault();
    const name = newName.trim();
    if (name === "") {
      nameError = messages.nameRequired; // recusado antes da API
      return;
    }
    nameError = null;
    try {
      const created = await createProject(name);
      projects = [...projects, created];
      newName = "";
      creating = false;
    } catch (e) {
      nameError = describeError(e as AppError, { port }); // a lista não muda em caso de recusa
    }
  }

  function startRename(project: ProjectSummary): void {
    renamingId = project.id;
    renameText = project.name;
    renameError = null;
  }

  async function submitRename(event: Event): Promise<void> {
    event.preventDefault();
    const id = renamingId;
    const name = renameText.trim();
    if (id === null) return;
    if (name === "") {
      renameError = messages.nameRequired;
      return;
    }
    try {
      replace(await renameProject(id, name));
      renamingId = null;
      renameError = null;
    } catch (e) {
      renameError = describeError(e as AppError, { port });
    }
  }

  async function confirmArchive(): Promise<void> {
    const target = archiving;
    archiving = null;
    if (!target) return;
    try {
      const outcome = await archiveProject(target.id);
      replace(outcome.project);
      notice = outcome.cancelledJobs > 0 ? `${outcome.cancelledJobs} ${messages.projectsNotFinishedCancelled}.` : null;
    } catch (e) {
      notice = describeError(e as AppError, { port });
    }
  }

  async function unarchive(project: ProjectSummary): Promise<void> {
    try {
      replace(await unarchiveProject(project.id));
      notice = null;
    } catch (e) {
      notice = describeError(e as AppError, { port }); // ex.: nome em uso; o projeto segue arquivado
    }
  }

  function setArchived(show: boolean): void {
    if (projectsState.showArchived === show) return;
    projectsState.showArchived = show;
    void load();
  }

  function backToList(): void {
    projectsState.close();
    void load();
  }

  function projectGone(): void {
    projectsState.close();
    void load().then(() => (notice = messages.projectGone));
  }
</script>

{#if projectsState.openProject}
  <ProjectDetail onBack={backToList} {onOpenSettings} {port} onGone={projectGone} />
{:else}
  <section class="projects-view" aria-labelledby="projects-title">
    <header class="view-toolbar">
      <h1 id="projects-title" class="view-title">{messages.projectsTitle}</h1>
      <span class="toolbar-spacer"></span>
      {#if !loading && available}
        <button type="button" class="button button-primary" onclick={startCreate}><Icon name="plus" />{messages.newProject}</button>
      {/if}
    </header>

    <div class="view-scroll">
      <div class="projects-body">
        {#if loading}
          <p class="viewer-status" role="status">{messages.loadingProjects}</p>
        {:else if !available}
          <div class="notice notice-warning" role="alert">
            <p>{apiUnavailableAt(port)}</p>
            <button type="button" class="button" onclick={onOpenSettings}>{messages.navSettings}</button>
            <button type="button" class="button" onclick={() => void load()}>{messages.apiRetry}</button>
          </div>
        {:else}
          {#if error}<p class="notice notice-error" role="alert">{error}</p>{/if}
          {#if notice}<p class="notice notice-warning" role="status">{notice}</p>{/if}

          {#if creating}
            <form class="field-row project-create" onsubmit={create}>
              <input
                class="text-input"
                type="text"
                aria-label={messages.projectNameLabel}
                placeholder={messages.projectNameLabel}
                bind:value={newName}
                bind:this={createInput}
              />
              <button type="submit" class="button button-primary">{messages.create}</button>
              <button type="button" class="button" onclick={cancelCreate}>{messages.cancel}</button>
            </form>
            {#if nameError}<p class="notice notice-error" role="alert">{nameError}</p>{/if}
          {/if}

          <div class="projects-filter">
            <label class="search-field">
              <Icon name="search" />
              <span class="visually-hidden">{messages.searchProjects}</span>
              <input type="search" placeholder={messages.searchProjects} bind:value={query} />
            </label>
            <div class="segmented" role="group" aria-label={messages.projectFilterLabel}>
              <button type="button" class="segment" aria-pressed={!projectsState.showArchived} onclick={() => setArchived(false)}>
                {messages.filterActive}
              </button>
              <button type="button" class="segment" aria-pressed={projectsState.showArchived} onclick={() => setArchived(true)}>
                {messages.filterArchived}
              </button>
            </div>
          </div>

          {#if visible.length === 0}
            <p class="tree-empty">
              {query.trim() !== "" ? messages.noProjectsFound : projectsState.showArchived ? messages.noArchivedProjects : messages.noProjects}
            </p>
          {:else}
            <div class="project-table">
              <div class="project-columns" aria-hidden="true">
                <span>{messages.columnName}</span><span>{messages.columnUpdated}</span><span>{messages.columnCreated}</span><span></span>
              </div>
              <ul class="project-list" aria-label={messages.projectsLabel}>
                {#each visible as project (project.id)}
                  <li class="project-item" data-project-id={project.id}>
                    <div class="project-main">
                      <span class="project-avatar" data-hue={projectHue(project.name)} aria-hidden="true">{projectInitials(project.name)}</span>
                      {#if renamingId === project.id}
                        <form class="field-row project-rename" onsubmit={submitRename}>
                          <input class="text-input" type="text" aria-label={messages.projectNameLabel} bind:value={renameText} />
                          <button type="submit" class="button button-primary">{messages.save}</button>
                          <button type="button" class="button" onclick={() => (renamingId = null)}>{messages.cancel}</button>
                        </form>
                      {:else}
                        <button type="button" class="link-button project-open" onclick={() => projectsState.open(project)}>{project.name}</button>
                        {#if !isActive(project)}<span class="status-badge status-muted">{messages.archivedMark}</span>{/if}
                      {/if}
                    </div>
                    <span class="project-date" title={project.updatedAt}>{formatDateTime(project.updatedAt)}</span>
                    <span class="project-date" title={project.createdAt}>{formatDateTime(project.createdAt)}</span>
                    <span class="project-row-actions">
                      {#if renamingId !== project.id}
                        {#if isActive(project)}
                          <button type="button" class="icon-button" title={messages.rename} onclick={() => startRename(project)}>
                            <Icon name="pencil" /><span class="visually-hidden">{messages.rename}</span>
                          </button>
                          <button type="button" class="icon-button" title={messages.archive} onclick={() => (archiving = project)}>
                            <Icon name="archive" /><span class="visually-hidden">{messages.archive}</span>
                          </button>
                        {:else}
                          <button type="button" class="icon-button" title={messages.unarchive} onclick={() => void unarchive(project)}>
                            <Icon name="unarchive" /><span class="visually-hidden">{messages.unarchive}</span>
                          </button>
                        {/if}
                      {/if}
                    </span>
                    {#if renamingId === project.id && renameError}<p class="notice notice-error" role="alert">{renameError}</p>{/if}
                  </li>
                {/each}
              </ul>
            </div>
          {/if}
        {/if}
      </div>
    </div>
  </section>
{/if}

{#if archiving}
  <ConfirmDialog
    title={messages.archiveTitle}
    message={messages.archiveWarning}
    confirmLabel={messages.archive}
    onConfirm={() => void confirmArchive()}
    onCancel={() => (archiving = null)}
  />
{/if}
