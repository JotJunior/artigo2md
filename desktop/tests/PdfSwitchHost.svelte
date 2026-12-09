<script lang="ts">
  // Hospedeiro de teste: troca o documento do painel por um clique, como o cartão seguinte faria (tarefa 5.4.5).
  import PdfPanel from "../src/components/PdfPanel.svelte";
  import type { PdfLoader } from "../src/lib/pdf";

  let { loader, read }: { loader: PdfLoader; read: (id: number) => Promise<ArrayBuffer> } = $props();
  let doc = $state({ id: 7, name: "a.pdf", page: 1 as number | null });
</script>

<button type="button" id="switch" onclick={() => (doc = { id: 8, name: "b.pdf", page: 3 })}>trocar</button>
<PdfPanel documentId={doc.id} documentName={doc.name} page={doc.page} onClose={() => undefined} {loader} {read} />
