<script lang="ts">
  // Custo acumulado da conversa (FR-020, FR-022, SC-005): o valor em dólares é só `computed_usd`; as respostas locais,
  // de custo desconhecido ou indisponível aparecem em contagens à parte. Sem teto, sem estimativa, sem bloquear o envio.
  import type { ConversationCost } from "../lib/chat";
  import { conversationCostLines } from "../lib/chat-cost";
  import { messages } from "../lib/messages";

  interface Props {
    cost: ConversationCost;
  }

  let { cost }: Props = $props();

  let lines = $derived(conversationCostLines(cost));
</script>

<div class="cost-summary" role="group" aria-label={messages.chatCostTitle}>
  <span class="cost-summary-title">{messages.chatCostTitle}:</span>
  {#if lines.length === 0}
    <span class="cost-summary-none">{messages.chatCostNone}</span>
  {/if}
  {#each lines as line (line.kind)}
    <span class="cost-summary-line" data-kind={line.kind}>
      {line.label}
      {#if line.amount !== null}<strong class="cost-summary-amount">{line.amount}</strong>{/if}
      ({line.count} {line.count === 1 ? "resposta" : "respostas"})
    </span>
  {/each}
</div>
