// Tarefa 6.1 (desktop-sharing): formulário de emissão de token (FR-018, FR-019, FR-023, US1-1, US1-3, US1-8). Regras de
// entrada (rótulo, validade, teto) e o componente `TokenIssueForm`. Nenhum IPC real: a emissão é uma função falsa.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import TokenIssueForm from "../src/components/TokenIssueForm.svelte";
import { messages } from "../src/lib/messages";
import { checkCostCap, checkExpiry, checkLabel, formatUtcOffset, timeZoneNote, uniqueProjectIds } from "../src/lib/token-input";
import { issueRefusal } from "../src/lib/token-errors";
import type { AppError, GatewayToken, IssuedToken, IssueTokenInput, ProjectSummary } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

// Valor falso montado em partes (não é credencial; evita falso positivo do scanner de segredos).
const ISSUED_VALUE = ["a2m_gw", "valor", "de", "teste"].join("_");

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const NOW = new Date(2026, 11, 10, 12, 0, 0);

function project(id: number, name: string, status = "active"): ProjectSummary {
  return { id, name, status, createdAt: "2026-12-01T00:00:00Z", updatedAt: "2026-12-01T00:00:00Z" };
}

function gatewayToken(over: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id: 7,
    label: "Revisor",
    project_ids: [1],
    expires_at: "2026-12-31T00:00:00+00:00",
    cost_cap_usd: "5.250000",
    state: "active",
    computed_usd: "0",
    unpriced_responses: 0,
    unpriced_limit: 50,
    local_zero_responses: 0,
    blocked_reason: null,
    created_at: "2026-12-10T12:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...over,
  };
}

function apiError(code: string, message: string, status = 422): AppError {
  return { code: "apiError", detail: null, api: { status, code, message } };
}

describe("regras de entrada (6.1.1, 6.1.4)", () => {
  it("rótulo: aparado, de 1 a 200 caracteres, sem controle", () => {
    expect(checkLabel("  Revisor externo  ")).toEqual({ ok: true, value: "Revisor externo" });
    expect(checkLabel("   ")).toEqual({ ok: false, problem: "empty" });
    expect(checkLabel("a".repeat(200)).ok).toBe(true);
    expect(checkLabel("a".repeat(201))).toEqual({ ok: false, problem: "length" });
    expect(checkLabel("com\ncontrole")).toEqual({ ok: false, problem: "control" });
    // 200 pontos de código fora do plano básico contam como 200.
    expect(checkLabel("😀".repeat(200)).ok).toBe(true);
  });

  it("teto: vírgula ou ponto viram ponto como TEXTO, sem conversão numérica", () => {
    expect(checkCostCap("5")).toEqual({ ok: true, value: "5" });
    expect(checkCostCap("5,25")).toEqual({ ok: true, value: "5.25" });
    expect(checkCostCap("5.25")).toEqual({ ok: true, value: "5.25" });
    expect(checkCostCap("0,000001")).toEqual({ ok: true, value: "0.000001" });
    // Zeros à direita e à esquerda são preservados: um número perderia os dois.
    expect(checkCostCap("5,250000")).toEqual({ ok: true, value: "5.250000" });
    expect(checkCostCap("007,50")).toEqual({ ok: true, value: "007.50" });
    expect(checkCostCap("  2,5  ")).toEqual({ ok: true, value: "2.5" });
  });

  it("teto: recusa vazio, formato fora do contrato, milhar e valor zero", () => {
    expect(checkCostCap("")).toEqual({ ok: false, problem: "empty" });
    for (const bad of [",5", ".5", "5,", "5.", "-5", "+5", "1e2", "NaN", "1 000", "5,1234567", "abc", "5,2,1x"]) {
      expect(checkCostCap(bad).ok, bad).toBe(false);
    }
    expect(checkCostCap("1.000,50")).toEqual({ ok: false, problem: "thousands" });
    expect(checkCostCap("1,000.50")).toEqual({ ok: false, problem: "thousands" });
    expect(checkCostCap("1.000.000")).toEqual({ ok: false, problem: "thousands" });
    expect(checkCostCap("0")).toEqual({ ok: false, problem: "zero" });
    expect(checkCostCap("0,00")).toEqual({ ok: false, problem: "zero" });
    expect(checkCostCap("0.000000")).toEqual({ ok: false, problem: "zero" });
  });

  it("teto: não fixa limite superior no código (FR-019)", () => {
    expect(checkCostCap("100000").ok).toBe(true);
    expect(checkCostCap("999999999,999999").ok).toBe(true);
  });

  it("validade: data e hora locais viram ISO-8601 com o deslocamento do fuso do sistema", () => {
    const result = checkExpiry("2026-12-31T18:00", NOW);
    expect(result.ok).toBe(true);
    if (!result.ok) return;
    expect(result.value).toMatch(/^2026-12-31T18:00:00[+-]\d{2}:\d{2}$/);
    expect(new Date(result.value).getTime()).toBe(new Date(2026, 11, 31, 18, 0, 0).getTime());
    expect(result.value.endsWith(formatUtcOffset(new Date(2026, 11, 31, 18, 0, 0)))).toBe(true);
  });

  it("validade: recusa vazia, malformada, inexistente e fora do futuro; não impõe máximo", () => {
    expect(checkExpiry("", NOW)).toEqual({ ok: false, problem: "empty" });
    expect(checkExpiry("amanhã", NOW)).toEqual({ ok: false, problem: "invalid" });
    expect(checkExpiry("2026-02-30T10:00", NOW)).toEqual({ ok: false, problem: "invalid" });
    expect(checkExpiry("2026-12-10T12:00", NOW)).toEqual({ ok: false, problem: "past" });
    expect(checkExpiry("2026-12-09T12:00", NOW)).toEqual({ ok: false, problem: "past" });
    expect(checkExpiry("2099-01-01T00:00", NOW).ok).toBe(true);
  });

  it("deslocamento e nota de fuso", () => {
    expect(formatUtcOffset(NOW)).toMatch(/^[+-]\d{2}:\d{2}$/);
    expect(timeZoneNote(NOW)).toContain(`UTC${formatUtcOffset(NOW)}`);
  });

  it("projetos sem repetição, na ordem marcada", () => {
    expect(uniqueProjectIds([3, 1, 3, 2, 1])).toEqual([3, 1, 2]);
  });
});

describe("tradução da recusa da API (6.1.3, FR-019)", () => {
  it("validation_failed cita só o nome do campo, sem repetir a mensagem da API nem fixar limite", () => {
    const cases: Array<[string, string, string]> = [
      ["O campo label precisa ter de 1 a 200 caracteres.", "label", "Rótulo"],
      ["O campo project_ids cita projeto inexistente ou arquivado.", "projectIds", "Projetos liberados"],
      ["O campo expires_at excede a validade máxima permitida.", "expiresAt", "Validade"],
      ["O campo cost_cap_usd excede o teto máximo permitido.", "costCapUsd", "Teto de custo"],
    ];
    for (const [message, field, name] of cases) {
      const refusal = issueRefusal(apiError("validation_failed", message));
      expect(refusal.field).toBe(field);
      expect(refusal.text).toContain(`“${name}”`);
      expect(refusal.text).not.toMatch(/\d/);
      expect(refusal.text).not.toContain("excede");
    }
  });

  it("invalid_request com campo citado também aponta o campo", () => {
    const refusal = issueRefusal(apiError("invalid_request", "O campo cost_cap_usd tem um tipo inválido.", 400));
    expect(refusal.field).toBe("costCapUsd");
  });

  it("recusa sem campo reconhecido vira texto genérico, sem campo", () => {
    for (const message of ["", "Algo inesperado.", "O campo desconhecido está fora do domínio aceito."]) {
      const refusal = issueRefusal(apiError("validation_failed", message));
      expect(refusal.field).toBeNull();
      expect(refusal.text).toBe(messages.tokenRefusedGeneric);
    }
  });

  it("falha de transporte na emissão manda conferir a lista antes de emitir de novo", () => {
    const refusal = issueRefusal({ code: "apiUnavailable", detail: null });
    expect(refusal.text).toBe(messages.tokenIssueUnknown);
  });

  it("invalidParams do núcleo não fala de infraestrutura", () => {
    const refusal = issueRefusal({ code: "invalidParams", detail: null });
    expect(refusal.text).toBe(messages.tokenRefusedGeneric);
  });

  it("outros erros usam o catálogo de mensagens", () => {
    const refusal = issueRefusal(apiError("assistant_not_configured", "O assistente não está configurado.", 409));
    expect(refusal.field).toBeNull();
    expect(refusal.text.trim()).not.toBe("");
  });
});

// ---- Componente ----

type Issue = (input: IssueTokenInput) => Promise<IssuedToken>;

function mountForm(over: Record<string, unknown> = {}) {
  const issue = vi.fn<Issue>(async (input) => ({ gatewayToken: gatewayToken({ label: input.label }), token: ISSUED_VALUE }));
  const props = {
    projects: [project(1, "Teses"), project(2, "Artigos"), project(3, "Antigo", "archived")],
    issue,
    onIssued: vi.fn(),
    onCancel: vi.fn(),
    onOpenProjects: vi.fn(),
    now: () => NOW,
    ...over,
  };
  h.render(TokenIssueForm, props);
  return props as typeof props & { issue: typeof issue };
}

const form = (): HTMLFormElement => h.target.querySelector("form")!;
const labelInput = (): HTMLInputElement => h.target.querySelector<HTMLInputElement>("#token-label")!;
const expiresInput = (): HTMLInputElement => h.target.querySelector<HTMLInputElement>("#token-expires")!;
const capInput = (): HTMLInputElement => h.target.querySelector<HTMLInputElement>("#token-cost-cap")!;
const projectBoxes = (): HTMLInputElement[] => Array.from(h.target.querySelectorAll<HTMLInputElement>('input[name="token-project"]'));

function fill(over: { label?: string; expires?: string; cap?: string; projects?: number[] } = {}): void {
  h.type(labelInput(), over.label ?? "Revisor externo");
  h.type(expiresInput(), over.expires ?? "2026-12-31T18:00");
  h.type(capInput(), over.cap ?? "5,25");
  for (const box of projectBoxes()) {
    const wanted = (over.projects ?? [1]).includes(Number(box.value));
    if (box.checked !== wanted) box.click();
  }
}

describe("TokenIssueForm (6.1.2)", () => {
  it("tem os quatro campos obrigatórios, nenhum valor pré-preenchido em validade, teto e projetos", () => {
    mountForm();
    expect(labelInput().value).toBe("");
    expect(expiresInput().value).toBe("");
    expect(capInput().value).toBe("");
    expect(projectBoxes().every((box) => !box.checked)).toBe(true);
    for (const input of [labelInput(), expiresInput(), capInput()]) {
      expect(input.required).toBe(true);
      const label = h.target.querySelector(`label[for="${input.id}"]`);
      expect(label, input.id).not.toBeNull();
    }
    expect(h.target.querySelector("fieldset legend")!.textContent).toBe(messages.tokenProjectsLegend);
    expect(expiresInput().type).toBe("datetime-local");
  });

  it("lista só projetos ativos, sem repetição", () => {
    mountForm({ projects: [project(1, "Teses"), project(1, "Teses"), project(3, "Antigo", "archived"), project(2, "Artigos")] });
    expect(projectBoxes().map((box) => Number(box.value))).toEqual([1, 2]);
  });

  it("mostra o fuso usado e dicas genéricas, sem fixar limite superior", () => {
    mountForm();
    expect(h.target.textContent).toContain(timeZoneNote(NOW));
    const hints = [messages.tokenLabelHint, messages.tokenExpiresHint, messages.tokenCostCapHint].join(" ");
    expect(hints).not.toMatch(/90|US\$ ?10\b|dias/);
    expect(h.target.textContent).toContain(messages.tokenCostCapHint);
  });

  it("não envia com campos faltando: mostra cada erro em português ligado ao campo e nada é chamado", async () => {
    const props = mountForm();
    h.submit(form());
    await tick();
    expect(props.issue).not.toHaveBeenCalled();
    const text = h.target.textContent ?? "";
    for (const expected of [messages.tokenErrLabelEmpty, messages.tokenErrProjects, messages.tokenErrExpiresEmpty, messages.tokenErrCostEmpty]) {
      expect(text).toContain(expected);
    }
    for (const input of [labelInput(), expiresInput(), capInput()]) {
      expect(input.getAttribute("aria-invalid")).toBe("true");
      const describedBy = input.getAttribute("aria-describedby")!.split(" ");
      expect(describedBy.some((id) => h.target.querySelector(`#${id}.field-error`) !== null)).toBe(true);
    }
    // `fieldset` não aceita `aria-invalid`: o erro dos projetos é ligado por `aria-describedby`.
    expect(h.target.querySelector("fieldset")!.getAttribute("aria-describedby")).toContain("token-projectIds-error");
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
  });

  it("valida rótulo, validade no passado e teto fora do formato antes de enviar", async () => {
    const props = mountForm();
    fill({ label: "x".repeat(201), expires: "2026-12-09T10:00", cap: "1.000,50" });
    h.submit(form());
    await tick();
    expect(props.issue).not.toHaveBeenCalled();
    const text = h.target.textContent ?? "";
    expect(text).toContain(messages.tokenErrLabelLength);
    expect(text).toContain(messages.tokenErrExpiresPast);
    expect(text).toContain(messages.tokenErrCostThousands);
  });

  it("envia os quatro campos: rótulo aparado, projetos marcados, validade ISO com fuso e teto como texto", async () => {
    const props = mountForm();
    fill({ label: "  Revisor externo ", expires: "2026-12-31T18:00", cap: "5,250000", projects: [2, 1] });
    h.submit(form());
    await until(() => props.issue.mock.calls.length > 0);
    const input = props.issue.mock.calls[0]![0];
    expect(input.label).toBe("Revisor externo");
    expect([...input.projectIds].sort()).toEqual([1, 2]);
    expect(input.expiresAt).toMatch(/^2026-12-31T18:00:00[+-]\d{2}:\d{2}$/);
    expect(typeof input.costCapUsd).toBe("string");
    expect(input.costCapUsd).toBe("5.250000");
    expect(Object.keys(input).sort()).toEqual(["costCapUsd", "expiresAt", "label", "projectIds"]);
    await until(() => props.onIssued.mock.calls.length > 0);
    expect(props.onIssued.mock.calls[0]![0].token).toBe(ISSUED_VALUE);
  });

  it("não deixa enviar de novo enquanto emite (um token por pedido)", async () => {
    let release: (value: IssuedToken) => void = () => undefined;
    const issue = vi.fn<Issue>(() => new Promise<IssuedToken>((resolve) => (release = resolve)));
    const props = mountForm({ issue });
    fill();
    h.submit(form());
    h.submit(form());
    await tick();
    expect(issue).toHaveBeenCalledTimes(1);
    const submit = h.button(messages.tokenIssuing)!;
    expect(submit.disabled).toBe(true);
    expect(form().getAttribute("aria-busy")).toBe("true");
    release({ gatewayToken: gatewayToken(), token: "a2m_gw_x" });
    await until(() => props.onIssued.mock.calls.length > 0);
  });

  it("recusa da API: mostra só o nome do campo em português e mantém o formulário preenchido", async () => {
    const issue = vi.fn<Issue>(async () => {
      throw apiError("validation_failed", "O campo cost_cap_usd excede o teto máximo permitido.");
    });
    const props = mountForm({ issue });
    fill({ label: "Revisor", expires: "2026-12-31T18:00", cap: "9999", projects: [1, 2] });
    h.submit(form());
    await until(() => issue.mock.calls.length > 0);
    await tick();
    expect(props.onIssued).not.toHaveBeenCalled();
    expect(h.target.textContent).toContain("“Teto de custo”");
    expect(h.target.textContent).not.toContain("excede");
    expect(capInput().getAttribute("aria-invalid")).toBe("true");
    expect(labelInput().getAttribute("aria-invalid")).not.toBe("true");
    // formulário mantido
    expect(labelInput().value).toBe("Revisor");
    expect(expiresInput().value).toBe("2026-12-31T18:00");
    expect(capInput().value).toBe("9999");
    expect(projectBoxes().filter((box) => box.checked).map((box) => Number(box.value))).toEqual([1, 2]);
    // e dá para corrigir e enviar de novo
    expect(h.button(messages.tokenIssue)!.disabled).toBe(false);
  });

  it("falha de transporte: avisa que o resultado é desconhecido e mantém o formulário", async () => {
    const issue = vi.fn<Issue>(async () => {
      throw { code: "apiUnavailable", detail: null } satisfies AppError;
    });
    mountForm({ issue });
    fill();
    h.submit(form());
    await until(() => issue.mock.calls.length > 0);
    await tick();
    expect(h.target.textContent).toContain(messages.tokenIssueUnknown);
    expect(labelInput().value).toBe("Revisor externo");
  });

  it("o valor do token não fica no componente depois de emitir (a resposta só vai a onIssued)", async () => {
    const props = mountForm();
    fill();
    h.submit(form());
    await until(() => props.onIssued.mock.calls.length > 0);
    await tick();
    expect(h.target.textContent).not.toContain(ISSUED_VALUE);
    expect(h.target.innerHTML).not.toContain(ISSUED_VALUE);
  });

  it("sem projeto ativo: explica, oferece Abrir Projetos, desabilita a emissão e não chama a API (US1-8, FR-041d)", async () => {
    const props = mountForm({ projects: [project(3, "Antigo", "archived")] });
    expect(h.target.textContent).toContain(messages.sharingEmptyNoActiveProject);
    expect(projectBoxes()).toHaveLength(0);
    expect(h.button(messages.tokenIssue)!.disabled).toBe(true);
    h.submit(form());
    await tick();
    expect(props.issue).not.toHaveBeenCalled();
    h.button(messages.sharingEmptyNoActiveProjectAction)!.click();
    expect(props.onOpenProjects).toHaveBeenCalledTimes(1);
  });

  it("enquanto os projetos carregam e se falharem, não emite", async () => {
    const props = mountForm({ projects: null });
    expect(h.target.textContent).toContain(messages.tokenProjectsLoading);
    expect(h.button(messages.tokenIssue)!.disabled).toBe(true);
    h.teardown();
    h.setup();
    const retry = vi.fn();
    mountForm({ projects: null, projectsError: true, onRetryProjects: retry });
    expect(h.target.textContent).toContain(messages.tokenProjectsLoadFailed);
    h.button(messages.tokenProjectsRetry)!.click();
    expect(retry).toHaveBeenCalledTimes(1);
    expect(props.issue).not.toHaveBeenCalled();
  });

  it("Cancelar fecha sem enviar nada", () => {
    const props = mountForm();
    fill();
    h.button(messages.cancel)!.click();
    expect(props.onCancel).toHaveBeenCalledTimes(1);
    expect(props.issue).not.toHaveBeenCalled();
  });
});
