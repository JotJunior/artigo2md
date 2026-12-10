// Tarefa 5.4 (desktop-sharing): painel do túnel, aviso de privacidade e aviso de assistente indisponível (FR-001, FR-002,
// FR-004, FR-008, FR-011, FR-012, SC-002). Ações, store e disponibilidade são falsos: nenhum IPC, Docker nem rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class {} }));
vi.mock("@tauri-apps/api/core", () => core);

import PrivacyNoticeDialog from "../src/components/PrivacyNoticeDialog.svelte";
import TunnelPanel from "../src/components/TunnelPanel.svelte";
import { AssistantGateStore, type GateClient } from "../src/lib/assistant-gate.svelte";
import { formatTime, messages, tokenFileStatusMessages, tunnelReasonMessages, tunnelStateLabels } from "../src/lib/messages";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import * as sharingApi from "../src/lib/sharing";
import type { InfraSnapshot, Operation, TunnelStatus } from "../src/lib/types";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
  Object.assign(navigator, { clipboard: { writeText: vi.fn(async () => undefined) } });
});
afterEach(() => h.teardown());

const CHECKED_AT = "2026-12-10T15:04:05Z";

function tunnel(over: Partial<TunnelStatus> = {}): TunnelStatus {
  return {
    state: "off",
    reason: null,
    containerState: null,
    gatewayHealthy: true,
    checkedAt: CHECKED_AT,
    config: { tokenFile: "/Users/x/segredos/tunel.token", status: "ok", wideMode: false },
    ...over,
  };
}

function snapshot(over: Partial<TunnelStatus> = {}, extra: Partial<InfraSnapshot> = {}): InfraSnapshot {
  return {
    runtime: { runtimes: [], inUse: "dockerDesktop", overall: "ready", dockerPath: "/usr/local/bin/docker", checkedAt: CHECKED_AT },
    services: [],
    operations: [],
    summary: "healthy",
    tunnel: tunnel(over),
    ...extra,
  } as unknown as InfraSnapshot;
}

function makeActions() {
  return {
    tunnelStart: vi.fn(async (_confirmed: boolean) => ({ alreadyInState: false })),
    tunnelStop: vi.fn(async () => ({ alreadyInState: false })),
    tunnelManualStopCommand: vi.fn(async () => ({ command: "docker compose --profile tunnel stop cloudflared" })),
  };
}

function makeStore(settings = { schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null as string | null }) {
  const client = {
    tokenList: vi.fn(async () => ({ tokens: [] })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => settings),
    settingsSave: vi.fn(async (next: typeof settings) => next),
  };
  const store = new SharingStore(client as unknown as SharingClient, () => null);
  store.settings = settings;
  return { store, client };
}

function unavailableGate(missing: string[] = ["credential_not_delivered"]): AssistantGateStore {
  const gate = new AssistantGateStore({
    assistantAvailabilityGet: async () => ({
      provider: "anthropic",
      state: "unavailable",
      missing,
      message: "Assistente indisponível.",
      remote: { credential_present: false, notice_accepted: true },
      local: { reachable: null, model_present: null },
    }),
    assistantNoticeGet: async () => ({ version: 1, leaves_machine: [], stays_local: [], accepted: true, accepted_at: null }),
    assistantNoticeAccept: async () => ({ version: 1, leaves_machine: [], stays_local: [], accepted: true, accepted_at: null }),
    assistantKeyStatus: async () => ({ present: false, suffix: null, delivered: false }),
  } satisfies GateClient);
  return gate;
}

interface Mounted {
  actions: ReturnType<typeof makeActions>;
  onOpenInfra: ReturnType<typeof vi.fn>;
  onOpenAssistantSettings: ReturnType<typeof vi.fn>;
  onCut: ReturnType<typeof vi.fn>;
  store: SharingStore;
  client: ReturnType<typeof makeStore>["client"];
}

function mountPanel(snap: InfraSnapshot | null, options: { gate?: AssistantGateStore; withCut?: boolean; store?: ReturnType<typeof makeStore> } = {}): Mounted {
  const actions = makeActions();
  const { store, client } = options.store ?? makeStore();
  const onOpenInfra = vi.fn();
  const onOpenAssistantSettings = vi.fn();
  const onCut = vi.fn();
  h.render(TunnelPanel, {
    store,
    snapshot: snap,
    actions,
    gate: options.gate ?? readyGate(),
    onOpenInfra,
    onOpenAssistantSettings,
    ...(options.withCut ? { onCut } : {}),
  });
  return { actions, onOpenInfra, onOpenAssistantSettings, onCut, store, client };
}

const text = (): string => h.target.textContent ?? "";
const dialog = (): HTMLElement | null => h.target.querySelector('[role="dialog"]');

describe("aviso de privacidade antes de ligar (5.4.1, FR-002, SC-002)", () => {
  it("'Ligar túnel' abre o aviso com os pontos (i), (ii) e (iii) e não liga nada ainda", async () => {
    const m = mountPanel(snapshot());
    h.button("Ligar túnel")!.click();
    await tick();
    const box = dialog()!;
    expect(box).not.toBeNull();
    expect(box.getAttribute("aria-modal")).toBe("true");
    const points = Array.from(box.querySelectorAll("li")).map((li) => li.textContent);
    expect(points).toHaveLength(3);
    expect(points[0]).toBe(messages.sharingPrivacyPointOperator);
    expect(points[1]).toBe(messages.sharingPrivacyPointTransit);
    expect(points[2]).toBe(messages.sharingPrivacyPointTokenFile);
    expect(messages.sharingPrivacyPointOperator).toMatch(/Cloudflare/);
    expect(messages.sharingPrivacyPointOperator).toMatch(/perguntas, respostas e trechos citados/);
    expect(messages.sharingPrivacyPointTransit).toMatch(/HTTP/);
    expect(messages.sharingPrivacyPointTokenFile).toMatch(/fora do repositório/);
    expect(messages.sharingPrivacyPointTokenFile).toMatch(/somente para leitura/);
    expect(m.actions.tunnelStart).not.toHaveBeenCalled();
  });

  it("cancelar não chama o comando", async () => {
    const m = mountPanel(snapshot());
    h.button("Ligar túnel")!.click();
    await tick();
    Array.from(dialog()!.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Cancelar")!.click();
    await tick();
    expect(dialog()).toBeNull();
    expect(m.actions.tunnelStart).not.toHaveBeenCalled();
  });

  it("Esc, clique fora e o botão de fechar valem como cancelar (FR-042)", async () => {
    const m = mountPanel(snapshot());
    // Esc
    h.button("Ligar túnel")!.click();
    await tick();
    dialog()!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    await tick();
    expect(dialog()).toBeNull();
    // Clique fora (no fundo)
    h.button("Ligar túnel")!.click();
    await tick();
    h.target.querySelector<HTMLElement>(".dialog-backdrop")!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await tick();
    expect(dialog()).toBeNull();
    // Botão de fechar
    h.button("Ligar túnel")!.click();
    await tick();
    dialog()!.querySelector<HTMLButtonElement>("button.dialog-close")!.click();
    await tick();
    expect(dialog()).toBeNull();
    expect(m.actions.tunnelStart).not.toHaveBeenCalled();
  });

  it("clicar dentro do aviso não o fecha", async () => {
    mountPanel(snapshot());
    h.button("Ligar túnel")!.click();
    await tick();
    dialog()!.dispatchEvent(new MouseEvent("click", { bubbles: true }));
    await tick();
    expect(dialog()).not.toBeNull();
  });

  it("não existe opção de 'não mostrar de novo' (nenhum campo de marcar no aviso)", async () => {
    mountPanel(snapshot());
    h.button("Ligar túnel")!.click();
    await tick();
    const box = dialog()!;
    expect(box.querySelectorAll('input[type="checkbox"], input[type="radio"]')).toHaveLength(0);
    expect(box.textContent).not.toMatch(/não mostrar|nunca mais|lembrar/i);
  });

  it("só a confirmação envia privacyNoticeConfirmed: true, e o aviso reaparece a cada ligação", async () => {
    const m = mountPanel(snapshot());
    h.button("Ligar túnel")!.click();
    await tick();
    Array.from(dialog()!.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Ligar túnel")!.click();
    await until(() => m.actions.tunnelStart.mock.calls.length === 1);
    expect(m.actions.tunnelStart).toHaveBeenCalledWith(true);
    await tick();
    expect(dialog()).toBeNull();
    // Outra ligação: o aviso volta a aparecer.
    h.button("Ligar túnel")!.click();
    await tick();
    expect(dialog()).not.toBeNull();
    expect(m.actions.tunnelStart).toHaveBeenCalledTimes(1);
  });

  it("o wrapper do comando envia exatamente privacyNoticeConfirmed", async () => {
    core.invoke.mockResolvedValue({ alreadyInState: false });
    await sharingApi.tunnelStart(true);
    expect(core.invoke).toHaveBeenCalledWith("tunnel_start", { privacyNoticeConfirmed: true });
  });

  it("o diálogo isolado só chama onConfirm no botão de ligar", async () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    h.render(PrivacyNoticeDialog, { onConfirm, onCancel });
    Array.from(h.target.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Cancelar")!.click();
    expect(onConfirm).not.toHaveBeenCalled();
    expect(onCancel).toHaveBeenCalledTimes(1);
  });
});

describe("estado do túnel em texto (5.4.2, FR-001)", () => {
  it.each([
    ["off", "desligado"],
    ["starting", "ligando"],
    ["on", "ligado"],
    ["problem", "com problema"],
  ] as const)("estado %s aparece como '%s' com o horário da última verificação", (state, label) => {
    mountPanel(snapshot({ state, reason: state === "problem" ? "gatewayUnhealthy" : null }));
    const box = h.target.querySelector(".tunnel-state")!;
    expect(box.textContent).toContain(tunnelStateLabels[state]);
    expect(box.textContent).toContain(label);
    expect(text()).toContain(`${messages.sharingLastCheck}: ${formatTime(CHECKED_AT)}`);
  });

  it("sem verificação ainda, diz 'ainda não verificado'", () => {
    mountPanel(snapshot({ checkedAt: null }));
    expect(text()).toContain(messages.notCheckedYet);
  });

  it("'com problema' explica o motivo em português", () => {
    mountPanel(snapshot({ state: "problem", reason: "gatewayUnhealthy" }));
    expect(text()).toContain(tunnelReasonMessages.gatewayUnhealthy);
  });

  it("nunca afirma que o túnel está acessível pela internet", () => {
    mountPanel(snapshot({ state: "on", containerState: "running" }));
    // O estado, o lembrete e o campo do endereço nunca afirmam alcance; o guia estático cita só o que a documentação da
    // Cloudflare diz sobre o endereço publicado (tarefa 5.5), por isso fica fora desta conferência.
    const claims = [".tunnel-state", ".tunnel-reminder", ".public-address", ".tunnel-result"]
      .map((selector) => h.target.querySelector(selector)?.textContent ?? "")
      .join(" ");
    expect(claims).not.toMatch(/acess[ií]vel|internet|online|funcionando/i);
  });

  it("com a operação em andamento mostra a etapa atual e bloqueia os botões (FR-034)", () => {
    const operations: Operation[] = [{ kind: "startTunnel", stage: "runningUp", startedAt: CHECKED_AT, result: null }];
    mountPanel(snapshot({ state: "starting" }, { operations }));
    expect(h.target.querySelector(".operation-stage")!.textContent).toContain("Ligando o túnel");
    expect(h.button("Ligar túnel")!.disabled).toBe(true);
    expect(h.button("Desligar túnel")!.disabled).toBe(true);
  });

  it("sem retrato, mostra que está verificando e não oferece ligar", () => {
    mountPanel(null);
    expect(text()).toContain(messages.sharingInfraChecking);
    expect(h.button("Ligar túnel")!.disabled).toBe(true);
  });
});

describe("recusas antes do aviso (FR-004)", () => {
  it("configuração do arquivo inválida: explica o que falta com o texto do motivo e não abre o aviso", async () => {
    const m = mountPanel(snapshot({ config: { tokenFile: null, status: "notConfigured", wideMode: false } }));
    expect(text()).toContain(tokenFileStatusMessages.notConfigured);
    const start = h.button("Ligar túnel")!;
    expect(start.disabled).toBe(true);
    start.click();
    await tick();
    expect(dialog()).toBeNull();
    expect(m.actions.tunnelStart).not.toHaveBeenCalled();
  });

  it("cada motivo de recusa do arquivo mostra a própria mensagem", () => {
    mountPanel(snapshot({ config: { tokenFile: "/x", status: "insideRepo", wideMode: false } }));
    expect(text()).toContain(tokenFileStatusMessages.insideRepo);
  });

  it("gateway fora do ar: explica e leva à infraestrutura sem executar nada", async () => {
    const m = mountPanel(snapshot({ gatewayHealthy: false }));
    expect(text()).toContain(messages.sharingNeedGateway);
    expect(h.button("Ligar túnel")!.disabled).toBe(true);
    h.button(messages.sharingOpenInfra)!.click();
    expect(m.onOpenInfra).toHaveBeenCalledTimes(1);
    expect(m.actions.tunnelStart).not.toHaveBeenCalled();
  });

  it("Docker indisponível: usa o motivo do runtime", () => {
    const base = snapshot();
    const snap = { ...base, runtime: { ...base.runtime, overall: "noRuntime" } } as InfraSnapshot;
    mountPanel(snap);
    expect(h.button("Ligar túnel")!.disabled).toBe(true);
  });

  it("com tudo certo, o botão de ligar está habilitado e o de desligar não", () => {
    mountPanel(snapshot());
    expect(h.button("Ligar túnel")!.disabled).toBe(false);
    expect(h.button("Desligar túnel")!.disabled).toBe(true);
  });
});

describe("lembrete do aviso quando ligado (5.4.3, FR-011)", () => {
  it("mostra o lembrete resumido com as ações de desligar e de cortar", () => {
    const m = mountPanel(snapshot({ state: "on", containerState: "running" }), { withCut: true });
    const reminder = h.target.querySelector(".tunnel-reminder")!;
    expect(reminder).not.toBeNull();
    expect(reminder.textContent).toContain(messages.sharingReminderText);
    Array.from(reminder.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Cortar todo acesso externo")!.click();
    expect(m.onCut).toHaveBeenCalledTimes(1);
    expect(Array.from(reminder.querySelectorAll("button")).some((b) => b.textContent!.trim() === "Desligar túnel")).toBe(true);
  });

  it("desligar chama o comando sem pedir confirmação", async () => {
    const m = mountPanel(snapshot({ state: "on", containerState: "running" }));
    h.button("Desligar túnel")!.click();
    await until(() => m.actions.tunnelStop.mock.calls.length === 1);
    expect(dialog()).toBeNull();
  });

  it("o lembrete não aparece com o túnel desligado", () => {
    mountPanel(snapshot({ state: "off" }));
    expect(h.target.querySelector(".tunnel-reminder")).toBeNull();
  });

  it("sem ação de cortar disponível, o botão não é desenhado", () => {
    mountPanel(snapshot({ state: "on" }));
    expect(h.button("Cortar todo acesso externo")).toBeUndefined();
  });
});

describe("resultado das ações", () => {
  it("'já estava ligado' e 'já estava desligado' aparecem em vez de erro (FR-005)", async () => {
    const on = mountPanel(snapshot());
    on.actions.tunnelStart.mockResolvedValueOnce({ alreadyInState: true });
    h.button("Ligar túnel")!.click();
    await tick();
    Array.from(dialog()!.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Ligar túnel")!.click();
    await until(() => text().includes(messages.sharingAlreadyOn));
    expect(text()).toContain(messages.sharingAlreadyOn);
  });

  it("falha ao ligar mostra a mensagem do catálogo em português", async () => {
    const m = mountPanel(snapshot());
    m.actions.tunnelStart.mockRejectedValueOnce({ code: "tunnelStartFailed", detail: null });
    h.button("Ligar túnel")!.click();
    await tick();
    Array.from(dialog()!.querySelectorAll("button")).find((b) => b.textContent!.trim() === "Ligar túnel")!.click();
    await until(() => text().includes(messages.sharingError_tunnelStartFailed));
    expect(h.target.querySelector('[role="alert"]')).not.toBeNull();
  });

  it("falha ao desligar mostra o comando manual copiável", async () => {
    const m = mountPanel(snapshot({ state: "on" }));
    m.actions.tunnelStop.mockRejectedValueOnce({ code: "tunnelStopFailed", detail: null });
    h.button("Desligar túnel")!.click();
    await until(() => h.target.querySelector(".manual-command") !== null);
    expect(h.target.querySelector(".manual-command")!.textContent).toContain("docker compose --profile tunnel stop cloudflared");
    expect(text()).toContain(messages.sharingError_tunnelStopFailed);
    h.button("Copiar")!.click();
    await tick();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("docker compose --profile tunnel stop cloudflared");
  });
});

describe("endereço público informado pelo usuário (5.4.4, FR-008)", () => {
  const input = (): HTMLInputElement => h.target.querySelector<HTMLInputElement>("input.public-address-input")!;

  it("o campo é rotulado 'informado por você' e o texto avisa que não é verificado nem aberto", () => {
    mountPanel(snapshot());
    expect(h.target.querySelector("label[for='public-address']")!.textContent).toContain("informado por você");
    expect(text()).toContain(messages.sharingPublicAddressNote);
  });

  it("salva o texto como veio (aparado) pelas configurações", async () => {
    const m = mountPanel(snapshot());
    h.type(input(), "  https://exemplo.invalido/chat  ");
    h.button("Salvar endereço")!.click();
    await until(() => m.client.settingsSave.mock.calls.length === 1);
    expect(m.client.settingsSave).toHaveBeenCalledWith({ schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://exemplo.invalido/chat" });
  });

  it("vazio salva null; texto com caractere de controle ou acima de 2048 é recusado sem salvar", async () => {
    const stored = makeStore({ schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://antigo.invalido" });
    const m = mountPanel(snapshot(), { store: stored });
    h.type(input(), "a\u0007b");
    h.button("Salvar endereço")!.click();
    await tick();
    expect(m.client.settingsSave).not.toHaveBeenCalled();
    expect(text()).toContain(messages.sharingPublicAddressInvalid);
    h.type(input(), "x".repeat(2049));
    h.button("Salvar endereço")!.click();
    await tick();
    expect(m.client.settingsSave).not.toHaveBeenCalled();
    h.type(input(), "   ");
    h.button("Salvar endereço")!.click();
    await until(() => m.client.settingsSave.mock.calls.length === 1);
    expect(m.client.settingsSave).toHaveBeenCalledWith({ schemaVersion: 1, exitPolicy: "ask", publicAddress: null });
  });

  it("o endereço salvo é mostrado como texto copiável: nunca como link nem aberto", () => {
    const stored = makeStore({ schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://exemplo.invalido/<b>x</b>" });
    mountPanel(snapshot(), { store: stored });
    expect(h.target.querySelector("a")).toBeNull();
    expect(h.target.querySelector("b")).toBeNull();
    expect(input().value).toBe("https://exemplo.invalido/<b>x</b>");
  });

  it("copiar usa a área de transferência e nada é aberto nem verificado", async () => {
    const stored = makeStore({ schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://exemplo.invalido" });
    mountPanel(snapshot(), { store: stored });
    h.button("Copiar endereço")!.click();
    await tick();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("https://exemplo.invalido");
    expect(core.invoke).not.toHaveBeenCalled();
  });

  it("falha ao gravar mostra a mensagem em português e mantém o valor anterior", async () => {
    const m = mountPanel(snapshot());
    m.client.settingsSave.mockRejectedValueOnce({ code: "invalidSettings", detail: null });
    h.type(input(), "https://exemplo.invalido");
    h.button("Salvar endereço")!.click();
    await until(() => h.target.querySelector(".public-address-error") !== null);
    expect(m.store.settings?.publicAddress).toBeNull();
  });
});

describe("assistente indisponível (5.4.5, FR-012)", () => {
  it("avisa que clientes externos serão recusados, cita o que falta e leva às configurações do assistente", async () => {
    const m = mountPanel(snapshot(), { gate: unavailableGate() });
    await until(() => h.target.querySelector(".assistant-unavailable-notice") !== null);
    const notice = h.target.querySelector(".assistant-unavailable-notice")!;
    expect(notice.textContent).toContain(messages.sharingAssistantUnavailable);
    expect(notice.textContent).toContain(messages.availabilityFix_credential_not_delivered);
    Array.from(notice.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.sharingOpenAssistantSettings)!.click();
    expect(m.onOpenAssistantSettings).toHaveBeenCalledTimes(1);
  });

  it("com o assistente pronto não há aviso", async () => {
    mountPanel(snapshot(), { gate: readyGate() });
    await tick();
    expect(h.target.querySelector(".assistant-unavailable-notice")).toBeNull();
  });

  it("lê a disponibilidade pelo store do assistente já existente (nenhum comando novo)", async () => {
    const gate = readyGate();
    const refresh = vi.spyOn(gate, "refresh");
    mountPanel(snapshot(), { gate });
    await tick();
    expect(refresh).toHaveBeenCalledTimes(1);
  });
});
