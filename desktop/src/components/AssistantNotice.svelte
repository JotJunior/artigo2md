<script lang="ts">
  // Aviso do Princípio I (desktop-chat 6.4; FR-038, FR-048): `leaves_machine` e `stays_local` aparecem exatamente como a
  // API devolve (como texto simples; este app não redefine nem resume o aviso), e o aceite envia a `version` exibida.
  // Só aparece quando a pergunta seria ao Claude Haiku e a versão atual ainda não foi aceita.
  import type { AssistantGateStore } from "../lib/assistant-gate.svelte";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import PlainText from "./PlainText.svelte";

  interface Props {
    store: AssistantGateStore;
  }

  let { store }: Props = $props();

  let notice = $derived(store.notice);
</script>

{#if store.needsNotice && notice}
  <section class="assistant-notice notice notice-warning" aria-labelledby="assistant-notice-title" data-version={notice.version}>
    <h3 id="assistant-notice-title">{messages.assistantNoticeTitle}</h3>
    {#if store.noticeVersionChanged}
      <p class="assistant-notice-changed" role="status">{messages.assistantNoticeNewVersion}</p>
    {/if}
    <h4>{messages.assistantNoticeLeaves}</h4>
    <ul class="assistant-notice-leaves">
      {#each notice.leaves_machine as item, index (index)}
        <li><PlainText value={item} limit={TEXT_LIMITS.label} /></li>
      {/each}
    </ul>
    <h4>{messages.assistantNoticeStays}</h4>
    <ul class="assistant-notice-stays">
      {#each notice.stays_local as item, index (index)}
        <li><PlainText value={item} limit={TEXT_LIMITS.label} /></li>
      {/each}
    </ul>
    {#if store.noticeError}
      <p class="field-error assistant-notice-error" role="alert"><PlainText value={store.noticeError} limit={TEXT_LIMITS.label} /></p>
    {/if}
    <div class="infra-actions">
      <button type="button" class="button button-primary assistant-notice-accept" disabled={store.accepting} onclick={() => void store.accept()}>
        {store.accepting ? messages.assistantNoticeAccepting : messages.assistantNoticeAccept}
      </button>
    </div>
  </section>
{:else if store.noticeError && store.provider === "anthropic"}
  <p class="notice notice-warning assistant-notice-error" role="alert">{store.noticeError}</p>
{/if}
