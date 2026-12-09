// Aplicação das anotações do servidor (`annotations.citations` e `annotations.numbers`) ao texto da resposta (feature
// desktop-chat, tarefa 4.1; spec FR-023 e FR-029; research Decision 12 F7). Funções puras, sem estado nem rede.
//
// `start` e `end` são posições em code points no `content` recebido (contrato `chat-http.md`). O texto nunca é alterado:
// a resposta é fatiada em trechos consecutivos cuja concatenação é exatamente o `content`. Anotação com posição inválida
// (fora de `0 <= start < end <= len`, não inteira ou sobreposta a outra) não ganha marca inline: vira "referência não
// posicionada" (citação) ou fica só na lista de numerais, sem invenção de posição.

import type { Annotations, Citation, NumberMark } from "./chat";

/** Marca aplicada a um trecho do texto; `none` é texto sem anotação. */
export type SegmentMark =
  | { kind: "none" }
  | { kind: "citation"; citation: Citation }
  | { kind: "number"; number: NumberMark };

/** Trecho consecutivo do `content`; `chunk` é o texto bruto (a exibição ainda passa por `plainText`). */
export interface Segment {
  /** Posição inicial em code points (inclusive). */
  start: number;
  /** Posição final em code points (exclusiva). */
  end: number;
  chunk: string;
  mark: SegmentMark;
}

export interface AnnotationLayout {
  /** Trechos em ordem; a concatenação de `chunk` é o `content` recebido. */
  segments: Segment[];
  /** Citações sem posição utilizável: aparecem no cartão como "referência não posicionada". */
  unplacedCitations: Citation[];
  /** Numerais sem posição utilizável: continuam na lista de "não conferido", sem marca inline. */
  unplacedNumbers: NumberMark[];
}

/** Comprimento em code points (não em unidades UTF-16). */
export function codePointCount(text: string): number {
  let count = 0;
  for (const _ of text) count += 1;
  return count;
}

/** `true` quando `0 <= start < end <= length`, ambos inteiros (FR-023, Decision 12 F7). */
export function isValidRange(start: unknown, end: unknown, length: number): boolean {
  return (
    typeof start === "number" &&
    typeof end === "number" &&
    Number.isInteger(start) &&
    Number.isInteger(end) &&
    start >= 0 &&
    start < end &&
    end <= length
  );
}

/** Fatia `[start, end)` em code points; nunca parte um par substituto. Intervalo inválido devolve "". */
export function sliceCodePoints(text: string, start: number, end: number): string {
  const points = Array.from(text);
  if (!isValidRange(start, end, points.length)) return "";
  return points.slice(start, end).join("");
}

interface Candidate<T> {
  item: T;
  start: number;
  end: number;
}

/** Dois intervalos `[start, end)` se sobrepõem quando cada um começa antes de o outro terminar (adjacentes não). */
function overlaps(a: { start: number; end: number }, b: { start: number; end: number }): boolean {
  return a.start < b.end && b.start < a.end;
}

/**
 * Monta os trechos do texto com as marcas de citação e de numeral. Citações têm prioridade: um numeral que cairia dentro
 * de uma citação posicionada não ganha marca inline (continua na lista). Duas citações (ou dois numerais) que se
 * sobrepõem são ambos não posicionados, porque a posição certa é ambígua.
 */
export function layoutAnnotations(content: string, annotations: Annotations | null | undefined): AnnotationLayout {
  const points = Array.from(content);
  const length = points.length;
  const citations = annotations?.citations ?? [];
  const numbers = annotations?.numbers ?? [];

  const validCitations: Array<Candidate<Citation>> = [];
  const unplacedCitations: Citation[] = [];
  for (const citation of citations) {
    if (isValidRange(citation.start, citation.end, length)) {
      validCitations.push({ item: citation, start: citation.start, end: citation.end });
    } else {
      unplacedCitations.push(citation);
    }
  }
  const placedCitations = validCitations.filter(
    (candidate) => !validCitations.some((other) => other !== candidate && overlaps(candidate, other)),
  );
  for (const candidate of validCitations) {
    if (!placedCitations.includes(candidate)) unplacedCitations.push(candidate.item);
  }

  const validNumbers: Array<Candidate<NumberMark>> = [];
  const unplacedNumbers: NumberMark[] = [];
  for (const mark of numbers) {
    if (isValidRange(mark.start, mark.end, length)) {
      validNumbers.push({ item: mark, start: mark.start, end: mark.end });
    } else {
      unplacedNumbers.push(mark);
    }
  }
  const placedNumbers = validNumbers.filter(
    (candidate) =>
      !validNumbers.some((other) => other !== candidate && overlaps(candidate, other)) &&
      !placedCitations.some((other) => overlaps(candidate, other)),
  );
  for (const candidate of validNumbers) {
    if (!placedNumbers.includes(candidate)) unplacedNumbers.push(candidate.item);
  }

  const placed: Array<{ start: number; end: number; mark: SegmentMark }> = [
    ...placedCitations.map((c) => ({ start: c.start, end: c.end, mark: { kind: "citation", citation: c.item } as SegmentMark })),
    ...placedNumbers.map((c) => ({ start: c.start, end: c.end, mark: { kind: "number", number: c.item } as SegmentMark })),
  ].sort((a, b) => a.start - b.start);

  const segments: Segment[] = [];
  let cursor = 0;
  for (const entry of placed) {
    if (entry.start > cursor) {
      segments.push({ start: cursor, end: entry.start, chunk: points.slice(cursor, entry.start).join(""), mark: { kind: "none" } });
    }
    segments.push({ start: entry.start, end: entry.end, chunk: points.slice(entry.start, entry.end).join(""), mark: entry.mark });
    cursor = entry.end;
  }
  if (cursor < length) {
    segments.push({ start: cursor, end: length, chunk: points.slice(cursor).join(""), mark: { kind: "none" } });
  }
  return { segments, unplacedCitations, unplacedNumbers };
}

/** Um cartão por `ref`, na ordem da primeira aparição (posicionada ou não); `placed` diz se alguma marca inline a aponta. */
export interface CitationGroup {
  ref: number;
  citation: Citation;
  placed: boolean;
}

/** Agrupa as citações por `ref`: o cartão mostra o trecho uma só vez, mesmo que o texto o cite várias vezes. */
export function groupCitations(layout: AnnotationLayout, annotations: Annotations | null | undefined): CitationGroup[] {
  const placedRefs = new Set<number>();
  for (const segment of layout.segments) {
    if (segment.mark.kind === "citation") placedRefs.add(segment.mark.citation.ref);
  }
  const groups = new Map<number, CitationGroup>();
  for (const citation of annotations?.citations ?? []) {
    const current = groups.get(citation.ref);
    if (current === undefined) {
      groups.set(citation.ref, { ref: citation.ref, citation, placed: placedRefs.has(citation.ref) });
    } else if (!current.citation.passage && citation.passage) {
      current.citation = citation;
    }
  }
  return Array.from(groups.values());
}
