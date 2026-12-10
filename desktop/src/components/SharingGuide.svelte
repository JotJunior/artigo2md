<script lang="ts">
  // Guia estático de configuração do túnel (FR-010): texto e fontes de `sharing-guide.ts`. Sem link, sem rede e sem abrir
  // o navegador: cada endereço é um texto com o botão "Copiar".
  import { messages } from "../lib/messages";
  import { SHARING_GUIDE, type GuideSource } from "../lib/sharing-guide";

  interface Props {
    /** Guia aberto (sem configuração ou com o arquivo inutilizável) ou fechado atrás do resumo. */
    open?: boolean;
  }

  let { open = false }: Props = $props();

  let isOpen = $state(false);
  $effect(() => {
    if (open) isOpen = true;
  });

  let copyFailed = $state(false);

  async function copy(value: string): Promise<void> {
    copyFailed = false;
    try {
      await navigator.clipboard.writeText(value);
    } catch {
      copyFailed = true;
    }
  }

  const dateLabel = (source: GuideSource): string =>
    `${source.kind === "cloudflare" ? messages.sharingGuidePageUpdated : messages.sharingGuideChecked} ${source.date}`;
</script>

<details class="sharing-guide" bind:open={isOpen}>
  <summary>{messages.sharingGuideTitle}</summary>
  <p class="infra-muted">{messages.sharingGuideIntro}</p>
  <ol class="guide-steps">
    {#each SHARING_GUIDE as step (step.id)}
      <li class="guide-step" data-step={step.id}>
        <h3>{step.title}</h3>
        <p>{step.body}</p>
        {#each step.copyable ?? [] as value (value)}
          <div class="guide-copy-row">
            <code class="guide-copyable">{value}</code>
            <button type="button" class="button button-small" onclick={() => void copy(value)}>{messages.guideCopy}</button>
          </div>
        {/each}
        <ul class="guide-sources">
          {#each step.sources as source (source.reference)}
            <li class="guide-source">
              <span class="infra-muted">{messages.sharingGuideSource}:</span>
              {#if source.kind === "cloudflare"}
                <div class="guide-copy-row">
                  <code class="guide-copyable">{source.reference}</code>
                  <button type="button" class="button button-small" onclick={() => void copy(source.reference)}>{messages.guideCopy}</button>
                </div>
              {:else}
                <span>{source.reference}</span>
              {/if}
              <span class="infra-muted">({dateLabel(source)})</span>
            </li>
          {/each}
        </ul>
      </li>
    {/each}
  </ol>
  {#if copyFailed}<p role="alert" class="notice notice-warning">{messages.guideCopyFailed}</p>{/if}
</details>
