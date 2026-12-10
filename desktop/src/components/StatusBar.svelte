<script lang="ts">
  import { chat } from "../lib/chat.svelte";
  import { TONE_ICONS, poolTone, serviceTone } from "../lib/infra-tones";
  import { messages, poolAriaLabel, serviceAriaLabel, serviceShortNames } from "../lib/messages";
  import { readTunnel } from "../lib/sharing-status";
  import type { InfraSnapshot } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    /** Onde o usuário está ("Projetos › Tese", "Infraestrutura"). */
    context: string;
    /** Retrato da infraestrutura; `null` até a primeira leitura. */
    snapshot: InfraSnapshot | null;
    onOpenInfra: () => void;
    /** Abre a confirmação de cortar todo acesso externo; sem ela o indicador não é desenhado. */
    onCut?: () => void;
  }

  let { context, snapshot, onOpenInfra, onCut }: Props = $props();

  // FR-007: o indicador existe só com o túnel ligado; com o túnel desligado o corte fica na área "Compartilhamento".
  // O retrato inicial (ainda não verificado) nunca afirma o túnel ligado.
  let externalOn = $derived(readTunnel(snapshot)?.state === "on");
</script>

<footer class="status-bar" aria-label={messages.statusBarLabel}>
  <span class="status-context">{context}</span>
  <!-- Geração em qualquer conversa (FR-003): forma (pulso) + texto, nunca só cor; não é botão, para não tirar o foco. -->
  <span
    class="status-chat"
    role="status"
    data-generating={chat.anyGenerating ? "true" : "false"}
    aria-label={chat.anyGenerating ? messages.chatStatusGeneratingAria : undefined}
  >
    {#if chat.anyGenerating}
      <Icon name="pulse" small />
      <span class="status-chat-text">{messages.chatStatusGenerating}</span>
    {/if}
  </span>
  <!-- Acesso externo ligado (FR-007): texto + ícone (nunca só cor); acionar leva direto à confirmação do corte. -->
  {#if externalOn && onCut}
    <span class="status-external" role="status">
      <button
        type="button"
        class="status-item status-external-button"
        data-tone="warn"
        aria-label={messages.cutIndicatorAria}
        title={messages.cutIndicatorAria}
        onclick={onCut}
      >
        <Icon name={TONE_ICONS.warn} small />
        {messages.cutIndicator}
      </button>
    </span>
  {/if}
  {#if snapshot}
    <div class="status-services">
      {#each snapshot.services as service (service.service)}
        {@const tone = serviceTone(service.state)}
        <button
          type="button"
          class="status-item"
          data-tone={tone}
          data-service={service.service}
          aria-label={serviceAriaLabel(service.service, service.state)}
          title={serviceAriaLabel(service.service, service.state)}
          onclick={onOpenInfra}
        >
          <Icon name={TONE_ICONS[tone]} small />
          {serviceShortNames[service.service]}
        </button>
      {/each}
      <button
        type="button"
        class="status-item status-workers"
        data-tone={poolTone(snapshot.pool.state)}
        aria-label={poolAriaLabel(snapshot.pool)}
        title={poolAriaLabel(snapshot.pool)}
        onclick={onOpenInfra}
      >
        <Icon name={TONE_ICONS[poolTone(snapshot.pool.state)]} small />
        {messages.statusWorkers}
      </button>
    </div>
  {/if}
</footer>
