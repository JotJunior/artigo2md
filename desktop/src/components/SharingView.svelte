<script lang="ts">
  import { untrack } from "svelte";
  import { TONE_ICONS } from "../lib/infra-tones";
  import { messages, tunnelStateLabels } from "../lib/messages";
  import type { SharingStore } from "../lib/sharing.svelte";
  import { AccessRecordsStore, type RecordsClient } from "../lib/sharing-records.svelte";
  import { apiHealthy, infraBlock, readTunnel, tunnelTone } from "../lib/sharing-status";
  import { tabKeyTarget } from "../lib/tabs";
  import type { AssistantGateStore } from "../lib/assistant-gate.svelte";
  import type { TokenFileActions, TunnelActions } from "../lib/sharing";
  import type { InfraSnapshot } from "../lib/types";
  import AccessRecords from "./AccessRecords.svelte";
  import Icon from "./Icon.svelte";
  import TokensPanel from "./TokensPanel.svelte";
  import TunnelPanel from "./TunnelPanel.svelte";

  interface Props {
    store: SharingStore;
    /** Último retrato da infraestrutura (`null` antes da primeira leitura). */
    snapshot: InfraSnapshot | null;
    /** Leva ao painel de infraestrutura (atalho do motivo, FR-004). */
    onOpenInfra: () => void;
    /** Leva às configurações do assistente (aviso de assistente indisponível, FR-012). */
    onOpenAssistantSettings: () => void;
    /** Leva a "Projetos" (atalho do estado vazio da emissão de token, FR-041d). */
    onOpenProjects?: () => void;
    /** Abre a confirmação de cortar todo acesso externo (visível em todas as abas, FR-014). */
    onCut?: () => void;
    /** Só para testes: ações do túnel e disponibilidade do assistente falsas. */
    actions?: TunnelActions;
    tokenActions?: TokenFileActions;
    gate?: AssistantGateStore;
    /** Relê o retrato da infraestrutura (depois de registrar o arquivo do token do túnel). */
    onRefresh?: () => void;
    /** Só para testes: cliente do registro de acessos. */
    recordsClient?: RecordsClient;
  }

  let { store, snapshot, onOpenInfra, onOpenAssistantSettings, onOpenProjects = () => {}, onCut, actions, tokenActions, gate, onRefresh, recordsClient }: Props = $props();

  type SharingTab = "tunnel" | "tokens" | "records";
  let tab = $state<SharingTab>("tunnel");

  const TABS: { id: SharingTab; label: string }[] = [
    { id: "tunnel", label: messages.sharingTabTunnel },
    { id: "tokens", label: messages.sharingTabTokens },
    { id: "records", label: messages.sharingTabRecords },
  ];

  const records = new AccessRecordsStore(untrack(() => recordsClient));
  /** Token cujo registro de acessos está escolhido na aba "Registros". */
  let recordsTokenId = $state<number | null>(null);

  function showRecords(tokenId: number): void {
    recordsTokenId = tokenId;
    tab = "records";
    document.getElementById("sharing-tab-records")?.focus();
  }

  // O seletor da aba "Registros" precisa dos tokens: lê a lista se ainda não foi lida (a API precisa estar no ar).
  $effect(() => {
    if (tab === "records" && apiHealthy(snapshot) && !store.loaded && !store.loading) void store.loadTokens();
  });

  let block = $derived(infraBlock(snapshot));
  let tunnel = $derived(readTunnel(snapshot));
  let tone = $derived(tunnel === null ? "idle" : tunnelTone(tunnel.state));

  function handleTabKey(event: KeyboardEvent): void {
    const next = tabKeyTarget(TABS.map((item) => item.id), tab, event.key);
    if (next === null) return;
    event.preventDefault();
    tab = next;
    document.getElementById(`sharing-tab-${next}`)?.focus();
  }
</script>

<section class="sharing-view" aria-labelledby="sharing-title">
  <header class="view-toolbar">
    <h1 id="sharing-title" class="view-title">{messages.sharingTitle}</h1>
    {#if tunnel !== null}
      <p class="state-summary" role="status" data-tone={tone}>
        <Icon name={TONE_ICONS[tone]} /><span class="visually-hidden">{`${messages.sharingTunnelStateLabel}: `}</span>{tunnelStateLabels[tunnel.state]}
      </p>
    {/if}
    {#if onCut}
      <button type="button" class="button sharing-cut" onclick={onCut}>{messages.sharingCutAll}</button>
    {/if}
  </header>

  {#if block !== null}
    <div class="notice notice-warning banner sharing-infra-notice" role="status">
      <span>{block.text}</span>
      {#if block.kind !== "checking"}
        <button type="button" class="button button-small" onclick={onOpenInfra}>{messages.sharingOpenInfra}</button>
      {/if}
    </div>
  {/if}

  <div class="tabs sharing-tabs" role="tablist" aria-label={messages.sharingTabsLabel}>
    {#each TABS as item (item.id)}
      <button
        type="button"
        class="tab"
        role="tab"
        id={`sharing-tab-${item.id}`}
        aria-selected={tab === item.id}
        aria-controls={`sharing-panel-${item.id}`}
        tabindex={tab === item.id ? 0 : -1}
        onclick={() => (tab = item.id)}
        onkeydown={handleTabKey}
      >{item.label}</button>
    {/each}
  </div>

  <div class="view-scroll">
    {#each TABS as item (item.id)}
      <div class="sharing-panel" role="tabpanel" id={`sharing-panel-${item.id}`} aria-labelledby={`sharing-tab-${item.id}`} hidden={tab !== item.id}>
        {#if item.id === "tunnel"}
          <TunnelPanel {store} {snapshot} {actions} {tokenActions} {gate} {onRefresh} {onOpenInfra} {onOpenAssistantSettings} {onCut} />
        {:else if item.id === "tokens"}
          <TokensPanel {store} {snapshot} {onOpenProjects} {onOpenInfra} active={tab === "tokens"} onShowRecords={showRecords} />
        {:else if apiHealthy(snapshot)}
          <AccessRecords {store} {records} tokenId={recordsTokenId} onSelect={(id) => (recordsTokenId = id)} />
        {:else}
          <h2 class="sharing-panel-title">{messages.recordsTitle}</h2>
          <p class="notice notice-warning" role="status">{messages.tokensNeedApi}</p>
        {/if}
      </div>
    {/each}
  </div>
</section>
