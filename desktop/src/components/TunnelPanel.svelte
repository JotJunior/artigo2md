<script lang="ts">
  // Painel do túnel (feature desktop-sharing, tarefa 5.4; FR-001, FR-002, FR-004, FR-005, FR-008, FR-011, FR-012).
  // O estado vem do retrato da infraestrutura (sondagem única do app) e é mostrado em texto, com o horário da última
  // verificação; o painel nunca afirma que o endereço está acessível. Ligar passa SEMPRE pelo aviso de privacidade.
  import { onMount, untrack } from "svelte";
  import { gate as defaultGate, missingFix, type AssistantGateStore } from "../lib/assistant-gate.svelte";
  import { activeOperations } from "../lib/infra.svelte";
  import { TONE_ICONS } from "../lib/infra-tones";
  import {
    errorMessage,
    exitPolicyLabels,
    formatTime,
    messages,
    operationKindLabels,
    operationStageMessages,
    runtimeMessage,
    tunnelReasonMessages,
    tunnelStateLabels,
  } from "../lib/messages";
  import * as sharingApi from "../lib/sharing";
  import type { TokenFileActions, TunnelActions } from "../lib/sharing";
  import type { SharingStore } from "../lib/sharing.svelte";
  import { infraUnverified, readTunnel, tunnelTone } from "../lib/sharing-status";
  import type { InfraSnapshot, OperationKind } from "../lib/types";
  import Icon from "./Icon.svelte";
  import PrivacyNoticeDialog from "./PrivacyNoticeDialog.svelte";
  import TunnelSetup from "./TunnelSetup.svelte";

  interface Props {
    store: SharingStore;
    snapshot: InfraSnapshot | null;
    actions?: TunnelActions;
    /** Seletor e registro do arquivo do token do túnel. */
    tokenActions?: TokenFileActions;
    /** O arquivo do token foi registrado: o retrato da infraestrutura deve ser relido. */
    onRefresh?: () => void;
    gate?: AssistantGateStore;
    onOpenInfra: () => void;
    onOpenAssistantSettings: () => void;
    /** Abre a confirmação de cortar todo acesso externo; sem ela o botão não é desenhado. */
    onCut?: () => void;
  }

  let {
    store,
    snapshot,
    actions = sharingApi,
    tokenActions = sharingApi,
    onRefresh,
    gate = defaultGate,
    onOpenInfra,
    onOpenAssistantSettings,
    onCut,
  }: Props = $props();

  /** Operações que ocupam o ciclo de vida do túnel (uma por vez, FR-033). */
  const TUNNEL_OPERATIONS: OperationKind[] = ["startTunnel", "stopTunnel", "cutAccess"];

  type Notice = { kind: "info" | "error"; text: string };

  let showPrivacy = $state(false);
  let pending = $state<"start" | "stop" | null>(null);
  let result = $state<Notice | null>(null);
  let manualCommand = $state<string | null>(null);
  let copyFailed = $state(false);

  let tunnel = $derived(readTunnel(snapshot));
  let ready = $derived(!infraUnverified(snapshot) && snapshot?.runtime.overall === "ready");
  let running = $derived(snapshot === null ? [] : activeOperations(snapshot).filter((operation) => TUNNEL_OPERATIONS.includes(operation.kind)));
  let busy = $derived(pending !== null || (snapshot !== null && activeOperations(snapshot).length > 0));
  let tone = $derived(tunnel === null ? "idle" : tunnelTone(tunnel.state));
  let isOn = $derived(tunnel?.state === "on");
  let canTurnOn = $derived(tunnel !== null && (tunnel.state === "off" || tunnel.state === "problem"));

  interface Blocker {
    text: string;
    shortcut: boolean;
  }

  /** O que impede de ligar agora, em português e com o atalho que resolve (FR-004). Nada é executado. */
  let blockers = $derived.by((): Blocker[] => {
    if (snapshot === null || tunnel === null) return [{ text: messages.sharingInfraChecking, shortcut: false }];
    if (!canTurnOn) return [];
    const list: Blocker[] = [];
    if (!ready) list.push({ text: runtimeMessage(snapshot.runtime), shortcut: true });
    else if (tunnel.gatewayHealthy !== true) list.push({ text: messages.sharingNeedGateway, shortcut: true });
    if (tunnel.config.status !== "ok") list.push({ text: messages.sharingBlockerConfigure, shortcut: false });
    return list;
  });

  let canStart = $derived(!busy && canTurnOn && blockers.length === 0);
  // Desligar só depende do Docker (FR-004): a API pode estar fora do ar.
  let canStop = $derived(!busy && ready && tunnel !== null && tunnel.state !== "off");

  let assistantUnavailable = $derived(gate.availability?.state === "unavailable");

  function errorText(raw: unknown): string {
    return errorMessage(sharingApi.toSharingError(raw).code, "settings");
  }

  async function confirmStart(): Promise<void> {
    showPrivacy = false;
    pending = "start";
    result = null;
    manualCommand = null;
    try {
      const outcome = await actions.tunnelStart(true);
      result = { kind: "info", text: outcome.alreadyInState ? messages.sharingAlreadyOn : messages.sharingStarted };
    } catch (raw) {
      result = { kind: "error", text: errorText(raw) };
    } finally {
      pending = null;
    }
  }

  async function stop(): Promise<void> {
    pending = "stop";
    result = null;
    manualCommand = null;
    try {
      const outcome = await actions.tunnelStop();
      result = { kind: "info", text: outcome.alreadyInState ? messages.sharingAlreadyOff : messages.sharingStopped };
    } catch (raw) {
      const error = sharingApi.toSharingError(raw);
      result = { kind: "error", text: errorMessage(error.code, "settings") };
      if (error.code === "tunnelStopFailed") {
        try {
          manualCommand = (await actions.tunnelManualStopCommand()).command;
        } catch {
          manualCommand = null;
        }
      }
    } finally {
      pending = null;
    }
  }

  async function copy(value: string): Promise<void> {
    copyFailed = false;
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      copyFailed = true;
    }
  }

  // ---- Endereço público informado pelo usuário (FR-008): só texto, nunca verificado nem aberto ----

  const ADDRESS_MAX_CHARS = 2048;
  // Mesma regra do núcleo (`is_valid_public_address`): 1 a 2048 caracteres, nenhum de controle.
  const CONTROL = /[\u0000-\u001f\u007f-\u009f]/;

  let address = $state("");
  let addressError = $state<string | null>(null);
  let addressSaved = $state(false);

  $effect(() => {
    const saved = store.settings?.publicAddress ?? "";
    untrack(() => {
      address = saved;
    });
  });

  async function saveAddress(): Promise<void> {
    addressError = null;
    addressSaved = false;
    const trimmed = address.trim();
    if (trimmed !== "" && ([...trimmed].length > ADDRESS_MAX_CHARS || CONTROL.test(trimmed))) {
      addressError = messages.sharingPublicAddressInvalid;
      return;
    }
    if (store.settings === null) await store.loadSettings();
    const current = store.settings;
    if (current === null) {
      addressError = messages.sharingPublicAddressSaveFailed;
      return;
    }
    const outcome = await store.saveSettings({ ...current, publicAddress: trimmed === "" ? null : trimmed });
    if (outcome.ok) {
      addressSaved = true;
      address = trimmed;
    } else {
      addressError = errorText(outcome.error);
    }
  }

  onMount(() => {
    if (store.settings === null) void store.loadSettings();
    void gate.refresh();
  });
</script>

<div class="tunnel-panel">
  <section class="infra-section tunnel-state" role="status" data-tone={tone} aria-labelledby="tunnel-state-title">
    <h2 id="tunnel-state-title">{messages.sharingTunnelStateLabel}</h2>
    {#if tunnel === null}
      <p>{messages.sharingInfraChecking}</p>
    {:else}
      <p class="state-pill" data-tone={tone}>
        <Icon name={TONE_ICONS[tone]} /><span>{tunnelStateLabels[tunnel.state]}</span>
      </p>
      <p class="infra-muted">{messages.sharingLastCheck}: {formatTime(tunnel.checkedAt)}</p>
      {#if tunnel.state === "problem" && tunnel.reason !== null}
        <p>{tunnelReasonMessages[tunnel.reason]}</p>
      {/if}
      {#if tunnel.state === "on"}
        <p class="infra-muted">{messages.sharingTunnelOnNote}</p>
      {/if}
    {/if}
  </section>

  {#if assistantUnavailable && gate.availability}
    <div class="notice notice-warning assistant-unavailable-notice" role="status">
      <p>{messages.sharingAssistantUnavailable}</p>
      <ul>
        {#each gate.availability.missing as code (code)}
          <li>{missingFix(code)}</li>
        {/each}
      </ul>
      <button type="button" class="button button-small" onclick={onOpenAssistantSettings}>{messages.sharingOpenAssistantSettings}</button>
    </div>
  {/if}

  {#if isOn}
    <div class="notice notice-info tunnel-reminder" role="note">
      <strong>{messages.sharingReminderTitle}</strong>
      <p>{messages.sharingReminderText}</p>
      <div class="infra-actions">
        <button type="button" class="button" disabled={!canStop} onclick={() => void stop()}>
          <Icon name="stop" filled class="tone-bad" />{messages.sharingStopTunnel}
        </button>
        {#if onCut}
          <button type="button" class="button" disabled={busy} onclick={onCut}>{messages.sharingCutAll}</button>
        {/if}
      </div>
    </div>
  {/if}

  <div class="infra-toolbar" role="group" aria-label={messages.sharingTabTunnel}>
    <button type="button" class="button button-primary action-start-tunnel" disabled={!canStart} onclick={() => (showPrivacy = true)}>
      <Icon name="play" filled />{messages.sharingStartTunnel}
    </button>
    <button type="button" class="button action-stop-tunnel" disabled={!canStop} onclick={() => void stop()}>
      <Icon name="stop" filled class="tone-bad" />{messages.sharingStopTunnel}
    </button>
    {#each running as operation (operation.kind)}
      <p role="status" aria-busy="true" class="operation-stage">
        <strong>{operationKindLabels[operation.kind]}</strong> — {operationStageMessages[operation.stage]}
      </p>
    {/each}
    {#if pending !== null && running.length === 0}
      <p role="status" aria-busy="true" class="operation-working">{messages.working}</p>
    {/if}
  </div>

  {#if blockers.length > 0}
    <div class="notice notice-warning tunnel-blockers" role="status">
      {#if tunnel !== null}<strong>{messages.sharingBlockersTitle}</strong>{/if}
      <ul>
        {#each blockers as blocker (blocker.text)}
          <li>
            {blocker.text}
            {#if blocker.shortcut}
              <button type="button" class="button button-small" onclick={onOpenInfra}>{messages.sharingOpenInfra}</button>
            {/if}
          </li>
        {/each}
      </ul>
    </div>
  {/if}

  {#if result}
    <div class={`notice ${result.kind === "error" ? "notice-error" : "notice-info"} tunnel-result`} role={result.kind === "error" ? "alert" : "status"}>
      <span>{result.text}</span>
    </div>
  {/if}

  {#if manualCommand !== null}
    <div class="notice tunnel-manual">
      <p>{messages.sharingManualCommandLabel}</p>
      <code class="manual-command">{manualCommand}</code>
      <button type="button" class="button button-small" onclick={() => void copy(manualCommand!)}>{messages.sharingCopy}</button>
      {#if copyFailed}<p role="alert">{messages.guideCopyFailed}</p>{/if}
    </div>
  {/if}

  {#if tunnel !== null}
    <TunnelSetup {tunnel} actions={tokenActions} onChanged={onRefresh} />
  {/if}

  <section class="infra-section public-address" aria-labelledby="public-address-title">
    <h2 id="public-address-title">{messages.sharingPublicAddressLabel}</h2>
    <label for="public-address" class="visually-hidden">{messages.sharingPublicAddressLabel}</label>
    <div class="infra-actions">
      <input id="public-address" class="public-address-input" type="text" autocomplete="off" spellcheck="false" bind:value={address} />
      <button type="button" class="button" onclick={() => void saveAddress()}>{messages.sharingPublicAddressSave}</button>
      <button type="button" class="button" disabled={(store.settings?.publicAddress ?? null) === null} onclick={() => void copy(store.settings!.publicAddress!)}>
        {messages.sharingPublicAddressCopy}
      </button>
    </div>
    <p class="infra-muted">{messages.sharingPublicAddressNote}</p>
    {#if addressError}<p class="public-address-error" role="alert">{addressError}</p>{/if}
  </section>

  {#if store.settings}
    <p class="infra-muted exit-policy-current">
      {messages.exitPolicyCurrentLabel} <strong>{exitPolicyLabels[store.settings.exitPolicy ?? "ask"]}</strong>. {messages.exitPolicyWhere}
    </p>
  {/if}
</div>

{#if showPrivacy}
  <PrivacyNoticeDialog onConfirm={() => void confirmStart()} onCancel={() => (showPrivacy = false)} />
{/if}
