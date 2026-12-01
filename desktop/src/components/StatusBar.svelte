<script lang="ts">
  import { TONE_ICONS, poolTone, serviceTone } from "../lib/infra-tones";
  import { messages, poolAriaLabel, serviceAriaLabel, serviceShortNames } from "../lib/messages";
  import type { InfraSnapshot } from "../lib/types";
  import Icon from "./Icon.svelte";

  interface Props {
    /** Onde o usuário está ("Projetos › Tese", "Infraestrutura"). */
    context: string;
    /** Retrato da infraestrutura; `null` até a primeira leitura. */
    snapshot: InfraSnapshot | null;
    onOpenInfra: () => void;
  }

  let { context, snapshot, onOpenInfra }: Props = $props();
</script>

<footer class="status-bar" aria-label={messages.statusBarLabel}>
  <span class="status-context">{context}</span>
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
