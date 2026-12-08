<script lang="ts">
  // Casca da aba Assistente (FR-001, FR-002): fica sempre montada, `hidden` fora da aba. Tudo o que precisa sobreviver à
  // troca de aba (conversa selecionada, rascunho, rolagem, gerações) vive no store `chat`, não neste componente. A lista
  // de conversas (3.5) fica à esquerda; as mensagens e o campo de pergunta (3.6) entram na região da conversa.
  import { chat as defaultChat, type ChatStore } from "../lib/chat.svelte";
  import { conversations as defaultList, type ConversationListStore } from "../lib/chat-list.svelte";
  import { conversationDisplayTitle } from "../lib/chat-format";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import { projectsState } from "../lib/projects.svelte";
  import type { ProviderStore } from "../lib/provider.svelte";
  import ChatAnnouncer from "./ChatAnnouncer.svelte";
  import Composer from "./Composer.svelte";
  import ConfirmDialog from "./ConfirmDialog.svelte";
  import ConversationList from "./ConversationList.svelte";
  import CostSummary from "./CostSummary.svelte";
  import MessageList from "./MessageList.svelte";
  import PlainText from "./PlainText.svelte";
  import ProviderBar from "./ProviderBar.svelte";

  interface Props {
    store?: ChatStore;
    list?: ConversationListStore;
    /** A aba está à vista: lê (de novo) as conversas e os projetos ao entrar. */
    active?: boolean;
    onOpenProjects?: () => void;
    onOpenSettings?: () => void;
    /** Provedor global (padrão: o store do app); os testes passam um com cliente falso. */
    providerStore?: ProviderStore;
  }

  let { store = defaultChat, list = defaultList, active = true, onOpenProjects = () => undefined, onOpenSettings, providerStore }: Props = $props();

  let selected = $derived(store.selected);
  let conversation = $derived(selected?.conversation ?? null);
  let confirming = $state(false);
  let deleting = $state(false);
  let deleteError = $state<string | null>(null);

  let wasActive = false;
  $effect(() => {
    if (active && !wasActive) {
      void list.loadProjects();
      void list.load();
    }
    wasActive = active;
  });

  /** "Abrir o projeto" (aviso `empty_index`): abre o projeto da conversa na tela Projetos. */
  function openConversationProject(): void {
    const id = conversation?.project_id ?? null;
    const target = id === null ? undefined : list.projects.find((candidate) => candidate.id === id);
    if (target !== undefined) projectsState.open(target);
    onOpenProjects();
  }

  async function confirmDelete(): Promise<void> {
    const target = conversation;
    confirming = false;
    if (target === null) return;
    deleting = true;
    deleteError = null;
    const outcome = await list.remove(target.id);
    deleting = false;
    if (!outcome.ok) deleteError = outcome.detail;
  }
</script>

<section class="assistant-view" aria-label={messages.chatTitle}>
  <aside class="assistant-list" aria-label={messages.chatConversationsLabel}>
    <ConversationList store={list} chat={store} {onOpenProjects} />
  </aside>
  <div class="assistant-conversation" role="region" aria-label={messages.chatMessagesLabel}>
    <ProviderBar store={providerStore} inProgress={selected?.live?.provider ?? null} {onOpenSettings} />
    {#if list.notice}
      <div class="notice" role="status">
        <span>{list.notice}</span>
        <button type="button" class="button button-small" onclick={() => list.dismissNotice()}>{messages.dismiss}</button>
      </div>
    {/if}
    {#if store.goneNotice}
      <div class="notice notice-warning" role="status">
        <span>{messages.chatConversationGone}</span>
        <button type="button" class="button button-small" onclick={() => store.dismissGone()}>{messages.dismiss}</button>
      </div>
    {/if}
    {#if conversation}
      <div class="view-toolbar assistant-toolbar">
        <h2 class="view-title assistant-title">
          <PlainText value={conversationDisplayTitle(conversation)} limit={TEXT_LIMITS.label} />
        </h2>
        <span class="toolbar-spacer"></span>
        <CostSummary cost={conversation.cost} />
        <button type="button" class="button button-small" disabled={deleting} onclick={() => (confirming = true)}>
          {messages.chatDeleteAction}
        </button>
      </div>
      {#if deleteError}
        <div class="notice notice-warning" role="alert">
          <span>{deleteError}</span>
          <button type="button" class="button button-small" onclick={() => (deleteError = null)}>{messages.dismiss}</button>
        </div>
      {/if}
      {#if selected}
        {#key selected.id}
          <MessageList {store} view={selected} {active} onOpenProject={openConversationProject} />
          <Composer {store} view={selected} />
        {/key}
      {/if}
    {:else}
      <p class="assistant-empty">{messages.chatNoSelection}</p>
    {/if}
  </div>
  <ChatAnnouncer view={selected} />
</section>

{#if confirming}
  <ConfirmDialog
    title={messages.chatDeleteTitle}
    message={messages.chatDeleteBody}
    confirmLabel={messages.chatDeleteConfirm}
    onConfirm={() => void confirmDelete()}
    onCancel={() => (confirming = false)}
  />
{/if}
