// Testes da configuração de segurança do Tauri (tarefas 5.1.1 a 5.1.5, SC-004): a CSP não pode
// ter origem remota e as capabilities não podem dar ao webview acesso a disco nem a diálogo.

import { describe, expect, it } from "vitest";
import apiClientSource from "../src-tauri/src/api_client.rs?raw";
import libSource from "../src-tauri/src/lib.rs?raw";
import capability from "../src-tauri/capabilities/default.json";
import pkg from "../package.json";
import config from "../src-tauri/tauri.conf.json";

const security = config.app.security as { csp?: string; devCsp?: string };

function parse(csp: string): Map<string, string[]> {
  const directives = new Map<string, string[]>();
  for (const part of csp.split(";")) {
    const tokens = part.trim().split(/\s+/).filter(Boolean);
    if (tokens.length > 0) directives.set(tokens[0]!, tokens.slice(1));
  }
  return directives;
}

/** Fontes permitidas na CSP de produção: só o próprio app, `blob:` e o IPC do Tauri. */
const PRODUCTION_SOURCES = new Set(["'self'", "'none'", "blob:", "ipc:", "http://ipc.localhost"]);
/** Em desenvolvimento entram também o servidor do Vite (localhost) e `'unsafe-inline'` só para estilos. */
const DEVELOPMENT_SOURCES = new Set([...PRODUCTION_SOURCES, "'unsafe-inline'", "http://localhost:1420", "ws://localhost:1420"]);

const REQUIRED: Record<string, string[]> = {
  "default-src": ["'self'"],
  "img-src": ["'self'", "blob:"],
  "font-src": ["'self'"],
  "script-src": ["'self'"],
  "worker-src": ["'self'"],
  "base-uri": ["'none'"],
  "form-action": ["'none'"],
  "object-src": ["'none'"],
  "frame-src": ["'none'"],
};

describe("CSP (FR-015, SC-004, plan.md §Rede)", () => {
  it("está definida para produção e desenvolvimento", () => {
    expect(typeof security.csp).toBe("string");
    expect(typeof security.devCsp).toBe("string");
  });

  it("não tem nenhuma origem remota", () => {
    for (const [name, csp, allowed] of [
      ["csp", security.csp!, PRODUCTION_SOURCES],
      ["devCsp", security.devCsp!, DEVELOPMENT_SOURCES],
    ] as const) {
      for (const [directive, sources] of parse(csp)) {
        for (const source of sources) {
          expect(allowed.has(source), `${name}: ${directive} ${source}`).toBe(true);
        }
        expect(sources.join(" "), `${name}: ${directive}`).not.toMatch(/\*|https?:\/\/(?!ipc\.localhost|localhost:1420)|data:|unsafe-eval/);
      }
    }
  });

  it("a CSP de produção não usa 'unsafe-inline' em lugar nenhum", () => {
    expect(security.csp).not.toContain("unsafe-inline");
  });

  it("tem as diretivas obrigatórias (inclui base-uri, form-action, object-src e frame-src 'none')", () => {
    for (const csp of [security.csp!, security.devCsp!]) {
      const directives = parse(csp);
      for (const [name, required] of Object.entries(REQUIRED)) {
        for (const source of required) {
          expect(directives.get(name), name).toContain(source);
        }
      }
      expect(directives.get("connect-src")).toEqual(expect.arrayContaining(["ipc:", "http://ipc.localhost"]));
    }
  });

  it("a CSP de produção libera estilos só de 'self' e fontes só de 'self' (KaTeX local)", () => {
    const directives = parse(security.csp!);
    expect(directives.get("style-src")).toEqual(["'self'"]);
    expect(directives.get("font-src")).toEqual(["'self'"]);
  });
});

describe("capabilities (FR-006, tarefa 5.1.2)", () => {
  it("só para a janela principal", () => {
    expect(capability.windows).toEqual(["main"]);
    expect(config.app.windows.map((w) => w.label)).toEqual(["main"]);
  });

  it("sem diálogo, sem arquivos e sem conjunto padrão inteiro no webview", () => {
    const permissions = capability.permissions.map((p) => (typeof p === "string" ? p : (p as { identifier: string }).identifier));
    expect(permissions).not.toContain("dialog:allow-open");
    for (const permission of permissions) {
      expect(permission, permission).not.toMatch(/^(fs|dialog|shell|http|opener|process)[:-]/);
      expect(permission, permission).not.toMatch(/:default$/);
    }
  });

  it("não é remota", () => {
    expect(capability).not.toHaveProperty("remote");
  });
});

describe("tauri.conf.json (FR-025, FR-026, FR-042)", () => {
  it("minimumSystemVersion 11.0 e só o alvo app", () => {
    expect(config.bundle.macOS.minimumSystemVersion).toBe("11.0");
    expect(config.bundle.targets).toEqual(["app"]);
  });

  it("assinatura ad hoc do bundle inteiro, sem identidade de desenvolvedor (FR-026, tarefa 10.1.1)", () => {
    const macOS = config.bundle.macOS as Record<string, unknown>;
    // "-" é a identidade ad hoc do codesign: sela o Info.plist e os recursos (sem ela o macOS recusa
    // o .app em quarentena como "danificado"); não é conta de desenvolvedor nem notarização.
    expect(macOS.signingIdentity).toBe("-");
    expect(macOS).not.toHaveProperty("providerShortName");
    expect(macOS).not.toHaveProperty("entitlements");
  });

  it("o build do .app verifica a assinatura com codesign --verify --deep --strict (tarefa 10.2.1)", () => {
    const scripts = pkg.scripts as Record<string, string>;
    expect(scripts["verify:app"]).toContain("codesign --verify --deep --strict");
    expect(scripts["verify:app"]).toContain("artigo2md.app");
    expect(scripts["build:app"]).toContain("tauri build --bundles app --target aarch64-apple-darwin");
    expect(scripts["build:app"]).toContain("npm run verify:app");
  });

  it("a janela é criada pelo Rust (para restringir a navegação)", () => {
    expect((config.app.windows[0] as { create?: boolean }).create).toBe(false);
  });
});

describe("desktop-projects: nenhuma superfície nova no webview (tarefas 2.2.6 e 9.1.1, SC-006)", () => {
  it("a capability continua com `permissions` vazio (o Channel não precisa de permissão)", () => {
    expect(capability.permissions).toEqual([]);
  });

  it("connect-src continua o mesmo: em produção só ipc: e http://ipc.localhost; em desenvolvimento, mais só o servidor do Vite", () => {
    expect(parse(security.csp!).get("connect-src")).toEqual(["ipc:", "http://ipc.localhost"]);
    expect(parse(security.devCsp!).get("connect-src")).toEqual([
      "ipc:",
      "http://ipc.localhost",
      "http://localhost:1420",
      "ws://localhost:1420",
    ]);
  });

  it("nenhuma CSP cita 127.0.0.1: a interface nunca faz HTTP direto (a API local é chamada pelo Rust)", () => {
    expect(`${security.csp} ${security.devCsp}`).not.toMatch(/127\.0\.0\.1|https?:\/\/(?!ipc\.localhost|localhost:1420)/);
  });
});

// Tarefa 9.1.5: controles da tabela "Superfície de segurança" do plan.md que eram só convenção de código.
// Os fontes entram como texto pelo Vite (`?raw`), sem depender das APIs do Node.
const svelteSources = import.meta.glob<string>("../src/**/*.svelte", { query: "?raw", import: "default", eager: true });

describe("desktop-projects: controles de código da superfície de segurança (tarefa 9.1.5)", () => {
  it("nenhum componente usa {@html}: a `message` da API e todo texto entram como texto, nunca como HTML", () => {
    const files = Object.entries(svelteSources);
    expect(files.length).toBeGreaterThan(0);
    for (const [file, source] of files) expect(source, file).not.toContain("{@html");
  });

  it("nenhum comando registrado no Tauri exclui ou remove dado (FR-020: sem comando de exclusão)", () => {
    const handlers = /generate_handler!\[([\s\S]*?)\]/.exec(libSource)?.[1] ?? "";
    // Os comandos do assistente (llm-providers) têm lista fechada própria, fixada abaixo e em `assistant::commands`
    // (`registered_assistant_commands_are_exactly_the_contract_list`). A ÚNICA exceção ao `remove` é o nome exato
    // `assistant_key_remove` (dec-038), que apaga a chave do Keychain (FR-004) e nunca dado de projeto.
    const assistantPrefix = /^assistant::commands::/;
    const keyRemoval = "assistant::commands::assistant_key_remove";
    const names = handlers.split(",").map((n) => n.trim()).filter(Boolean);
    expect(names.length).toBeGreaterThan(10);
    for (const name of names.filter((n) => !assistantPrefix.test(n))) {
      expect(name, name).not.toMatch(/delete|remove|exclu|unlink|trash|purge/i);
    }
    const assistantNames = names.filter((n) => assistantPrefix.test(n));
    expect([...assistantNames].sort()).toEqual(
      [
        "assistant::commands::assistant_key_remove",
        "assistant::commands::assistant_key_save",
        "assistant::commands::assistant_key_status",
        "assistant::commands::assistant_local_model_set",
        "assistant::commands::assistant_ollama_port_get",
        "assistant::commands::assistant_ollama_port_set",
        "assistant::commands::assistant_settings_get",
        "assistant::commands::ollama_diagnose",
        "assistant::commands::ollama_guide",
      ].sort(),
    );
    const violates = (n: string) => n !== keyRemoval && /delete|remove|exclu|unlink|trash|purge/i.test(n);
    for (const name of assistantNames) expect(violates(name), name).toBe(false);
    // o guarda não é decorativo: a isenção é só do nome exato, nunca de outro comando nem de nome parecido
    expect(violates("assistant::commands::assistant_settings_remove")).toBe(true);
    expect(violates("assistant::commands::assistant_key_remove_all")).toBe(true);
    expect(violates("assistant::commands::assistant_key_delete")).toBe(true);
  });

  it("o cliente HTTP da API não tem rota nem método DELETE", () => {
    // Só o código de produção: o módulo de testes começa em `#[cfg(test)]`.
    const production = apiClientSource.split("#[cfg(test)]")[0]!;
    expect(production).not.toMatch(/Method::DELETE/);
  });
});

// Tarefa 8.3.2 (desktop-chat, SC-007, FR-041 a FR-043): a feature do assistente não abre superfície nova. CSP sem origem remota,
// `data:` nem `unsafe-eval`; capacidades sem `fs`, `assetProtocol` nem rede; nenhuma telemetria.
const tsSources = import.meta.glob<string>("../src/**/*.ts", { query: "?raw", import: "default", eager: true });
const cargoToml = import.meta.glob<string>("../src-tauri/Cargo.toml", { query: "?raw", import: "default", eager: true });
const cargoSource = Object.values(cargoToml)[0] ?? "";

describe("desktop-chat: CSP, capacidades e telemetria (tarefa 8.3.2)", () => {
  it("nenhuma CSP, de produção ou de desenvolvimento, tem 'unsafe-eval', 'wasm-unsafe-eval', data: ou curinga", () => {
    for (const [name, csp] of [["csp", security.csp!], ["devCsp", security.devCsp!]] as const) {
      expect(csp, name).not.toMatch(/unsafe-eval|wasm-unsafe-eval|data:|\*|https?:\/\/(?!ipc\.localhost|localhost:1420)|wss?:\/\/(?!localhost:1420)/);
      expect(parse(csp).get("script-src"), name).toEqual(["'self'"]);
      expect(parse(csp).get("default-src"), name).toEqual(["'self'"]);
    }
  });

  it("não há protocolo de arquivos (assetProtocol), esquema remoto nem desligamento de proteção na configuração do Tauri", () => {
    const app = config.app as Record<string, unknown>;
    expect(app).not.toHaveProperty("assetProtocol");
    expect(security).not.toHaveProperty("assetProtocol");
    expect(security).not.toHaveProperty("dangerousDisableAssetCspModification");
    expect(security).not.toHaveProperty("dangerousRemoteDomainIpcAccess");
    expect(JSON.stringify(config)).not.toMatch(/assetProtocol|dangerousRemoteDomainIpcAccess|"updater"|"pubkey"/);
    expect(config).not.toHaveProperty("plugins"); // sem updater, sem configuração de plugin de rede
  });

  it("a capability não concede fs, rede, shell, opener nem protocolo de arquivos ao webview", () => {
    const permissions = capability.permissions as unknown[];
    expect(permissions).toEqual([]);
    expect(JSON.stringify(capability)).not.toMatch(/fs:|asset|http:|websocket|shell:|opener:|process:|updater|"remote"/);
  });

  it("a interface não depende de plugin de arquivos nem de rede, nem no npm nem no cargo", () => {
    const names = [...Object.keys(pkg.dependencies), ...Object.keys(pkg.devDependencies)];
    for (const name of names) expect(name, name).not.toMatch(/plugin-(fs|http|shell|opener|process|websocket|updater|upload|os)\b/);
    expect(cargoSource).not.toMatch(/tauri-plugin-(fs|http|shell|opener|process|websocket|updater|upload)\b/);
    expect(cargoSource).not.toMatch(/asset-protocol|protocol-asset/);
  });

  it("nenhuma telemetria: sem dependência de coleta e sem chamada de rede direta no código da interface", () => {
    const TELEMETRY = /sentry|telemetry|analytics|posthog|mixpanel|segment|amplitude|datadog|bugsnag|rollbar|opentelemetry|google-tag|gtag|hotjar|fullstory/i;
    for (const name of [...Object.keys(pkg.dependencies), ...Object.keys(pkg.devDependencies)]) expect(name, name).not.toMatch(TELEMETRY);
    expect(cargoSource).not.toMatch(TELEMETRY);
    const NETWORK_API = /\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|new\s+EventSource|sendBeacon|window\.open\s*\(/;
    const sources = { ...svelteSources, ...tsSources };
    expect(Object.keys(sources).length).toBeGreaterThan(40);
    for (const [file, source] of Object.entries(sources)) expect(source, file).not.toMatch(NETWORK_API);
    for (const [file, source] of Object.entries(svelteSources)) {
      expect(source, file).not.toMatch(/<(iframe|script[^>]*\bsrc=|link[^>]*\bhref=|img[^>]*\bsrc="?https?:|embed|object)\b/i);
    }
  });
});
