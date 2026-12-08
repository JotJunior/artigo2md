<script lang="ts">
  // Casca da aba Assistente (FR-001, FR-002): fica sempre montada, `hidden` fora da aba. Tudo o que precisa sobreviver à
  // troca de aba (conversa selecionada, rascunho, rolagem, gerações) vive no store `chat`, não neste componente. A lista
  // de conversas (3.5) e o campo de pergunta e as mensagens (3.6) entram nas regiões abaixo.
  import { chat as defaultStore, type ChatStore } from "../lib/chat.svelte";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import PlainText from "./PlainText.svelte";

  interface Props {
    store?: ChatStore;
  }

  let { store = defaultStore }: Props = $props();

  let conversation = $derived(store.selected?.conversation ?? null);
</script>

<section class="assistant-view" aria-label={messages.chatTitle}>
  <aside class="assistant-list" aria-label={messages.chatConversationsLabel}></aside>
  <div class="assistant-conversation" role="region" aria-label={messages.chatMessagesLabel}>
    {#if conversation}
      <h2 class="view-title assistant-title"><PlainText value={conversation.title} limit={TEXT_LIMITS.label} /></h2>
    {:else}
      <p class="assistant-empty">{messages.chatNoSelection}</p>
    {/if}
  </div>
</section>
