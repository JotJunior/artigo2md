<script lang="ts">
  // Barra do provedor da aba Assistente (FR-017, FR-018, FR-040; decisão 1.1.4): provedor e modelo em uso, escolha entre
  // Claude Haiku e Ollama e atalho às Configurações (guia, modelo local e porta do Ollama). O Ollama só é oferecido quando
  // está instalado; senão aparece indisponível, com a explicação. A troca vale para a próxima pergunta: a geração em curso
  // mantém o provedor com que começou.
  import { PROVIDERS, type Provider } from "../lib/chat";
  import { messages } from "../lib/messages";
  import { provider as defaultStore, providerName, type ProviderStore } from "../lib/provider.svelte";
  import PlainText from "./PlainText.svelte";
  import { TEXT_LIMITS } from "../lib/plain-text";

  interface Props {
    store?: ProviderStore;
    /** Provedor da resposta que está sendo gerada agora (`provider` do `message_started`); `null` sem geração. */
    inProgress?: string | null;
    onOpenSettings?: () => void;
  }

  let { store = defaultStore, inProgress = null, onOpenSettings }: Props = $props();

  let current = $derived(store.settings?.provider ?? "");
  let differs = $derived(inProgress !== null && inProgress !== current);

  function offered(option: Provider): boolean {
    return option === "anthropic" || store.ollamaOffered;
  }

  function onChange(event: Event): void {
    const value = (event.currentTarget as HTMLSelectElement).value;
    if (value === "anthropic" || value === "ollama") void store.select(value);
  }

  $effect(() => {
    store.ensureLoaded();
  });
</script>

<div class="provider-bar" role="group" aria-label={messages.chatProviderBarLabel}>
  {#if store.settings === null}
    <span class="provider-loading">{store.loading ? messages.chatProviderLoading : messages.chatProviderLoadFailed}</span>
    {#if !store.loading}
      <button type="button" class="button button-small provider-retry" onclick={() => void store.reload()}>{messages.chatProviderRetry}</button>
    {/if}
  {:else}
    <label class="provider-select">
      <span>{messages.chatProviderSelectLabel}</span>
      <select value={current} disabled={store.busy} onchange={onChange}>
        {#each PROVIDERS as option (option)}
          <option value={option} disabled={!offered(option)}>
            {providerName(option)}{offered(option) ? "" : ` — ${messages.chatProviderOllamaUnavailable}`}
          </option>
        {/each}
        {#if !PROVIDERS.some((known) => known === current)}
          <option value={current} disabled>{providerName(current)}</option>
        {/if}
      </select>
    </label>
    {#if store.model}
      <span class="provider-model">{messages.chatProviderModel}: <PlainText value={store.model} limit={TEXT_LIMITS.label} /></span>
    {/if}
    {#if current === "ollama"}
      <span class="provider-privacy">{messages.chatProviderLocalPrivacy}</span>
    {/if}
    {#if differs}
      <span class="provider-note" role="status">
        {messages.chatProviderInProgress} {providerName(inProgress)}. {messages.chatProviderNextQuestion}
      </span>
    {/if}
  {/if}
  {#if store.ollamaHint !== null && store.settings !== null}
    <span class="provider-hint" data-state={store.diagnosis?.state ?? "unknown"}>{store.ollamaHint}</span>
  {/if}
  {#if store.error}
    <span class="provider-error" role="status">{store.error}</span>
  {/if}
  {#if onOpenSettings}
    <button type="button" class="button button-small" onclick={onOpenSettings}>
      {current === "ollama" || (store.ollamaHint !== null && store.settings !== null) ? messages.chatProviderLocalSettings : messages.chatProviderOpenSettings}
    </button>
  {/if}
</div>
