// Tarefa 8.1 (desktop-sharing): testes transversais de segurança e isolamento da área "Compartilhamento".
// 8.1.1: todo texto que vem do servidor ou do usuário (rótulo, nome de projeto, rota, origem, endereço informado, caminho do
//        arquivo do token do túnel) é texto puro, sem marcação ativa, sem requisição (FR-024).
// 8.1.2: busca final (SC-004): nenhum valor de token do gateway, token do app nem conteúdo do arquivo do token do túnel
//        em código, fixtures, documentação, mensagens de erro, configurações nem registros de console.
// 8.1.3: o app só abre conexão em 127.0.0.1, não contata a Cloudflare nem endereço público e não envia telemetria (FR-031).
// Nenhum IPC real e nenhuma rede.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const core = vi.hoisted(() => ({ invoke: vi.fn(), Channel: class {} }));
vi.mock("@tauri-apps/api/core", () => core);

import AccessRecords from "../src/components/AccessRecords.svelte";
import SharingGuide from "../src/components/SharingGuide.svelte";
import TokenList from "../src/components/TokenList.svelte";
import TunnelPanel from "../src/components/TunnelPanel.svelte";
import { describeError } from "../src/lib/api-errors";
import { AccessRecordsStore, type RecordsClient } from "../src/lib/sharing-records.svelte";
import { SharingStore, type SharingClient } from "../src/lib/sharing.svelte";
import type { AccessRecord, AccessRecordPage, AppError, GatewayToken, InfraSnapshot, TunnelStatus } from "../src/lib/types";
import { Harness, readyGate, tick } from "./ui-helpers";

const h = new Harness();

// ---- Cargas hostis e guarda de rede (mesmo critério de chat-display-security.test.ts) ----

const HOST = "evil.example";
const PAYLOADS = [
  `<script>globalThis.__pwned = "script"</script>`,
  `<img src="https://${HOST}/pixel.png" onerror="globalThis.__pwned = 'onerror'">`,
  `<iframe src="https://${HOST}/frame"></iframe>`,
  `<a href="https://${HOST}/click" onclick="globalThis.__pwned = 'click'">clique</a>`,
  `<svg onload="globalThis.__pwned = 'svg'"><image href="https://${HOST}/i.svg"/></svg>`,
  `<style>@import url("https://${HOST}/x.css")</style>`,
  `<link rel="stylesheet" href="https://${HOST}/s.css"><meta http-equiv="refresh" content="0;url=https://${HOST}/">`,
  `<form action="https://${HOST}/post"><input name="k"></form>`,
  `<object data="https://${HOST}/o"></object><embed src="https://${HOST}/e"><video src="https://${HOST}/v"></video>`,
  `[link](https://${HOST}/md) ![img](https://${HOST}/md.png) javascript:globalThis.__pwned='js'`,
];
const HOSTILE = PAYLOADS.join(" ");

/** Elementos ativos que o texto jamais pode criar. Elementos da própria interface (`svg` de ícone, `input`, `select`) ficam fora. */
const DANGEROUS_TAGS = "script, iframe, frame, object, embed, video, audio, link, meta, form, style, base, a[href], img, svg image, svg script, svg foreignObject";

let requests: string[];
let restore: Array<() => void> = [];

function installNetworkGuard(): void {
  requests = [];
  const g = globalThis as Record<string, unknown>;
  g.__pwned = undefined;
  const spy = (object: any, name: string, label: string): void => {
    const original = object[name];
    object[name] = function (...args: unknown[]) {
      requests.push(`${label}(${String(args[0])})`);
      throw new Error(`rede bloqueada pelo guarda: ${label}`);
    };
    restore.push(() => {
      object[name] = original;
    });
  };
  spy(globalThis, "fetch", "fetch");
  spy(XMLHttpRequest.prototype, "open", "xhr");
  spy(window, "open", "window.open");
  if (typeof navigator.sendBeacon === "function") spy(navigator, "sendBeacon", "sendBeacon");
  for (const name of ["WebSocket", "EventSource"]) {
    const original = g[name];
    g[name] = function Blocked(url: unknown) {
      requests.push(`${name}(${String(url)})`);
      throw new Error(`rede bloqueada pelo guarda: ${name}`);
    };
    restore.push(() => {
      g[name] = original;
    });
  }
  const descriptor = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, "src")!;
  Object.defineProperty(HTMLImageElement.prototype, "src", {
    configurable: true,
    get: descriptor.get,
    set(value: string) {
      requests.push(`img.src(${value})`);
    },
  });
  restore.push(() => Object.defineProperty(HTMLImageElement.prototype, "src", descriptor));
}

beforeEach(() => {
  h.setup();
  core.invoke.mockReset();
  Object.assign(navigator, { clipboard: { writeText: vi.fn(async () => undefined) } });
  installNetworkGuard();
});
afterEach(() => {
  h.teardown();
  for (const undo of restore.reverse()) undo();
  restore = [];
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

function sharingClient(tokens: GatewayToken[], settings = { schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: null as string | null }) {
  return {
    tokenList: vi.fn(async () => ({ tokens })),
    tokenIssue: vi.fn(),
    tokenRevoke: vi.fn(),
    settingsGet: vi.fn(async () => settings),
    settingsSave: vi.fn(async (next: typeof settings) => next),
  } as unknown as SharingClient;
}

/** Marcação, nenhum elemento ativo, nenhum efeito colateral e nenhuma requisição. */
function expectInert(label: string): void {
  expect(h.target.querySelectorAll(DANGEROUS_TAGS).length, `${label}: elemento ativo nasceu do texto`).toBe(0);
  expect(h.target.querySelectorAll("[onerror], [onclick], [onload]").length, `${label}: atributo de evento`).toBe(0);
  expect((globalThis as Record<string, unknown>).__pwned, `${label}: código executou`).toBeUndefined();
  expect(requests, `${label}: requisição saiu`).toEqual([]);
}

describe("exibição de textos externos sempre como texto puro (8.1.1, FR-024)", () => {
  it("rótulo do token e nome de projeto aparecem literais na lista", async () => {
    const store = new SharingStore(sharingClient([token(1, { label: HOSTILE, project_ids: [1] })]), () => null);
    await store.loadTokens();
    h.render(TokenList, { store, projectNames: new Map([[1, HOSTILE]]), onNew: vi.fn(), onShowRecords: vi.fn() });
    await tick();
    expectInert("lista de tokens");
    // o primeiro payload é longo o bastante para aparecer inteiro ou truncado, mas sempre como texto e nunca interpretado
    expect(h.target.textContent).toContain("<script>globalThis.__pwned");
    expect(h.target.textContent).toContain("<img src=");
  });

  it("rota e origem do registro aparecem literais, inclusive um registro com valores desconhecidos", async () => {
    const hostile: AccessRecord = {
      id: 1,
      occurred_at: "2026-12-10T12:00:00+00:00",
      method: HOSTILE,
      route: HOSTILE,
      status: 200,
      outcome: HOSTILE,
      origin: HOSTILE,
      occurrences: 1,
      source: HOSTILE,
    };
    const list = vi.fn(async (tokenId: number): Promise<AccessRecordPage> => ({ token: token(tokenId), access_records: [hostile] }));
    const recordsClient: RecordsClient = { list, clear: vi.fn(async () => null) };
    const store = new SharingStore(sharingClient([token(1, { label: HOSTILE })]), () => null);
    await store.loadTokens();
    h.render(AccessRecords, { store, records: new AccessRecordsStore(recordsClient), tokenId: 1, onSelect: vi.fn() });
    await tick();
    expect(list).toHaveBeenCalled();
    expectInert("registro de acessos");
    expect(h.target.querySelectorAll("tbody tr")).toHaveLength(1);
    expect(h.target.textContent).toContain("<script>globalThis.__pwned");
  });

  it("endereço informado e caminho do arquivo do token do túnel nunca viram marcação", async () => {
    const settings = { schemaVersion: 1 as const, exitPolicy: "ask" as const, publicAddress: HOSTILE as string | null };
    const store = new SharingStore(sharingClient([], settings), () => null);
    store.settings = settings;
    const tunnel: TunnelStatus = {
      state: "problem",
      reason: "containerState",
      containerState: HOSTILE,
      gatewayHealthy: true,
      checkedAt: "2026-12-10T15:04:05Z",
      config: { tokenFile: `/Users/x/${HOSTILE}/tunel.token`, status: "ok", wideMode: false },
    };
    const snapshot = {
      runtime: { runtimes: [], inUse: "dockerDesktop", overall: "ready", dockerPath: "/usr/local/bin/docker", checkedAt: "2026-12-10T15:04:05Z" },
      services: [],
      operations: [],
      summary: "healthy",
      tunnel,
    } as unknown as InfraSnapshot;
    h.render(TunnelPanel, {
      store,
      snapshot,
      actions: { tunnelStart: vi.fn(), tunnelStop: vi.fn(), tunnelManualStopCommand: vi.fn() },
      gate: readyGate(),
      onOpenInfra: vi.fn(),
      onOpenAssistantSettings: vi.fn(),
    });
    await tick();
    // o campo do endereço é um `input`: o valor fica no atributo `value`, nunca interpretado
    const input = h.target.querySelector<HTMLInputElement>("#public-address")!;
    expect(input.value).toBe(HOSTILE);
    // `input` e `button` da interface não são alvo da lista de elementos ativos; `form` nem existe na tela
    expectInert("painel do túnel");
  });

  it("o guia estático mostra os endereços como texto, nunca como link, e não faz requisição", async () => {
    h.render(SharingGuide, { open: true });
    await tick();
    expect(h.target.querySelectorAll("a, iframe, img, script, link").length).toBe(0);
    expect(h.target.textContent).toContain("https://developers.cloudflare.com");
    expect(requests).toEqual([]);
  });

  it("mensagem de erro da API passa como texto, sem marcação inventada pelo app", () => {
    const error: AppError = { code: "apiError", detail: null, api: { status: 422, code: "validation_failed", message: HOSTILE } };
    // o texto do servidor segue intacto e quem o exibe usa interpolação escapada (conferido na varredura de fonte abaixo)
    expect(describeError(error)).toBe(HOSTILE);
    // código desconhecido nunca repete o texto do servidor
    const unknown: AppError = { code: "apiError", detail: null, api: { status: 500, code: "codigo_novo", message: HOSTILE } };
    expect(describeError(unknown)).not.toContain("<script>");
  });
});

// ---- Varredura de fonte (8.1.1 e 8.1.3) ----

const sharingSources = {
  ...import.meta.glob("../src/components/{Sharing*,Tunnel*,Token*,AccessRecords,CutAccessDialog,ExitTunnelDialog,ExitPolicySetting,PrivacyNoticeDialog}.svelte", {
    query: "?raw",
    import: "default",
    eager: true,
  }),
  ...import.meta.glob("../src/lib/{sharing*,token-*}.ts", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../src/lib/sharing*.svelte.ts", { query: "?raw", import: "default", eager: true }),
} as Record<string, string>;

describe("fonte da área de compartilhamento (8.1.1, 8.1.3)", () => {
  it("encontra os arquivos esperados", () => {
    const names = Object.keys(sharingSources).map((path) => path.split("/").pop());
    for (const expected of ["SharingView.svelte", "TunnelPanel.svelte", "TokenList.svelte", "AccessRecords.svelte", "sharing.ts", "sharing.svelte.ts"]) {
      expect(names, expected).toContain(expected);
    }
  });

  it("nenhum arquivo insere HTML, escreve no documento nem avalia código (FR-024)", () => {
    for (const [path, source] of Object.entries(sharingSources)) {
      expect(source, path).not.toMatch(/\{@html/);
      expect(source, path).not.toMatch(/\.(innerHTML|outerHTML)\s*=/);
      expect(source, path).not.toMatch(/insertAdjacentHTML|document\.write|\beval\s*\(|new Function\s*\(/);
    }
  });

  it("nenhum arquivo abre conexão, rastreia ou envia telemetria (FR-031)", () => {
    // só a ponte `invoke` do Tauri sai da interface; nada de rede do webview
    for (const [path, source] of Object.entries(sharingSources)) {
      expect(source, path).not.toMatch(/\bfetch\s*\(|XMLHttpRequest|WebSocket|EventSource|sendBeacon|window\.open|navigator\.(geolocation|connection)/);
      expect(source, path).not.toMatch(/analytics|telemetry|telemetria|sentry|posthog|mixpanel|segment\.io/i);
    }
  });

  it("endereço http(s) só aparece no guia estático, como texto de fonte, nunca em outro arquivo", () => {
    const withUrl = Object.entries(sharingSources)
      .filter(([, source]) => /https?:\/\//.test(source))
      .map(([path]) => path.split("/").pop());
    expect(withUrl).toEqual(["sharing-guide.ts"]);
  });
});

// ---- Núcleo Rust: sem rede própria e só 127.0.0.1 (8.1.3) ----

const rustSharing = import.meta.glob("../src-tauri/src/sharing/*.rs", { query: "?raw", import: "default", eager: true }) as Record<string, string>;
const gatewayClient = import.meta.glob("../src-tauri/src/api_client/gateway.rs", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

/** Parte do arquivo antes do módulo de testes (o código de produção). */
function production(source: string): string {
  const at = source.search(/#\[cfg\(test\)\]/);
  return at === -1 ? source : source.slice(0, at);
}

describe("núcleo Rust do compartilhamento (8.1.3, FR-031)", () => {
  it("encontra os módulos do compartilhamento", () => {
    const names = Object.keys(rustSharing).map((path) => path.split("/").pop());
    for (const expected of ["commands.rs", "cut.rs", "exit.rs", "mod.rs", "settings.rs", "token_file.rs", "tunnel.rs"]) expect(names, expected).toContain(expected);
  });

  it("o código de produção não cria cliente HTTP nem soquete: a única saída de rede é o ApiClient em 127.0.0.1", () => {
    for (const [path, source] of Object.entries({ ...rustSharing, ...gatewayClient })) {
      const code = production(source);
      expect(code, path).not.toMatch(/reqwest::(Client|ClientBuilder|get|blocking)|TcpStream|UdpSocket|ToSocketAddrs|hyper::|ureq::/);
      expect(code, path).not.toMatch(/https?:\/\/(?!127\.0\.0\.1)/);
    }
  });

  it("nenhum módulo conhece host da Cloudflare: só o nome do serviço do Compose (`cloudflared`)", () => {
    for (const [path, source] of Object.entries(rustSharing)) {
      const code = production(source);
      expect(code, path).not.toMatch(/cloudflare\.com|trycloudflare|argotunnel|cloudflareaccess/i);
    }
  });

  it("a base do ApiClient é sempre loopback", async () => {
    const apiClient = (await import("../src-tauri/src/api_client.rs?raw")).default as string;
    expect(apiClient).toMatch(/base: format!\("http:\/\/127\.0\.0\.1:\{port\}"\)/);
    expect(production(apiClient)).not.toMatch(/https?:\/\/(?!127\.0\.0\.1)[a-z0-9]/i);
  });
});

// ---- 8.3.4 e 8.4.5 (SC-008): nenhum teste automatizado sobe o túnel real nem usa a stack do operador ----

const roundtripSource = import.meta.glob("../src-tauri/tests/sharing_roundtrip.rs", { query: "?raw", import: "default", eager: true }) as Record<string, string>;

describe("testes automatizados nunca sobem o túnel real nem tocam a stack do operador (8.3.4, 8.4.5, SC-008)", () => {
  it("o código do compartilhamento só roda o `docker` por um executável injetado (nos testes, um script falso)", () => {
    for (const [path, source] of Object.entries(rustSharing)) {
      expect(source, path).not.toMatch(/Command::new\("docker"\)/);
    }
    const tunnel = Object.entries(rustSharing).find(([path]) => path.endsWith("/tunnel.rs"))![1];
    expect(tunnel).toContain("const FAKE_DOCKER");
  });

  it("o roundtrip opt-in só roda com as duas variáveis, recusa as portas do operador e nunca chama up.sh, down.sh nem a imagem local", () => {
    const [full] = Object.values(roundtripSource);
    const source = full!.split("\n").filter((line) => !line.trim().startsWith("//")).join("\n"); // o código, sem os comentários
    expect(source).toContain('"ARTIGO2MD_STACK"');
    expect(source).toContain('"ARTIGO2MD_DB_TESTS"');
    expect(source).toMatch(/OPERATOR_PORTS: \[u16; 4\] = \[5432, 5672, 8778, 15672\]/);
    expect(source).not.toMatch(/Command::new|std::process/);
    expect(source).not.toMatch(/artigo2md-api:local/);
  });
});

// ---- 8.1.2: busca final por valores de segredo (SC-004) ----

const everything = {
  ...import.meta.glob("../src/**/*.{ts,svelte,css,html,json}", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../tests/**/*.{ts,svelte,json}", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../src-tauri/src/**/*.{rs,json,jsonl,txt,env}", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../src-tauri/tests/**/*.rs", { query: "?raw", import: "default", eager: true }),
  ...import.meta.glob("../README.md", { query: "?raw", import: "default", eager: true }),
} as Record<string, string>;

/** Documentação da feature (fora da raiz do Vite): lida pelo sistema de arquivos. */
function readTree(directory: string, extension: string, into: Record<string, string>): void {
  for (const name of readdirSync(directory)) {
    const path = `${directory}/${name}`;
    if (statSync(path).isDirectory()) readTree(path, extension, into);
    else if (name.endsWith(extension)) into[path] = readFileSync(path, "utf8");
  }
}
// `npm test` roda sempre em `desktop/`.
readTree("../docs/specs/desktop-sharing", ".md", everything);

/** Valor de token do gateway na forma do contrato: prefixo e 43 caracteres base64url (`gateway/routes.py`, `tokens.py`). */
const GATEWAY_TOKEN = /a2m_gw_[A-Za-z0-9_-]{43}/;
/** Token de túnel da Cloudflare: JSON codificado em base64 (`{"a":...`), sempre começa por `eyJ`. */
const TUNNEL_TOKEN = /eyJ[A-Za-z0-9_-]{20,}/;
/** Token do app no `.env`: 32 bytes em hexadecimal (`env_file.rs`, `random_hex`). */
const APP_TOKEN_VALUE = /ARTIGO2MD_API_APP_TOKEN\s*=\s*[0-9a-f]{64}\b/;
/** Credencial interna do gateway no `.env`, com valor real (não vazio, não o nome apenas). */
const ENGINE_KEY_VALUE = /ARTIGO2MD_GATEWAY_ENGINE_KEY\s*=\s*[0-9A-Za-z_-]{32,}/;

describe("busca final de segredos (8.1.2, SC-004)", () => {
  it("varre um número plausível de arquivos", () => {
    expect(Object.keys(everything).length).toBeGreaterThan(200);
  });

  it("nenhum arquivo traz valor de token do gateway, do app, do túnel nem a credencial interna", () => {
    const hits: string[] = [];
    for (const [path, source] of Object.entries(everything)) {
      // este arquivo declara os padrões, não valores
      if (path.endsWith("sharing-security.test.ts")) continue;
      for (const [name, pattern] of [
        ["token do gateway", GATEWAY_TOKEN],
        ["token do túnel", TUNNEL_TOKEN],
        ["token do app", APP_TOKEN_VALUE],
        ["credencial interna do gateway", ENGINE_KEY_VALUE],
      ] as const) {
        if (pattern.test(source)) hits.push(`${path}: ${name}`);
      }
    }
    expect(hits).toEqual([]);
  });

  it("o IPC nunca devolve nem recebe o token do app, a credencial interna nem o conteúdo do arquivo do túnel", () => {
    const sharingTs = sharingSources["../src/lib/sharing.ts"]!;
    // nenhuma chamada passa segredo: só rótulo, projetos, validade, teto, ids e o caminho do arquivo
    expect(sharingTs).not.toMatch(/app_?token|appToken|engine_?key|engineKey|ARTIGO2MD_API_APP_TOKEN|ARTIGO2MD_GATEWAY_ENGINE_KEY/i);
    expect(sharingTs).not.toMatch(/tokenFileContent|tunnelToken\b|tunnel_token_content/i);
  });

  it("depois de emitir e descartar, o valor do token não está em lista, configurações, console nem mensagem de erro", async () => {
    const SECRET = "a2m_gw_SEGREDO-ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789";
    const logged: string[] = [];
    for (const level of ["log", "info", "warn", "error", "debug"] as const) {
      vi.spyOn(console, level).mockImplementation((...args: unknown[]) => void logged.push(args.map(String).join(" ")));
    }
    const created = token(900);
    const client = {
      tokenList: vi.fn(async () => ({ tokens: [created] })),
      tokenIssue: vi.fn(async () => ({ gatewayToken: created, token: SECRET })),
      tokenRevoke: vi.fn(),
      settingsGet: vi.fn(async () => ({ schemaVersion: 1, exitPolicy: "ask", publicAddress: null })),
      settingsSave: vi.fn(),
    } as unknown as SharingClient;
    const store = new SharingStore(client, () => null);
    const issued = await store.issueToken({ label: "r", projectIds: [1], expiresAt: "2027-01-01T00:00:00+00:00", costCapUsd: "1" } as never);
    expect(issued.token).toBe(SECRET);
    await store.loadTokens();
    await store.loadSettings();
    expect(JSON.stringify(store.tokens)).not.toContain(SECRET);
    expect(JSON.stringify(store.settings)).not.toContain(SECRET);
    expect(JSON.stringify(Object.entries(store).filter(([, value]) => typeof value !== "function"))).not.toContain(SECRET);
    expect(logged.join("\n")).not.toContain(SECRET);
    // erro de qualquer código nunca repete o valor
    const failure: AppError = { code: "apiError", detail: null, api: { status: 500, code: "database_unavailable", message: "Falha ao emitir." } };
    expect(describeError(failure)).not.toContain(SECRET);
  });
});
