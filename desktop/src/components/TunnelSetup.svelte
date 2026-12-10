<script lang="ts">
  // Configuração do túnel (US6, FR-009): indicar o arquivo com o token do túnel pelo seletor nativo. O núcleo valida e
  // registra só o caminho; esta tela mostra o caminho e o motivo de cada recusa, nunca o conteúdo do arquivo.
  import { errorMessage, messages, tokenFileStatusMessages } from "../lib/messages";
  import * as sharingApi from "../lib/sharing";
  import type { TokenFileActions } from "../lib/sharing";
  import type { TunnelConfig, TunnelStatus } from "../lib/types";
  import SharingGuide from "./SharingGuide.svelte";

  interface Props {
    tunnel: TunnelStatus;
    actions?: TokenFileActions;
    /** O arquivo foi registrado: o retrato da infraestrutura deve ser relido. */
    onChanged?: () => void;
  }

  let { tunnel, actions = sharingApi, onChanged }: Props = $props();

  /** Caminho escolhido no seletor e já validado, ainda não registrado. */
  let picked = $state<{ path: string; check: TunnelConfig } | null>(null);
  /** Configuração devolvida pelo último registro, até o retrato seguinte chegar. */
  let saved = $state<TunnelConfig | null>(null);
  let working = $state(false);
  let error = $state<string | null>(null);

  // O retrato novo é a fonte de verdade: o registro local só cobre o intervalo até ele chegar.
  $effect(() => {
    void tunnel.checkedAt;
    saved = null;
  });

  let config = $derived(saved ?? tunnel.config);
  let locked = $derived(tunnel.state === "on" || tunnel.state === "starting");
  let usable = $derived(config.status === "ok");
  let needsSetup = $derived(!usable);

  function failure(raw: unknown): string {
    return errorMessage(sharingApi.toSharingError(raw).code, "settings");
  }

  async function choose(): Promise<void> {
    error = null;
    working = true;
    try {
      const result = await actions.tunnelTokenFilePick();
      picked = result.path === null ? null : { path: result.path, check: result.check };
    } catch (raw) {
      error = failure(raw);
    } finally {
      working = false;
    }
  }

  async function use(): Promise<void> {
    if (picked === null) return;
    error = null;
    working = true;
    try {
      saved = await actions.tunnelTokenFileSave(picked.path);
      picked = null;
      onChanged?.();
    } catch (raw) {
      error = failure(raw);
    } finally {
      working = false;
    }
  }
</script>

<section class="infra-section tunnel-setup" aria-labelledby="tunnel-setup-title">
  <h2 id="tunnel-setup-title">{messages.sharingSetupTitle}</h2>
  <p class="infra-muted">{messages.sharingSetupIntro}</p>

  <dl class="setup-file">
    <dt>{messages.sharingTokenFilePath}</dt>
    <dd>
      {#if config.tokenFile !== null}<code class="setup-path">{config.tokenFile}</code>{/if}
      <span class="setup-status" role="status">{tokenFileStatusMessages[config.status]}</span>
    </dd>
  </dl>
  {#if config.status === "ok" && config.wideMode}
    <p class="notice notice-warning">{messages.sharingTokenFileWide}</p>
  {/if}
  {#if needsSetup && config.tokenFile !== null}
    <p>{messages.sharingSetupAgain}</p>
  {/if}

  {#if picked !== null}
    <div class="notice notice-info setup-picked">
      <p><code class="setup-path">{picked.path}</code></p>
      <p role="status">{tokenFileStatusMessages[picked.check.status]}</p>
      {#if picked.check.status === "ok" && picked.check.wideMode}
        <p>{messages.sharingTokenFileWide}</p>
      {/if}
      {#if picked.check.status === "ok"}
        <button type="button" class="button button-primary" disabled={working} onclick={() => void use()}>{messages.sharingUseFile}</button>
      {/if}
    </div>
  {/if}

  <div class="infra-actions">
    <button type="button" class="button" disabled={locked || working} onclick={() => void choose()}>
      {usable || config.tokenFile !== null ? messages.sharingChangeFile : messages.sharingChooseFile}
    </button>
  </div>
  {#if locked}
    <p class="infra-muted">{messages.sharingError_tunnelRunning}</p>
  {/if}
  {#if error}
    <p class="notice notice-error" role="alert">{error}</p>
  {/if}

  <SharingGuide open={needsSetup} />
</section>
