<script lang="ts">
  import {
    assistantErrorMessage,
    assistantLocalModelSet,
    assistantOllamaPortGet,
    assistantOllamaPortSet,
    assistantSettingsGet,
    ollamaDiagnose,
    ollamaGuide,
    parseOllamaPort,
    toAssistantError,
    type GuideStep,
    type LocalModel,
    type OllamaDiagnosis,
    type OllamaPort,
    type OllamaState,
    type ToolSupport,
  } from "../lib/assistant";
  import { messages, runtimeNames } from "../lib/messages";

  // Tela mínima do assistente local (contracts/desktop-assistant.md). Só lê e mostra: nada é iniciado,
  // baixado ou instalado, e nenhum endereço é aberto (FR-019). A verificação roda ao montar, no botão
  // "Verificar de novo" e quando a janela volta ao foco; não há atualização por intervalo (CHK076).

  let loading = $state(true);
  let diagnosis = $state<OllamaDiagnosis | null>(null);
  let diagnoseError = $state<string | null>(null);
  let steps = $state<GuideStep[]>([]);
  let selected = $state("");
  let settingsError = $state<string | null>(null);
  let saveNotice = $state<{ kind: "info" | "error"; text: string } | null>(null);
  let copyNotice = $state<string | null>(null);
  let running = false;
  // Porta do Ollama (dec-047): só a porta, host sempre 127.0.0.1. O texto digitado só é sobrescrito pela
  // porta salva quando a pessoa não o alterou.
  let portView = $state<OllamaPort | null>(null);
  let portText = $state("");
  let portError = $state<string | null>(null);
  let portNotice = $state<string | null>(null);
  let savingPort = $state(false);

  const stateText = (state: OllamaState): string => messages[`assistantState_${state}` as const];

  const toolsText: Record<ToolSupport, string> = {
    supported: messages.assistantToolsSupported,
    unsupported: messages.assistantToolsUnsupported,
    unknown: messages.assistantToolsUnknown,
  };

  const ready = $derived(diagnosis?.state === "ready");
  const models = $derived<LocalModel[]>(diagnosis?.models ?? []);

  /** Texto único anunciado em `aria-live="polite"` a cada mudança de estado (CHK074). */
  const announcement = $derived.by(() => {
    if (loading) return messages.assistantLoading;
    if (diagnoseError) return diagnoseError;
    if (diagnosis) return stateText(diagnosis.state);
    return "";
  });

  function probeText(d: OllamaDiagnosis): string {
    if (d.container_reachable === true) return messages.assistantProbeReachable;
    // Sonda do container com falha: o resultado local fica e a linha mostra "não alcançável" (CHK075).
    if (d.container_reachable === false || d.stack_query_failed) return messages.assistantProbeUnreachable;
    return messages.assistantProbeUnknown;
  }

  async function loadPort(): Promise<void> {
    try {
      const view = await assistantOllamaPortGet();
      const untouched = portView === null || portText === String(portView.port);
      portView = view;
      if (untouched) portText = String(view.port);
    } catch (raw) {
      portError = assistantErrorMessage(toAssistantError(raw));
    }
  }

  async function savePort(event: Event): Promise<void> {
    event.preventDefault();
    portNotice = null;
    const parsed = parseOllamaPort(portText);
    if (parsed === null) {
      portError = messages.assistantPortInvalid;
      return;
    }
    portError = null;
    if (portView !== null && parsed === portView.port) {
      portText = String(parsed);
      portNotice = messages.assistantPortUnchanged;
      return;
    }
    savingPort = true;
    try {
      portView = await assistantOllamaPortSet(parsed);
      portText = String(portView.port);
      portNotice = messages.assistantPortSaved;
      await verify();
    } catch (raw) {
      portError = assistantErrorMessage(toAssistantError(raw));
    } finally {
      savingPort = false;
    }
  }

  async function loadSelected(): Promise<void> {
    try {
      const current = await assistantSettingsGet();
      selected = current.local_model ?? "";
      settingsError = null;
    } catch (raw) {
      settingsError = assistantErrorMessage(toAssistantError(raw));
    }
  }

  async function verify(): Promise<void> {
    if (running) return;
    running = true;
    loading = true;
    saveNotice = null;
    copyNotice = null;
    try {
      await loadPort();
      const result = await ollamaDiagnose();
      diagnosis = result;
      diagnoseError = null;
      try {
        steps = await ollamaGuide(result.state, result.container_reachable);
      } catch {
        steps = [];
      }
      await loadSelected();
    } catch (raw) {
      // Falha da consulta não apaga o resultado local anterior (CHK075).
      diagnoseError = assistantErrorMessage(toAssistantError(raw));
    } finally {
      loading = false;
      running = false;
    }
  }

  async function chooseModel(event: Event): Promise<void> {
    const name = (event.currentTarget as HTMLSelectElement).value;
    if (!name) return;
    saveNotice = null;
    try {
      const saved = await assistantLocalModelSet(name);
      selected = saved.local_model;
      saveNotice = { kind: "info", text: messages.assistantModelSaved };
    } catch (raw) {
      saveNotice = { kind: "error", text: assistantErrorMessage(toAssistantError(raw)) };
    }
  }

  async function copy(text: string): Promise<void> {
    try {
      await navigator.clipboard.writeText(text);
      copyNotice = messages.assistantCopied;
    } catch {
      copyNotice = messages.assistantCopyFailed;
    }
  }

  $effect(() => {
    void verify();
    const onFocus = (): void => void verify();
    window.addEventListener("focus", onFocus);
    return () => window.removeEventListener("focus", onFocus);
  });
</script>

<section class="assistant-settings" aria-labelledby="assistant-settings-title">
  <h2 id="assistant-settings-title">{messages.assistantTitle}</h2>
  <p class="infra-muted">{messages.assistantIntro}</p>

  <p class="visually-hidden assistant-live" role="status" aria-live="polite">{announcement}</p>

  {#if loading}
    <p class="assistant-loading" aria-busy="true">{messages.assistantLoading}</p>
  {/if}
  {#if diagnoseError}
    <p class="notice notice-error assistant-error" role="alert">{diagnoseError}</p>
  {/if}

  {#if portView}
    <form class="setting-group assistant-port" onsubmit={(event) => void savePort(event)} novalidate>
      <div class="field">
        <label for="assistant-ollama-port">{messages.assistantPortLabel}</label>
        <input
          id="assistant-ollama-port"
          type="text"
          inputmode="numeric"
          maxlength="5"
          autocomplete="off"
          bind:value={portText}
          disabled={!portView.editable || savingPort}
          aria-invalid={portError !== null}
          aria-describedby="assistant-ollama-port-help"
        />
        <span id="assistant-ollama-port-help" class="infra-muted">
          {portView.editable ? messages.assistantPortHelp : messages.assistantPortNoEnv}
        </span>
        {#if diagnosis?.state === "installed_stopped"}
          <span class="infra-muted assistant-port-hint">{messages.assistantPortStoppedHint}</span>
        {/if}
        {#if portError}<span class="field-error" role="alert">{portError}</span>{/if}
        {#if portNotice}<span class="infra-muted assistant-port-notice" role="status">{portNotice}</span>{/if}
      </div>
      <div class="infra-actions">
        <button type="submit" class="button button-small assistant-port-save" disabled={!portView.editable || savingPort}>
          {savingPort ? messages.assistantPortSaving : messages.assistantPortSave}
        </button>
      </div>
    </form>
  {/if}

  {#if diagnosis}
    <p class="assistant-state" data-state={diagnosis.state}>{stateText(diagnosis.state)}</p>
    {#if diagnosis.stack_query_failed}
      <p class="notice notice-warning assistant-stack-failed">{messages.assistantStackQueryFailed}</p>
    {/if}
    <dl class="assistant-facts">
      <dt>{messages.assistantPortQueried}</dt>
      <dd class="path-text assistant-queried">http://127.0.0.1:{diagnosis.port}</dd>
      {#if diagnosis.runtime}
        <dt>{messages.assistantRuntimeLabel}</dt>
        <dd>{runtimeNames[diagnosis.runtime]}</dd>
      {/if}
      <dt>{messages.assistantProbeLabel}</dt>
      <dd class="assistant-probe">{probeText(diagnosis)}</dd>
    </dl>

    <fieldset class="setting-group assistant-models">
      <legend>{messages.assistantModelsTitle}</legend>
      {#if models.length === 0}
        <p class="infra-muted">{messages.assistantNoModels}</p>
      {:else}
        <ul class="assistant-model-list">
          {#each models as model (model.name)}
            <li>
              <span class="path-text">{model.name}</span>
              <span class="infra-muted">
                {messages.assistantToolsLabel}: {toolsText[model.tools]}; {messages.assistantStreamingLabel}:
                {messages.assistantStreamingSupported}
              </span>
            </li>
          {/each}
        </ul>
      {/if}

      <div class="field">
        <label for="assistant-local-model">{messages.assistantModelSelectLabel}</label>
        <select
          id="assistant-local-model"
          value={selected}
          disabled={!ready || models.length === 0}
          aria-describedby="assistant-local-model-help"
          onchange={(event) => void chooseModel(event)}
        >
          <option value="" disabled>{messages.assistantModelSelectNone}</option>
          {#each models as model (model.name)}
            <option value={model.name}>{model.name}</option>
          {/each}
        </select>
        <span id="assistant-local-model-help" class="infra-muted">
          {#if !ready}{messages.assistantModelSelectDisabled}{/if}
        </span>
        {#if settingsError}<span class="field-error">{settingsError}</span>{/if}
        {#if saveNotice}
          <span class={saveNotice.kind === "error" ? "field-error" : "infra-muted"} role={saveNotice.kind === "error" ? "alert" : "status"}>
            {saveNotice.text}
          </span>
        {/if}
      </div>
    </fieldset>

    <section class="assistant-guide" aria-labelledby="assistant-guide-title">
      <h3 id="assistant-guide-title">{messages.assistantGuideTitle}</h3>
      {#if steps.length === 0}
        <p class="infra-muted">{diagnosis.state === "ready" ? messages.assistantReadyNote : ""}</p>
      {:else}
        <ol class="assistant-steps">
          {#each steps as step (step.id)}
            <li data-step={step.id}>
              <strong>{step.title}</strong>
              <p>{step.body}</p>
              {#each step.copyable as value, index (value)}
                <div class="assistant-copy">
                  <label for={`assistant-copy-${step.id}-${index}`} class="infra-muted">{step.title}</label>
                  <input id={`assistant-copy-${step.id}-${index}`} class="path-text" type="text" readonly {value} />
                  <button type="button" class="button button-small" aria-label={`${messages.assistantCopy}: ${value}`} onclick={() => void copy(value)}>
                    {messages.assistantCopy}
                  </button>
                </div>
              {/each}
              <p class="infra-muted">{messages.assistantGuideSource}: <span class="path-text">{step.source_url}</span></p>
            </li>
          {/each}
        </ol>
      {/if}
      {#if copyNotice}<p class="infra-muted assistant-copy-notice" role="status">{copyNotice}</p>{/if}
    </section>
  {/if}

  <div class="infra-actions">
    <button type="button" id="assistant-recheck" class="button assistant-recheck" disabled={loading} onclick={() => void verify()}>
      {loading ? messages.assistantRechecking : messages.assistantRecheck}
    </button>
  </div>
</section>
