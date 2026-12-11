<script lang="ts">
  // Regiões ao vivo das mudanças dinâmicas da infraestrutura (desktop-index, FR-035, política de 1.2): uma região
  // educada (`role="status"`) para estado do worker de embeddings e passos do download dos modelos, e uma região de
  // alerta (`role="alert"`) para falhas. As regiões ficam sempre no DOM (um leitor de tela só anuncia mudança de
  // texto numa região que já existia) e escondidas só visualmente. A primeira leitura não é anunciada.
  import { infraAnnouncements } from "../lib/infra-announce";
  import type { InfraSnapshot } from "../lib/types";

  interface Props {
    snapshot: InfraSnapshot | null;
  }

  let { snapshot }: Props = $props();

  let polite = $state("");
  let alert = $state("");
  let previous: InfraSnapshot | null = null;

  $effect(() => {
    const next = snapshot;
    if (next === null) return;
    const found = infraAnnouncements(previous, next);
    previous = next;
    if (found.polite.length > 0) polite = found.polite.join(" ");
    if (found.alert.length > 0) alert = found.alert.join(" ");
  });
</script>

<div class="visually-hidden infra-announcer" data-announcer="polite" role="status" aria-live="polite" aria-atomic="true">{polite}</div>
<div class="visually-hidden infra-announcer" data-announcer="alert" role="alert" aria-atomic="true">{alert}</div>
