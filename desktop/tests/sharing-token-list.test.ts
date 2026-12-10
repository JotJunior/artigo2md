// Tarefa 6.3 (desktop-sharing): lista de tokens, custo e revogação (FR-021 a FR-024, FR-030, FR-041a, FR-044; US1-4 a
// US1-7, US1-9). Cliente falso: nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi, type Mock } from "vitest";

import TokenList from "../src/components/TokenList.svelte";
import { blockedReasonMessages, formatDateTime, messages, tokenCostText, tokenRevokedText } from "../src/lib/messages";
import { SHARING_PAGE_SIZE, SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { AppError, GatewayToken } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

function token(id: number, over: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id,
    label: `Token ${id}`,
    project_ids: [1],
    expires_at: "2027-01-01T12:00:00+00:00",
    cost_cap_usd: "5.250000",
    state: "active",
    computed_usd: "1.234500",
    unpriced_responses: 3,
    unpriced_limit: 50,
    local_zero_responses: 2,
    blocked_reason: null,
    created_at: "2026-12-01T10:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...over,
  };
}

function makeStore(server: GatewayToken[], over: Partial<SharingClient> = {}) {
  const state = { server };
  const client = {
    tokenList: vi.fn(async (limit: number, offset: number) => ({
      tokens: [...state.server].sort((a, b) => b.id - a.id).slice(offset, offset + limit),
    })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(async (tokenId: number) => {
      const found = state.server.find((item) => item.id === tokenId) ?? token(tokenId);
      const revoked = { ...found, state: "revoked", revoked_at: "2026-12-10T10:00:00+00:00" };
      state.server = state.server.map((item) => (item.id === tokenId ? revoked : item));
      return { token: revoked, cancelled_generations: 2 };
    }),
    settingsGet: vi.fn(),
    settingsSave: vi.fn(),
    ...over,
  } as SharingClient & { tokenList: Mock<SharingClient["tokenList"]>; tokenRevoke: Mock<SharingClient["tokenRevoke"]> };
  return { store: new SharingStore(client, () => null), client, state };
}

async function mountList(server: GatewayToken[], props: Record<string, unknown> = {}, clientOver: Partial<SharingClient> = {}) {
  const made = makeStore(server, clientOver);
  await made.store.loadTokens();
  const onNew = vi.fn();
  const onShowRecords = vi.fn();
  h.render(TokenList, {
    store: made.store,
    projectNames: new Map([[1, "Teses"], [2, "Artigos"]]),
    onNew,
    onShowRecords,
    ...props,
  });
  await tick();
  return { ...made, onNew, onShowRecords };
}

const rows = (): HTMLTableRowElement[] => Array.from(h.target.querySelectorAll<HTMLTableRowElement>("tbody tr"));
const text = (): string => h.target.textContent ?? "";
const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');
const dialogButton = (label: string): HTMLButtonElement =>
  Array.from(dialog()!.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === label)!;

describe("lista (6.3.1, 6.3.2)", () => {
  it("do mais recente ao mais antigo, com rótulo, estado em texto, projetos, validade e último uso", async () => {
    await mountList([
      token(1, { label: "Primeiro" }),
      token(3, { label: "Terceiro", state: "expired" }),
      token(2, { label: "Segundo", state: "revoked", revoked_at: "2026-12-05T10:00:00+00:00", last_used_at: "2026-12-04T09:00:00+00:00" }),
    ]);
    const body = rows();
    expect(body).toHaveLength(3);
    expect(body.map((row) => row.querySelector(".token-label-text")!.textContent!.trim())).toEqual(["Terceiro", "Segundo", "Primeiro"]);
    expect(body[0]!.textContent).toContain("expirado");
    expect(body[1]!.textContent).toContain("revogado");
    expect(body[2]!.textContent).toContain("ativo");
    expect(body[2]!.textContent).toContain("Teses");
    expect(body[2]!.textContent).toContain(formatDateTime("2027-01-01T12:00:00+00:00"));
    expect(body[2]!.textContent).toContain(messages.tokenNeverUsed);
    expect(body[1]!.textContent).toContain(formatDateTime("2026-12-04T09:00:00+00:00"));
    expect(body[1]!.textContent).toContain(`${messages.tokenRevokedAt} ${formatDateTime("2026-12-05T10:00:00+00:00")}`);
    expect(h.target.querySelector("table")!.getAttribute("aria-label")).toBe(messages.tokenListLabel);
    for (const th of h.target.querySelectorAll("thead th")) expect(th.getAttribute("scope")).toBe("col");
  });

  it("estado desconhecido da API aparece pelo valor original (SC-009)", async () => {
    await mountList([token(1, { state: "suspended" })]);
    expect(rows()[0]!.textContent).toContain("suspended");
  });

  it("nunca mostra o valor de um token (a lista não tem esse dado)", async () => {
    await mountList([token(1)]);
    expect(h.target.innerHTML).not.toMatch(/a2m_gw_/);
  });

  it("custo calculado contra o teto, sem converter os decimais da API, e respostas sem custo calculado contra o limite", async () => {
    await mountList([token(1, { computed_usd: "0.100000", cost_cap_usd: "10", unpriced_responses: 7, unpriced_limit: 25, local_zero_responses: 1 })]);
    const row = rows()[0]!;
    expect(row.textContent).toContain(tokenCostText("0.100000", "10"));
    expect(row.textContent).toContain("US$ 0.100000 de US$ 10");
    expect(row.textContent).toContain("7 de 25 respostas sem custo calculado");
    expect(row.textContent).toContain("1 resposta de custo zero em modelo local");
    expect(text()).toContain(messages.tokenCostNote);
    // valor com zeros que um número perderia
    expect(row.textContent).not.toContain("US$ 0.1 de");
  });

  it("zero respostas locais de custo zero também aparece, sem esconder a linha", async () => {
    await mountList([token(1, { local_zero_responses: 0 })]);
    expect(rows()[0]!.textContent).toContain("0 respostas de custo zero em modelo local");
  });

  it("token ativo bloqueado mostra o motivo com a explicação de como reabilitar", async () => {
    await mountList([
      token(1, { blocked_reason: "cost_cap_reached" }),
      token(2, { blocked_reason: "unpriced_limit_reached" }),
      token(3, { blocked_reason: "motivo_novo" }),
    ]);
    const [third, second, first] = rows();
    expect(first!.textContent).toContain(blockedReasonMessages.cost_cap_reached);
    expect(second!.textContent).toContain(blockedReasonMessages.unpriced_limit_reached);
    for (const row of [first, second]) {
      expect(row!.textContent).toMatch(/emitir outro token/);
      expect(row!.textContent).toMatch(/apagar conversas externas/);
    }
    // motivo novo da API: pelo valor original, nunca omitido
    expect(third!.textContent).toContain("motivo_novo");
  });

  it("explica que apagar conversa externa devolve orçamento ao token (FR-030)", async () => {
    await mountList([token(1)]);
    expect(text()).toContain(messages.tokenBudgetReturnNote);
  });

  it("projeto indisponível aparece como tal, com o id, sem nome inventado; nomes como texto puro", async () => {
    await mountList([token(1, { project_ids: [1, 9] }), token(2, { project_ids: [2] })], {
      projectNames: new Map([[1, "<b>Teses</b>"], [2, "Artigos"]]),
    });
    const [second, first] = rows();
    expect(first!.textContent).toContain("<b>Teses</b>");
    expect(first!.querySelector("b")).toBeNull();
    expect(first!.textContent).toContain(`${messages.tokenProjectUnavailable} (id 9)`);
    expect(second!.textContent).toContain("Artigos");
    expect(second!.textContent).not.toContain(messages.tokenProjectUnavailable);
  });

  it("sem lista de nomes (falha ao ler projetos), todos os projetos aparecem como indisponíveis com o id", async () => {
    await mountList([token(1, { project_ids: [4] })], { projectNames: null });
    expect(rows()[0]!.textContent).toContain(`${messages.tokenProjectUnavailable} (id 4)`);
  });

  it("rótulo vindo do servidor é texto puro, nunca marcação", async () => {
    await mountList([token(1, { label: "<img src=x onerror=alert(1)>" })]);
    expect(h.target.querySelector("img")).toBeNull();
    expect(rows()[0]!.textContent).toContain("<img src=x onerror=alert(1)>");
  });

  it("estado vazio: texto em português e ação Novo token", async () => {
    const { onNew } = await mountList([]);
    expect(text()).toContain(messages.sharingEmptyTokens);
    expect(h.target.querySelector("table")).toBeNull();
    h.button(messages.sharingEmptyTokensAction)!.click();
    expect(onNew).toHaveBeenCalledTimes(1);
  });

  it("erro de leitura: mensagem em português e nova tentativa; antes de ler, informa que carrega", async () => {
    const failing = vi.fn(async (): Promise<{ tokens: GatewayToken[] }> => {
      throw { code: "apiUnavailable", detail: null } satisfies AppError;
    });
    const { store } = await mountList([], {}, { tokenList: failing });
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
    expect(text()).not.toContain(messages.sharingEmptyTokens);
    failing.mockImplementationOnce(async () => ({ tokens: [token(1)] }));
    h.button(messages.tokenListRetry)!.click();
    await until(() => store.tokens.length === 1);
    await tick();
    expect(rows()).toHaveLength(1);
  });

  it("'Ver registros' leva ao registro do token", async () => {
    const { onShowRecords } = await mountList([token(5)]);
    h.button(messages.tokenShowRecords)!.click();
    expect(onShowRecords).toHaveBeenCalledWith(5);
  });
});

describe("paginação (6.3.1, FR-044, US1-7)", () => {
  function many(count: number): GatewayToken[] {
    return Array.from({ length: count }, (_, index) => token(index + 1));
  }

  it("150 tokens: 100 primeiro, 'Carregar mais' alcança os outros 50 e a ação some", async () => {
    const { client } = await mountList(many(150));
    expect(rows()).toHaveLength(100);
    expect(rows()[0]!.querySelector(".token-label-text")!.textContent!.trim()).toBe("Token 150");
    h.button(messages.tokenLoadMore)!.click();
    await until(() => rows().length === 150);
    expect(client.tokenList).toHaveBeenLastCalledWith(SHARING_PAGE_SIZE, 100);
    expect(rows()[149]!.querySelector(".token-label-text")!.textContent!.trim()).toBe("Token 1");
    expect(h.button(messages.tokenLoadMore)).toBeUndefined();
  });

  it("página cheia mantém 'Carregar mais'; a seguinte vazia declara o fim sem erro", async () => {
    await mountList(many(100));
    expect(h.button(messages.tokenLoadMore)).toBeDefined();
    h.button(messages.tokenLoadMore)!.click();
    await until(() => h.button(messages.tokenLoadMore) === undefined);
    expect(rows()).toHaveLength(100);
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("enquanto carrega, aria-busy e o botão fica desabilitado; é operável por teclado (botão nativo)", async () => {
    let release: () => void = () => undefined;
    const made = makeStore(many(100));
    const first = made.client.tokenList.getMockImplementation()!;
    made.client.tokenList.mockImplementation(async (limit: number, offset: number) => {
      if (offset === 0) return first(limit, offset);
      await new Promise<void>((resolve) => (release = resolve));
      return first(limit, offset);
    });
    await made.store.loadTokens();
    h.render(TokenList, { store: made.store, projectNames: new Map(), onNew: vi.fn(), onShowRecords: vi.fn() });
    await tick();
    const button = h.button(messages.tokenLoadMore)!;
    expect(button.tagName).toBe("BUTTON");
    button.click();
    await tick();
    expect(h.target.querySelector("[aria-busy='true']")).not.toBeNull();
    expect(h.buttonStarting(messages.tokenLoadingMore)!.disabled).toBe(true);
    release();
    await until(() => h.target.querySelector("[aria-busy='true']") === null);
  });

  it("itens repetidos entre páginas aparecem uma vez só (dedup por id)", async () => {
    const all = many(101);
    const made = makeStore(all);
    // um token novo deslocou o offset: a segunda página repete o último da primeira
    made.client.tokenList.mockImplementation(async (_limit: number, offset: number) => {
      const ordered = [...all].sort((a, b) => b.id - a.id);
      return offset === 0 ? { tokens: ordered.slice(0, 100) } : { tokens: ordered.slice(99, 101) };
    });
    await made.store.loadTokens();
    h.render(TokenList, { store: made.store, projectNames: new Map(), onNew: vi.fn(), onShowRecords: vi.fn() });
    await tick();
    h.button(messages.tokenLoadMore)!.click();
    await until(() => rows().length === 101);
    const ids = rows().map((row) => row.querySelector(".token-label-text")!.textContent!.trim());
    expect(new Set(ids).size).toBe(101);
  });
});

describe("revogação (6.3.3, FR-022, FR-042)", () => {
  it("só tokens ativos têm 'Revogar'", async () => {
    await mountList([token(1), token(2, { state: "expired" }), token(3, { state: "revoked", revoked_at: "2026-12-05T10:00:00+00:00" })]);
    const [revoked, expired, active] = rows();
    expect(Array.from(active!.querySelectorAll("button")).map((b) => b.textContent!.trim())).toContain(messages.tokenRevoke);
    for (const row of [revoked, expired]) {
      const names = Array.from(row!.querySelectorAll("button")).map((b) => b.textContent!.trim());
      expect(names).not.toContain(messages.tokenRevoke);
    }
  });

  it("pede confirmação que diz que não se desfaz; cancelar, Esc, clique fora e fechar não revogam", async () => {
    for (const how of ["cancel", "escape", "backdrop", "x"] as const) {
      h.teardown();
      h.setup();
      const { client } = await mountList([token(1)]);
      h.button(messages.tokenRevoke)!.click();
      await tick();
      expect(dialog()).not.toBeNull();
      expect(dialog()!.textContent).toContain(messages.tokenRevokeText);
      expect(dialog()!.textContent).toMatch(/não se desfaz/);
      if (how === "cancel") h.button(messages.cancel)!.click();
      if (how === "escape") dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
      if (how === "backdrop") h.target.querySelector<HTMLElement>(".dialog-backdrop")!.click();
      if (how === "x") h.target.querySelector<HTMLButtonElement>(".dialog-close")!.click();
      await tick();
      expect(dialog(), how).toBeNull();
      expect(client.tokenRevoke, how).not.toHaveBeenCalled();
      expect(rows()[0]!.textContent, how).toContain("ativo");
    }
  });

  it("confirmar revoga, mostra o estado atualizado e as gerações encerradas devolvidas pela API", async () => {
    const { client } = await mountList([token(1, { label: "Revisor" })]);
    h.button(messages.tokenRevoke)!.click();
    await tick();
    const confirm = dialogButton(messages.tokenRevokeConfirm);
    confirm.click();
    await until(() => client.tokenRevoke.mock.calls.length > 0);
    expect(client.tokenRevoke).toHaveBeenCalledWith(1);
    await until(() => rows()[0]!.textContent!.includes("revogado"));
    const status = h.target.querySelector('[role="status"].token-revoke-result');
    expect(status!.textContent).toBe(tokenRevokedText("Revisor", 2));
    expect(status!.textContent).toContain("2 gerações em andamento foram encerradas");
    const names = Array.from(rows()[0]!.querySelectorAll("button")).map((b) => b.textContent!.trim());
    expect(names).not.toContain(messages.tokenRevoke);
  });

  it("revogar um token já revogado por outra janela é sucesso sem efeito novo", async () => {
    const { client } = await mountList([token(1, { label: "Revisor" })], {}, {
      tokenRevoke: vi.fn(async () => ({
        token: token(1, { label: "Revisor", state: "revoked", revoked_at: "2026-12-09T10:00:00+00:00" }),
        cancelled_generations: 0,
      })),
    });
    h.button(messages.tokenRevoke)!.click();
    await tick();
    dialogButton(messages.tokenRevokeConfirm).click();
    await until(() => client.tokenRevoke.mock.calls.length > 0);
    await until(() => rows()[0]!.textContent!.includes("revogado"));
    const status = h.target.querySelector('[role="status"].token-revoke-result')!;
    expect(status.textContent).toContain("nenhuma geração em andamento foi encerrada");
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("falha na revogação mostra o erro em português e mantém o token ativo", async () => {
    const { client } = await mountList([token(1)], {}, {
      tokenRevoke: vi.fn(async () => {
        throw { code: "apiUnavailable", detail: null } satisfies AppError;
      }),
    });
    h.button(messages.tokenRevoke)!.click();
    await tick();
    dialogButton(messages.tokenRevokeConfirm).click();
    await until(() => client.tokenRevoke.mock.calls.length > 0);
    await tick();
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
    expect(rows()[0]!.textContent).toContain("ativo");
    expect(dialog()).toBeNull();
  });
});

describe("expiração com o app aberto (6.3.4)", () => {
  it("o estado só muda na leitura seguinte: o app não o calcula sozinho", async () => {
    const { store, state } = await mountList([token(1, { expires_at: "2026-12-10T12:00:00+00:00" })]);
    expect(rows()[0]!.textContent).toContain("ativo");
    // o tempo passa e nada é relido: continua o que a API disse
    await tick();
    expect(rows()[0]!.textContent).toContain("ativo");
    state.server = [token(1, { expires_at: "2026-12-10T12:00:00+00:00", state: "expired" })];
    h.button(messages.tokenListRefresh)!.click();
    await until(() => store.tokens[0]!.state === "expired");
    await tick();
    expect(rows()[0]!.textContent).toContain("expirado");
    const names = Array.from(rows()[0]!.querySelectorAll("button")).map((b) => b.textContent!.trim());
    expect(names).not.toContain(messages.tokenRevoke);
  });
});
