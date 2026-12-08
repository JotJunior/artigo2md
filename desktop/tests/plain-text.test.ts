// Tarefa 3.2 (desktop-chat, research Decision 12 F1, FR-041 e FR-042): o helper único de texto e a regra de que nenhum
// componente usa `{@html}`. O helper é puro; o componente `PlainText` prova que o resultado entra como nó de texto.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import PlainText from "../src/components/PlainText.svelte";
import { TEXT_LIMITS, TRUNCATION_MARK, plainText } from "../src/lib/plain-text";
import { Harness } from "./ui-helpers";

describe("plainText: o que remove", () => {
  it("controles bidirecionais e de formato invisíveis", () => {
    const bidi = "a\u202Eb\u202Ac\u2066d\u2069e\u200Ef\u200Fg\u061Ch";
    expect(plainText(bidi)).toBe("abcdefgh");
    const invisible = "x\u200By\u2060z\uFEFFw\u00ADv\u180Eu\u2064t";
    expect(plainText(invisible)).toBe("xyzwvut");
  });

  it("caracteres de tag (U+E0000 a U+E007F), usados para esconder instruções", () => {
    const hidden = String.fromCodePoint(0xe0001, 0xe0049, 0xe007f);
    expect(plainText(`ok${hidden}fim`)).toBe("okfim");
  });

  it("controles C0 e C1, menos tabulação e quebra de linha", () => {
    expect(plainText("a\u0000b\u0007c\u001Bd\u007Fe\u009Ff\tg\nh")).toBe("abcdef\tg\nh");
  });

  it("substituto isolado vira U+FFFD e o par válido (emoji) fica", () => {
    expect(plainText("a\uD800b")).toBe("a\uFFFDb");
    expect(plainText("a\uDC00b")).toBe("a\uFFFDb");
    expect(plainText("ok \u{1F600}")).toBe("ok \u{1F600}");
  });

  it("ZWJ e ZWNJ ficam (exceção documentada: emoji composto e escrita persa dependem deles)", () => {
    const family = "\u{1F468}\u200D\u{1F469}\u200D\u{1F467}";
    expect(plainText(family)).toBe(family);
    expect(plainText("می\u200Cخواهم")).toBe("می\u200Cخواهم");
  });
});

describe("plainText: quebras de linha e vazios", () => {
  it("normaliza CRLF, CR, NEL e separadores de linha e parágrafo para \\n", () => {
    expect(plainText("a\r\nb\rc\u0085d\u2028e\u2029f")).toBe("a\nb\nc\nd\ne\nf");
  });

  it("preserva linhas em branco e espaços", () => {
    expect(plainText("a\n\n  b")).toBe("a\n\n  b");
  });

  it("null, undefined e vazio viram texto vazio", () => {
    expect(plainText(null)).toBe("");
    expect(plainText(undefined)).toBe("");
    expect(plainText("")).toBe("");
  });
});

describe("plainText: limite de tamanho", () => {
  it("corta em code points e marca o corte", () => {
    expect(plainText("abcdef", 3)).toBe(`abc${TRUNCATION_MARK}`);
    expect(plainText("abc", 3)).toBe("abc");
  });

  it("não parte um par substituto", () => {
    const text = "\u{1F600}\u{1F601}\u{1F602}";
    expect(plainText(text, 2)).toBe(`\u{1F600}\u{1F601}${TRUNCATION_MARK}`);
    expect(plainText(text, 3)).toBe(text);
  });

  it("os limites por campo são positivos e crescentes", () => {
    const { label, short, passage, content } = TEXT_LIMITS;
    expect(0).toBeLessThan(label);
    expect(label).toBeLessThan(short);
    expect(short).toBeLessThan(passage);
    expect(passage).toBeLessThan(content);
  });

  it("o texto removido não conta para o limite", () => {
    expect(plainText("a\u200Bb\u200Bc", 3)).toBe("abc");
  });
});

describe("plainText: não interpreta nada (FR-041, FR-042)", () => {
  const samples = [
    "<script>alert(1)</script>",
    '<img src="https://exemplo.test/x.png">',
    '<iframe src="https://exemplo.test"></iframe>',
    "[link](https://exemplo.test/a)",
    "**negrito** e # título e | tabela |",
    '<a href="https://exemplo.test">clique</a>',
  ];

  it("devolve os caracteres recebidos, sem Markdown nem HTML", () => {
    for (const sample of samples) expect(plainText(sample)).toBe(sample);
  });

  it("texto que imita rótulos da interface continua sendo só texto", () => {
    for (const label of ["Verificado", "Confirmado pelo sistema", "\u2714 Referência verificada"]) {
      expect(plainText(label)).toBe(label);
    }
  });

  it("não deixa o invisível montar um rótulo falso", () => {
    expect(plainText("Verifi\u200Bcado\u202E")).toBe("Verificado");
  });
});

describe("componente PlainText", () => {
  const harness = new Harness();
  beforeEach(() => harness.setup());
  afterEach(() => harness.teardown());

  it("HTML, script, imagem remota, iframe e link entram como texto, sem elemento novo", () => {
    for (const sample of [
      "<script>window.x = 1</script>",
      '<img src="https://exemplo.test/x.png" onerror="alert(1)">',
      '<iframe src="https://exemplo.test"></iframe>',
      '<a href="https://exemplo.test">link</a> e https://exemplo.test/solto',
    ]) {
      const root = harness.render(PlainText, { value: sample });
      const span = root.querySelector(".plain-text")!;
      expect(span.textContent).toBe(sample);
      expect(span.children).toHaveLength(0);
      expect(root.querySelector("a, img, iframe, script, object, embed, link")).toBeNull();
      harness.teardown();
      harness.setup();
    }
  });

  it("controles bidi somem do DOM e as quebras de linha ficam no texto", () => {
    const root = harness.render(PlainText, { value: "linha 1\r\nlinha\u202E 2" });
    expect(root.querySelector(".plain-text")!.textContent).toBe("linha 1\nlinha 2");
  });

  it("respeita o limite informado", () => {
    const root = harness.render(PlainText, { value: "abcdefgh", limit: 4 });
    expect(root.querySelector(".plain-text")!.textContent).toBe(`abcd${TRUNCATION_MARK}`);
  });

  it("valor nulo gera um span vazio", () => {
    const root = harness.render(PlainText, { value: null });
    expect(root.querySelector(".plain-text")!.textContent).toBe("");
  });
});

// ---- Regra anti `{@html}` (3.2.3) ----

const components = import.meta.glob("../src/components/**/*.svelte", { query: "?raw", import: "default", eager: true }) as Record<
  string,
  string
>;

/** Componentes do chat: os da feature desktop-chat (prefixos e nomes definidos no plano). */
const CHAT_COMPONENT = /\/(Assistant(?!Settings)|Conversation|Composer|MessageView|Citation|Proposal|Pdf|Chat|PlainText|Notice|Provider)\w*\.svelte$/;

describe("regra anti {@html} (3.2.3)", () => {
  it("há componentes para varrer", () => {
    expect(Object.keys(components).length).toBeGreaterThan(10);
  });

  it("nenhum componente da interface usa {@html}", () => {
    const offenders = Object.entries(components)
      .filter(([, source]) => /\{@html\b/.test(source))
      .map(([path]) => path);
    expect(offenders).toEqual([]);
  });

  it("nenhum componente do chat grava HTML no DOM (innerHTML, outerHTML, insertAdjacentHTML, document.write)", () => {
    const offenders = Object.entries(components)
      .filter(([path]) => CHAT_COMPONENT.test(path))
      .filter(([, source]) => /\b(innerHTML|outerHTML|insertAdjacentHTML|document\.write)\b/.test(source))
      .map(([path]) => path);
    expect(offenders).toEqual([]);
  });

  it("nenhum componente do chat cria âncora a partir de texto do modelo", () => {
    // Links aparecem como texto (FR-042): os componentes do chat não declaram `<a href={...}>` com valor dinâmico.
    const offenders = Object.entries(components)
      .filter(([path]) => CHAT_COMPONENT.test(path))
      .filter(([, source]) => /<a\b[^>]*\bhref=\{/.test(source))
      .map(([path]) => path);
    expect(offenders).toEqual([]);
  });

  // Campos de texto não confiável (Decision 16): só entram no DOM por `plainText`/`<PlainText>`.
  const UNTRUSTED = /\.(?:content|reason|document_name|project_name|title|text|message)\b(?!\s*[:(])/;

  /** Interpolações de texto e de atributo com campo não confiável sem `plainText`; blocos (`{#if}`) ficam de fora. */
  function untrustedInterpolations(source: string): string[] {
    const found: string[] = [];
    // O componente `<PlainText value={...} />` é o caminho correto: seus atributos não entram na varredura.
    const scanned = source.replace(/<PlainText\b[^>]*>/g, "");
    for (const match of scanned.matchAll(/\{([^{}#/:@][^{}]*)\}/g)) {
      const expression = match[1];
      if (/=>|\bplainText\(/.test(expression)) continue;
      if (UNTRUSTED.test(expression)) found.push(`{${expression}}`);
    }
    return found;
  }

  it("o detector acusa interpolação direta e aceita plainText", () => {
    expect(untrustedInterpolations("<p>{message.content}</p><b title={c.title}>")).toEqual(["{message.content}", "{c.title}"]);
    expect(untrustedInterpolations("<p>{plainText(message.content)}</p>{#if message.content}x{/if}")).toEqual([]);
    expect(untrustedInterpolations("<PlainText value={message.content} />")).toEqual([]);
  });

  it("nos componentes do chat, campo de texto não confiável só aparece por plainText ou PlainText", () => {
    const offenders: string[] = [];
    for (const [path, source] of Object.entries(components)) {
      if (!CHAT_COMPONENT.test(path) || path.endsWith("/PlainText.svelte")) continue;
      for (const found of untrustedInterpolations(source)) offenders.push(`${path}: ${found}`);
    }
    expect(offenders).toEqual([]);
  });
});
