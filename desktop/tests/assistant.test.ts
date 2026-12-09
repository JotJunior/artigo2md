// Tarefa 6.1 (llm-providers, FR-004, FR-019..FR-021): cada chamada de `assistant.ts` usa um comando registrado
// em `generate_handler!` com os argumentos camelCase do contrato (parâmetros em `assistant/commands.rs`), as
// saídas chegam em snake_case e nenhum erro repassa a chave nem texto da API.

import { beforeEach, describe, expect, it, vi } from "vitest";

const calls: { command: string; args: Record<string, unknown> | undefined }[] = [];
const invokeMock = vi.hoisted(() => vi.fn());

vi.mock("@tauri-apps/api/core", () => ({ invoke: invokeMock }));

import * as assistant from "../src/lib/assistant";
import { errorMessage, messages } from "../src/lib/messages";
import commandsRs from "../src-tauri/src/assistant/commands.rs?raw";
import libRs from "../src-tauri/src/lib.rs?raw";

const camel = (name: string): string => name.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());

function registered(): string[] {
  const start = libRs.indexOf("generate_handler![");
  const end = start + libRs.slice(start).indexOf("])");
  return [...libRs.slice(start, end).matchAll(/assistant::commands::(\w+)/g)].map((m) => m[1]);
}

/** Parâmetros (camelCase) de um comando, sem os injetados (`State`, `AppHandle`). */
function commandParams(name: string): string[] {
  const match = new RegExp(`pub (?:async )?fn ${name}\\(([^)]*)\\)`).exec(commandsRs);
  expect(match, `comando ${name} em assistant/commands.rs`).not.toBeNull();
  return [...match![1].matchAll(/^\s*(\w+):\s*([^,]+),?$/gm)]
    .filter((m) => !/^(State|AppHandle)\b/.test(m[2].trim()))
    .map((m) => camel(m[1]));
}

beforeEach(() => {
  calls.length = 0;
  invokeMock.mockReset();
  invokeMock.mockImplementation(async (command: string, args?: Record<string, unknown>) => {
    calls.push({ command, args });
    return null;
  });
});

describe("assistant.ts: chamadas dos comandos (6.1.1)", () => {
  it("cada função chama o comando do contrato com os argumentos camelCase do núcleo", async () => {
    await assistant.assistantKeySave("sk-chave-ficticia");
    await assistant.assistantKeyRemove();
    await assistant.assistantKeyStatus();
    await assistant.ollamaDiagnose();
    await assistant.ollamaGuide("ready", true);
    await assistant.assistantSettingsGet();
    await assistant.assistantLocalModelSet("gemma4:e2b");
    await assistant.assistantOllamaPortGet();
    await assistant.assistantOllamaPortSet(12345);

    expect(calls.map((c) => c.command)).toEqual([
      "assistant_key_save",
      "assistant_key_remove",
      "assistant_key_status",
      "ollama_diagnose",
      "ollama_guide",
      "assistant_settings_get",
      "assistant_local_model_set",
      "assistant_ollama_port_get",
      "assistant_ollama_port_set",
    ]);
    for (const { command, args } of calls) {
      expect(registered(), command).toContain(command);
      expect(Object.keys(args ?? {}).sort(), command).toEqual(commandParams(command).sort());
    }
  });

  it("ollama_guide sem argumentos pede todos os passos; sem sonda não envia containerReachable", async () => {
    await assistant.ollamaGuide();
    await assistant.ollamaGuide("not_installed", null);
    expect(calls[0].args).toEqual({});
    expect(calls[1].args).toEqual({ state: "not_installed" });
  });

  it("devolve as saídas em snake_case como chegam do núcleo", async () => {
    const diagnosis = {
      state: "ready",
      port: 12345,
      models: [{ name: "gemma4:e2b", tools: "supported", streaming: "supported" }],
      runtime: "orbstack",
      container_reachable: true,
      stack_query_failed: false,
    };
    invokeMock.mockResolvedValueOnce(diagnosis);
    expect(await assistant.ollamaDiagnose()).toEqual(diagnosis);
    invokeMock.mockResolvedValueOnce({ provider: "ollama", remote_model: "modelo-remoto-de-teste", local_model: "gemma4:e2b", notice_accepted: true });
    const settings = await assistant.assistantSettingsGet();
    expect(settings.local_model).toBe("gemma4:e2b");
    expect(settings.remote_model).toBe("modelo-remoto-de-teste");
    invokeMock.mockResolvedValueOnce({ present: true, suffix: "1234", delivered: false });
    expect(await assistant.assistantKeyStatus()).toEqual({ present: true, suffix: "1234", delivered: false });
  });

  it("todos os comandos registrados do assistente têm função em assistant.ts", () => {
    expect(registered().sort()).toEqual(
      [
        "assistant_key_save",
        "assistant_key_remove",
        "assistant_key_status",
        "ollama_diagnose",
        "ollama_guide",
        "assistant_settings_get",
        "assistant_local_model_set",
        "assistant_ollama_port_get",
        "assistant_ollama_port_set",
      ].sort(),
    );
  });
});

describe("assistant.ts: erros (6.1.2, 6.1.3)", () => {
  const SECRET = "sk-ant-chave-ficticia-0123456789";

  it("erro de Keychain vira a mensagem em português do catálogo, sem a chave", async () => {
    invokeMock.mockRejectedValueOnce({ code: "keychainUnavailable", detail: SECRET });
    const error = await assistant.assistantKeySave(SECRET).catch((e) => e);
    expect(error).toEqual({ code: "keychainUnavailable", detail: null });
    const text = assistant.assistantErrorMessage(error);
    expect(text).toBe("Não foi possível guardar a chave com segurança.");
    expect(text).not.toContain(SECRET);
    expect(JSON.stringify(error)).not.toContain(SECRET);
  });

  it("stack fora do ar vira a mensagem de consulta à stack", async () => {
    invokeMock.mockRejectedValueOnce({ code: "apiUnavailable", detail: null });
    const error = await assistant.ollamaDiagnose().catch((e) => e);
    expect(error.code).toBe("apiUnavailable");
    expect(assistant.assistantErrorMessage(error)).toBe(messages.assistantStackQueryFailed);
  });

  it("código do assistente da API usa a mensagem em português já definida pelo núcleo", async () => {
    invokeMock.mockRejectedValueOnce({
      code: "apiError",
      api: { status: 503, code: "assistant_not_configured", message: "O assistente não está configurado nesta API." },
    });
    const error = await assistant.assistantSettingsGet().catch((e) => e);
    expect(assistant.assistantErrorMessage(error)).toBe("O assistente não está configurado nesta API.");
  });

  it("apiError com código desconhecido cai na mensagem genérica, sem repassar o texto da API", async () => {
    invokeMock.mockRejectedValueOnce({
      code: "apiError",
      api: { status: 500, code: "internal", message: "Detalhe interno em inglês" },
    });
    const error = await assistant.assistantSettingsGet().catch((e) => e);
    const text = assistant.assistantErrorMessage(error);
    expect(text).toBe(errorMessage("apiError", "settings"));
    expect(text).not.toContain("interno");
  });

  it("rejeição sem formato conhecido vira io", async () => {
    invokeMock.mockRejectedValueOnce("falha estranha");
    expect(await assistant.ollamaDiagnose().catch((e) => e)).toEqual({ code: "io", detail: null });
    invokeMock.mockRejectedValueOnce({ code: "inexistente" });
    expect(await assistant.ollamaDiagnose().catch((e) => e)).toEqual({ code: "io", detail: null });
  });
});

describe("assistant.ts: porta do Ollama (8.4.1, dec-047)", () => {
  it("parseOllamaPort aceita só inteiro de 1 a 65535 e recusa endereço, sinal, decimal e vazio", () => {
    for (const [text, expected] of [
      ["11434", 11434],
      [" 12345 ", 12345],
      ["1", 1],
      ["65535", 65535],
      ["00080", 80],
    ] as const) {
      expect(assistant.parseOllamaPort(text), text).toBe(expected);
    }
    for (const bad of ["", "  ", "0", "65536", "99999", "100000", "-1", "+80", "11.5", "1e3", "abc", "127.0.0.1:11434", "0.0.0.0", "host.docker.internal", "http://localhost:11434", "1 2"]) {
      expect(assistant.parseOllamaPort(bad), bad).toBeNull();
    }
    expect(assistant.DEFAULT_OLLAMA_PORT).toBe(11434);
    expect([assistant.OLLAMA_PORT_MIN, assistant.OLLAMA_PORT_MAX]).toEqual([1, 65535]);
  });

  it("assistantOllamaPortSet envia só o número `port`, nunca endereço, e devolve a visão em snake_case", async () => {
    invokeMock.mockResolvedValueOnce({ port: 12345, default_port: 11434, editable: true });
    expect(await assistant.assistantOllamaPortSet(12345)).toEqual({ port: 12345, default_port: 11434, editable: true });
    expect(invokeMock).toHaveBeenNthCalledWith(1, "assistant_ollama_port_set", { port: 12345 });
    invokeMock.mockResolvedValueOnce({ port: 11434, default_port: 11434, editable: false });
    expect((await assistant.assistantOllamaPortGet()).editable).toBe(false);
    expect(invokeMock).toHaveBeenNthCalledWith(2, "assistant_ollama_port_get", undefined);
    for (const param of [...commandParams("assistant_ollama_port_set"), ...commandParams("assistant_ollama_port_get")]) {
      expect(param).toBe("port");
    }
  });

  it("os erros da porta viram mensagem em português do catálogo", async () => {
    invokeMock.mockRejectedValueOnce({ code: "invalidParams" });
    const error = await assistant.assistantOllamaPortSet(70000).catch((e) => e);
    expect(assistant.assistantErrorMessage(error)).toBe(errorMessage("invalidParams", "settings"));
    invokeMock.mockRejectedValueOnce({ code: "invalidStackSettings" });
    const noEnv = await assistant.assistantOllamaPortSet(12345).catch((e) => e);
    expect(assistant.assistantErrorMessage(noEnv)).toBe(errorMessage("invalidStackSettings", "settings"));
    expect(messages.assistantPortInvalid).toContain("1 a 65535");
  });
});
