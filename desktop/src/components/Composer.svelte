<script lang="ts">
  // Campo de pergunta (FR-009, FR-012, FR-013; decisão 1.5.3): valida antes de chamar a API, preserva o rascunho em
  // qualquer erro, não aceita segunda pergunta durante a geração e oferece "Parar". O rascunho vive no store (sobrevive
  // à troca de aba e de conversa). O foco volta ao campo depois de erro, "Parar" e `message_final`, sem roubar o foco de
  // outro controle que a pessoa já escolheu.
  import type { ChatStore, ConversationView } from "../lib/chat.svelte";
  import { chatErrorMessage, chatErrorShortcut } from "../lib/chat";
  import { checkQuestion } from "../lib/chat-compose";
  import { messages } from "../lib/messages";
  import PlainText from "./PlainText.svelte";
  import { TEXT_LIMITS } from "../lib/plain-text";

  interface Props {
    store: ChatStore;
    view: ConversationView;
    /** Motivo pelo qual perguntas estão bloqueadas (aviso, chave ou indisponibilidade); `null` sem bloqueio. */
    blockText?: string | null;
    /** Atalhos de correção depois de um erro de envio (tarefa 6.5.2). */
    onOpenInfra?: () => void;
    onOpenSettings?: () => void;
  }

  let { store, view, blockText = null, onOpenInfra, onOpenSettings }: Props = $props();

  let root = $state<HTMLElement | null>(null);
  let field = $state<HTMLTextAreaElement | null>(null);
  /** Explicação da validação local (FR-009): a API não foi chamada. */
  let localError = $state<string | null>(null);

  let busy = $derived(view.generating || view.phase === "finishing");
  let readOnly = $derived(view.readOnly);
  let apiError = $derived(view.lastError === null ? null : chatErrorMessage(view.lastError));
  let shortcut = $derived(view.lastError === null ? null : chatErrorShortcut(view.lastError));
  /** Bloqueado por falta de chave, aviso ou disponibilidade: o rascunho fica no campo e nada é enviado. */
  let blocked = $derived(blockText !== null);

  /** Devolve o foco ao campo só se ele está com a pessoa sem destino próprio: corpo, campo ou controles deste bloco. */
  function refocus(): void {
    if (field === null || root === null || field.disabled) return;
    if (field.closest("[hidden]") !== null) return;
    const active = document.activeElement;
    if (active === null || active === document.body || root.contains(active)) field.focus();
  }

  // Fim de uma geração (`message_final`, erro de conexão ou parada): foco de volta ao campo.
  let wasBusy = false;
  $effect(() => {
    const now = busy;
    if (wasBusy && !now) refocus();
    wasBusy = now;
  });

  async function submit(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (busy || readOnly || blocked) return;
    const checked = checkQuestion(view.draft);
    if (!checked.ok) {
      localError = checked.detail;
      field?.focus();
      return;
    }
    localError = null;
    const outcome = await store.send(view.id, checked.content);
    if (!outcome.ok) refocus();
  }

  async function stop(): Promise<void> {
    await store.stop(view.id);
    refocus();
  }

  function onKeydown(event: KeyboardEvent): void {
    // Enter envia; Shift+Enter quebra a linha. Durante a composição por IME o Enter confirma o texto, não envia.
    if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
    event.preventDefault();
    (event.currentTarget as HTMLElement).closest("form")?.requestSubmit();
  }
</script>

<form class="composer" bind:this={root} onsubmit={submit} aria-label={messages.chatComposerLabel}>
  {#if readOnly}
    <p class="field-hint composer-note">{messages.chatReadOnlyArchived}</p>
  {/if}
  <label class="visually-hidden" for="composer-field-{view.id}">{messages.chatComposerLabel}</label>
  <textarea
    id="composer-field-{view.id}"
    class="composer-field"
    rows="3"
    bind:this={field}
    bind:value={view.draft}
    placeholder={messages.chatComposerPlaceholder}
    disabled={readOnly || busy}
    aria-invalid={localError !== null}
    aria-describedby="composer-help-{view.id}"
    oninput={() => (localError = null)}
    onkeydown={onKeydown}
  ></textarea>
  <div class="composer-actions">
    <p id="composer-help-{view.id}" class="composer-help">
      {#if localError}
        <span class="field-error">{localError}</span>
      {:else if apiError}
        <span class="field-error"><PlainText value={apiError} limit={TEXT_LIMITS.label} /></span>
      {:else if blockText}
        <span class="field-hint composer-blocked">{blockText}</span>
      {:else if busy}
        <span class="field-hint">{messages.chatSendDisabledBusy}</span>
      {/if}
    </p>
    {#if shortcut === "infra" && onOpenInfra}
      <button type="button" class="button button-small composer-shortcut" onclick={onOpenInfra}>{messages.chatShortcutInfra}</button>
    {:else if shortcut === "settings" && onOpenSettings}
      <button type="button" class="button button-small composer-shortcut" onclick={onOpenSettings}>{messages.chatShortcutSettings}</button>
    {/if}
    {#if busy && view.phase !== "finishing"}
      <button type="button" class="button" disabled={view.stopping} onclick={() => void stop()}>
        {view.stopping ? messages.chatStopping : messages.chatStop}
      </button>
    {/if}
    <button type="submit" class="button button-primary" disabled={busy || readOnly || blocked}>{messages.chatSend}</button>
  </div>
</form>
