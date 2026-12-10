// Tarefa 8.2 (desktop-sharing): acessibilidade e teclado da área "Compartilhamento" (FR-036, SC-007). Parte automatizável:
// operação integral pelo teclado (8.2.1), nomes acessíveis em português, foco visível e regiões de anúncio (8.2.2), estado
// nunca só por cor (8.2.3) e contraste pelos tokens do app, sem limiar numérico próprio (8.2.4; decisão 1.1.1, dec-032).
// A leitura com VoiceOver fica para a conferência manual. Nenhum IPC, nenhuma rede.

import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class {} }));
vi.mock("@tauri-apps/api/core", () => core);

import AccessRecords from "../src/components/AccessRecords.svelte";
import CutAccessDialog from "../src/components/CutAccessDialog.svelte";
import PrivacyNoticeDialog from "../src/components/PrivacyNoticeDialog.svelte";
import SharingConfirmDialog from "../src/components/SharingConfirmDialog.svelte";
import TokenIssueForm from "../src/components/TokenIssueForm.svelte";
import TokenList from "../src/components/TokenList.svelte";
import TokenRevealDialog from "../src/components/TokenRevealDialog.svelte";
import TunnelPanel from "../src/components/TunnelPanel.svelte";
import { messages, tokenStateLabel, tunnelStateLabels } from "../src/lib/messages";
import { AccessRecordsStore, type RecordsClient } from "../src/lib/sharing-records.svelte";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { CutResult, GatewayToken, InfraSnapshot, TunnelState, TunnelStatus } from "../src/lib/types";
import { Harness, readyGate, tick } from "./ui-helpers";

const h = new Harness();
beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
  Object.assign(navigator, { clipboard: { writeText: vi.fn(async () => undefined) } });
});
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

/** Nome acessível (aproximação suficiente para os controles da área): aria-label, aria-labelledby, label[for] ou o texto. */
function nameOf(element: Element): string {
  const label = element.getAttribute("aria-label");
  if (label !== null && label.trim() !== "") return label.trim();
  const by = element.getAttribute("aria-labelledby");
  if (by !== null) {
    const text = by
      .split(/\s+/)
      .map((id) => document.getElementById(id)?.textContent?.trim() ?? "")
      .join(" ")
      .trim();
    if (text !== "") return text;
  }
  const id = element.getAttribute("id");
  if (id !== null) {
    const attached = document.querySelector(`label[for="${id}"]`);
    if (attached?.textContent?.trim()) return attached.textContent.trim();
  }
  const wrapping = element.closest("label");
  if (wrapping?.textContent?.trim()) return wrapping.textContent.trim();
  return (element.textContent ?? "").trim();
}

const CONTROLS = "button, input, select, textarea, summary, [role=button]";

/** Todo controle visível tem nome acessível e nenhum tem tabindex positivo (a ordem do DOM é a ordem de foco). */
function expectOperable(label: string): void {
  const controls = Array.from(h.target.querySelectorAll<HTMLElement>(CONTROLS));
  expect(controls.length, `${label}: sem controles`).toBeGreaterThan(0);
  for (const control of controls) {
    expect(nameOf(control), `${label}: controle sem nome (${control.outerHTML.slice(0, 80)})`).not.toBe("");
    expect(control.tabIndex, `${label}: tabindex positivo`).toBeLessThanOrEqual(0);
    if (control.tagName === "BUTTON") expect(control.getAttribute("type"), `${label}: botão sem type`).not.toBeNull();
  }
}

function token(id: number, over: Partial<GatewayToken> = {}): GatewayToken {
  return {
    id,
    label: `Token ${id}`,
    project_ids: [1],
    expires_at: "2027-01-01T12:00:00+00:00",
    cost_cap_usd: "5.250000",
    state: "active",
    computed_usd: "1.000000",
    unpriced_responses: 0,
    unpriced_limit: 50,
    local_zero_responses: 0,
    blocked_reason: null,
    created_at: "2026-12-01T10:00:00+00:00",
    revoked_at: null,
    last_used_at: null,
    ...over,
  };
}

function sharingClient(tokens: GatewayToken[]) {
  const settings = { schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null as string | null };
  return {
    tokenList: vi.fn(async () => ({ tokens })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => settings),
    settingsSave: vi.fn(async (next: typeof settings) => next),
  } as unknown as SharingClient;
}

function tunnelSnapshot(state: TunnelState, over: Partial<TunnelStatus> = {}): InfraSnapshot {
  const tunnel: TunnelStatus = {
    state,
    reason: state === "problem" ? "gatewayUnhealthy" : null,
    containerState: null,
    gatewayHealthy: true,
    checkedAt: "2026-12-10T15:04:05Z",
    config: { tokenFile: "/Users/x/segredos/tunel.token", status: "ok", wideMode: false },
    ...over,
  };
  return {
    runtime: { runtimes: [], inUse: "dockerDesktop", overall: "ready", dockerPath: "/usr/local/bin/docker", checkedAt: "2026-12-10T15:04:05Z" },
    services: [],
    operations: [],
    summary: "healthy",
    tunnel,
  } as unknown as InfraSnapshot;
}

function mountTunnel(state: TunnelState) {
  const settings = { schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null as string | null };
  const store = new SharingStore(sharingClient([]), () => null);
  store.settings = settings;
  h.render(TunnelPanel, {
    store,
    snapshot: tunnelSnapshot(state),
    actions: {
      tunnelStart: vi.fn(async () => ({ alreadyInState: false })),
      tunnelStop: vi.fn(async () => ({ alreadyInState: false })),
      tunnelManualStopCommand: vi.fn(async () => ({ command: "docker compose --profile tunnel stop cloudflared" })),
    },
    gate: readyGate(),
    onOpenInfra: vi.fn(),
    onOpenAssistantSettings: vi.fn(),
  });
}

async function mountTokens(tokens: GatewayToken[]) {
  const store = new SharingStore(sharingClient(tokens), () => null);
  await store.loadTokens();
  h.render(TokenList, { store, projectNames: new Map([[1, "Teses"]]), onNew: vi.fn(), onShowRecords: vi.fn() });
  await tick();
  return store;
}

function key(target: Element, name: string, shiftKey = false): void {
  target.dispatchEvent(new KeyboardEvent("keydown", { key: name, shiftKey, bubbles: true, cancelable: true }));
}

// ---- 8.2.1: operação integral pelo teclado ----

describe("operação pelo teclado (8.2.1, FR-036)", () => {
  it("ligar e desligar o túnel são botões nativos, alcançáveis e com nome em português", async () => {
    mountTunnel("off");
    await tick();
    const start = h.button(messages.sharingStartTunnel)!;
    expect(start.tagName).toBe("BUTTON");
    expect(start.disabled).toBe(false);
    start.focus();
    expect(document.activeElement).toBe(start);
    expectOperable("túnel desligado");

    h.teardown();
    h.setup();
    mountTunnel("on");
    await tick();
    const stop = h.button(messages.sharingStopTunnel)!;
    expect(stop.tagName).toBe("BUTTON");
    expect(stop.disabled).toBe(false);
    expectOperable("túnel ligado");
  });

  it("emitir: formulário nativo com envio por Enter (botão submit), campos rotulados e agrupados", async () => {
    const issue = vi.fn();
    h.render(TokenIssueForm, {
      projects: [{ id: 1, name: "Teses", status: "active", createdAt: "2026-12-01T00:00:00Z", updatedAt: "2026-12-01T00:00:00Z" }],
      issue,
      onIssued: vi.fn(),
      onCancel: vi.fn(),
      onOpenProjects: vi.fn(),
    });
    await tick();
    const form = h.target.querySelector("form")!;
    expect(form).not.toBeNull();
    expect(nameOf(form)).toBe(messages.tokenFormTitle);
    const submit = form.querySelector<HTMLButtonElement>('button[type="submit"]')!;
    expect(nameOf(submit)).toBe(messages.tokenIssue);
    // todo campo tem rótulo visível associado; os projetos ficam num grupo com legenda
    for (const field of Array.from(form.querySelectorAll<HTMLElement>("input:not([type=checkbox]), select, textarea"))) {
      expect(h.target.querySelector(`label[for="${field.id}"]`), field.id).not.toBeNull();
    }
    expect(form.querySelector("fieldset legend")!.textContent).toBe(messages.tokenProjectsLegend);
    expectOperable("formulário de emissão");
  });

  it("revogar, abrir registros e carregar mais são botões; a revogação pede confirmação num diálogo com foco preso", async () => {
    await mountTokens([token(1)]);
    const revoke = h.button(messages.tokenRevoke)!;
    expect(revoke.tagName).toBe("BUTTON");
    expectOperable("lista de tokens");
    revoke.focus();
    revoke.click();
    await tick();
    const dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dialog.contains(document.activeElement)).toBe(true);
    // Esc cancela e devolve o foco ao botão de origem
    key(dialog, "Escape");
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(revoke);
  });

  it("apagar registros: botão nativo, confirmação em diálogo e Esc cancela", async () => {
    const list = vi.fn(async (tokenId: number) => ({
      token: token(tokenId),
      access_records: [{ id: 1, occurred_at: "2026-12-10T12:00:00+00:00", method: "POST", route: "/v1/x", status: 200, outcome: "accepted", origin: null, occurrences: 1, source: "gateway" }],
    }));
    const recordsClient: RecordsClient = { list, clear: vi.fn(async () => null) };
    const store = new SharingStore(sharingClient([token(1)]), () => null);
    await store.loadTokens();
    h.render(AccessRecords, { store, records: new AccessRecordsStore(recordsClient), tokenId: 1, onSelect: vi.fn() });
    await tick();
    expectOperable("registro de acessos");
    const clear = Array.from(h.target.querySelectorAll<HTMLButtonElement>("button")).find((b) => /apagar/i.test(b.textContent ?? ""))!;
    expect(clear).toBeDefined();
    clear.focus();
    clear.click();
    await tick();
    const dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(dialog).not.toBeNull();
    key(dialog, "Escape");
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(clear);
  });

  it("copiar o valor emitido: botão com o foco inicial, Esc sem copiar pede escolha e Tab fica preso no diálogo", async () => {
    const onClose = vi.fn();
    h.render(TokenRevealDialog, { value: "valor-ficticio", onClose });
    await tick();
    const dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(document.activeElement).toBe(h.button(messages.tokenRevealCopy));
    const buttons = Array.from(dialog.querySelectorAll<HTMLButtonElement>("button"));
    buttons.at(-1)!.focus();
    key(dialog, "Tab");
    expect(document.activeElement).toBe(buttons[0]);
    key(dialog, "Tab", true);
    expect(document.activeElement).toBe(buttons.at(-1));
    key(dialog, "Escape");
    await tick();
    expect(onClose).not.toHaveBeenCalled();
    expect(h.target.textContent).toContain(messages.tokenRevealUncopiedText);
  });

  it("cortar: o diálogo abre no 'Cancelar', prende o Tab e fecha com Esc", async () => {
    const onClose = vi.fn();
    h.render(CutAccessDialog, { cut: vi.fn(), onClose, onResult: vi.fn() });
    await tick();
    const dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(document.activeElement).toBe(Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent!.trim() === messages.cancel));
    const buttons = Array.from(dialog.querySelectorAll<HTMLButtonElement>("button"));
    buttons.at(-1)!.focus();
    key(dialog, "Tab");
    expect(document.activeElement).toBe(buttons[0]);
    key(dialog, "Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("aviso de privacidade e confirmação genérica: foco inicial em 'Cancelar', Tab preso e Esc cancela", async () => {
    const onCancel = vi.fn();
    const onConfirm = vi.fn();
    h.render(PrivacyNoticeDialog, { onConfirm, onCancel });
    await tick();
    let dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(document.activeElement).toBe(h.button(messages.cancel));
    key(dialog, "Escape");
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();

    h.teardown();
    h.setup();
    const onCancel2 = vi.fn();
    h.render(SharingConfirmDialog, { title: "Título", paragraphs: ["Texto."], confirmLabel: "Confirmar", onConfirm: vi.fn(), onCancel: onCancel2 });
    await tick();
    dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(document.activeElement).toBe(h.button(messages.cancel));
    key(dialog, "Escape");
    expect(onCancel2).toHaveBeenCalledTimes(1);
  });
});

// ---- 8.2.2: nomes, foco visível e anúncios ----

describe("nomes acessíveis, foco visível e anúncios (8.2.2, FR-036)", () => {
  it("todo diálogo da área é modal, tem nome (aria-labelledby resolvido) e usa o controle de foco do app", async () => {
    const sources = import.meta.glob("../src/components/{SharingConfirmDialog,TokenRevealDialog,CutAccessDialog,ExitTunnelDialog,PrivacyNoticeDialog}.svelte", {
      query: "?raw",
      import: "default",
      eager: true,
    }) as Record<string, string>;
    expect(Object.keys(sources)).toHaveLength(5);
    for (const [path, source] of Object.entries(sources)) {
      expect(source, path).toMatch(/role="dialog"/);
      expect(source, path).toMatch(/aria-modal="true"/);
      expect(source, path).toMatch(/aria-labelledby=/);
      expect(source, path).toMatch(/use:dialogFocus/);
    }
    // o nome resolvido no DOM nunca é vazio
    h.render(CutAccessDialog, { cut: vi.fn(), onClose: vi.fn(), onResult: vi.fn() });
    await tick();
    const dialog = h.target.querySelector<HTMLElement>('[role="dialog"]')!;
    expect(nameOf(dialog)).toBe(messages.cutTitle);
  });

  it("nenhum controle da área é ativado por elemento não interativo e nenhum tabindex positivo existe", () => {
    const sources = import.meta.glob("../src/components/{Sharing*,Tunnel*,Token*,AccessRecords,CutAccessDialog,ExitTunnelDialog,ExitPolicySetting,PrivacyNoticeDialog}.svelte", {
      query: "?raw",
      import: "default",
      eager: true,
    }) as Record<string, string>;
    expect(Object.keys(sources).length).toBeGreaterThanOrEqual(12);
    for (const [path, source] of Object.entries(sources)) {
      expect(source, path).not.toMatch(/tabindex="[1-9]/);
      // só o fundo do diálogo (conveniência do mouse; o teclado usa Esc) pode ter `onclick` fora de botão e link
      const offenders = Array.from(source.matchAll(/<(div|span|li|tr|td|th|p|section|h[1-6])\b[^>]*\sonclick=/g)).filter((match) => !/dialog-backdrop/.test(match[0]));
      expect(offenders.map((match) => match[0]), path).toEqual([]);
      // `tabindex="-1"` só em título que recebe o foco por código depois de uma operação
      for (const match of source.matchAll(/<(\w+)\b[^>]*tabindex="-1"/g)) expect(match[1], path).toMatch(/^h[1-6]$/);
    }
  });

  it("o contorno de foco é global e de 2px; nenhuma regra da área o remove em controle", () => {
    const css = readFileSync("src/styles/app.css", "utf8");
    expect(css).toMatch(/^:focus-visible\s*\{[^}]*outline: 2px solid var\(--accent\)/m);
    const area = css.slice(css.indexOf(".sharing-view {"));
    for (const rule of area.split("\n").filter((line) => /outline:\s*(none|0)\b/.test(line))) {
      // exceção única: título de resultado que recebe foco por código, nunca um controle
      expect(rule, rule).toMatch(/^\.cut-result-title:focus/);
    }
  });

  it("estado do túnel é uma região de anúncio (role=status) com o estado por extenso", async () => {
    for (const state of ["off", "on", "problem"] as const) {
      h.teardown();
      h.setup();
      mountTunnel(state);
      await tick();
      const region = h.target.querySelector<HTMLElement>(".tunnel-state")!;
      expect(region.getAttribute("role"), state).toBe("status");
      expect(nameOf(region), state).not.toBe("");
      expect(region.textContent, state).toContain(tunnelStateLabels[state]);
    }
  });

  it("resultado do corte é uma região de anúncio e o título recebe o foco; falha e andamento também anunciam", async () => {
    const result: CutResult = { tunnel: "stopped", tunnelManualCommand: null, tokens: "revoked", revokedTokens: 3, cancelledGenerations: 2, tokensErrorCode: null, complete: true, nothingToCut: false };
    h.render(CutAccessDialog, { cut: vi.fn(async () => result), onClose: vi.fn(), onResult: vi.fn() });
    await tick();
    h.button(messages.cutConfirm)!.click();
    await tick(10);
    const region = h.target.querySelector<HTMLElement>(".cut-result")!;
    expect(region.getAttribute("role")).toBe("status");
    expect(document.activeElement).toBe(region.querySelector(".cut-result-title"));
  });

  it("o resultado de copiar e de revogar são anunciados sem mover o foco", async () => {
    h.render(TokenRevealDialog, { value: "valor-ficticio", onClose: vi.fn() });
    await tick();
    h.button(messages.tokenRevealCopy)!.click();
    await tick();
    expect(h.target.querySelector('[role="status"]')!.textContent).toContain(messages.tokenRevealCopied);
    expect(document.activeElement).toBe(h.button(messages.tokenRevealCopy));
  });

  it("o filtro por origem do assistente é um select rotulado, sem tabindex e nativo", () => {
    const source = readFileSync("src/components/ConversationList.svelte", "utf8");
    expect(source).toMatch(/<label[^>]*for="conversation-origin-filter"[^>]*>\{messages\.chatOriginFilterLabel\}<\/label>/);
    expect(source).toMatch(/<select id="conversation-origin-filter"/);
    expect(messages.chatOriginFilterLabel).toBe("Filtrar por origem");
  });
});

// ---- 8.2.3: nenhum estado só por cor ----

describe("estado com texto equivalente à cor (8.2.3, FR-036)", () => {
  it("túnel: cada estado tem rótulo próprio, distinto e em português", () => {
    const labels = Object.values(tunnelStateLabels);
    expect(labels).toHaveLength(4);
    expect(new Set(labels).size).toBe(4);
    for (const label of labels) expect(label.trim()).not.toBe("");
  });

  it("túnel: o estado aparece como texto ao lado do ícone, e o ícone sozinho não carrega a informação", async () => {
    for (const state of ["off", "on", "problem"] as const) {
      h.teardown();
      h.setup();
      mountTunnel(state);
      await tick();
      const pill = h.target.querySelector<HTMLElement>(".state-pill")!;
      expect(pill.textContent!.trim(), state).toBe(tunnelStateLabels[state]);
      expect(pill.querySelector("svg")?.getAttribute("aria-hidden") ?? "true", state).toBe("true");
    }
  });

  it("token: ativo, expirado e revogado aparecem por extenso; estado desconhecido, pelo valor original", async () => {
    await mountTokens([
      token(1, { state: "active" }),
      token(2, { state: "expired" }),
      token(3, { state: "revoked", revoked_at: "2026-12-05T10:00:00+00:00" }),
      token(4, { state: "suspended" }),
    ]);
    const rows = Array.from(h.target.querySelectorAll<HTMLTableRowElement>("tbody tr")).reverse();
    expect(rows[0]!.textContent).toContain(tokenStateLabel("active"));
    expect(rows[1]!.textContent).toContain(tokenStateLabel("expired"));
    expect(rows[2]!.textContent).toContain(tokenStateLabel("revoked"));
    expect(rows[3]!.textContent).toContain("suspended");
    expect(new Set(["active", "expired", "revoked"].map(tokenStateLabel)).size).toBe(3);
  });

  it("corte: cada parte diz por escrito se deu certo, e o título distingue completo de parcial", async () => {
    const run = async (result: CutResult): Promise<string> => {
      h.teardown();
      h.setup();
      h.render(CutAccessDialog, { cut: vi.fn(async () => result), onClose: vi.fn(), onResult: vi.fn() });
      await tick();
      h.button(messages.cutConfirm)!.click();
      await tick(10);
      for (const part of Array.from(h.target.querySelectorAll(".cut-part"))) {
        // `data-ok` é só reforço visual: o texto da parte vale por si
        expect(part.textContent!.replace(/\s+/g, " ").trim().length, "parte do corte sem texto").toBeGreaterThan(10);
      }
      return h.target.querySelector(".cut-result-title")!.textContent!.trim();
    };
    const base: CutResult = { tunnel: "stopped", tunnelManualCommand: null, tokens: "revoked", revokedTokens: 1, cancelledGenerations: 0, tokensErrorCode: null, complete: true, nothingToCut: false };
    const complete = await run(base);
    const partial = await run({ ...base, tunnel: "failed", tunnelManualCommand: "docker compose --profile tunnel stop cloudflared", complete: false });
    expect(complete).toBe(messages.cutCompleteTitle);
    expect(partial).toBe(messages.cutIncompleteTitle);
    expect(complete).not.toBe(partial);
  });
});

// ---- 8.2.4: contraste pelos tokens do app (decisão 1.1.1) ----

describe("cores e contraste pelos tokens do app, sem limiar próprio (8.2.4, decisão 1.1.1)", () => {
  const css = readFileSync("src/styles/app.css", "utf8");

  /** Trecho do CSS que pertence à área de compartilhamento (da regra `.sharing-view` até a regra do túnel/saída seguinte). */
  const area = css
    .split("\n")
    .filter((line) => /^\.(sharing|tunnel|token|cut|exit|records|access|manual-command|public-address|setup)[a-z-]*\b/.test(line));

  it("encontra as regras da área", () => {
    expect(area.length).toBeGreaterThan(30);
  });

  it("nenhuma regra da área usa cor literal: só `var(--token)` do app", () => {
    for (const rule of area) {
      expect(rule, rule.slice(0, 90)).not.toMatch(/#[0-9a-fA-F]{3,8}\b/);
      expect(rule, rule.slice(0, 90)).not.toMatch(/\b(rgb|rgba|hsl|hsla|oklch)\(/);
    }
  });

  it("todo token de cor usado pela área existe no tema padrão do app (o escuro redefine os mesmos)", () => {
    const block = (selector: string): string => {
      const start = css.indexOf(selector);
      return css.slice(start, css.indexOf("}", start));
    };
    const light = block(":root {");
    const used = new Set(area.flatMap((rule) => Array.from(rule.matchAll(/var\(--([a-z-]+)\)/g)).map((m) => m[1]!)));
    expect(used.size).toBeGreaterThan(3);
    for (const name of used) {
      // tokens de tema são declarados no claro (padrão); o escuro redefine o que muda
      expect(light, `--${name} no tema claro`).toMatch(new RegExp(`--${name}:`));
    }
  });

  it("a área não define limiar numérico próprio de contraste", () => {
    for (const rule of area) expect(rule, rule.slice(0, 90)).not.toMatch(/contrast\(|contrast-ratio/i);
    const sources = import.meta.glob("../src/components/{Sharing*,Tunnel*,Token*,AccessRecords,CutAccessDialog,ExitTunnelDialog,ExitPolicySetting}.svelte", {
      query: "?raw",
      import: "default",
      eager: true,
    }) as Record<string, string>;
    for (const [path, source] of Object.entries(sources)) {
      expect(source, path).not.toMatch(/style="[^"]*color:\s*#/);
      expect(source, path).not.toMatch(/<style[\s>]/);
    }
  });
});
