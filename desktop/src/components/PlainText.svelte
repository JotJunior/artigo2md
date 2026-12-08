<script lang="ts">
  // Único ponto de exibição de texto não confiável do chat (research Decision 12 F1): o valor passa por `plainText` e
  // entra no DOM como nó de texto, com as quebras de linha preservadas por CSS. Sem interpretação de HTML e sem âncora: links
  // aparecem como texto (FR-041, FR-042).
  import { plainText, TEXT_LIMITS } from "../lib/plain-text";

  interface Props {
    value: string | null | undefined;
    /** Limite em code points (padrão: o de `Message.content`). */
    limit?: number;
  }

  let { value, limit = TEXT_LIMITS.content }: Props = $props();
</script>

<span class="plain-text">{plainText(value, limit)}</span>

<style>
  .plain-text {
    white-space: pre-wrap;
    overflow-wrap: anywhere;
  }
</style>
