// Tarefa 5.5 (desktop-sharing): configuração inicial do túnel e guia estático (FR-009, FR-010, US6). O guia só usa os fatos
// da tabela de `research.md` (Decision 3), não faz chamada de rede, não abre o navegador e mostra endereços como texto
// copiável com a fonte e a data de cada passo. Nenhum IPC real.

import { readFileSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class {} }));
vi.mock("@tauri-apps/api/core", () => core);

import SharingGuide from "../src/components/SharingGuide.svelte";
import TunnelSetup from "../src/components/TunnelSetup.svelte";
import { messages, tokenFileStatusMessages } from "../src/lib/messages";
import { SERVICE_URL, SHARING_GUIDE } from "../src/lib/sharing-guide";
import * as sharingApi from "../src/lib/sharing";
import { TOKEN_FILE_STATUSES, type TunnelConfig, type TunnelStatus } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

const ENGLISH_TECHNICAL = /\b(the|failed|error|exception|stderr|stdout|exit code|undefined|null|timeout|refused|not found|invalid)\b/i;
const research = readFileSync("../docs/specs/desktop-sharing/research.md", "utf8");

const h = new Harness();
beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
  Object.assign(navigator, { clipboard: { writeText: vi.fn(async () => undefined) } });
});
afterEach(() => {
  h.teardown();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const text = (): string => h.target.textContent ?? "";

describe("guia estático (5.5.1, 5.5.2, FR-010)", () => {
  it("cada passo traz fonte e data, e as fontes da Cloudflare são só as páginas da tabela da research D3", () => {
    const table = research.slice(research.indexOf("## Decision 3"), research.indexOf("## Decision 4"));
    const paths = new Set([...table.matchAll(/`(\/cloudflare-one\/[a-z0-9/-]+\/)`/g)].map((m) => m[1] as string));
    expect(paths.size).toBeGreaterThanOrEqual(4);
    for (const step of SHARING_GUIDE) {
      expect(step.sources.length, step.id).toBeGreaterThan(0);
      for (const source of step.sources) {
        expect(source.date, `${step.id}: data`).toMatch(/^\d{4}-\d{2}-\d{2}$/);
        expect(source.reference.trim(), `${step.id}: fonte`).not.toBe("");
        if (source.kind === "cloudflare") {
          expect(source.reference).toMatch(/^https:\/\/developers\.cloudflare\.com\/cloudflare-one\//);
          const path = source.reference.replace("https://developers.cloudflare.com", "");
          expect(paths.has(path), `${step.id}: ${path} não está na tabela da research`).toBe(true);
        }
      }
    }
  });

  it("as datas de atualização conferem com a tabela da research", () => {
    const table = research.slice(research.indexOf("## Decision 3"), research.indexOf("## Decision 4"));
    for (const step of SHARING_GUIDE) {
      for (const source of step.sources.filter((s) => s.kind === "cloudflare")) {
        const path = source.reference.replace("https://developers.cloudflare.com", "");
        const row = table.split("\n").filter((line) => line.includes(path));
        expect(row.length, path).toBeGreaterThan(0);
        expect(row.some((line) => line.includes(source.date)), `${path} ${source.date}`).toBe(true);
      }
    }
  });

  it("o destino do roteamento é o do README (http://gateway:8000) e o último passo trata de 'Rotate token'", () => {
    expect(SERVICE_URL).toBe("http://gateway:8000");
    expect(readFileSync("../README.md", "utf8")).toContain("http://gateway:8000");
    const joined = SHARING_GUIDE.map((step) => `${step.title} ${step.body} ${(step.copyable ?? []).join(" ")}`).join("\n");
    expect(joined).toContain("http://gateway:8000");
    const last = SHARING_GUIDE[SHARING_GUIDE.length - 1]!;
    expect(`${last.title} ${last.body}`).toContain("Rotate token");
    expect(last.body).toMatch(/não invalida/);
    expect(last.body).toMatch(/réplicas/);
  });

  it("todo texto do guia está em português (nomes de menu da Cloudflare entre aspas, como na documentação)", () => {
    for (const step of SHARING_GUIDE) {
      expect(`${step.title} ${step.body}`.replace(/“[^”]*”/g, ""), step.id).not.toMatch(ENGLISH_TECHNICAL);
    }
  });

  it("o guia desenhado mostra cada passo com suas fontes e datas, sem links, sem rede e sem abrir o navegador", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    h.render(SharingGuide, { open: true });
    await tick();
    expect(h.target.querySelectorAll(".guide-step")).toHaveLength(SHARING_GUIDE.length);
    const sources = h.target.querySelectorAll(".guide-source");
    expect(sources).toHaveLength(SHARING_GUIDE.reduce((total, step) => total + step.sources.length, 0));
    for (const step of SHARING_GUIDE) {
      for (const source of step.sources) {
        expect(text()).toContain(source.reference);
        expect(text()).toContain(source.date);
      }
    }
    expect(h.target.querySelector("a")).toBeNull();
    expect(h.target.querySelector("[href], [src], iframe, form[action]")).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(open).not.toHaveBeenCalled();
    expect(core.invoke).not.toHaveBeenCalled();
  });

  it("endereços aparecem como texto copiável e o botão copia exatamente o texto", async () => {
    h.render(SharingGuide, { open: true });
    await tick();
    const urls = Array.from(h.target.querySelectorAll<HTMLElement>("code.guide-copyable"));
    expect(urls.length).toBeGreaterThan(1);
    expect(urls.some((el) => el.textContent === "http://gateway:8000")).toBe(true);
    const row = urls.find((el) => el.textContent === "http://gateway:8000")!.closest(".guide-copy-row")!;
    row.querySelector<HTMLButtonElement>("button")!.click();
    await tick();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("http://gateway:8000");
  });

  it("falha ao copiar mostra o aviso em português", async () => {
    (navigator.clipboard.writeText as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("negado"));
    h.render(SharingGuide, { open: true });
    await tick();
    h.target.querySelector<HTMLButtonElement>(".guide-copy-row button")!.click();
    await until(() => text().includes(messages.guideCopyFailed));
  });

  it("fechado, o guia continua disponível por um resumo operável", () => {
    h.render(SharingGuide, { open: false });
    expect(h.target.querySelector("details")!.hasAttribute("open")).toBe(false);
    expect(h.target.querySelector("summary")!.textContent).toContain(messages.sharingGuideTitle);
  });
});

// ---- Indicar o arquivo (5.5.3) ----

function config(over: Partial<TunnelConfig> = {}): TunnelConfig {
  return { tokenFile: null, status: "notConfigured", wideMode: false, ...over };
}

function status(over: Partial<TunnelStatus> = {}): TunnelStatus {
  return { state: "off", reason: null, containerState: null, gatewayHealthy: true, checkedAt: "2026-12-10T15:04:05Z", config: config(), ...over };
}

function makeSetupActions() {
  return {
    tunnelTokenFilePick: vi.fn(async () => ({ path: null as string | null, check: config() })),
    tunnelTokenFileSave: vi.fn(async (path: string) => config({ tokenFile: path, status: "ok" })),
  };
}

function mountSetup(tunnel: TunnelStatus, actions = makeSetupActions()) {
  const onChanged = vi.fn();
  h.render(TunnelSetup, { tunnel, actions, onChanged });
  return { actions, onChanged };
}

const FILE = "/Users/x/segredos/tunel.token";

describe("indicar o arquivo do token (5.5.3, FR-009, US6)", () => {
  it("sem configuração mostra o passo 'Configurar o túnel', o motivo e o guia aberto", () => {
    mountSetup(status());
    expect(text()).toContain(messages.sharingSetupTitle);
    expect(text()).toContain(tokenFileStatusMessages.notConfigured);
    expect(h.target.querySelector("details.sharing-guide")!.hasAttribute("open")).toBe(true);
  });

  it("escolher abre o seletor nativo, valida e só então oferece usar o arquivo; usar grava e mostra o caminho", async () => {
    const m = mountSetup(status());
    m.actions.tunnelTokenFilePick.mockResolvedValueOnce({ path: FILE, check: config({ tokenFile: FILE, status: "ok" }) });
    h.button(messages.sharingChooseFile)!.click();
    await until(() => h.button(messages.sharingUseFile) !== undefined);
    expect(text()).toContain(FILE);
    expect(text()).toContain(tokenFileStatusMessages.ok);
    expect(m.actions.tunnelTokenFileSave).not.toHaveBeenCalled();
    h.button(messages.sharingUseFile)!.click();
    await until(() => m.actions.tunnelTokenFileSave.mock.calls.length === 1);
    expect(m.actions.tunnelTokenFileSave).toHaveBeenCalledWith(FILE);
    await until(() => m.onChanged.mock.calls.length === 1);
    expect(text()).toContain(FILE);
    expect(h.button(messages.sharingUseFile)).toBeUndefined();
  });

  it("caminho recusado mostra o motivo específico e não oferece gravar", async () => {
    const m = mountSetup(status());
    m.actions.tunnelTokenFilePick.mockResolvedValueOnce({ path: "/repo/stack/x", check: config({ tokenFile: null, status: "insideRepo" }) });
    h.button(messages.sharingChooseFile)!.click();
    await until(() => text().includes(tokenFileStatusMessages.insideRepo));
    expect(h.button(messages.sharingUseFile)).toBeUndefined();
    expect(m.actions.tunnelTokenFileSave).not.toHaveBeenCalled();
  });

  it("seletor fechado não muda nada nem grava", async () => {
    const m = mountSetup(status());
    h.button(messages.sharingChooseFile)!.click();
    await tick();
    expect(m.actions.tunnelTokenFileSave).not.toHaveBeenCalled();
    expect(h.button(messages.sharingUseFile)).toBeUndefined();
  });

  it("permissão ampla é só aviso: o arquivo ainda pode ser usado", async () => {
    const m = mountSetup(status());
    m.actions.tunnelTokenFilePick.mockResolvedValueOnce({ path: FILE, check: config({ tokenFile: FILE, status: "ok", wideMode: true }) });
    h.button(messages.sharingChooseFile)!.click();
    await until(() => text().includes(messages.sharingTokenFileWide));
    expect(h.button(messages.sharingUseFile)).toBeDefined();
  });

  it("arquivo removido por fora: volta ao passo de configuração, mostra o caminho e o motivo (US6-4)", () => {
    mountSetup(status({ config: config({ tokenFile: FILE, status: "missing" }) }));
    expect(text()).toContain(FILE);
    expect(text()).toContain(tokenFileStatusMessages.missing);
    expect(text()).toContain(messages.sharingSetupAgain);
    expect(h.target.querySelector("details.sharing-guide")!.hasAttribute("open")).toBe(true);
  });

  it("arquivo válido: mostra o caminho, não abre o guia e permite trocar", () => {
    mountSetup(status({ config: config({ tokenFile: FILE, status: "ok" }) }));
    expect(text()).toContain(FILE);
    expect(text()).toContain(tokenFileStatusMessages.ok);
    expect(h.target.querySelector("details.sharing-guide")!.hasAttribute("open")).toBe(false);
    expect(h.button(messages.sharingChangeFile)!.disabled).toBe(false);
  });

  it("com o túnel ligado ou ligando, trocar é recusado antes de qualquer chamada (US6-5)", () => {
    for (const state of ["on", "starting"] as const) {
      h.teardown();
      h.setup();
      mountSetup(status({ state, config: config({ tokenFile: FILE, status: "ok" }) }));
      expect(h.button(messages.sharingChangeFile)!.disabled, state).toBe(true);
      expect(text()).toContain(messages.sharingError_tunnelRunning);
    }
  });

  it("falha ao gravar mostra a mensagem em português do código", async () => {
    const m = mountSetup(status());
    m.actions.tunnelTokenFilePick.mockResolvedValueOnce({ path: FILE, check: config({ tokenFile: FILE, status: "ok" }) });
    m.actions.tunnelTokenFileSave.mockRejectedValueOnce({ code: "tunnelRunning", detail: null });
    h.button(messages.sharingChooseFile)!.click();
    await until(() => h.button(messages.sharingUseFile) !== undefined);
    h.button(messages.sharingUseFile)!.click();
    await until(() => h.target.querySelector('[role="alert"]') !== null);
    expect(h.target.querySelector('[role="alert"]')!.textContent).toContain(messages.sharingError_tunnelRunning);
  });

  it("falha do seletor mostra a mensagem do catálogo", async () => {
    const m = mountSetup(status());
    m.actions.tunnelTokenFilePick.mockRejectedValueOnce({ code: "io", detail: null });
    h.button(messages.sharingChooseFile)!.click();
    await until(() => h.target.querySelector('[role="alert"]') !== null);
  });

  it("os wrappers dos comandos nunca enviam nem recebem o conteúdo do arquivo", async () => {
    core.invoke.mockResolvedValue({ path: null, check: config() });
    await sharingApi.tunnelTokenFilePick();
    expect(core.invoke).toHaveBeenLastCalledWith("tunnel_token_file_pick", undefined);
    core.invoke.mockResolvedValue(config({ tokenFile: FILE, status: "ok" }));
    await sharingApi.tunnelTokenFileSave(FILE);
    expect(core.invoke).toHaveBeenLastCalledWith("tunnel_token_file_save", { path: FILE });
  });
});

describe("motivos de recusa do arquivo (5.5.4)", () => {
  it.each(TOKEN_FILE_STATUSES.filter((s) => s !== "ok"))("o motivo %s aparece com mensagem própria em português", (reason) => {
    mountSetup(status({ config: config({ tokenFile: reason === "notConfigured" ? null : FILE, status: reason }) }));
    expect(text()).toContain(tokenFileStatusMessages[reason]);
    expect(tokenFileStatusMessages[reason]).not.toMatch(ENGLISH_TECHNICAL);
    // Nenhum outro motivo aparece junto.
    for (const other of TOKEN_FILE_STATUSES.filter((s) => s !== reason && s !== "ok")) {
      expect(text(), other).not.toContain(tokenFileStatusMessages[other]);
    }
  });
});
