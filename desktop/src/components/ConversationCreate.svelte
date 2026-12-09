<script lang="ts">
  // Formulário de nova conversa (FR-005): escopo entre um projeto ativo e "todos os projetos", título opcional validado
  // antes de chamar a API (1 a 200) e sempre `mode = full` (o comando de criação não aceita outro modo).
  import type { ConversationListStore } from "../lib/chat-list.svelte";
  import { checkTitle } from "../lib/chat-format";
  import { messages } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import { projectsState } from "../lib/projects.svelte";
  import { PROJECT_STATUS_ACTIVE } from "../lib/types";
  import PlainText from "./PlainText.svelte";

  interface Props {
    store: ConversationListStore;
    onOpenProjects: () => void;
    onDone: () => void;
  }

  let { store, onOpenProjects, onDone }: Props = $props();

  const openActive = projectsState.openProject?.status === PROJECT_STATUS_ACTIVE ? projectsState.openProject.id : null;
  /** "" = todos os projetos; senão o `id` do projeto. */
  let scope = $state(openActive === null ? "" : String(openActive));
  let title = $state("");
  let error = $state<string | null>(null);
  let busy = $state(false);

  let noProject = $derived(!store.projectsLoading && store.projectsError === null && store.activeProjects.length === 0);
  let titleInvalid = $derived(!checkTitle(title).ok);

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    const checked = checkTitle(title);
    if (!checked.ok) {
      error = checked.detail;
      return;
    }
    busy = true;
    error = null;
    const outcome = await store.create(scope === "" ? null : Number(scope), title);
    busy = false;
    if (outcome.ok) onDone();
    else error = outcome.detail;
  }
</script>

<form class="conversation-create" onsubmit={submit} aria-label={messages.chatNewConversation}>
  {#if store.projectsLoading}
    <p class="field-hint" role="status">{messages.chatProjectsLoading}</p>
  {:else if store.projectsError}
    <p class="field-hint" role="alert">{store.projectsError}</p>
  {:else if noProject}
    <p class="field-hint">{messages.chatNoActiveProject}</p>
    <button type="button" class="button button-small" onclick={onOpenProjects}>{messages.chatOpenProjects}</button>
  {/if}

  <label class="field-hint" for="conversation-scope">{messages.chatScopeLabel}</label>
  <select id="conversation-scope" class="select" bind:value={scope} disabled={busy || noProject}>
    <option value="">{messages.chatScopeAll}</option>
    {#each store.activeProjects as project (project.id)}
      <option value={String(project.id)}>{plainText(project.name, TEXT_LIMITS.label)}</option>
    {/each}
  </select>

  <label class="field-hint" for="conversation-title">{messages.chatTitleLabel}</label>
  <input
    id="conversation-title"
    class="text-input"
    type="text"
    bind:value={title}
    disabled={busy || noProject}
    aria-invalid={titleInvalid}
    aria-describedby="conversation-title-help"
    autocomplete="off"
  />
  <p id="conversation-title-help" class="field-hint">
    {#if titleInvalid}
      {messages.chatTitleInvalid}
    {:else}
      {messages.chatTitleHelp}
    {/if}
  </p>

  {#if error}
    <p class="field-error" role="alert"><PlainText value={error} limit={TEXT_LIMITS.label} /></p>
  {/if}

  <div class="dialog-actions">
    <button type="button" class="button button-small" disabled={busy} onclick={onDone}>{messages.chatCreateCancel}</button>
    <button type="submit" class="button button-small button-primary" disabled={busy || noProject || titleInvalid}>
      {busy ? messages.chatCreating : messages.chatCreate}
    </button>
  </div>
</form>
