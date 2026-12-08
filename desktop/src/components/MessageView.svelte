<script lang="ts">
  // Uma mensagem da conversa (FR-010, FR-011, FR-014 a FR-016): a pergunta, a resposta gravada ou a resposta ao vivo.
  // Todo texto da API ou do modelo entra por `PlainText` (texto simples, sem HTML nem âncora, Decision 12). Sem cor como
  // único sinal: cada `status` tem ícone de forma própria e texto. Citações e propostas entram nas tarefas 4.2 e 7.1.
  import type { Message } from "../lib/chat";
  import type { LiveMessage } from "../lib/chat.svelte";
  import { messageStatusInfo } from "../lib/chat-format";
  import { chatToolRoundText, messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import Icon from "./Icon.svelte";
  import PlainText from "./PlainText.svelte";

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
  }

  let { message, live, pending, projectId = null, onOpenProject }: Props = $props();

  let isUser = $derived(pending !== undefined || message?.role === "user");
  let info = $derived(message !== undefined && !isUser ? messageStatusInfo(message.status) : null);
  let notices = $derived(message?.notices ?? []);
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
  </article>
{:else if message !== undefined && isUser}
  <article class="message message-user" aria-label={messages.chatRoleUser}>
    <header class="message-role">{messages.chatRoleUser}</header>
    <div class="message-body"><PlainText value={message.content} /></div>
  </article>
{:else if message !== undefined && info !== null}
  <article class="message message-assistant" data-status={info.status} aria-label={messages.chatRoleAssistant}>
    <header class="message-role">{messages.chatRoleAssistant}</header>
    <div class="message-state" data-status={info.status}>
      <Icon name={info.icon} small />
      <span>{info.label}</span>
    </div>
    {#if message.content !== ""}
      <div class="message-body"><PlainText value={message.content} /></div>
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
