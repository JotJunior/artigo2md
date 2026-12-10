<script lang="ts">
  // Preferência de saída com o túnel ligado (feature desktop-sharing, tarefa 7.3; FR-013(b)): "perguntar a cada vez"
  // (padrão), "sempre desligar e sair" ou "sempre sair sem desligar". Grava ao escolher, só o valor da preferência: o
  // restante das configurações do túnel é devolvido como veio. Falha ao gravar mantém a preferência anterior.
  import { onMount } from "svelte";
  import { errorMessage, exitPolicyLabels, messages } from "../lib/messages";
  import { sharing as defaultSharing, type SharingStore } from "../lib/sharing.svelte";
  import { toSharingError } from "../lib/sharing";
  import { EXIT_POLICIES, type ExitPolicy } from "../lib/types";

  interface Props {
    store?: SharingStore;
  }

  let { store = defaultSharing }: Props = $props();

  let saving = $state(false);
  let failure = $state<string | null>(null);
  let loadFailed = $state(false);
  /** Muda a cada falha: recria os botões para o marcado voltar à preferência vigente. */
  let resetKey = $state(0);

  onMount(async () => {
    if (store.settings !== null) return;
    await store.loadSettings();
    loadFailed = store.settings === null;
  });

  async function choose(policy: ExitPolicy): Promise<void> {
    const current = store.settings;
    if (current === null || saving || current.exitPolicy === policy) return;
    saving = true;
    failure = null;
    const outcome = await store.saveSettings({ ...current, exitPolicy: policy });
    saving = false;
    if (!outcome.ok) {
      failure = errorMessage(toSharingError(outcome.error).code, "settings");
      resetKey += 1;
    }
  }
</script>

<fieldset class="setting-group exit-policy" aria-describedby="exit-policy-hint">
  <legend>{messages.exitPolicyTitle}</legend>
  {#key resetKey}
    {#each EXIT_POLICIES as value (value)}
      <label class="exit-policy-option">
        <input
          type="radio"
          name="exit-policy"
          {value}
          checked={(store.settings?.exitPolicy ?? "ask") === value}
          disabled={store.settings === null || saving}
          onchange={() => void choose(value)}
        />
        <span>{exitPolicyLabels[value]}</span>
      </label>
    {/each}
  {/key}
  <p id="exit-policy-hint" class="field-hint">{messages.exitPolicyHint}</p>
  {#if loadFailed && store.settings === null}
    <p class="notice notice-error" role="alert">{messages.exitPolicyLoadFailed}</p>
  {:else if failure}
    <p class="notice notice-error" role="alert">{failure}</p>
  {/if}
</fieldset>
