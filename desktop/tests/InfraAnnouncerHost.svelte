<script lang="ts">
  // Anfitrião de teste: entrega ao anunciador o retrato corrente de um `InfraStore` (que é reativo).
  import InfraAnnouncer from "../src/components/InfraAnnouncer.svelte";
  import type { InfraStore } from "../src/lib/infra.svelte";

  let { store }: { store: InfraStore } = $props();
</script>

<InfraAnnouncer snapshot={store.snapshot} />
