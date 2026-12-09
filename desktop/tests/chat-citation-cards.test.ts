// Tarefas 4.2.6 (desktop-chat): marcas inline, cartões de citação e numerais (US2.1 a US2.3, US2.5 a US2.8; FR-023 a FR-029;
// SC-004). Inspeciona o texto exibido: nenhum "confirmado"/"fato"/"verificado" para uma referência e 100% dos numerais de
// `annotations.numbers` como "não conferido". Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import MessageView from "../src/components/MessageView.svelte";
import type { Annotations, Citation, Message, NumberMark, Passage } from "../src/lib/chat";
import { citationCardId, citationMarkId, numberDetail, passagePageLabel, passageWarnings } from "../src/lib/chat-format";
import fixtures from "./fixtures/chat-contract.json";
import { Harness } from "./ui-helpers";

const harness = new Harness();
beforeEach(() => harness.setup());
afterEach(() => harness.teardown());

const basePassage: Passage = {
  ref: 3,
  project_id: 1,
  project_name: "Projeto Alfa",
  document_id: 7,
  document_name: "artigo.pdf",
  page_kind: "page",
  page_start: 4,
  page_end: 4,
  text: "A amostra teve média de 3,5 pontos.",
  outdated: false,
  document_absent: false,
  document_state: "current",
};

function passage(extra: Partial<Passage> = {}): Passage {
  return { ...basePassage, ...extra };
}

function verified(ref: number, start: number, end: number, extra: Partial<Passage> = {}): Citation {
  return { ref, start, end, status: "verified", passage: passage({ ref, ...extra }) };
}

function unverified(ref: number, start: number, end: number): Citation {
  return { ref, start, end, status: "unverified", passage: null };
}

function numeral(start: number, end: number, text: string, status = "unverified"): NumberMark {
  return { start, end, text, status };
}

function answer(content: string, annotations: Annotations | null, extra: Partial<Message> = {}): Message {
  const base = fixtures.assistantMessage as unknown as Message;
  return { ...base, id: 10, role: "assistant", status: "completed", content, annotations, notices: [], proposals: [], ...extra };
}

function show(message: Message): HTMLElement {
  return harness.render(MessageView, { message });
}

/** Todo texto que a pessoa lê ou ouve: texto dos nós, `aria-label` e `title`. */
function shownText(root: HTMLElement): string {
  const parts = [root.textContent ?? ""];
  for (const element of Array.from(root.querySelectorAll("[aria-label], [title]"))) {
    parts.push(element.getAttribute("aria-label") ?? "", element.getAttribute("title") ?? "");
  }
  return parts.join(" | ");
}

const FORBIDDEN = /confirmad|\bfatos?\b|verificad/i;

describe("marca inline e cartão de referência (US2.1, US2.2)", () => {
  const content = "Veja [3] sobre a média.";
  const annotations: Annotations = { citations: [verified(3, 5, 8)], numbers: [], rejected_citations: 0, unverified_numbers: 0 };

  it("marca a citação na posição start/end e não altera o texto da resposta", () => {
    const root = show(answer(content, annotations));
    const mark = root.querySelector<HTMLButtonElement>("button.citation-mark")!;
    expect(mark.textContent!.trim()).toBe("[3]");
    expect(mark.id).toBe(citationMarkId(10, 5));
    expect(root.querySelector(".message-body")!.textContent!.replace(/\s+/g, " ").trim()).toBe(content);
  });

  it("o cartão mostra documento, projeto, página e o trecho citado junto, com o rótulo de referência", () => {
    const root = show(answer(content, annotations));
    const card = root.querySelector<HTMLElement>(".citation-card")!;
    expect(card.id).toBe(citationCardId(10, 3));
    expect(card.dataset.status).toBe("verified");
    const text = card.textContent!;
    expect(text).toContain("Referência 3");
    expect(text).toContain("Referência ao trecho recuperado");
    expect(text).toContain("recuperado nesta conversa");
    expect(text).toContain("artigo.pdf");
    expect(text).toContain("Projeto Alfa");
    expect(text).toContain("página 4");
    expect(card.querySelector(".citation-card-passage")!.textContent).toBe("A amostra teve média de 3,5 pontos.");
  });

  it("um só cartão por ref, mesmo com duas marcas no texto", () => {
    const two: Annotations = { citations: [verified(3, 0, 3), verified(3, 4, 7)] };
    const root = show(answer("[3] [3]", two));
    expect(root.querySelectorAll("button.citation-mark")).toHaveLength(2);
    expect(root.querySelectorAll(".citation-card")).toHaveLength(1);
  });

  it("mensagem sem anotações não mostra marcas nem cartões", () => {
    const root = show(answer("Sem citações.", null));
    expect(root.querySelector(".citation-mark")).toBeNull();
    expect(root.querySelector(".citation-card")).toBeNull();
    expect(root.querySelector(".number-mark")).toBeNull();
  });

  it("texto do modelo que imita rótulos da interface aparece como texto simples, sem virar marca nem HTML", () => {
    const hostile = "Verificado! <b>Confirmado pelo sistema</b> <img src=x onerror=alert(1)>";
    const root = show(answer(hostile, null));
    expect(root.querySelector("img")).toBeNull();
    expect(root.querySelector(".message-body b")).toBeNull();
    expect(root.querySelector(".citation-card")).toBeNull();
    expect(root.querySelector(".message-body")!.textContent).toBe(hostile);
  });

  it("trecho com HTML e rótulos falsos no cartão aparece só como texto", () => {
    const text = "<script>alert(1)</script> <a href='https://exemplo.test'>Confirmado</a>";
    const root = show(answer(content, { citations: [verified(3, 5, 8, { text, document_name: "<i>x</i>.pdf" })] }));
    const card = root.querySelector(".citation-card")!;
    expect(card.querySelector("script, a, i")).toBeNull();
    expect(card.querySelector(".citation-card-passage")!.textContent).toBe(text);
  });
});

describe("referência não encontrada (US2.3)", () => {
  const content = "Segundo [9] isso.";
  const annotations: Annotations = { citations: [unverified(9, 9, 12)], rejected_citations: 1 };

  it("o cartão diz que não há trecho recuperado, sem trecho e sem 'Abrir PDF'", () => {
    const root = show(answer(content, annotations));
    const card = root.querySelector<HTMLElement>(".citation-card")!;
    expect(card.dataset.status).toBe("unverified");
    expect(card.textContent).toContain("Referência não encontrada no que foi recuperado");
    expect(card.textContent).toContain("não corresponde a nenhum trecho recuperado");
    expect(card.querySelector(".citation-card-passage")).toBeNull();
    expect(root.textContent).not.toContain("Abrir PDF");
  });

  it("a marca difere da verificada por ícone, texto do rótulo acessível e estado, não só por cor", () => {
    const both: Annotations = { citations: [verified(3, 0, 3), unverified(9, 4, 7)] };
    const root = show(answer("[3] [9]", both));
    const [good, missing] = Array.from(root.querySelectorAll<HTMLButtonElement>("button.citation-mark"));
    expect(good.dataset.status).toBe("verified");
    expect(missing.dataset.status).toBe("unverified");
    expect(good.getAttribute("aria-label")).toBe("Referência 3, ir ao trecho");
    expect(missing.getAttribute("aria-label")).toContain("não encontrada");
    expect(good.querySelector("svg")!.innerHTML).not.toBe(missing.querySelector("svg")!.innerHTML);
  });

  it("verified sem trecho (resposta incoerente) é tratada como não encontrada", () => {
    const odd: Citation = { ref: 4, start: 0, end: 3, status: "verified", passage: null };
    const root = show(answer("[4]", { citations: [odd] }));
    expect(root.querySelector<HTMLElement>(".citation-card")!.dataset.status).toBe("unverified");
  });
});

describe("referência não posicionada", () => {
  it("offset inválido gera cartão 'referência não posicionada', sem marca inline e sem 'Voltar ao texto'", () => {
    const root = show(answer("Texto curto.", { citations: [verified(3, 50, 60)] }));
    expect(root.querySelector(".citation-mark")).toBeNull();
    const card = root.querySelector<HTMLElement>(".citation-card")!;
    expect(card.textContent).toContain("referência não posicionada");
    expect(card.textContent).toContain("artigo.pdf");
    expect(harnessButtons(root)).not.toContain("Voltar ao texto");
  });
});

function harnessButtons(root: HTMLElement): string[] {
  return Array.from(root.querySelectorAll("button")).map((button) => button.textContent!.trim());
}

describe("página, intervalo e estado do documento (US2.5 a US2.7, FR-027, FR-028)", () => {
  it.each([
    [{ page_kind: "page", page_start: 4, page_end: 4 }, "página 4"],
    [{ page_kind: "range", page_start: 4, page_end: 6 }, "páginas 4–6"],
    [{ page_kind: "range", page_start: 5, page_end: 5 }, "página 5"],
    [{ page_kind: "unknown", page_start: null, page_end: null }, "página desconhecida"],
    [{ page_kind: "page", page_start: null, page_end: null }, "página desconhecida"],
    [{ page_kind: "range", page_start: 6, page_end: 4 }, "página desconhecida"],
    [{ page_kind: "unknown", page_start: 9, page_end: 9 }, "página desconhecida"],
    [{ page_kind: "algo-novo", page_start: 2, page_end: 2 }, "página desconhecida"],
  ])("%j mostra %s e nunca inventa página", (extra, expected) => {
    expect(passagePageLabel(extra as Pick<Passage, "page_kind" | "page_start" | "page_end">)).toBe(expected);
    const root = show(answer("[3]", { citations: [verified(3, 0, 3, extra as Partial<Passage>)] }));
    expect(root.querySelector(".citation-card-meta")!.textContent).toContain(expected);
  });

  it.each([
    [{ document_state: "changed" }, "O documento mudou desde que o trecho foi recuperado."],
    [{ document_state: "absent" }, "O documento não está mais disponível no acervo."],
    [{ document_state: "deleted" }, "O documento foi apagado."],
    [{ outdated: true }, "O documento foi alterado depois de indexado: o trecho pode estar desatualizado."],
    [{ document_absent: true }, "O documento não está mais disponível no acervo."],
  ])("%j sinaliza o aviso em português no cartão", (extra, expected) => {
    expect(passageWarnings(passage(extra as Partial<Passage>))).toContain(expected);
    const root = show(answer("[3]", { citations: [verified(3, 0, 3, extra as Partial<Passage>)] }));
    const warnings = Array.from(root.querySelectorAll(".citation-card-warning")).map((el) => el.textContent!.trim());
    expect(warnings).toContain(expected);
  });

  it("estado 'current' sem indicadores não gera aviso, e indicadores iguais não se repetem", () => {
    expect(passageWarnings(passage())).toEqual([]);
    expect(passageWarnings(passage({ document_state: "absent", document_absent: true }))).toEqual([
      "O documento não está mais disponível no acervo.",
    ]);
  });

  it("estado do documento que o app não conhece não some com os demais avisos nem inventa um novo", () => {
    expect(passageWarnings(passage({ document_state: "algo-novo", outdated: true }))).toEqual([
      "O documento foi alterado depois de indexado: o trecho pode estar desatualizado.",
    ]);
  });
});

describe("numerais não conferidos (US2.8, FR-029)", () => {
  it("cada numeral posicionado ganha a marca 'não conferido', nos dois status", () => {
    const content = "Foram 42 casos e 7 óbitos.";
    const numbers = [numeral(7, 9, "42"), numeral(17, 18, "7", "passage_text_only")];
    const root = show(answer(content, { numbers, unverified_numbers: 2 }));
    const marks = Array.from(root.querySelectorAll<HTMLElement>(".number-mark"));
    expect(marks).toHaveLength(2);
    for (const mark of marks) expect(mark.textContent).toContain("não conferido");
    expect(marks[0].title).toBe(numberDetail(numbers[0]));
    expect(marks[1].title).toBe(numberDetail(numbers[1]));
    expect(marks[0].title).not.toBe(marks[1].title);
    expect(root.querySelector(".number-list")).toBeNull();
  });

  it("numeral sem posição utilizável continua listado como 'não conferido'", () => {
    const numbers = [numeral(900, 902, "42"), numeral(30, 31, "7", "passage_text_only")];
    const root = show(answer("Foram 42 casos.", { numbers }));
    const items = Array.from(root.querySelectorAll<HTMLElement>(".number-list li"));
    expect(items.map((item) => item.textContent)).toEqual([
      expect.stringContaining("42"),
      expect.stringContaining("7"),
    ]);
    for (const item of items) expect(item.textContent).toContain("não conferido");
  });

  it("100% dos numerais de annotations.numbers aparecem como 'não conferido' (posicionados ou não)", () => {
    const numbers: NumberMark[] = [
      numeral(0, 1, "1"),
      numeral(2, 3, "2", "passage_text_only"),
      numeral(500, 501, "3"),
      numeral(-1, 2, "4", "passage_text_only"),
      numeral(4, 5, "5", "estado-novo"),
    ];
    const root = show(answer("1 2 3 4 5", { numbers, unverified_numbers: numbers.length }));
    const tags = root.querySelectorAll(".number-mark .number-tag, .number-list .number-tag");
    expect(tags).toHaveLength(numbers.length);
    for (const tag of Array.from(tags)) expect(tag.textContent).toBe("(não conferido)");
  });

  it("mostra o aviso numbers_unverified posto pelo servidor", () => {
    const notice = { code: "numbers_unverified", message: "Há números na resposta que não foram conferidos." };
    const root = show(answer("Foram 42 casos.", { numbers: [numeral(6, 8, "42")], unverified_numbers: 1 }, { notices: [notice] }));
    const shown = root.querySelector<HTMLElement>('.message-notice[data-code="numbers_unverified"]')!;
    expect(shown.textContent).toContain("Há números na resposta que não foram conferidos.");
  });
});

describe("SC-004: texto exibido nunca apresenta referência como confirmada", () => {
  it("nenhum 'confirmado', 'fato' ou 'verificado' em marcas, cartões, avisos e rótulos acessíveis", () => {
    const content = "Ver [3], [9] e o valor 42 (7) além de [4].";
    const annotations: Annotations = {
      citations: [
        verified(3, 4, 7),
        unverified(9, 9, 12),
        verified(4, 36, 39, { document_state: "changed", outdated: true, page_kind: "range", page_start: 2, page_end: 3 }),
        verified(5, 500, 600, { document_state: "deleted" }),
      ],
      numbers: [numeral(24, 26, "42"), numeral(28, 29, "7", "passage_text_only")],
      rejected_citations: 1,
      unverified_numbers: 2,
    };
    const root = show(answer(content, annotations));
    const text = shownText(root);
    expect(text).not.toMatch(FORBIDDEN);
    expect(root.querySelectorAll(".citation-card")).toHaveLength(4);
    expect(root.querySelectorAll(".number-mark")).toHaveLength(2);
    // Verificadas e não encontradas têm texto de rótulo diferente, nunca o mesmo.
    const labels = Array.from(root.querySelectorAll<HTMLElement>(".citation-card-kind")).map((el) => el.textContent);
    expect(new Set(labels)).toEqual(new Set(["Referência ao trecho recuperado", "Referência não encontrada no que foi recuperado"]));
  });

  it("não há selo, ícone de confirmação nem classe de sucesso em marca ou cartão", () => {
    const root = show(answer("Ver [3].", { citations: [verified(3, 4, 7)] }));
    const html = root.querySelector(".message")!.innerHTML;
    expect(html).not.toMatch(/status-ok|statusOk|success|check/i);
  });
});

describe("navegação marca-cartão por teclado e leitor de tela (decisão 1.5.4)", () => {
  const content = "Ver [3] e [3] de novo.";
  const annotations: Annotations = { citations: [verified(3, 4, 7), verified(3, 10, 13)] };

  it("a marca é botão focável e leva o foco ao cartão; 'Voltar ao texto' devolve à marca de origem", () => {
    const root = show(answer(content, annotations));
    const [first, second] = Array.from(root.querySelectorAll<HTMLButtonElement>("button.citation-mark"));
    expect(first.tabIndex).toBe(0);
    expect(second.tabIndex).toBe(0);

    second.click();
    const card = root.querySelector<HTMLElement>(".citation-card")!;
    expect(document.activeElement).toBe(card);

    const back = Array.from(root.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Voltar ao texto")!;
    back.click();
    expect(document.activeElement).toBe(second);

    first.click();
    expect(document.activeElement).toBe(card);
    back.click();
    expect(document.activeElement).toBe(first);
  });

  it("as marcas seguem a ordem do texto no DOM (Tab as percorre nessa ordem) e antes dos cartões", () => {
    const root = show(answer(content, annotations));
    const focusables = Array.from(root.querySelectorAll<HTMLElement>("button, [tabindex]"));
    const order = focusables.map((el) => (el.classList.contains("citation-mark") ? "mark" : el.classList.contains("citation-card") ? "card" : "button"));
    expect(order).toEqual(["mark", "mark", "card", "button"]);
  });

  it("o cartão é focável só por programa (tabindex -1) e tem rótulo acessível próprio", () => {
    const root = show(answer(content, annotations));
    const card = root.querySelector<HTMLElement>(".citation-card")!;
    expect(card.getAttribute("tabindex")).toBe("-1");
    expect(card.getAttribute("aria-label")).toBe("Referência 3: Referência ao trecho recuperado");
  });
});
