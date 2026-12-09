<script lang="ts">
  // Hospedeiro de teste: alterna a aba "Assistente" entre fora e à vista por um clique, como o `App.svelte` faz (tarefa 12.2.1).
  import AssistantView from "../src/components/AssistantView.svelte";
  import type { AssistantGateStore } from "../src/lib/assistant-gate.svelte";
  import type { ChatStore } from "../src/lib/chat.svelte";
  import type { ConversationListStore } from "../src/lib/chat-list.svelte";
  import type { ProviderStore } from "../src/lib/provider.svelte";

  let {
    store,
    list,
    gateStore,
    providerStore,
  }: { store: ChatStore; list: ConversationListStore; gateStore: AssistantGateStore; providerStore: ProviderStore } = $props();
  let active = $state(true);
</script>

<button type="button" id="toggle-tab" onclick={() => (active = !active)}>alternar</button>
<AssistantView {store} {list} {active} {gateStore} {providerStore} />
