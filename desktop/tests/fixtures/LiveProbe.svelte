<script lang="ts">
  // Sonda de teste (tarefa 3.3.5): mostra só o que o store expõe da mensagem ao vivo, pelos mesmos caminhos de
  // exibição que o chat usa (`PlainText` e `chatToolRoundText`). A tarefa 3.6 repete as medições com o MessageView real.
  import PlainText from "../../src/components/PlainText.svelte";
  import type { ConversationView } from "../../src/lib/chat.svelte";
  import { chatToolRoundText } from "../../src/lib/messages";

  let { view }: { view: ConversationView } = $props();
</script>

{#if view.live}
  <div class="live">
    <div class="live-text"><PlainText value={view.live.text} /></div>
    {#if view.live.tool_round !== null}
      <p class="tool-round">{chatToolRoundText(view.live.tool_round)}</p>
    {/if}
  </div>
{/if}
