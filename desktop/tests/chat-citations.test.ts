// Tarefa 4.1.3 (desktop-chat): corte por code points e validação de offsets das anotações (FR-023, FR-029; research
// Decision 12 F7). Funções puras; nenhum IPC nem rede.

import { describe, expect, it } from "vitest";
import type { Citation, NumberMark } from "../src/lib/chat";
import { codePointCount, groupCitations, isValidRange, layoutAnnotations, sliceCodePoints } from "../src/lib/citations";

function citation(ref: number, start: number, end: number, status = "verified"): Citation {
  return { ref, start, end, status, passage: status === "verified" ? ({ ref } as Citation["passage"]) : null };
}

function numeral(start: number, end: number, text = "42", status = "unverified"): NumberMark {
  return { start, end, text, status };
}

const joined = (content: string, layout: ReturnType<typeof layoutAnnotations>): string => layout.segments.map((s) => s.chunk).join("");

describe("sliceCodePoints", () => {
  it("corta por code points, não por unidades UTF-16", () => {
    const text = "a😀b𝒳c";
    expect(codePointCount(text)).toBe(5);
    expect(sliceCodePoints(text, 1, 2)).toBe("😀");
    expect(sliceCodePoints(text, 3, 4)).toBe("𝒳");
    expect(sliceCodePoints(text, 0, 5)).toBe(text);
  });

  it("devolve vazio para intervalo inválido, sem lançar", () => {
    expect(sliceCodePoints("abc", 2, 2)).toBe("");
    expect(sliceCodePoints("abc", 2, 1)).toBe("");
    expect(sliceCodePoints("abc", -1, 2)).toBe("");
    expect(sliceCodePoints("abc", 1, 4)).toBe("");
  });
});

describe("isValidRange", () => {
  it("aceita só 0 <= start < end <= len com inteiros", () => {
    expect(isValidRange(0, 1, 1)).toBe(true);
    expect(isValidRange(0, 0, 5)).toBe(false);
    expect(isValidRange(3, 2, 5)).toBe(false);
    expect(isValidRange(-1, 2, 5)).toBe(false);
    expect(isValidRange(0, 6, 5)).toBe(false);
    expect(isValidRange(0.5, 2, 5)).toBe(false);
    expect(isValidRange(Number.NaN, 2, 5)).toBe(false);
    expect(isValidRange("0", 2, 5)).toBe(false);
    expect(isValidRange(undefined, 2, 5)).toBe(false);
  });
});

describe("layoutAnnotations: texto preservado", () => {
  it("sem anotações devolve um único trecho com o texto inteiro", () => {
    const layout = layoutAnnotations("olá mundo", null);
    expect(layout.segments).toHaveLength(1);
    expect(layout.segments[0].mark.kind).toBe("none");
    expect(joined("olá mundo", layout)).toBe("olá mundo");
    expect(layout.unplacedCitations).toEqual([]);
    expect(layout.unplacedNumbers).toEqual([]);
  });

  it("texto vazio não gera trechos", () => {
    expect(layoutAnnotations("", { citations: [citation(1, 0, 1)] }).segments).toEqual([]);
  });

  it("a concatenação dos trechos é exatamente o content, mesmo com emoji e pares substitutos", () => {
    const content = "Veja 😀[3] e 𝒳 o valor 42 aqui.";
    const start = codePointCount("Veja 😀");
    const layout = layoutAnnotations(content, {
      citations: [citation(3, start, start + 3)],
      numbers: [numeral(codePointCount("Veja 😀[3] e 𝒳 o valor "), codePointCount("Veja 😀[3] e 𝒳 o valor 42"))],
    });
    expect(joined(content, layout)).toBe(content);
    const marks = layout.segments.filter((s) => s.mark.kind !== "none");
    expect(marks.map((s) => s.chunk)).toEqual(["[3]", "42"]);
    expect(marks.map((s) => s.mark.kind)).toEqual(["citation", "number"]);
  });
});

describe("layoutAnnotations: offsets em code points", () => {
  it("a posição conta emoji como um code point", () => {
    // "😀😀ab": offsets 2..4 cobrem "ab" (em UTF-16 seria 4..6).
    const layout = layoutAnnotations("😀😀ab", { citations: [citation(1, 2, 4)] });
    expect(layout.segments.map((s) => s.chunk)).toEqual(["😀😀", "ab"]);
    expect(layout.segments[1].mark.kind).toBe("citation");
    expect(layout.segments[0].start).toBe(0);
    expect(layout.segments[1].end).toBe(4);
  });

  it("citação que cobre um emoji inteiro não parte o par substituto", () => {
    const layout = layoutAnnotations("a😀b", { citations: [citation(2, 1, 2)] });
    expect(layout.segments.map((s) => s.chunk)).toEqual(["a", "😀", "b"]);
  });

  it("citações adjacentes (end == start seguinte) são ambas posicionadas", () => {
    const layout = layoutAnnotations("[1][2]", { citations: [citation(1, 0, 3), citation(2, 3, 6)] });
    expect(layout.unplacedCitations).toEqual([]);
    expect(layout.segments.map((s) => s.chunk)).toEqual(["[1]", "[2]"]);
    expect(layout.segments.every((s) => s.mark.kind === "citation")).toBe(true);
  });

  it("citações fora de ordem na lista saem em ordem de posição no texto", () => {
    const layout = layoutAnnotations("aa[2]bb[1]", { citations: [citation(1, 7, 10), citation(2, 2, 5)] });
    expect(layout.segments.map((s) => s.chunk)).toEqual(["aa", "[2]", "bb", "[1]"]);
  });

  it("a mesma ref citada duas vezes gera duas marcas e um só grupo de cartão", () => {
    const annotations = { citations: [citation(5, 0, 3), citation(5, 4, 7)] };
    const layout = layoutAnnotations("[5] [5]", annotations);
    expect(layout.segments.filter((s) => s.mark.kind === "citation")).toHaveLength(2);
    expect(groupCitations(layout, annotations)).toEqual([{ ref: 5, citation: annotations.citations[0], placed: true }]);
  });
});

describe("layoutAnnotations: offsets inválidos", () => {
  const content = "Texto [1] curto";

  it.each([
    ["start negativo", -1, 3],
    ["end além do tamanho", 0, 99],
    ["start igual a end", 4, 4],
    ["start maior que end", 8, 6],
    ["não inteiro", 0.5, 3],
    ["NaN", Number.NaN, 3],
  ])("%s vira referência não posicionada, sem marca inline", (_nome, start, end) => {
    const annotations = { citations: [citation(1, start, end)] };
    const layout = layoutAnnotations(content, annotations);
    expect(layout.unplacedCitations).toEqual([annotations.citations[0]]);
    expect(layout.segments).toHaveLength(1);
    expect(layout.segments[0].mark.kind).toBe("none");
    expect(joined(content, layout)).toBe(content);
    expect(groupCitations(layout, annotations)).toEqual([{ ref: 1, citation: annotations.citations[0], placed: false }]);
  });

  it("citações sobrepostas ficam ambas sem marca (posição ambígua), a válida vizinha permanece", () => {
    const a = citation(1, 0, 6);
    const b = citation(2, 4, 9);
    const c = citation(3, 10, 15);
    const layout = layoutAnnotations(content, { citations: [a, b, c] });
    expect(layout.unplacedCitations).toEqual(expect.arrayContaining([a, b]));
    expect(layout.unplacedCitations).toHaveLength(2);
    const placed = layout.segments.filter((s) => s.mark.kind === "citation");
    expect(placed.map((s) => s.chunk)).toEqual(["curto"]);
    expect(joined(content, layout)).toBe(content);
  });

  it("citação contida em outra é tratada como sobreposição", () => {
    const outer = citation(1, 0, 10);
    const inner = citation(2, 2, 4);
    const layout = layoutAnnotations(content, { citations: [outer, inner] });
    expect(layout.unplacedCitations).toHaveLength(2);
    expect(layout.segments).toHaveLength(1);
  });

  it("ref não posicionada ainda ganha cartão", () => {
    const annotations = { citations: [citation(9, 0, 99), citation(4, 0, 5)] };
    const layout = layoutAnnotations(content, annotations);
    const groups = groupCitations(layout, annotations);
    expect(groups.map((g) => [g.ref, g.placed])).toEqual([
      [9, false],
      [4, true],
    ]);
  });
});

describe("layoutAnnotations: numerais", () => {
  it("numeral válido ganha marca; inválido fica só na lista de não posicionados", () => {
    const content = "Total 42 e 7";
    const ok = numeral(6, 8);
    const bad = numeral(10, 99, "7", "passage_text_only");
    const layout = layoutAnnotations(content, { numbers: [ok, bad] });
    expect(layout.segments.filter((s) => s.mark.kind === "number").map((s) => s.chunk)).toEqual(["42"]);
    expect(layout.unplacedNumbers).toEqual([bad]);
  });

  it("numeral dentro de citação posicionada não ganha marca inline, e a citação permanece", () => {
    const content = "Veja [42] aqui";
    const layout = layoutAnnotations(content, { citations: [citation(42, 5, 9)], numbers: [numeral(6, 8)] });
    expect(layout.segments.filter((s) => s.mark.kind === "citation").map((s) => s.chunk)).toEqual(["[42]"]);
    expect(layout.segments.some((s) => s.mark.kind === "number")).toBe(false);
    expect(layout.unplacedNumbers).toHaveLength(1);
    expect(joined(content, layout)).toBe(content);
  });

  it("numerais sobrepostos ficam ambos sem marca", () => {
    const layout = layoutAnnotations("1234567", { numbers: [numeral(0, 4, "1234"), numeral(2, 6, "3456")] });
    expect(layout.unplacedNumbers).toHaveLength(2);
    expect(layout.segments.every((s) => s.mark.kind === "none")).toBe(true);
  });

  it("numeral dentro de citação inválida (não posicionada) continua com marca inline", () => {
    const layout = layoutAnnotations("valor 42", { citations: [citation(1, 0, 99)], numbers: [numeral(6, 8)] });
    expect(layout.segments.filter((s) => s.mark.kind === "number").map((s) => s.chunk)).toEqual(["42"]);
  });
});
