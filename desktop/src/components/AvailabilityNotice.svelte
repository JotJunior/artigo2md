<script lang="ts">
  // Disponibilidade do assistente (desktop-chat 6.5; FR-019, FR-039, FR-044). Com `state = unavailable` mostra a `message`
  // da API e o caminho de correção de cada código de `missing`, sem enviar pergunta; quando a leitura falha (stack fora do
  // ar, token, banco) mostra a mensagem do catálogo com o atalho à infraestrutura. Nada aqui inicia, baixa ou instala.
  import { missingFix, missingShortcut, type AssistantGateStore } from "../lib/assistant-gate.svelte";
  import type { ChatErrorShortcut } from "../lib/chat";
  import { messages } from "../lib/messages";
  import { TEXT_LIMITS } from "../lib/plain-text";
  import PlainText from "./PlainText.svelte";

  interface Props {
    store: AssistantGateStore;
    onOpenInfra?: () => void;
    onOpenSettings?: () => void;
  }

  let { store, onOpenInfra, onOpenSettings }: Props = $props();

  let availability = $derived(store.availability);
  let unavailable = $derived(availability?.state === "unavailable");

  function open(target: ChatErrorShortcut): void {
    if (target === "infra") onOpenInfra?.();
    else onOpenSettings?.();
  }

  const shortcutLabel = (target: ChatErrorShortcut): string =>
    target === "infra" ? messages.chatShortcutInfra : messages.chatShortcutSettings;
  const canOpen = (target: ChatErrorShortcut): boolean => (target === "infra" ? onOpenInfra !== undefined : onOpenSettings !== undefined);
</script>

{#if store.availabilityError}
  <div class="notice notice-warning availability-error" role="alert">
    <span><PlainText value={store.availabilityError} limit={TEXT_LIMITS.label} /></span>
    {#if store.availabilityShortcut && canOpen(store.availabilityShortcut)}
      {@const target = store.availabilityShortcut}
      <button type="button" class="button button-small availability-shortcut" onclick={() => open(target)}>{shortcutLabel(target)}</button>
    {/if}
    <button type="button" class="button button-small availability-recheck" disabled={store.loading} onclick={() => void store.refresh()}>
      {store.loading ? messages.availabilityChecking : messages.availabilityRecheck}
    </button>
  </div>
{/if}
{#if availability && unavailable}
  <section class="notice notice-warning availability-unavailable" aria-labelledby="availability-title">
    <h3 id="availability-title">{messages.availabilityTitle}</h3>
    <p class="availability-message"><PlainText value={availability.message} limit={TEXT_LIMITS.label} /></p>
    <ul class="availability-missing">
      {#each availability.missing as code (code)}
        {@const target = missingShortcut(code)}
        <li data-code={code}>
          <span>{missingFix(code)}</span>
          {#if target !== null && canOpen(target)}
            <button type="button" class="button button-small availability-shortcut" onclick={() => open(target)}>{shortcutLabel(target)}</button>
          {/if}
        </li>
      {/each}
    </ul>
    <div class="infra-actions">
      <button type="button" class="button button-small availability-recheck" disabled={store.loading} onclick={() => void store.refresh()}>
        {store.loading ? messages.availabilityChecking : messages.availabilityRecheck}
      </button>
    </div>
  </section>
{/if}
