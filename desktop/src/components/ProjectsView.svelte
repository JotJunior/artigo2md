<script lang="ts">
  import { onMount } from "svelte";
  import { archiveProject, checkApi, createProject, listProjects, renameProject, unarchiveProject } from "../lib/api";
  import { describeError } from "../lib/api-errors";
  import { apiUnavailableAt, messages } from "../lib/messages";
  import { projectsState } from "../lib/projects.svelte";
  import { PROJECT_STATUS_ACTIVE, type AppError, type ProjectSummary } from "../lib/types";
  import ConfirmDialog from "./ConfirmDialog.svelte";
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
  let loadSeq = 0;

  const isActive = (p: ProjectSummary): boolean => p.status === PROJECT_STATUS_ACTIVE;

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

  function toggleArchived(): void {
    projectsState.showArchived = !projectsState.showArchived;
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
    <h1 id="projects-title">{messages.projectsTitle}</h1>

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

      <form class="field-row" onsubmit={create}>
        <input
          class="text-input"
          type="text"
          aria-label={messages.projectNameLabel}
          placeholder={messages.projectNameLabel}
          bind:value={newName}
        />
        <button type="submit" class="button button-primary">{messages.newProject}</button>
      </form>
      {#if nameError}<p class="notice notice-error" role="alert">{nameError}</p>{/if}

      <label class="radio">
        <input type="checkbox" checked={projectsState.showArchived} onchange={toggleArchived} />
        <span>{messages.showArchived}</span>
      </label>

      {#if projects.length === 0}
        <p class="tree-empty">{messages.noProjects}</p>
      {:else}
        <ul class="project-list" aria-label={messages.projectsLabel}>
          {#each projects as project (project.id)}
            <li class="project-item" data-project-id={project.id}>
              {#if renamingId === project.id}
                <form class="field-row" onsubmit={submitRename}>
                  <input class="text-input" type="text" aria-label={messages.projectNameLabel} bind:value={renameText} />
                  <button type="submit" class="button">{messages.save}</button>
                  <button type="button" class="button" onclick={() => (renamingId = null)}>{messages.cancel}</button>
                </form>
                {#if renameError}<p class="notice notice-error" role="alert">{renameError}</p>{/if}
              {:else}
                <button type="button" class="link-button" onclick={() => projectsState.open(project)}>{project.name}</button>
                {#if !isActive(project)}<span class="status-badge status-muted">{messages.archivedMark}</span>{/if}
                {#if isActive(project)}
                  <button type="button" class="button button-small" onclick={() => startRename(project)}>{messages.rename}</button>
                  <button type="button" class="button button-small" onclick={() => (archiving = project)}>{messages.archive}</button>
                {:else}
                  <button type="button" class="button button-small" onclick={() => void unarchive(project)}>{messages.unarchive}</button>
                {/if}
              {/if}
            </li>
          {/each}
        </ul>
      {/if}
    {/if}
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
