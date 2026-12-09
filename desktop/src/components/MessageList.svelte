<script lang="ts">
  // Mensagens da conversa selecionada (FR-002, FR-010, FR-014; decisões 1.1.1, 1.1.2 e 1.3.4). Renderiza só as últimas
  // `visibleCount` mensagens; a rolagem acompanha o fim enquanto a pessoa está no fim e para ao rolar para cima.
  // A posição e `follow` ficam no store e sobrevivem à troca de aba.
  import { tick } from "svelte";
  import type { ChatStore, ConversationView } from "../lib/chat.svelte";
  import { chatEarlierCount, messages } from "../lib/messages";
  import MessageView from "./MessageView.svelte";

  interface Props {
    store: ChatStore;
    view: ConversationView;
    /** A aba está à vista: reaplica a posição guardada ao voltar. */
    active?: boolean;
    onOpenProject?: () => void;
    /** Leva ao processamento do documento de uma proposta (7.2.2). */
    onOpenProcessing?: (projectId: number, documentId: number) => void;
  }

  let { store, view, active = true, onOpenProject, onOpenProcessing }: Props = $props();

  let scroller = $state<HTMLElement | null>(null);

  const hidden = (): boolean => scroller === null || scroller.closest("[hidden]") !== null;

  function toEnd(): void {
    if (scroller === null) return;
    scroller.scrollTop = scroller.scrollHeight;
  }

  function onScroll(): void {
    // Aba oculta: o navegador pode zerar a rolagem; isso não é a pessoa rolando.
    if (scroller === null || hidden()) return;
    const distance = scroller.scrollHeight - scroller.clientHeight - scroller.scrollTop;
    store.setScroll(view.id, scroller.scrollTop, distance);
  }

  function goToEnd(): void {
    store.followEnd(view.id);
    toEnd();
  }

  // Acompanha o fim a cada lote de texto, mensagem nova ou pergunta pendente (um lote por quadro, Decision 10).
  $effect(() => {
    void view.live?.text;
    void view.messages;
    void view.pending;
    void view.visibleCount;
    if (!view.follow || scroller === null || !active) return;
    void tick().then(() => {
      if (view.follow) toEnd();
    });
  });

  // Ao montar e ao voltar para a aba: restaura a posição (ou o fim, se estava acompanhando).
  $effect(() => {
    if (!active || scroller === null) return;
    void tick().then(() => {
      if (scroller === null) return;
      if (view.follow) toEnd();
      else scroller.scrollTop = view.scrollTop;
    });
  });
</script>

<div class="message-list-wrap">
  <!-- Região rolável: precisa de foco para rolar pelo teclado (WCAG 2.1.1); o nome vem do `aria-label`. -->
  <!-- svelte-ignore a11y_no_noninteractive_tabindex -->
  <div
    class="message-list"
    bind:this={scroller}
    onscroll={onScroll}
    tabindex="0"
    role="group"
    aria-label={messages.chatMessagesLabel}
    aria-busy={view.loading}
  >
    {#if view.loading && !view.loaded}
      <p class="assistant-empty" role="status">{messages.chatLoading}</p>
    {:else if view.loadError}
      <div class="notice notice-warning">
        <span>{messages.chatMessagesError}</span>
        <button type="button" class="button button-small" onclick={() => void store.refresh(view.id)}>{messages.chatRetryRefresh}</button>
      </div>
    {/if}

    {#if view.hiddenCount > 0}
      <div class="message-earlier">
        <button type="button" class="button button-small" onclick={() => store.showEarlier(view.id)}>{messages.chatLoadEarlier}</button>
        <span class="field-hint">{chatEarlierCount(view.hiddenCount)}</span>
      </div>
    {/if}

    {#each view.visibleMessages as message (message.id)}
      <MessageView
        {message}
        projectId={view.conversation?.project_id ?? null}
        {onOpenProject}
        {store}
        {view}
        readOnly={view.readOnly || (view.conversation?.mode ?? "full") !== "full"}
        {onOpenProcessing}
      />
    {/each}
    {#if view.pending !== null}
      <MessageView pending={view.pending.text} />
    {/if}
    {#if view.live !== null}
      <MessageView
        live={view.live}
        {store}
        {view}
        readOnly={view.readOnly || (view.conversation?.mode ?? "full") !== "full"}
        {onOpenProcessing}
      />
    {:else if view.phase === "sending"}
      <div class="message-state message-waiting" data-status="generating">
        <span>{messages.chatMessageGenerating}</span>
      </div>
    {/if}

    {#if view.connectionLost}
      <div class="notice notice-warning message-lost">
        <strong>{messages.chatConnectionInterrupted}</strong>
        <span>{messages.chatConnectionInterruptedHint}</span>
        {#if view.needsRefresh}
          <button type="button" class="button button-small" onclick={() => void store.refresh(view.id)}>{messages.chatRetryRefresh}</button>
        {/if}
      </div>
    {/if}
  </div>
  {#if !view.follow}
    <button type="button" class="button button-small message-to-end" onclick={goToEnd} aria-label={messages.chatGoToEnd}>
      {messages.chatGoToEnd}
    </button>
  {/if}
</div>
