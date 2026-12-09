// Tarefa 6.2.4 (desktop-chat): custo da conversa e de cada resposta (US3.3, US3.4, US3.6, US3.7; FR-020 a FR-022; SC-005;
// dec-064). O valor mostrado é só `computed_usd`; os demais estados ficam em contagens à parte. Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it } from "vitest";
import CostSummary from "../src/components/CostSummary.svelte";
import MessageView from "../src/components/MessageView.svelte";
import type { ConversationCost, Message, MessageCostSummary } from "../src/lib/chat";
import { conversationCostLines, messageCostText } from "../src/lib/chat-cost";
import { messages } from "../src/lib/messages";
import fixtures from "./fixtures/chat-contract.json";
import { Harness } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

const cost = (extra: Partial<ConversationCost> = {}): ConversationCost => ({
  computed_usd: "0",
  computed_messages: 0,
  local_zero_messages: 0,
  unknown_messages: 0,
  unavailable_messages: 0,
  ...extra,
});

const show = (value: ConversationCost): HTMLElement => h.render(CostSummary, { cost: value }).querySelector<HTMLElement>(".cost-summary")!;

describe("custo da conversa (SC-005)", () => {
  const cases: Array<[string, ConversationCost]> = [
    ["só calculadas", cost({ computed_usd: "0.0123", computed_messages: 3 })],
    ["calculadas e locais", cost({ computed_usd: "1.5", computed_messages: 2, local_zero_messages: 4 })],
    ["calculadas e desconhecidas", cost({ computed_usd: "0.2", computed_messages: 1, unknown_messages: 5 })],
    ["calculadas e indisponíveis", cost({ computed_usd: "0.2", computed_messages: 1, unavailable_messages: 2 })],
    ["todos os estados", cost({ computed_usd: "7.77", computed_messages: 7, local_zero_messages: 1, unknown_messages: 2, unavailable_messages: 3 })],
  ];

  it.each(cases)("%s: o valor é exatamente computed_usd e os demais estados ficam em contagens à parte", (_name, value) => {
    const root = show(value);
    const amounts = Array.from(root.querySelectorAll(".cost-summary-amount"));
    expect(amounts).toHaveLength(1);
    expect(amounts[0].textContent).toBe(`US$ ${value.computed_usd.replace(".", ",")}`);
    const lineOf = (kind: string) => root.querySelector<HTMLElement>(`.cost-summary-line[data-kind="${kind}"]`);
    expect(lineOf("computed")!.textContent).toContain(`${value.computed_messages} `);
    for (const [kind, count] of [
      ["local_zero", value.local_zero_messages],
      ["unknown", value.unknown_messages],
      ["unavailable", value.unavailable_messages],
    ] as const) {
      const line = lineOf(kind);
      if (count === 0) expect(line).toBeNull();
      else {
        expect(line!.textContent).toContain(`(${count} `);
        expect(line!.querySelector(".cost-summary-amount")).toBeNull();
        expect(line!.textContent).not.toMatch(/US\$/);
      }
    }
  });

  it("conversa só com Ollama diz 'local, sem custo' e nunca 'US$ 0,00 calculado'", () => {
    const root = show(cost({ computed_usd: "0", local_zero_messages: 3 }));
    expect(root.textContent).toContain("Local, sem custo");
    expect(root.textContent).not.toMatch(/US\$/);
    expect(root.textContent).not.toMatch(/0,00/);
    expect(root.querySelector(".cost-summary-amount")).toBeNull();
  });

  it("sem resposta com custo registrado, diz 'sem custo calculado' sem inventar valor", () => {
    const root = show(cost());
    expect(root.textContent).toContain(messages.chatCostNone);
    expect(root.textContent).not.toMatch(/US\$/);
  });

  it("linhas são calculadas só dos campos recebidos (sem somar estados)", () => {
    const lines = conversationCostLines(cost({ computed_usd: "2", computed_messages: 1, unknown_messages: 1, unavailable_messages: 1, local_zero_messages: 1 }));
    expect(lines.map((l) => l.kind)).toEqual(["computed", "local_zero", "unknown", "unavailable"]);
    expect(lines.filter((l) => l.amount !== null)).toHaveLength(1);
    expect(lines.find((l) => l.kind === "computed")!.amount).toBe("US$ 2");
  });
});

describe("custo de cada resposta (FR-021)", () => {
  const withCost = (summary: MessageCostSummary | null): Message => {
    const base = fixtures.assistantMessage as unknown as Message;
    return { ...base, annotations: null, notices: [], cost: summary };
  };
  const costText = (summary: MessageCostSummary | null): string | null =>
    h.render(MessageView, { message: withCost(summary) }).querySelector(".message-cost")?.textContent ?? null;

  it("computed mostra o valor da API", () => {
    expect(costText({ status: "computed", amount_usd: "0.0001", calls: [] })).toBe("US$ 0,0001");
  });

  it("local_zero é 'local, sem custo' e nunca um valor", () => {
    const text = costText({ status: "local_zero", amount_usd: "0", calls: [] })!;
    expect(text).toBe("local, sem custo");
    expect(text).not.toMatch(/US\$|0,00/);
  });

  it.each([
    ["unknown", "não está na tabela de preços"],
    ["unavailable", "não devolveu o uso completo de tokens"],
  ])("%s é 'não calculado' com o motivo, sem valor", (status, reason) => {
    const text = costText({ status, amount_usd: null, calls: [] })!;
    expect(text).toContain("Custo não calculado");
    expect(text).toContain(reason);
    expect(text).not.toMatch(/US\$/);
  });

  it("estado desconhecido para o app ou computed sem valor é 'não calculado', nunca um valor inventado", () => {
    expect(messageCostText({ status: "novo-estado", amount_usd: "5" })!.detail).toBe(messages.chatCostMessageOther);
    expect(messageCostText({ status: "computed", amount_usd: null })!.detail).toBe(messages.chatCostMessageOther);
    expect(messageCostText(null)).toBeNull();
    expect(messageCostText(undefined)).toBeNull();
  });

  it("sem custo (resposta ainda gerando) não mostra linha de custo", () => {
    expect(costText(null)).toBeNull();
  });
});

describe("sem teto, sugestão nem estimativa de custo (US3.7, FR-022)", () => {
  const sources = import.meta.glob("../src/components/{Composer,MessageList,ProviderBar,CostSummary}.svelte", {
    query: "?raw",
    import: "default",
    eager: true,
  }) as Record<string, string>;
  const compose = import.meta.glob("../src/lib/chat-compose.ts", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

  it("o campo de pergunta e a lista de mensagens não leem custo: o envio nunca é bloqueado por ele", () => {
    for (const [path, source] of Object.entries({ ...sources, ...compose })) {
      if (path.endsWith("CostSummary.svelte")) continue;
      expect(source, path).not.toMatch(/\bcost\b|\.cost\b|computed_usd/);
    }
  });

  it("nenhum texto do app fala em teto, limite, orçamento ou estimativa de custo", () => {
    const costTexts = Object.entries(messages)
      .filter(([key]) => /^chatCost/.test(key))
      .map(([, value]) => String(value));
    expect(costTexts.length).toBeGreaterThan(0);
    for (const text of costTexts) expect(text).not.toMatch(/teto|limite|orçamento|estimativa|estimad|previs/i);
  });

  it("um custo acumulado alto só é mostrado, sem aviso nem alerta", () => {
    const root = show(cost({ computed_usd: "99999.99", computed_messages: 1000 }));
    expect(root.textContent).toContain("US$ 99999,99");
    expect(root.querySelector("[role=alert], [role=status], button")).toBeNull();
  });
});
