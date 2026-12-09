<script lang="ts">
  // Cartão de proposta de ação (desktop-chat 7.1 e 7.2; FR-030 a FR-032; research Decision 8 e 12 F2). A proposta é só um
  // pedido do assistente: nada executa sem a pessoa clicar em "Confirmar" (única forma de executar, FR-030). `reason` é
  // texto do modelo (não confiável), mostrado como texto simples num bloco rotulado; tipo, documento, motor e estado vêm dos
  // campos estruturados da API. Os botões só existem para `pending` em conversa `full` e ignoram cliques repetidos. O status
  // do job é o da resposta da confirmação ou da última leitura da conversa, rotulado com a hora dessa leitura: não há
  // polling nem assinatura de eventos ao vivo por causa do cartão.
  import type { ChatStore, ConversationView } from "../lib/chat.svelte";
  import type { ActionProposal } from "../lib/chat";
  import { formatTime, messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import { engineLabel } from "../lib/processing-messages";
  import PlainText from "./PlainText.svelte";

  interface Props {
    proposal: ActionProposal;
    store: ChatStore;
    view: ConversationView;
    /** Conversa `read_only` ou projeto arquivado: sem botões. */
    readOnly?: boolean;
    /** Leva à área de processamento do documento (7.2.2); sem o atalho, o botão não aparece. */
    onOpenProcessing?: (projectId: number, documentId: number) => void;
  }

  let { proposal: base, store, view, readOnly = false, onOpenProcessing }: Props = $props();

  let known = $derived(view.decided[base.id]);
  let proposal = $derived(known?.proposal ?? base);
  /** Hora da leitura que trouxe o estado mostrado: a da decisão, ou a da última leitura das mensagens. */
  let readAt = $derived(known?.readAt ?? view.readAt);
  let working = $derived(view.proposalBusy.includes(base.id));
  let failure = $derived(view.proposalErrors[base.id] ?? null);
  let pending = $derived(proposal.status === "pending");
  let job = $derived(proposal.job ?? null);

  const KIND: Record<string, string> = {
    convert: messages.chatProposalKind_convert,
    reprocess: messages.chatProposalKind_reprocess,
  };
  const STATE: Record<string, string> = {
    pending: messages.chatProposalState_pending,
    confirmed: messages.chatProposalState_confirmed,
    declined: messages.chatProposalState_declined,
    failed: messages.chatProposalState_failed,
  };
  const JOB_STATUS: Record<string, string> = {
    pending: messages.statusPending,
    running: messages.statusRunning,
    succeeded: messages.statusSucceeded,
    failed: messages.statusFailed,
    cancelled: messages.statusCancelled,
  };

  const decide = (action: "confirm" | "decline"): void => void store.decideProposal(view.id, base.id, action);
</script>

<section class="proposal-card" data-status={proposal.status} data-kind={proposal.kind} aria-label={messages.chatProposalTitle}>
  <p class="proposal-kind">{KIND[proposal.kind] ?? messages.chatProposalKindUnknown}</p>
  <dl class="proposal-facts">
    <dt>{messages.chatProposalDocument}</dt>
    <dd class="proposal-document"><PlainText value={proposal.document_name} limit={TEXT_LIMITS.label} /></dd>
    <dt>{messages.chatProposalEngine}</dt>
    <dd class="proposal-engine">{engineLabel(proposal.engine)}</dd>
  </dl>
  <div class="proposal-reason">
    <p class="proposal-reason-label">{messages.chatProposalReasonLabel}</p>
    <blockquote class="proposal-reason-text"><PlainText value={proposal.reason} limit={TEXT_LIMITS.short} /></blockquote>
  </div>
  <p class="proposal-state" data-status={proposal.status}>{STATE[proposal.status] ?? messages.chatProposalState_unknown}</p>
  {#if proposal.status === "failed" && proposal.failure?.message}
    <p class="proposal-failure">
      {messages.chatProposalFailureLabel}: <PlainText value={proposal.failure.message} limit={TEXT_LIMITS.label} />
    </p>
  {/if}
  {#if job}
    <p class="proposal-job" data-job-status={job.status}>
      {messages.chatProposalJobLabel}: <span class="proposal-job-status">{JOB_STATUS[job.status] ?? messages.statusUnknown}</span>
      {#if readAt}<span class="infra-muted proposal-job-read">({messages.chatProposalJobRead} {formatTime(readAt)})</span>{/if}
      {#if job.status === "failed" && job.error_summary}
        <PlainText value={job.error_summary} limit={TEXT_LIMITS.label} />
      {/if}
    </p>
    {#if onOpenProcessing}
      <button type="button" class="button button-small proposal-open" onclick={() => onOpenProcessing(proposal.project_id, proposal.document_id)}>
        {messages.chatProposalOpenProcessing}
      </button>
    {/if}
  {/if}
  {#if failure}
    <p class="field-error proposal-error" role="alert"><PlainText value={failure} limit={TEXT_LIMITS.label} /></p>
  {/if}
  {#if pending && readOnly}
    <p class="field-hint proposal-readonly">{messages.chatProposalReadOnly}</p>
  {:else if pending}
    <div class="proposal-actions">
      <button type="button" class="button button-primary proposal-confirm" disabled={working} onclick={() => decide("confirm")}>
        {working ? messages.chatProposalWorking : messages.chatProposalConfirm}
      </button>
      <button type="button" class="button proposal-decline" disabled={working} onclick={() => decide("decline")}>
        {messages.chatProposalDecline}
      </button>
    </div>
  {/if}
</section>
