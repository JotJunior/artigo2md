<script lang="ts">
  // Casca da aba Assistente (FR-001, FR-002): fica sempre montada, `hidden` fora da aba. Tudo o que precisa sobreviver à
  // troca de aba (conversa selecionada, rascunho, rolagem, gerações) vive no store `chat`, não neste componente. A lista
  // de conversas (3.5) fica à esquerda; as mensagens e o campo de pergunta (3.6) entram na região da conversa.
  import { gate as defaultGate, type AssistantGateStore } from "../lib/assistant-gate.svelte";
  import { chat as defaultChat, type ChatStore } from "../lib/chat.svelte";
  import { conversations as defaultList, isExternalConversation, type ConversationListStore } from "../lib/chat-list.svelte";
  import { conversationDisplayTitle } from "../lib/chat-format";
  import {
    clampPdfPanelWidth,
    PDF_PANEL_MIN_WIDTH,
    pdfPanelKeyWidth,
    pdfPanelMaxWidth,
    type AssistantListState,
  } from "../lib/chat-layout";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import { projectsState } from "../lib/projects.svelte";
  import type { SharingStore } from "../lib/sharing.svelte";
  import { provider as defaultProvider, type ProviderStore } from "../lib/provider.svelte";
  import AssistantNotice from "./AssistantNotice.svelte";
  import AvailabilityNotice from "./AvailabilityNotice.svelte";
  import ChatAnnouncer from "./ChatAnnouncer.svelte";
  import Composer from "./Composer.svelte";
  import ConfirmDialog from "./ConfirmDialog.svelte";
  import ConversationList from "./ConversationList.svelte";
  import CostSummary from "./CostSummary.svelte";
  import Icon from "./Icon.svelte";
  import MessageList from "./MessageList.svelte";
  import PdfPanel from "./PdfPanel.svelte";
  import PlainText from "./PlainText.svelte";
  import ProviderBar from "./ProviderBar.svelte";

  interface Props {
    store?: ChatStore;
    list?: ConversationListStore;
    /** A aba está à vista: lê (de novo) as conversas e os projetos ao entrar. */
    active?: boolean;
    onOpenProjects?: () => void;
    onOpenSettings?: () => void;
    /** Atalho ao painel de infraestrutura (stack fora do ar, token, banco). */
    onOpenInfra?: () => void;
    /** Disponibilidade, aviso e chave (padrão: o store do app); os testes passam um com cliente falso. */
    gateStore?: AssistantGateStore;
    /** Provedor global (padrão: o store do app); os testes passam um com cliente falso. */
    providerStore?: ProviderStore;
    /** Cache de rótulos dos tokens para as conversas externas (padrão: o store do app); os testes passam um com cliente falso. */
    sharingStore?: SharingStore;
  }

  let {
    store = defaultChat,
    list = defaultList,
    active = true,
    onOpenProjects = () => undefined,
    onOpenSettings,
    onOpenInfra,
    gateStore = defaultGate,
    providerStore,
    sharingStore,
  }: Props = $props();

  let selected = $derived(store.selected);
  let conversation = $derived(selected?.conversation ?? null);
  let confirming = $state(false);
  let deleting = $state(false);
  let deleteError = $state<string | null>(null);

  // Painel de PDF ao lado (US2.4; decisões 1.1.5 e 1.2.1). Em janela estreita ele ocupa a área da conversa (que continua
  // montada, a geração continua) e "Voltar à conversa" o recolhe; abrir outro cartão o mostra de novo.
  let pdf = $derived(store.pdf);
  let showConversation = $state(false);
  let lastSerial = 0;
  $effect(() => {
    const serial = pdf?.serial ?? 0;
    if (serial !== lastSerial) showConversation = false;
    lastSerial = serial;
  });

  // Lista recolhível a uma faixa de ícones e divisor arrastável do painel de PDF (decisão 1.1.5). `auto` deixa a lista
  // recolher sozinha em janela estreita (CSS); "Mostrar a lista" a mantém aberta mesmo assim.
  let listState = $state<AssistantListState>("auto");
  let pdfWidth = $state<number | null>(null);
  let viewEl = $state<HTMLElement | null>(null);
  let listEl = $state<HTMLElement | null>(null);

  /** Largura livre para conversa + painel: a da aba menos a da lista (ou da faixa) que estiver à vista. */
  function availableWidth(): number {
    const view = viewEl?.getBoundingClientRect().width ?? 0;
    const list = listEl?.getBoundingClientRect().width ?? 0;
    return view - list;
  }

  function startPdfDrag(event: PointerEvent): void {
    const handle = event.currentTarget as HTMLElement;
    const right = viewEl?.getBoundingClientRect().right ?? 0;
    const available = availableWidth();
    handle.setPointerCapture(event.pointerId);
    const move = (e: PointerEvent): void => {
      pdfWidth = clampPdfPanelWidth(right - e.clientX, available);
    };
    const end = (): void => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", end);
      handle.removeEventListener("pointercancel", end);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
  }

  function pdfResizeKey(event: KeyboardEvent): void {
    const handle = event.currentTarget as HTMLElement;
    const current = pdfWidth ?? Math.round(handle.parentElement?.getBoundingClientRect().width ?? PDF_PANEL_MIN_WIDTH);
    const next = pdfPanelKeyWidth(event.key, current, pdfPanelMaxWidth(availableWidth()));
    if (next !== null) {
      event.preventDefault();
      pdfWidth = next;
    }
  }

  let wasActive = false;
  $effect(() => {
    if (active && !wasActive) {
      void list.loadProjects();
      void list.load();
      void gateStore.refresh();
      // Ollama instalado ou modelo trocado nas Configurações enquanto a aba estava fora: a barra relê (FR-018).
      void (providerStore ?? defaultProvider).reload();
    }
    wasActive = active;
  });

  // Trocar o provedor muda o que falta para perguntar (chave e aviso só valem para o Claude Haiku): relê a disponibilidade.
  let lastProvider: string | undefined;
  $effect(() => {
    const current = (providerStore ?? defaultProvider).settings?.provider;
    if (current !== undefined && lastProvider !== undefined && current !== lastProvider) void gateStore.refresh();
    lastProvider = current;
  });

  /** "Abrir o projeto" (aviso `empty_index`): abre o projeto da conversa na tela Projetos. */
  function openConversationProject(): void {
    const id = conversation?.project_id ?? null;
    const target = id === null ? undefined : list.projects.find((candidate) => candidate.id === id);
    if (target !== undefined) projectsState.open(target);
    onOpenProjects();
  }

  /** "Abrir o processamento" de uma proposta: abre o projeto na tela Projetos, com o painel do documento aberto (7.2.2). */
  function openProcessing(projectId: number, documentId: number): void {
    const target = list.projects.find((candidate) => candidate.id === projectId);
    if (target === undefined) {
      list.notice = messages.chatOpenProcessingUnavailable;
      return;
    }
    projectsState.open(target);
    projectsState.requestProcessing(documentId);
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

<section
  class="assistant-view"
  aria-label={messages.chatTitle}
  data-pdf={pdf !== null ? (showConversation ? "beside" : "open") : "closed"}
  data-list={listState}
  bind:this={viewEl}
>
  <aside class="assistant-list" aria-label={messages.chatConversationsLabel} bind:this={listEl}>
    <div class="assistant-list-strip">
      <button
        type="button"
        class="sidebar-toggle assistant-list-toggle"
        aria-label={messages.chatExpandList}
        aria-expanded="false"
        onclick={() => (listState = "expanded")}
      >
        <Icon name="panelLeft" />
      </button>
    </div>
    <div class="assistant-list-full">
      <button
        type="button"
        class="sidebar-toggle assistant-list-toggle assistant-list-collapse"
        aria-label={messages.chatCollapseList}
        aria-expanded="true"
        onclick={() => (listState = "collapsed")}
      >
        <Icon name="panelLeft" />
      </button>
      <ConversationList store={list} chat={store} {onOpenProjects} disabled={gateStore.blockReason === "infra"} sharing={sharingStore} />
    </div>
  </aside>
  <div class="assistant-conversation" role="region" aria-label={messages.chatMessagesLabel}>
    <ProviderBar store={providerStore} inProgress={selected?.live?.provider ?? null} {onOpenSettings} />
    <AvailabilityNotice store={gateStore} {onOpenInfra} {onOpenSettings} />
    <AssistantNotice store={gateStore} />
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
          <MessageList {store} view={selected} {active} onOpenProject={openConversationProject} onOpenProcessing={openProcessing} />
          <Composer {store} view={selected} blockText={gateStore.blockText} {onOpenInfra} {onOpenSettings} />
        {/key}
      {/if}
    {:else}
      <p class="assistant-empty">{messages.chatNoSelection}</p>
    {/if}
  </div>
  {#if pdf !== null}
    <aside class="assistant-pdf" aria-label={messages.pdfSidebarLabel} style:--pdf-width={pdfWidth === null ? undefined : `${pdfWidth}px`}>
      <!-- svelte-ignore a11y_no_noninteractive_tabindex, a11y_no_noninteractive_element_interactions -->
      <div
        class="assistant-pdf-resizer"
        role="separator"
        aria-orientation="vertical"
        aria-label={messages.pdfResize}
        aria-valuemin={PDF_PANEL_MIN_WIDTH}
        aria-valuenow={pdfWidth ?? undefined}
        tabindex="0"
        onpointerdown={startPdfDrag}
        onkeydown={pdfResizeKey}
      ></div>
      <button type="button" class="button button-small assistant-pdf-back" onclick={() => (showConversation = true)}>{messages.pdfBackToChat}</button>
      <div class="assistant-pdf-viewer">
        <PdfPanel documentId={pdf.documentId} documentName={pdf.documentName} page={pdf.page} onClose={() => store.closePdf()} />
      </div>
      <section class="assistant-pdf-passage" aria-label={messages.pdfPassageLabel}>
        <p class="assistant-pdf-passage-title">{messages.pdfPassageLabel}</p>
        <PlainText value={pdf.passageText} limit={TEXT_LIMITS.passage} />
      </section>
    </aside>
  {/if}
  <ChatAnnouncer view={selected} />
</section>

{#if confirming}
  <ConfirmDialog
    title={messages.chatDeleteTitle}
    message={conversation !== null && isExternalConversation(conversation) ? `${messages.chatDeleteBody} ${messages.tokenBudgetReturnNote}` : messages.chatDeleteBody}
    confirmLabel={messages.chatDeleteConfirm}
    onConfirm={() => void confirmDelete()}
    onCancel={() => (confirming = false)}
  />
{/if}
