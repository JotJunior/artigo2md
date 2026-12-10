// Tarefa 5.1 (desktop-sharing): store da área de Compartilhamento (FR-044, FR-020, FR-001). Cliente falso: nenhum IPC,
// nenhuma rede. Cobre tokens paginados (página de 100, fim por página curta ou vazia, dedup por `id`), cache de rótulos
// (carregamento completo), estado do túnel vindo do retrato da infraestrutura e a ausência de qualquer persistência do
// valor do token.

import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SHARING_PAGE_SIZE, SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import { toSharingError } from "../src/lib/sharing";
import type { AppError, GatewayToken, InfraSnapshot, IssuedToken, SharingSettings } from "../src/lib/types";

const SECRET = "a2m_gw_SEGREDO-QUE-NUNCA-PODE-SER-GUARDADO";

function token(id: number, extra: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id,
    label: `Token ${id}`,
    project_ids: [1],
    expires_at: "2027-01-01T00:00:00+00:00",
    cost_cap_usd: "5.000000",
    state: "active",
    computed_usd: "0",
    unpriced_responses: 0,
    unpriced_limit: 20,
    local_zero_responses: 0,
    blocked_reason: null,
    created_at: "2026-12-01T10:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...extra,
  };
}

/** Servidor falso: tokens do mais recente ao mais antigo (por `id` decrescente), como o contrato. */
function makeClient(server: GatewayToken[]) {
  const state = { server };
  const settings: SharingSettings = { schemaVersion: 1, exitPolicy: "ask", publicAddress: null };
  const client = {
    tokenList: vi.fn(async (limit: number, offset: number) => {
      const ordered = [...state.server].sort((a, b) => b.id - a.id);
      return { tokens: ordered.slice(offset, offset + limit) };
    }),
    tokenIssue: vi.fn(async (): Promise<IssuedToken> => {
      const created = token(900);
      state.server.push(created);
      return { gatewayToken: created, token: SECRET };
    }),
    tokenRevoke: vi.fn(async (tokenId: number) => {
      const found = state.server.find((t) => t.id === tokenId) ?? token(tokenId);
      const revoked = { ...found, state: "revoked", revoked_at: "2026-12-10T10:00:00+00:00" };
      state.server = state.server.map((t) => (t.id === tokenId ? revoked : t));
      return { token: revoked, cancelled_generations: 2 };
    }),
    settingsGet: vi.fn(async () => settings),
    settingsSave: vi.fn(async (next: SharingSettings) => next),
  };
  return { client: client satisfies SharingClient, state };
}

function snapshotWithTunnel(state: InfraSnapshot["tunnel"]["state"]): InfraSnapshot {
  return {
    tunnel: {
      state,
      reason: null,
      containerState: null,
      gatewayHealthy: null,
      checkedAt: "2026-12-10T12:00:00+00:00",
      config: { tokenFile: null, status: "notConfigured", wideMode: false },
    },
  } as unknown as InfraSnapshot;
}

function many(count: number): GatewayToken[] {
  return Array.from({ length: count }, (_, i) => token(i + 1));
}

describe("tokens paginados (FR-044)", () => {
  it("pede páginas de 100 com offset de 100 em 100 a partir de 0", async () => {
    const { client } = makeClient(many(250));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    expect(client.tokenList).toHaveBeenLastCalledWith(SHARING_PAGE_SIZE, 0);
    expect(store.tokens).toHaveLength(100);
    expect(store.hasMore).toBe(true);
    await store.loadMoreTokens();
    expect(client.tokenList).toHaveBeenLastCalledWith(SHARING_PAGE_SIZE, 100);
    expect(store.tokens).toHaveLength(200);
    expect(store.hasMore).toBe(true);
    await store.loadMoreTokens();
    expect(client.tokenList).toHaveBeenLastCalledWith(SHARING_PAGE_SIZE, 200);
    expect(store.tokens).toHaveLength(250);
    // Página curta é a última: "Carregar mais" deixa de ser oferecido.
    expect(store.hasMore).toBe(false);
  });

  it("uma página cheia mantém 'Carregar mais' e a seguinte vazia declara o fim sem erro", async () => {
    const { client } = makeClient(many(100));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    expect(store.tokens).toHaveLength(100);
    expect(store.hasMore).toBe(true);
    await store.loadMoreTokens();
    expect(store.tokens).toHaveLength(100);
    expect(store.hasMore).toBe(false);
    expect(store.error).toBeNull();
  });

  it("lista vazia: carregada, sem mais páginas", async () => {
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    expect(store.loaded).toBe(true);
    expect(store.tokens).toEqual([]);
    expect(store.hasMore).toBe(false);
  });

  it("deduplica por id quando um item novo desloca o offset", async () => {
    const { client, state } = makeClient(many(150));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    // Um token novo (id maior) entra no topo: o offset 100 repete o último item já lido (id 51).
    state.server.push(token(151));
    await store.loadMoreTokens();
    const ids = store.tokens.map((t) => t.id);
    expect(new Set(ids).size).toBe(ids.length);
    // Segunda página: ids 51..1 (51 itens); o 51 já estava na primeira, então entram 50 novos.
    expect(ids.filter((id) => id === 51)).toHaveLength(1);
    expect(ids).toContain(1);
    expect(store.tokens).toHaveLength(150);
    expect(store.hasMore).toBe(false);
  });

  it("recarregar volta à primeira página", async () => {
    const { client } = makeClient(many(130));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    await store.loadMoreTokens();
    expect(store.tokens).toHaveLength(130);
    await store.loadTokens();
    expect(store.tokens).toHaveLength(100);
    expect(store.hasMore).toBe(true);
  });

  it("erro de leitura fica em `error` como AppError e mantém o que já havia", async () => {
    const { client } = makeClient(many(10));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    const failure: AppError = { code: "apiUnavailable", detail: null };
    client.tokenList.mockRejectedValueOnce(failure);
    await store.loadTokens();
    expect(store.error).toEqual(failure);
    expect(store.tokens).toHaveLength(10);
  });

  it("uma leitura antiga que chega depois da nova é descartada", async () => {
    const { client } = makeClient(many(5));
    const store = new SharingStore(client, () => null);
    let release: (value: { tokens: GatewayToken[] }) => void = () => {};
    client.tokenList.mockImplementationOnce(() => new Promise((resolve) => (release = resolve)));
    const stale = store.loadTokens();
    await store.loadTokens();
    release({ tokens: [token(777)] });
    await stale;
    expect(store.tokens.map((t) => t.id)).not.toContain(777);
  });
});

describe("cache de rótulos (research, Decision 11)", () => {
  it("carrega todas as páginas até página curta ou vazia e responde o rótulo por id", async () => {
    const { client } = makeClient(many(230));
    const store = new SharingStore(client, () => null);
    expect(store.labelsComplete).toBe(false);
    await store.loadAllLabels();
    expect(client.tokenList).toHaveBeenCalledTimes(3);
    expect(store.labelsComplete).toBe(true);
    expect(store.labelFor(7)).toBe("Token 7");
    expect(store.labelFor(230)).toBe("Token 230");
  });

  it("id sem token correspondente não tem rótulo (marca 'externa' sem rótulo)", async () => {
    const { client } = makeClient(many(3));
    const store = new SharingStore(client, () => null);
    await store.loadAllLabels();
    expect(store.labelFor(99)).toBeNull();
    expect(store.labelFor(null)).toBeNull();
  });

  it("página cheia seguida de página vazia termina sem erro", async () => {
    const { client } = makeClient(many(100));
    const store = new SharingStore(client, () => null);
    await store.loadAllLabels();
    expect(client.tokenList).toHaveBeenCalledTimes(2);
    expect(store.labelsComplete).toBe(true);
    expect(store.error).toBeNull();
  });

  it("falha na leitura deixa o cache incompleto e registra o erro", async () => {
    const { client } = makeClient(many(150));
    const store = new SharingStore(client, () => null);
    const failure: AppError = { code: "apiUnavailable", detail: null };
    client.tokenList.mockRejectedValueOnce(failure);
    await store.loadAllLabels();
    expect(store.labelsComplete).toBe(false);
    expect(store.error).toEqual(failure);
  });

  it("emitir e revogar atualizam a lista e o cache sem nova leitura", async () => {
    const { client } = makeClient(many(3));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    await store.loadAllLabels();
    const calls = client.tokenList.mock.calls.length;
    const issued = await store.issueToken({ label: "Novo", projectIds: [1], expiresAt: "2027-01-01T00:00:00-03:00", costCapUsd: "5" });
    expect(issued.token).toBe(SECRET);
    expect(store.tokens[0]?.id).toBe(900);
    expect(store.labelFor(900)).toBe("Token 900");
    await store.revokeToken(2);
    expect(store.tokens.find((t) => t.id === 2)?.state).toBe("revoked");
    expect(client.tokenList.mock.calls.length).toBe(calls);
  });
});

describe("estado do túnel vindo do retrato", () => {
  it("é derivado do retrato da infraestrutura e nulo sem retrato", () => {
    let snapshot: InfraSnapshot | null = null;
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => snapshot);
    expect(store.tunnel).toBeNull();
    snapshot = snapshotWithTunnel("on");
    expect(store.tunnel?.state).toBe("on");
    snapshot = snapshotWithTunnel("problem");
    expect(store.tunnel?.state).toBe("problem");
  });

  it("o store não abre sondagem própria do túnel", async () => {
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => snapshotWithTunnel("off"));
    await store.loadTokens();
    expect(Object.keys(client).sort()).toEqual(["settingsGet", "settingsSave", "tokenIssue", "tokenList", "tokenRevoke"]);
    expect(store.tunnel?.state).toBe("off");
  });
});

describe("configurações da área", () => {
  it("lê e grava as configurações", async () => {
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => null);
    await store.loadSettings();
    expect(store.settings?.exitPolicy).toBe("ask");
    await store.saveSettings({ schemaVersion: 1, exitPolicy: "stopAndExit", publicAddress: "https://exemplo.invalido" });
    expect(client.settingsSave).toHaveBeenCalledWith({ schemaVersion: 1, exitPolicy: "stopAndExit", publicAddress: "https://exemplo.invalido" });
    expect(store.settings?.exitPolicy).toBe("stopAndExit");
  });

  it("falha ao gravar mantém as configurações anteriores e devolve o erro", async () => {
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => null);
    await store.loadSettings();
    const failure: AppError = { code: "invalidSettings", detail: null };
    client.settingsSave.mockRejectedValueOnce(failure);
    const outcome = await store.saveSettings({ schemaVersion: 1, exitPolicy: "exitWithoutStopping", publicAddress: null });
    expect(outcome).toEqual({ ok: false, error: failure });
    expect(store.settings?.exitPolicy).toBe("ask");
  });
});

describe("o valor do token nunca é guardado (FR-020)", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
  });

  it("emissão devolve o valor só a quem chamou: nada no store nem em armazenamento do navegador", async () => {
    const { client } = makeClient(many(2));
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    const issued = await store.issueToken({ label: "Novo", projectIds: [1], expiresAt: "2027-01-01T00:00:00-03:00", costCapUsd: "5" });
    expect(issued.token).toBe(SECRET);
    const snapshot = JSON.stringify({ ...store, tokens: store.tokens, settings: store.settings, error: store.error });
    expect(snapshot).not.toContain(SECRET);
    expect(JSON.stringify(Object.getOwnPropertyNames(store))).not.toMatch(/secret|value/i);
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
    expect(store.tokens.find((t) => t.id === 900)).toBeDefined();
    expect("token" in (store.tokens.find((t) => t.id === 900) ?? {})).toBe(false);
  });

  it("falha na emissão não guarda nada e devolve o erro", async () => {
    const { client } = makeClient([]);
    const store = new SharingStore(client, () => null);
    const failure: AppError = { code: "apiUnavailable", detail: null };
    client.tokenIssue.mockRejectedValueOnce(failure);
    await expect(store.issueToken({ label: "x", projectIds: [1], expiresAt: "2027-01-01T00:00:00-03:00", costCapUsd: "5" })).rejects.toEqual(failure);
    expect(store.tokens).toEqual([]);
  });

  it.each(["sharing.ts", "sharing.svelte.ts"])("%s não usa localStorage, sessionStorage, IndexedDB nem cookies", (file) => {
    const source = readFileSync(`src/lib/${file}`, "utf8");
    expect(source).not.toMatch(/localStorage|sessionStorage|indexedDB|document\.cookie|caches\./);
  });
});

describe("conversão de erro do IPC", () => {
  it("código desconhecido vira io e os códigos novos do túnel passam", () => {
    expect(toSharingError({ code: "tunnelRunning", detail: null })).toEqual({ code: "tunnelRunning", detail: null });
    expect(toSharingError({ code: "nao-existe" })).toEqual({ code: "io", detail: null });
    expect(toSharingError("texto")).toEqual({ code: "io", detail: null });
  });
});
