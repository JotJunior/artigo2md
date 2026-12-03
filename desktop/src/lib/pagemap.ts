// Utilitário de offsets do mapa de páginas (feature page-provenance; data-model.md, "Offsets em code points").
//
// Os offsets `start`/`end` do mapa são em CODE POINTS Unicode, no Markdown gravado (com marcadores), pois
// é a unidade do `str` do Python. Em TypeScript as strings são UTF-16: um emoji fora do plano básico ocupa 2
// unidades, então fatiar com `slice(start, end)` direto corta no lugar errado. Estas funções convertem e
// conferem os limites antes de fatiar; offsets fora do intervalo NUNCA lançam nem produzem trecho inventado:
// devolvem `null`.
//
// Conversão para Rust (bytes UTF-8), se um dia o núcleo Tauri precisar fatiar: o byte do offset `n` em code
// points é `texto.chars().take(n).map(char::len_utf8).sum::<usize>()`, conferindo antes
// `n <= texto.chars().count()`. Offsets do mapa nunca são bytes nem unidades UTF-16.

/** Quantidade de code points da string. */
export function codePointLength(text: string): number {
  let count = 0;
  for (const _ of text) count += 1;
  return count;
}

function isOffset(value: unknown): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

/**
 * Converte um offset em code points para a posição UTF-16 correspondente. Devolve `null` se o offset não é
 * inteiro não negativo ou excede o tamanho do texto em code points.
 */
export function codePointToUtf16(text: string, codePointOffset: number): number | null {
  if (!isOffset(codePointOffset)) return null;
  let utf16 = 0;
  let remaining = codePointOffset;
  while (remaining > 0) {
    if (utf16 >= text.length) return null;
    const point = text.codePointAt(utf16)!;
    utf16 += point > 0xffff ? 2 : 1;
    remaining -= 1;
  }
  return utf16;
}

/**
 * Fatia `text` por offsets em code points. Confere `0 <= start <= end <= codePointLength(text)` antes de
 * fatiar; fora disso devolve `null` (o chamador mostra "página desconhecida", nunca um trecho adivinhado).
 */
export function sliceByCodePoints(text: string, start: number, end: number): string | null {
  if (!isOffset(start) || !isOffset(end) || start > end) return null;
  const from = codePointToUtf16(text, start);
  if (from === null) return null;
  const to = codePointToUtf16(text, end);
  if (to === null) return null;
  return text.slice(from, to);
}
