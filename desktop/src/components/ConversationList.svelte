<script lang="ts">
  // Lista de conversas (FR-004, FR-006; decisões 1.1.3, 1.2.2, 1.2.4): recentes primeiro, com título (ou escopo e data),
  // escopo, custo e indicador de geração com forma (pulso) e texto. Todo texto da API entra por `PlainText`/`plainText`.
  import type { ChatStore } from "../lib/chat.svelte";
  import { originFilterValue, parseOriginFilter, ORIGIN_ALL, isExternalConversation, type ConversationListStore } from "../lib/chat-list.svelte";
  import { conversationDisplayTitle, conversationScope } from "../lib/chat-format";
  import { chatCostSummary, messages } from "../lib/messages";
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";
  import { sharing as defaultSharing, type SharingStore } from "../lib/sharing.svelte";
  import ConversationCreate from "./ConversationCreate.svelte";
  import Icon from "./Icon.svelte";
  import PlainText from "./PlainText.svelte";

  interface Props {
    store: ConversationListStore;
    chat: ChatStore;
    onOpenProjects: () => void;
    /** Infraestrutura fora do ar (Edge Case "Stack fora do ar"): criar e abrir conversas ficam desabilitados; "Atualizar" não. */
    disabled?: boolean;
    /** Cache de rótulos dos tokens (padrão: o store do app); os testes passam um com cliente falso. */
    sharing?: SharingStore;
  }

  let { store, chat, onOpenProjects, disabled = false, sharing = defaultSharing }: Props = $props();

  let creating = $state(false);
  let labelsRequested = false;

  // O rótulo da conversa externa vem da listagem de tokens (todas as páginas), lida uma vez por leitura da lista e só
  // quando há conversa externa; falha deixa só a marca "externa", sem rótulo inventado, e não repete em laço (FR-028).
  $effect(() => {
    if (labelsRequested) return;
    if (!store.items.some(isExternalConversation)) return;
    labelsRequested = true;
    void sharing.loadAllLabels();
  });

  function refresh(): void {
    labelsRequested = false;
    void store.load();
  }

  const unknownTokenIds = $derived(store.externalTokenIds.filter((id) => sharing.labelFor(id) === null));
  const knownTokens = $derived(sharing.knownLabels);
  const originValue = $derived(originFilterValue(store.originFilter));
  const filtering = $derived(store.originFilter.kind !== "all");

  function onOriginFilter(event: Event): void {
    void store.setOriginFilter(parseOriginFilter((event.currentTarget as HTMLSelectElement).value));
  }

  function onFilter(event: Event): void {
    const value = (event.currentTarget as HTMLSelectElement).value;
    void store.setFilter(value === "" ? null : Number(value));
  }
</script>

<div class="conversation-list">
  <div class="conversation-list-toolbar">
    <h2 class="view-title">{messages.chatConversationsLabel}</h2>
    <span class="toolbar-spacer"></span>
    <button type="button" class="button button-small" disabled={store.loading} onclick={refresh}>
      {messages.chatRefreshList}
    </button>
    <button type="button" class="button button-small button-primary" aria-expanded={creating} {disabled} onclick={() => (creating = !creating)}>
      {messages.chatNewConversation}
    </button>
  </div>

  {#if creating && !disabled}
    <ConversationCreate {store} {onOpenProjects} onDone={() => (creating = false)} />
  {/if}

  <div class="conversation-filter">
    <label class="field-hint" for="conversation-filter">{messages.chatFilterLabel}</label>
    <select id="conversation-filter" class="select" value={store.filterProjectId === null ? "" : String(store.filterProjectId)} onchange={onFilter}>
      <option value="">{messages.chatFilterAll}</option>
      {#each store.projects as project (project.id)}
        <option value={String(project.id)}>{plainText(project.name, TEXT_LIMITS.label)}</option>
      {/each}
    </select>
  </div>

  <div class="conversation-filter">
    <label class="field-hint" for="conversation-origin-filter">{messages.chatOriginFilterLabel}</label>
    <select id="conversation-origin-filter" class="select" value={originValue} onchange={onOriginFilter}>
      <option value="all">{messages.chatOriginAll}</option>
      <option value="app">{messages.chatOriginApp}</option>
      <option value="external">{messages.chatOriginExternal}</option>
      <optgroup label={messages.chatOriginByToken}>
        {#each knownTokens as known (known.id)}
          <option value={`token:${known.id}`}>{plainText(known.label, TEXT_LIMITS.label)}</option>
        {/each}
        {#each unknownTokenIds as id (id)}
          <option value={`token:${id}`}>{messages.chatOriginUnknownToken}</option>
        {/each}
        {#if store.originFilter.kind === "token" && !knownTokens.some((known) => known.id === (store.originFilter as { tokenId: number }).tokenId) && !unknownTokenIds.includes((store.originFilter as { tokenId: number }).tokenId)}
          <option value={originValue}>{messages.chatOriginUnknownToken}</option>
        {/if}
      </optgroup>
    </select>
  </div>

  {#if store.error}
    <div class="notice notice-warning" role="alert">
      <span>{messages.chatListError} <PlainText value={store.error} limit={TEXT_LIMITS.label} /></span>
      <button type="button" class="button button-small" onclick={() => void store.load()}>{messages.chatRetryRefresh}</button>
    </div>
  {/if}

  {#if !store.loaded && store.loading}
    <p class="assistant-empty" role="status">{messages.chatLoading}</p>
  {:else if store.loadingAll}
    <p class="assistant-empty conversation-origin-progress" role="status">{messages.chatOriginLoadingAll}</p>
  {:else if filtering && store.loaded && store.visibleItems.length === 0 && !store.error}
    <div class="assistant-empty conversation-empty">
      <p>{store.originFilter.kind === "app" ? messages.chatNoAppConversations : messages.sharingEmptyExternalConversations}</p>
      <button type="button" class="button" onclick={() => void store.setOriginFilter(ORIGIN_ALL)}>{messages.sharingEmptyExternalAction}</button>
    </div>
  {:else if !filtering && store.loaded && store.items.length === 0 && !store.error}
    <div class="assistant-empty conversation-empty">
      <p>{messages.chatNoConversations}</p>
      <button type="button" class="button" {disabled} onclick={() => (creating = true)}>{messages.chatNewConversation}</button>
    </div>
  {:else}
    {#if store.partialResult}
      <p class="field-hint conversation-origin-partial" role="status">{messages.chatOriginPartial}</p>
    {/if}
    <ul class="conversation-items" aria-label={messages.chatConversationsLabel}>
      {#each store.visibleItems as conversation (conversation.id)}
        <li>
          <button
            type="button"
            class="conversation-item"
            class:active={chat.selectedId === conversation.id}
            aria-current={chat.selectedId === conversation.id ? "true" : undefined}
            {disabled}
            onclick={() => store.open(conversation)}
          >
            <span class="conversation-item-title">
              <PlainText value={conversationDisplayTitle(conversation)} limit={TEXT_LIMITS.label} />
            </span>
            {#if isExternalConversation(conversation)}
              {@const label = sharing.labelFor(conversation.gateway_token_id)}
              <span class="conversation-item-origin"><span class="conversation-item-origin-mark">{messages.chatOriginMark}</span>{#if label !== null}<span aria-hidden="true">·</span><PlainText value={label} limit={TEXT_LIMITS.label} />{/if}</span>
            {/if}
            <span class="conversation-item-meta">
              <PlainText value={conversationScope(conversation)} limit={TEXT_LIMITS.label} />
              <span aria-hidden="true">·</span>
              <span class="conversation-item-cost">{chatCostSummary(conversation.cost)}</span>
            </span>
            {#if store.isGenerating(conversation)}
              <span class="conversation-item-generating" role="img" aria-label={messages.chatGeneratingAria}>
                <Icon name="pulse" small />
                {messages.chatGeneratingBadge}
              </span>
            {/if}
          </button>
        </li>
      {/each}
    </ul>
    {#if store.hasMore}
      <button type="button" class="button button-small conversation-more" disabled={store.loadingMore} aria-busy={store.loadingMore} onclick={() => void store.loadMore()}>
        {store.loadingMore ? messages.chatLoading : messages.chatLoadMoreConversations}
      </button>
    {/if}
  {/if}
</div>
