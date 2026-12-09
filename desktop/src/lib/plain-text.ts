// Helper único de exibição de texto vindo do modelo, de documentos ou de nomes de arquivo (feature desktop-chat,
// research Decision 12 F1 e Decision 16; spec FR-041 e FR-042). Todo texto não confiável do chat passa por aqui antes
// de chegar ao DOM, e só como nó de texto (`{plainText(valor)}` ou `<PlainText>`): nunca `{@html}`, nunca âncora.
//
// O que ele faz: normaliza quebras de linha para `\n` (a exibição preserva com `white-space: pre-wrap`), remove
// controles C0/C1 (exceto tabulação e quebra de linha), controles bidirecionais e caracteres invisíveis que servem para
// esconder ou reordenar texto, troca substitutos isolados por U+FFFD e limita o tamanho em code points.
// O que ele NÃO faz: não interpreta Markdown nem HTML (`<b>` aparece como os caracteres recebidos) e não transforma
// links (aparecem como texto). Exceção documentada: U+200C (ZWNJ) e U+200D (ZWJ) ficam, porque escrita persa/indiana e
// sequências de emoji dependem deles para serem exibidas corretamente.

/** Limites de exibição em code points, por tipo de campo (metas de projeto `[PROPOSTA]`, não dado externo). */
export const TEXT_LIMITS = {
  /** Nomes, títulos, mensagens de erro e avisos. */
  label: 1_000,
  /** `reason` de proposta e textos curtos semelhantes. */
  short: 4_000,
  /** `passage.text` (o servidor já limita o resultado de ferramenta a 20.000 caracteres). */
  passage: 20_000,
  /** `Message.content` e o texto acumulado de `text_delta`. */
  content: 200_000,
} as const;

/** Sufixo que marca texto cortado pelo limite. */
export const TRUNCATION_MARK = "…";

// Tudo que some: C0 (sem \t \n), DEL e C1, hífen opcional, marca de letra árabe, preenchedores invisíveis, seletores
// Mongol, espaço de largura zero e marcas direcionais, separadores e controles de formato (2060 a 206F, que inclui
// isolados e sobreposições bidirecionais), marcas bidirecionais 202A a 202E, BOM, anotações interlineares e o caractere
// de substituição de objeto, e os caracteres de "tag" (U+E0000 a U+E007F) usados para esconder instruções.
const STRIPPED =
  /[\u0000-\u0008\u000B\u000C\u000E-\u001F\u007F-\u009F\u00AD\u034F\u061C\u115F\u1160\u17B4\u17B5\u180B-\u180F\u200B\u200E\u200F\u202A-\u202E\u2060-\u206F\u3164\uFEFF\uFFA0\uFFF9-\uFFFC\u{E0000}-\u{E007F}]/gu;

/** Quebras de linha além de `\r\n` e `\r`: NEL (U+0085), separador de linha e de parágrafo. */
const OTHER_BREAKS = /[\u0085\u2028\u2029]/g;

/** Par válido (casa com 2 unidades) ou substituto isolado (1 unidade). Sem lookbehind: o piso do app é o Safari 14. */
const SURROGATES = /[\uD800-\uDBFF][\uDC00-\uDFFF]|[\uD800-\uDFFF]/g;

/** Corta em `limit` code points sem partir um par substituto; `limit` inválido não corta. */
function truncate(text: string, limit: number): string {
  if (!Number.isFinite(limit) || limit < 0 || text.length <= limit) return text;
  let index = 0;
  let count = 0;
  while (index < text.length && count < limit) {
    index += (text.codePointAt(index) ?? 0) > 0xffff ? 2 : 1;
    count += 1;
  }
  return index < text.length ? text.slice(0, index) + TRUNCATION_MARK : text;
}

/** Texto seguro para exibir como nó de texto; `null` e `undefined` viram texto vazio. */
export function plainText(value: string | null | undefined, limit: number = TEXT_LIMITS.content): string {
  if (typeof value !== "string" || value === "") return "";
  const cleaned = value
    .replace(/\r\n?/g, "\n")
    .replace(OTHER_BREAKS, "\n")
    .replace(STRIPPED, "")
    .replace(SURROGATES, (unit) => (unit.length === 2 ? unit : "\uFFFD"));
  return truncate(cleaned, limit);
}
