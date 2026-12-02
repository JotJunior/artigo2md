import { describe, expect, it } from "vitest";
import { codePointLength, codePointToUtf16, sliceByCodePoints } from "../src/lib/pagemap";

describe("offsets do mapa de páginas em code points (tarefa 6.2)", () => {
  const emoji = "a😀b😀c"; // 5 code points, 7 unidades UTF-16

  it("conta code points, não unidades UTF-16", () => {
    expect(codePointLength(emoji)).toBe(5);
    expect(emoji.length).toBe(7);
    expect(codePointLength("")).toBe(0);
  });

  it("converte offsets de code points para UTF-16 com emoji", () => {
    expect(codePointToUtf16(emoji, 0)).toBe(0);
    expect(codePointToUtf16(emoji, 1)).toBe(1);
    expect(codePointToUtf16(emoji, 2)).toBe(3);
    expect(codePointToUtf16(emoji, 5)).toBe(7);
  });

  it("fatia por code points; slice direto cortaria o emoji", () => {
    expect(sliceByCodePoints(emoji, 1, 2)).toBe("😀");
    expect(sliceByCodePoints(emoji, 2, 4)).toBe("b😀");
    expect(sliceByCodePoints(emoji, 0, 5)).toBe(emoji);
    expect(emoji.slice(1, 2)).not.toBe("😀");
  });

  it("caracteres combinados contam como code points separados", () => {
    const combined = "éx"; // e + acento agudo combinante + x
    expect(codePointLength(combined)).toBe(3);
    expect(sliceByCodePoints(combined, 0, 2)).toBe("é");
    expect(sliceByCodePoints(combined, 2, 3)).toBe("x");
  });

  it("intervalo vazio nos limites é válido", () => {
    expect(sliceByCodePoints(emoji, 0, 0)).toBe("");
    expect(sliceByCodePoints(emoji, 5, 5)).toBe("");
    expect(sliceByCodePoints("", 0, 0)).toBe("");
  });

  it("offsets fora do limite ou inválidos devolvem null", () => {
    expect(sliceByCodePoints(emoji, 0, 6)).toBeNull();
    expect(sliceByCodePoints(emoji, 6, 6)).toBeNull();
    expect(sliceByCodePoints(emoji, 3, 2)).toBeNull();
    expect(sliceByCodePoints(emoji, -1, 2)).toBeNull();
    expect(sliceByCodePoints(emoji, 0, 1.5)).toBeNull();
    expect(sliceByCodePoints(emoji, Number.NaN, 2)).toBeNull();
    expect(sliceByCodePoints(emoji, 0, Number.POSITIVE_INFINITY)).toBeNull();
    expect(sliceByCodePoints(emoji, 0, Number.MAX_SAFE_INTEGER + 1)).toBeNull();
    expect(codePointToUtf16(emoji, 6)).toBeNull();
    expect(codePointToUtf16(emoji, -1)).toBeNull();
  });
});
