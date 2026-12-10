// Fase 9 de desktop-sharing (convergência, dec-081): FR-032 (recusas com próximo passo nas telas do compartilhamento),
// FR-011 (corte no lembrete do túnel ligado), FR-033 (texto da parte "túnel" recusada) e FR-034 (etapa por parte no
// corte). Nenhum IPC, Docker nem rede: clientes e retrato falsos.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class { onmessage: unknown = null; } }));
vi.mock("@tauri-apps/api/core", () => core);

import AccessRecords from "../src/components/AccessRecords.svelte";
import CutAccessDialog from "../src/components/CutAccessDialog.svelte";
import SharingView from "../src/components/SharingView.svelte";
import StatusBar from "../src/components/StatusBar.svelte";
import TunnelPanel from "../src/components/TunnelPanel.svelte";
import TokenList from "../src/components/TokenList.svelte";
import { describeError } from "../src/lib/api-errors";
import { messages, operationStageMessages } from "../src/lib/messages";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import { AccessRecordsStore, type RecordsClient } from "../src/lib/sharing-records.svelte";
import { describeSharingError, issueRefusal } from "../src/lib/token-errors";
import type { AppError, CutResult, GatewayToken, InfraSnapshot } from "../src/lib/types";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
});
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const CORE_TOKEN_MESSAGE = "A API não reconheceu o token do app. Suba a infraestrutura pelo app, que gera o token, e tente de novo.";
const CORE_NOT_CONFIGURED = "A API não está configurada para a gestão do compartilhamento. Suba a infraestrutura pelo app, que gera o token, e tente de novo.";

function apiError(code: string, message: string, status = 401): AppError {
  return { code: "apiError", detail: null, api: { status, code, message } };
}

const text = (): string => h.target.textContent ?? "";

describe("FR-032: recusas do compartilhamento mantêm a mensagem do núcleo", () => {
  it("app_token_invalid e assistant_not_configured chegam com o texto do núcleo (e o texto genérico não aparece)", () => {
    expect(describeSharingError(apiError("app_token_invalid", CORE_TOKEN_MESSAGE))).toBe(CORE_TOKEN_MESSAGE);
    expect(describeSharingError(apiError("assistant_not_configured", CORE_NOT_CONFIGURED, 503))).toBe(CORE_NOT_CONFIGURED);
    expect(describeSharingError(apiError("app_token_invalid", CORE_TOKEN_MESSAGE))).not.toBe(messages.apiGenericError);
  });

  it("com a mensagem vazia cai no genérico em vez de mostrar texto vazio", () => {
    expect(describeSharingError(apiError("app_token_invalid", "  "))).toBe(messages.apiGenericError);
  });

  it("os demais erros seguem o mapeamento herdado", () => {
    const other = apiError("not_found", "Token não encontrado.", 404);
    expect(describeSharingError(other)).toBe(describeError(other));
    const unavailable: AppError = { code: "apiUnavailable", detail: null };
    expect(describeSharingError(unavailable)).toBe(describeError(unavailable));
  });

  it("a emissão de token mostra a mensagem do núcleo na recusa de credencial", () => {
    expect(issueRefusal(apiError("app_token_invalid", CORE_TOKEN_MESSAGE)).text).toBe(CORE_TOKEN_MESSAGE);
  });

  it("TokenList: a falha de revogação por app_token_invalid mostra o próximo passo", async () => {
    const token: GatewayToken = {
      id: 1, label: "Revisor", project_ids: [1], expires_at: "2027-01-01T12:00:00+00:00", cost_cap_usd: "5.250000", state: "active",
      computed_usd: "0.000000", unpriced_responses: 0, unpriced_limit: 50, local_zero_responses: 0, blocked_reason: null,
      created_at: "2026-12-01T10:00:00+00:00", revoked_at: null, last_used_at: null,
    };
    const client = {
      tokenList: vi.fn(async () => ({ tokens: [token] })),
      tokenIssue: vi.fn(),
      tokenRevoke: vi.fn(async () => {
        throw apiError("app_token_invalid", CORE_TOKEN_MESSAGE);
      }),
      settingsGet: vi.fn(),
      settingsSave: vi.fn(),
    } as unknown as SharingClient;
    const store = new SharingStore(client, () => null);
    await store.loadTokens();
    h.render(TokenList, { store, projectNames: new Map([[1, "Teses"]]), onNew: vi.fn(), onShowRecords: vi.fn() });
    await tick();
    h.button(messages.tokenRevoke)!.click();
    await tick();
    Array.from(h.target.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')).find((b) => b.textContent!.trim() === messages.tokenRevokeConfirm)!.click();
    await until(() => text().includes(CORE_TOKEN_MESSAGE));
    expect(text()).not.toContain(messages.apiGenericError);
  });

  it("AccessRecords: a falha de leitura por assistant_not_configured mostra a mensagem do núcleo", async () => {
    const list = vi.fn(async () => {
      throw apiError("assistant_not_configured", CORE_NOT_CONFIGURED, 503);
    });
    const recordsClient = { list, clear: vi.fn() } as unknown as RecordsClient;
    const sharingClient = { tokenList: vi.fn(async () => ({ tokens: [] })), tokenIssue: vi.fn(), tokenRevoke: vi.fn(), settingsGet: vi.fn(), settingsSave: vi.fn() } as unknown as SharingClient;
    const store = new SharingStore(sharingClient, () => null);
    const records = new AccessRecordsStore(recordsClient);
    await store.loadTokens();
    await records.select(1);
    h.render(AccessRecords, { store, records, tokenId: 1, onSelect: vi.fn() });
    await tick();
    expect(text()).toContain(CORE_NOT_CONFIGURED);
    expect(text()).not.toContain(messages.apiGenericError);
  });

  it("CutAccessDialog: a falha total do corte por app_token_invalid mostra a mensagem do núcleo", async () => {
    const cut = vi.fn(async (): Promise<CutResult> => {
      throw apiError("app_token_invalid", CORE_TOKEN_MESSAGE);
    });
    h.render(CutAccessDialog, { cut, onClose: vi.fn() });
    h.button(messages.cutConfirm)!.click();
    await until(() => text().includes(CORE_TOKEN_MESSAGE));
    expect(text()).not.toContain(messages.apiGenericError);
  });
});

function snapshot(over: Partial<InfraSnapshot> = {}): InfraSnapshot {
  return {
    runtime: { runtimes: [], inUse: "dockerDesktop", overall: "ready", dockerPath: "/usr/local/bin/docker", checkedAt: "2026-12-10T15:04:05Z" },
    services: [],
    operations: [],
    summary: "healthy",
    tunnel: {
      state: "on",
      reason: null,
      containerState: "running",
      gatewayHealthy: true,
      checkedAt: "2026-12-10T15:04:05Z",
      config: { tokenFile: "/Users/x/segredos/tunel.token", status: "ok", wideMode: false },
    },
    ...over,
  } as unknown as InfraSnapshot;
}

describe("FR-011: lembrete do túnel ligado tem a ação de cortar tudo", () => {
  it("SharingView repassa onCut ao painel do túnel: o lembrete mostra o botão e ele pede o corte", () => {
    const onCut = vi.fn();
    const client = { tokenList: vi.fn(async () => ({ tokens: [] })), tokenIssue: vi.fn(), tokenRevoke: vi.fn(), settingsGet: vi.fn(), settingsSave: vi.fn() } as unknown as SharingClient;
    const snap = snapshot();
    h.render(SharingView, {
      store: new SharingStore(client, () => snap),
      snapshot: snap,
      onOpenInfra: vi.fn(),
      onOpenAssistantSettings: vi.fn(),
      onCut,
      gate: readyGate(),
    });
    const reminder = h.target.querySelector<HTMLElement>(".tunnel-reminder");
    expect(reminder).not.toBeNull();
    const button = Array.from(reminder!.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === messages.sharingCutAll);
    expect(button).toBeDefined();
    button!.click();
    expect(onCut).toHaveBeenCalledTimes(1);
  });
});

describe("FR-033: parte do túnel recusada no corte", () => {
  it("o texto diz 'outra operação em andamento' sem atribuir a recusa só ao túnel", () => {
    expect(messages.cutTunnelBusy).toMatch(/outra operação em andamento/i);
    expect(messages.cutTunnelBusy).not.toMatch(/do túnel/i);
    expect(messages.cutTunnelBusy).toMatch(/tente de novo/i);
  });
});

describe("FR-034: etapa atual de cada parte durante o corte", () => {
  it("mostra uma linha por parte: o túnel com a etapa da operação cutAccess e os tokens em revogação", async () => {
    let finish: (value: CutResult) => void = () => {};
    const cut = vi.fn(() => new Promise<CutResult>((resolve) => { finish = resolve; }));
    const snap = snapshot({ operations: [{ kind: "cutAccess", stage: "runningDown", startedAt: "2026-12-10T15:04:06Z", result: null }] });
    h.render(CutAccessDialog, { cut, onClose: vi.fn(), snapshot: snap });
    h.button(messages.cutConfirm)!.click();
    await until(() => cut.mock.calls.length > 0);
    await tick();
    const parts = Array.from(h.target.querySelectorAll(".cut-part")).map((part) => part.textContent!.trim());
    expect(parts).toHaveLength(2);
    expect(parts[0]).toContain(messages.cutPartTunnel);
    expect(parts[0]).toContain(operationStageMessages.runningDown);
    expect(parts[1]).toContain(messages.cutPartTokens);
    expect(parts[1]).toContain(messages.cutTokensRevoking);
    finish({ tunnel: "stopped", tunnelManualCommand: null, tokens: "revoked", revokedTokens: 1, cancelledGenerations: 0, tokensErrorCode: null, complete: true, nothingToCut: false });
    await until(() => text().includes(messages.cutCompleteTitle));
  });

  it("sem a operação no retrato ainda, a parte do túnel diz que está em andamento (sem inventar etapa)", async () => {
    const cut = vi.fn(() => new Promise<CutResult>(() => {}));
    h.render(CutAccessDialog, { cut, onClose: vi.fn(), snapshot: snapshot() });
    h.button(messages.cutConfirm)!.click();
    await until(() => cut.mock.calls.length > 0);
    await tick();
    const parts = Array.from(h.target.querySelectorAll(".cut-part")).map((part) => part.textContent!.trim());
    expect(parts).toHaveLength(2);
    expect(parts[0]).toContain(messages.cutPartTunnel);
    expect(parts[0]).toContain(messages.cutTunnelWaiting);
  });
});

// FR-001 (10.1.1): o retrato inicial do núcleo (runtime.checkedAt vazio, nenhuma sondagem feita) não é uma leitura.
describe("FR-001: retrato inicial (runtime.checkedAt vazio) é 'não verificado'", () => {
  const initial = (): InfraSnapshot =>
    snapshot({
      runtime: { runtimes: [], inUse: null, overall: "noRuntime", dockerPath: null, checkedAt: "" },
      summary: "stopped",
      tunnel: { state: "off", reason: null, containerState: null, gatewayHealthy: null, checkedAt: "", config: { tokenFile: null, status: "missing", wideMode: false } },
    } as unknown as Partial<InfraSnapshot>);
  const client = { tokenList: vi.fn(async () => ({ tokens: [] })), tokenIssue: vi.fn(), tokenRevoke: vi.fn(), settingsGet: vi.fn(), settingsSave: vi.fn() } as unknown as SharingClient;

  it("TunnelPanel mostra 'verificando', sem pílula de estado, sem horário e sem ações de ligar", () => {
    const snap = initial();
    h.render(TunnelPanel, { store: new SharingStore(client, () => snap), snapshot: snap, onOpenInfra: vi.fn(), onOpenAssistantSettings: vi.fn(), gate: readyGate() });
    expect(h.target.querySelector(".state-pill")).toBeNull();
    expect(h.target.querySelector(".tunnel-state")!.textContent).toContain(messages.sharingInfraChecking);
    expect(text()).not.toContain(messages.sharingLastCheck);
    expect(h.target.querySelector<HTMLButtonElement>(".action-start-tunnel")!.disabled).toBe(true);
    expect(h.target.querySelector<HTMLButtonElement>(".action-stop-tunnel")!.disabled).toBe(true);
    expect(h.target.querySelector(".tunnel-blockers")!.textContent).toContain(messages.sharingInfraChecking);
  });

  it("SharingView não mostra o resumo do túnel e diz que verifica (sem afirmar 'sem Docker')", () => {
    const snap = initial();
    h.render(SharingView, { store: new SharingStore(client, () => snap), snapshot: snap, onOpenInfra: vi.fn(), onOpenAssistantSettings: vi.fn(), gate: readyGate() });
    expect(h.target.querySelector(".state-summary")).toBeNull();
    expect(h.target.querySelector(".sharing-infra-notice")!.textContent).toContain(messages.sharingInfraChecking);
    expect(h.target.querySelector(".sharing-infra-notice button")).toBeNull();
  });

  it("StatusBar não desenha o indicador de acesso externo com o retrato inicial", () => {
    const snap = initial();
    (snap.tunnel as { state: string }).state = "on";
    (snap as unknown as { pool: unknown }).pool = { state: "stopped" };
    h.render(StatusBar, { context: "x", snapshot: snap, onOpenInfra: vi.fn(), onCut: vi.fn() });
    expect(h.target.querySelector(".status-external")).toBeNull();
  });
});
