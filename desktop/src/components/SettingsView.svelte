<script lang="ts">
  import { appearanceLabels, fontSizeLabels, messages } from "../lib/messages";
  import type { SettingsStore } from "../lib/settings.svelte";
  import AssistantKeySettings from "./AssistantKeySettings.svelte";
  import AssistantSettings from "./AssistantSettings.svelte";
  import ExitPolicySetting from "./ExitPolicySetting.svelte";
  import StackSettings from "./StackSettings.svelte";
  import type { SharingStore } from "../lib/sharing.svelte";
  import { APPEARANCES, FONT_SIZES, type Appearance, type FontSize } from "../lib/types";

  interface Props {
    store: SettingsStore;
    /** Configurações do túnel (padrão: o store do app); os testes passam um com cliente falso. */
    sharingStore?: SharingStore;
  }

  let { store, sharingStore }: Props = $props();
</script>

<header class="view-toolbar">
  <h1 id="settings-title" class="view-title">{messages.navSettings}</h1>
</header>
<div class="view-scroll">
<section class="settings-view" aria-labelledby="settings-title">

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

  <button type="button" class="button" onclick={() => void store.restoreDefaults()}>
    {messages.restoreDefaults}
  </button>

  <StackSettings />

  <ExitPolicySetting store={sharingStore} />

  <AssistantKeySettings />

  <AssistantSettings />
</section>
</div>
