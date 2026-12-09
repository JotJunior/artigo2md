<script lang="ts">
  // Uma mensagem da conversa (FR-010, FR-011, FR-014 a FR-016): a pergunta, a resposta gravada ou a resposta ao vivo.
  // Todo texto da API ou do modelo entra por `PlainText` (texto simples, sem HTML nem âncora, Decision 12). Sem cor como
  // único sinal: cada `status` tem ícone de forma própria e texto. Citações e propostas entram nas tarefas 4.2 e 7.1.
  import type { Citation, Message } from "../lib/chat";
  import type { LiveMessage } from "../lib/chat.svelte";
  import { citationCardId, citationMarkId, citationMarkLabel, messageStatusInfo, numberDetail, pdfTargetFromPassage } from "../lib/chat-format";
  import { messageCostText } from "../lib/chat-cost";
  import { groupCitations, layoutAnnotations } from "../lib/citations";
  import { chatToolRoundText, messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import { providerName } from "../lib/provider.svelte";
  import CitationCard from "./CitationCard.svelte";
  import Icon from "./Icon.svelte";
  import PlainText from "./PlainText.svelte";
  import ProposalCard from "./ProposalCard.svelte";
  import type { ChatStore, ConversationView } from "../lib/chat.svelte";

  interface Props {
    /** Mensagem gravada (pergunta ou resposta). */
    message?: Message;
    /** Resposta em geração (texto acumulado dos `text_delta`). */
    live?: LiveMessage;
    /** Pergunta enviada que a API ainda não devolveu como `Message`. */
    pending?: string;
    /** Projeto da conversa: dá o atalho "Abrir o projeto" no aviso `empty_index`. */
    projectId?: number | null;
    onOpenProject?: () => void;
    /** Para decidir propostas de ação (7.1): sem eles o cartão não é mostrado. */
    store?: ChatStore;
    view?: ConversationView;
    /** Conversa só para leitura (`mode = read_only` ou projeto arquivado): propostas sem botões. */
    readOnly?: boolean;
    onOpenProcessing?: (projectId: number, documentId: number) => void;
  }

  let { message, live, pending, projectId = null, onOpenProject, store, view, readOnly = false, onOpenProcessing }: Props = $props();

  let isUser = $derived(pending !== undefined || message?.role === "user");
  let info = $derived(message !== undefined && !isUser ? messageStatusInfo(message.status) : null);
  let notices = $derived(message?.notices ?? []);
  let costInfo = $derived(message !== undefined && !isUser ? messageCostText(message.cost) : null);

  // Anotações da resposta final (FR-023, FR-029): o texto é fatiado por code points e cada trecho continua passando por
  // `PlainText`; o conteúdo recebido nunca é alterado.
  let layout = $derived(layoutAnnotations(message?.content ?? "", message?.annotations));
  let groups = $derived(groupCitations(layout, message?.annotations));
  let messageId = $derived(message?.id ?? 0);

  // Marca inline que levou ao cartão de cada `ref`: o "Voltar ao texto" devolve o foco a ela (decisão 1.5.4).
  let lastMarkByRef: Record<number, string> = {};

  function goToCard(ref: number, markId: string): void {
    lastMarkByRef[ref] = markId;
    document.getElementById(citationCardId(messageId, ref))?.focus();
  }

  // "Abrir PDF" (US2.4): o painel mostra o trecho ao lado; só a conversa deste cartão o abre (o store guarda o alvo).
  function openPdf(passage: NonNullable<Citation["passage"]>): void {
    if (store === undefined || view === undefined) return;
    store.openPdf(pdfTargetFromPassage(passage, view.id));
  }

  function backToText(ref: number): void {
    const markId = lastMarkByRef[ref];
    if (markId !== undefined) document.getElementById(markId)?.focus();
  }
</script>

{#if pending !== undefined}
  <article class="message message-user" data-pending="true" aria-label={messages.chatRoleUser}>
    <header class="message-role">{messages.chatRoleUser}</header>
    <div class="message-body"><PlainText value={pending} /></div>
  </article>
{:else if live !== undefined}
  <article class="message message-assistant" data-status="generating" aria-label={messages.chatRoleAssistant}>
    <header class="message-role">{messages.chatRoleAssistant}</header>
    <div class="message-state" data-status="generating">
      <Icon name="pulse" small />
      <span>{messages.chatMessageGenerating}</span>
    </div>
    {#if live.text !== ""}
      <div class="message-body"><PlainText value={live.text} /></div>
    {/if}
    {#if live.tool_round !== null}
      <p class="message-tool-round">{chatToolRoundText(live.tool_round)}</p>
    {/if}
    {#if store && view}
      {#each live.proposals as proposal (proposal.id)}
        <ProposalCard {proposal} {store} {view} {readOnly} {onOpenProcessing} />
      {/each}
    {/if}
  </article>
{:else if message !== undefined && isUser}
  <article class="message message-user" aria-label={messages.chatRoleUser}>
    <header class="message-role">{messages.chatRoleUser}</header>
    <div class="message-body"><PlainText value={message.content} /></div>
  </article>
{:else if message !== undefined && info !== null}
  <article class="message message-assistant" data-status={info.status} aria-label={messages.chatRoleAssistant}>
    <header class="message-role">
      {messages.chatRoleAssistant}
      {#if message.provider}
        <span class="message-provider">
          · {providerName(message.provider)}{#if message.model}&nbsp;· <PlainText value={message.model} limit={TEXT_LIMITS.label} />{/if}
        </span>
      {/if}
    </header>
    <div class="message-state" data-status={info.status}>
      <Icon name={info.icon} small />
      <span>{info.label}</span>
    </div>
    {#if message.content !== ""}
      <div class="message-body">
        {#each layout.segments as segment (segment.start)}
          {#if segment.mark.kind === "citation"}
            {@const mark = segment.mark.citation}
            {@const found = mark.status === "verified" && !!mark.passage}
            <button
              type="button"
              class="citation-mark"
              id={citationMarkId(messageId, segment.start)}
              data-status={found ? "verified" : "unverified"}
              data-ref={mark.ref}
              aria-label={citationMarkLabel(mark.ref, found)}
              onclick={() => goToCard(mark.ref, citationMarkId(messageId, segment.start))}
            >
              <Icon name={found ? "linkSolid" : "linkBroken"} small />
              <PlainText value={segment.chunk} />
            </button>
          {:else if segment.mark.kind === "number"}
            <span class="number-mark" data-status={segment.mark.number.status} title={numberDetail(segment.mark.number)}>
              <PlainText value={segment.chunk} /><span class="number-tag">({messages.chatNumberUnchecked})</span>
            </span>
          {:else}
            <PlainText value={segment.chunk} />
          {/if}
        {/each}
      </div>
    {/if}
    {#if layout.unplacedNumbers.length > 0}
      <section class="number-list" aria-label={messages.chatNumbersUnplacedTitle}>
        <p class="number-list-title">{messages.chatNumbersUnplacedTitle}</p>
        <ul>
          {#each layout.unplacedNumbers as item, index (index)}
            <li data-status={item.status}>
              <PlainText value={item.text} limit={TEXT_LIMITS.label} />
              <span class="number-tag">({messages.chatNumberUnchecked})</span>
              <span class="number-detail">{numberDetail(item)}</span>
            </li>
          {/each}
        </ul>
      </section>
    {/if}
    {#if groups.length > 0}
      <section class="citation-list" aria-label={messages.chatCitationsTitle}>
        <p class="citation-list-title">{messages.chatCitationsTitle}</p>
        {#each groups as group (group.ref)}
          <CitationCard
            citation={group.citation}
            {messageId}
            placed={group.placed}
            onBack={group.placed ? () => backToText(group.ref) : undefined}
            onOpenPdf={store !== undefined && view !== undefined ? openPdf : undefined}
          />
        {/each}
      </section>
    {/if}
    {#if store && view}
      {#each message.proposals ?? [] as proposal (proposal.id)}
        <ProposalCard {proposal} {store} {view} {readOnly} {onOpenProcessing} />
      {/each}
    {/if}
    {#if costInfo !== null}
      <p class="message-cost" data-kind={costInfo.kind}>{costInfo.detail}</p>
    {/if}
    {#if message.error}
      <p class="message-error"><PlainText value={message.error.message} limit={TEXT_LIMITS.label} /></p>
    {/if}
    {#each notices as notice, index (index)}
      <p class="message-notice" data-code={notice.code}>
        <Icon name="warning" small />
        <PlainText value={notice.message} limit={TEXT_LIMITS.label} />
        {#if notice.code === "empty_index" && projectId !== null && onOpenProject}
          <button type="button" class="button button-small" onclick={onOpenProject}>{messages.chatOpenProject}</button>
        {/if}
      </p>
    {/each}
  </article>
{/if}
