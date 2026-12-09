<script lang="ts">
  // Chave da Anthropic nas Configurações (desktop-chat 6.3; FR-037, SC-008; contracts/desktop-assistant.md). O campo é
  // `type=password` sem preenchimento automático. O valor digitado vive só no estado deste componente: é passado ao
  // comando `assistant_key_save` e zerado logo depois, com sucesso ou erro. A tela nunca mostra a chave de volta (só
  // `present`, `suffix` e `delivered`) e este componente não escreve em log, `Channel`, `AppError` nem área de
  // transferência. Keychain indisponível mostra o erro do catálogo e nada é guardado em outro lugar.
  import {
    assistantErrorMessage,
    assistantKeyRemove,
    assistantKeySave,
    assistantKeyStatus,
    toAssistantError,
    type KeyState,
  } from "../lib/assistant";
  import { messages } from "../lib/messages";
  import ConfirmDialog from "./ConfirmDialog.svelte";

  /** Recorte dos comandos de chave (permite um cliente falso nos testes). */
  interface KeyClient {
    assistantKeySave(apiKey: string): Promise<KeyState>;
    assistantKeyRemove(): Promise<KeyState>;
    assistantKeyStatus(): Promise<KeyState>;
  }

  interface Props {
    client?: KeyClient;
    /** Chamado depois de guardar ou remover, com o estado novo (nunca com a chave). */
    onChange?: (state: KeyState) => void;
  }

  let { client = { assistantKeySave, assistantKeyRemove, assistantKeyStatus }, onChange }: Props = $props();

  let status = $state<KeyState | null>(null);
  let statusError = $state<string | null>(null);
  let value = $state("");
  let saving = $state(false);
  let removing = $state(false);
  let confirming = $state(false);
  let error = $state<string | null>(null);
  let notice = $state<string | null>(null);

  async function load(): Promise<void> {
    try {
      status = await client.assistantKeyStatus();
      statusError = null;
    } catch {
      statusError = messages.assistantKeyStatusFailed;
    }
  }

  async function save(event: SubmitEvent): Promise<void> {
    event.preventDefault();
    if (saving) return;
    error = null;
    notice = null;
    if (value.trim() === "") {
      error = messages.assistantKeyEmpty;
      return;
    }
    saving = true;
    try {
      // O valor sai do estado antes de qualquer outra coisa acontecer com ele: nenhuma cópia fica neste componente.
      status = await client.assistantKeySave(takeValue());
      notice = messages.assistantKeySaved;
      onChange?.(status);
    } catch (raw) {
      error = assistantErrorMessage(toAssistantError(raw));
    } finally {
      value = "";
      saving = false;
    }
  }

  /** Entrega o valor digitado e já zera o campo (estado e DOM). */
  function takeValue(): string {
    const taken = value;
    value = "";
    return taken;
  }

  async function remove(): Promise<void> {
    confirming = false;
    removing = true;
    error = null;
    notice = null;
    try {
      status = await client.assistantKeyRemove();
      notice = messages.assistantKeyRemoved;
      onChange?.(status);
    } catch (raw) {
      error = assistantErrorMessage(toAssistantError(raw));
    } finally {
      removing = false;
    }
  }

  $effect(() => {
    void load();
  });
</script>

<section class="assistant-settings assistant-key" aria-labelledby="assistant-key-title">
  <h2 id="assistant-key-title">{messages.assistantKeyTitle}</h2>
  <p class="infra-muted">{messages.assistantKeyIntro}</p>

  {#if statusError}<p class="notice notice-warning assistant-key-status-error" role="alert">{statusError}</p>{/if}
  {#if status}
    <p class="assistant-key-state" data-present={status.present}>
      {#if status.present}
        {messages.assistantKeyPresent} <span class="path-text assistant-key-suffix">{status.suffix ?? ""}</span>.
        <span class="infra-muted">{status.delivered ? messages.assistantKeyDelivered : messages.assistantKeyNotDelivered}</span>
      {:else}
        {messages.assistantKeyAbsent}
      {/if}
    </p>
  {/if}

  <form class="setting-group" onsubmit={(event) => void save(event)} novalidate>
    <div class="field">
      <label for="assistant-key-input">{messages.assistantKeyLabel}</label>
      <input
        id="assistant-key-input"
        class="assistant-key-input"
        type="password"
        autocomplete="off"
        autocapitalize="off"
        spellcheck="false"
        bind:value
        disabled={saving}
        aria-invalid={error !== null}
        aria-describedby="assistant-key-feedback"
      />
      <span id="assistant-key-feedback" class="assistant-key-feedback">
        {#if error}<span class="field-error" role="alert">{error}</span>{/if}
        {#if notice}<span class="infra-muted" role="status">{notice}</span>{/if}
      </span>
    </div>
    <div class="infra-actions">
      <button type="submit" class="button button-small assistant-key-save" disabled={saving || removing}>
        {saving ? messages.assistantKeySaving : messages.assistantKeySave}
      </button>
      {#if status?.present}
        <button type="button" class="button button-small assistant-key-remove" disabled={saving || removing} onclick={() => (confirming = true)}>
          {removing ? messages.assistantKeyRemoving : messages.assistantKeyRemove}
        </button>
      {/if}
    </div>
  </form>
</section>

{#if confirming}
  <ConfirmDialog
    title={messages.assistantKeyRemoveTitle}
    message={messages.assistantKeyRemoveBody}
    confirmLabel={messages.assistantKeyRemoveConfirm}
    onConfirm={() => void remove()}
    onCancel={() => (confirming = false)}
  />
{/if}
