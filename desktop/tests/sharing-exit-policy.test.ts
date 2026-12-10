// Tarefa 7.3 (desktop-sharing): preferência de saída com o túnel ligado em Configurações (FR-013(b); data-model
// `SharingSettings`). Cliente falso: nenhum IPC, nenhuma rede. Só o valor da preferência é gravado (o resto das
// configurações é devolvido como veio).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import SettingsView from "../src/components/SettingsView.svelte";
import TunnelPanel from "../src/components/TunnelPanel.svelte";
import { exitPolicyLabels, messages } from "../src/lib/messages";
import { DEFAULT_SETTINGS, SettingsStore } from "../src/lib/settings.svelte";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { ExitPolicy, SharingSettings } from "../src/lib/types";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

function makeStore(initial: Partial<SharingSettings> = {}) {
  const stored: SharingSettings = { schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://exemplo.invalido/chat", ...initial };
  const client = {
    tokenList: vi.fn(async () => ({ tokens: [] })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => stored),
    settingsSave: vi.fn(async (next: SharingSettings) => next),
  };
  return { store: new SharingStore(client as unknown as SharingClient, () => null), client };
}

function mountSettings(store: SharingStore): void {
  const settings = new SettingsStore({ saveSettings: vi.fn(async (s) => ({ ...s })), resetSettings: vi.fn(async () => ({ ...DEFAULT_SETTINGS })) });
  settings.init({ ...DEFAULT_SETTINGS });
  h.render(SettingsView, { store: settings, sharingStore: store });
}

const radio = (policy: ExitPolicy): HTMLInputElement => h.target.querySelector<HTMLInputElement>(`input[name="exit-policy"][value="${policy}"]`)!;
const group = (): HTMLElement | null => h.target.querySelector<HTMLElement>("fieldset.exit-policy");

describe("7.3.1: controle em Configurações", () => {
  it("o padrão é 'perguntar a cada vez', com as três opções em português e a explicação do escopo", async () => {
    const { store } = makeStore();
    mountSettings(store);
    await until(() => radio("ask") !== null && store.settings !== null);
    await tick();
    expect(group()!.querySelector("legend")!.textContent).toBe(messages.exitPolicyTitle);
    expect(radio("ask").checked).toBe(true);
    expect(radio("stopAndExit").checked).toBe(false);
    expect(radio("exitWithoutStopping").checked).toBe(false);
    for (const policy of ["ask", "stopAndExit", "exitWithoutStopping"] as const) expect(group()!.textContent).toContain(exitPolicyLabels[policy]);
    expect(exitPolicyLabels.ask).toBe("Perguntar a cada vez");
    expect(exitPolicyLabels.stopAndExit).toBe("Sempre desligar e sair");
    expect(exitPolicyLabels.exitWithoutStopping).toBe("Sempre sair sem desligar");
    expect(group()!.textContent).toContain(messages.exitPolicyHint);
  });

  it("guarda 'sempre desligar e sair' e depois 'sempre sair sem desligar', e volta a 'perguntar'", async () => {
    const { store, client } = makeStore();
    mountSettings(store);
    await until(() => store.settings !== null);
    await tick();

    radio("stopAndExit").click();
    await until(() => client.settingsSave.mock.calls.length === 1);
    await tick();
    expect(client.settingsSave).toHaveBeenLastCalledWith({ schemaVersion: 1, exitPolicy: "stopAndExit", publicAddress: "https://exemplo.invalido/chat" });
    expect(radio("stopAndExit").checked).toBe(true);

    radio("exitWithoutStopping").click();
    await until(() => client.settingsSave.mock.calls.length === 2);
    await tick();
    expect(client.settingsSave).toHaveBeenLastCalledWith({ schemaVersion: 1, exitPolicy: "exitWithoutStopping", publicAddress: "https://exemplo.invalido/chat" });
    expect(radio("exitWithoutStopping").checked).toBe(true);

    radio("ask").click();
    await until(() => client.settingsSave.mock.calls.length === 3);
    await tick();
    expect(client.settingsSave).toHaveBeenLastCalledWith({ schemaVersion: 1, exitPolicy: "ask", publicAddress: "https://exemplo.invalido/chat" });
    expect(radio("ask").checked).toBe(true);
  });

  it("mostra a preferência já guardada", async () => {
    const { store } = makeStore({ exitPolicy: "stopAndExit" });
    mountSettings(store);
    await until(() => store.settings !== null);
    await tick();
    expect(radio("stopAndExit").checked).toBe(true);
    expect(radio("ask").checked).toBe(false);
  });

  it("falha ao gravar avisa em português e mantém a preferência anterior", async () => {
    const { store, client } = makeStore();
    client.settingsSave.mockRejectedValueOnce({ code: "invalidSettings", detail: null });
    mountSettings(store);
    await until(() => store.settings !== null);
    await tick();
    radio("stopAndExit").click();
    await until(() => group()!.querySelector("[role=alert]") !== null);
    expect(group()!.querySelector("[role=alert]")!.textContent!.length).toBeGreaterThan(0);
    expect(radio("ask").checked).toBe(true);
    expect(store.settings!.exitPolicy).toBe("ask");
  });

  it("sem conseguir ler as configurações do túnel, avisa e não oferece gravar às cegas", async () => {
    const { store, client } = makeStore();
    client.settingsGet.mockRejectedValue({ code: "io", detail: null });
    mountSettings(store);
    await until(() => group() !== null && group()!.querySelector("[role=alert]") !== null);
    expect(group()!.querySelector("[role=alert]")!.textContent).toContain(messages.exitPolicyLoadFailed);
    expect(Array.from(group()!.querySelectorAll<HTMLInputElement>("input")).every((input) => input.disabled)).toBe(true);
  });
});

describe("7.3.3: só o valor da preferência é persistido", () => {
  it("o objeto enviado tem só as três chaves do contrato, sem token do app nem texto da tela", async () => {
    const { store, client } = makeStore();
    mountSettings(store);
    await until(() => store.settings !== null);
    await tick();
    radio("stopAndExit").click();
    await until(() => client.settingsSave.mock.calls.length === 1);
    const sent = client.settingsSave.mock.calls[0]![0] as unknown as Record<string, unknown>;
    expect(Object.keys(sent).sort()).toEqual(["exitPolicy", "publicAddress", "schemaVersion"]);
    expect(JSON.stringify(sent)).not.toMatch(/token|confirmed|command/i);
  });
});

describe("7.3.1: a preferência vigente também na área 'Compartilhamento'", () => {
  for (const policy of ["ask", "stopAndExit", "exitWithoutStopping"] as const) {
    it(`mostra '${exitPolicyLabels[policy]}' no painel do túnel`, async () => {
      const { store } = makeStore({ exitPolicy: policy });
      h.render(TunnelPanel, { store, snapshot: null, gate: readyGate(), onOpenInfra: vi.fn(), onOpenAssistantSettings: vi.fn() });
      await until(() => store.settings !== null);
      await tick();
      const line = h.target.querySelector<HTMLElement>(".exit-policy-current")!;
      expect(line.textContent).toContain(messages.exitPolicyCurrentLabel);
      expect(line.textContent).toContain(exitPolicyLabels[policy]);
      expect(line.textContent).toContain(messages.exitPolicyWhere);
    });
  }
});
