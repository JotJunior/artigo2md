<script lang="ts">
  import { appearanceLabels, fontSizeLabels, messages } from "../lib/messages";
  import type { SettingsStore } from "../lib/settings.svelte";
  import { APPEARANCES, FONT_SIZES, type Appearance, type FontSize } from "../lib/types";

  interface Props {
    store: SettingsStore;
  }

  let { store }: Props = $props();

  // svelte-ignore state_referenced_locally
  let portText = $state(String(store.current.apiPort));
  let portError = $state<string | null>(null);

  $effect(() => {
    portText = String(store.current.apiPort);
  });

  /** Inteiro de 1 a 65535 (FR-021); fora disso nada é gravado. */
  function savePort(event: Event): void {
    event.preventDefault();
    const text = portText.trim();
    const value = Number(text);
    if (!/^\d+$/.test(text) || !Number.isInteger(value) || value < 1 || value > 65535) {
      portError = messages.invalidPort;
      return;
    }
    portError = null;
    void store.update({ apiPort: value });
  }
</script>

<section class="settings-view" aria-labelledby="settings-title">
  <h1 id="settings-title">{messages.navSettings}</h1>

  {#if store.saveError}
    <p class="notice notice-error" role="alert">{store.saveError}</p>
  {/if}

  <fieldset class="setting-group">
    <legend>{messages.appearanceLabel}</legend>
    {#each APPEARANCES as value (value)}
      <label class="radio">
        <input
          type="radio"
          name="appearance"
          {value}
          checked={store.current.appearance === value}
          onchange={() => void store.update({ appearance: value as Appearance })}
        />
        <span>{appearanceLabels[value]}</span>
      </label>
    {/each}
  </fieldset>

  <fieldset class="setting-group">
    <legend>{messages.fontSizeLabel}</legend>
    {#each FONT_SIZES as value (value)}
      <label class="radio">
        <input
          type="radio"
          name="font-size"
          {value}
          checked={store.current.viewerFontSize === value}
          onchange={() => void store.update({ viewerFontSize: value as FontSize })}
        />
        <span>{fontSizeLabels[value]}</span>
      </label>
    {/each}
  </fieldset>

  <fieldset class="setting-group">
    <legend>{messages.apiPortLabel}</legend>
    <form class="field-row" onsubmit={savePort}>
      <input
        id="api-port"
        class="text-input"
        type="text"
        inputmode="numeric"
        aria-label={messages.apiPortLabel}
        aria-describedby="api-port-hint"
        bind:value={portText}
      />
      <button type="submit" class="button">{messages.savePort}</button>
    </form>
    <p id="api-port-hint" class="field-hint">{messages.apiPortHint}</p>
    {#if portError}<p class="notice notice-error" role="alert">{portError}</p>{/if}
  </fieldset>

  <fieldset class="setting-group">
    <legend>{messages.dataDirLabel}</legend>
    {#if store.dataDir}
      <p class="data-dir-path">{store.dataDir.path}</p>
      {#if !store.dataDir.available}
        <p class="notice notice-warning" role="status">{messages.dataDirGone}</p>
      {/if}
    {:else}
      <p class="field-hint">{messages.dataDirNone}</p>
    {/if}
    <button type="button" class="button" onclick={() => void store.pickDataDir()}>{messages.pickDataDir}</button>
  </fieldset>

  <button type="button" class="button" onclick={() => void store.restoreDefaults()}>
    {messages.restoreDefaults}
  </button>
</section>
