// Tarefa 3.1 (desktop-chat): cada chamada de `chat.ts` usa um comando registrado em `generate_handler!` com os
// argumentos camelCase dos parâmetros reais do núcleo (`chat/commands.rs`), as saídas chegam em snake_case e os
// erros viram texto em português sem repassar nada além do que o contrato permite.

import { beforeEach, describe, expect, it, vi } from "vitest";

const invokeMock = vi.hoisted(() => vi.fn());
const channels = vi.hoisted(() => [] as { onmessage: (event: unknown) => void }[]);

vi.mock("@tauri-apps/api/core", () => ({
  invoke: invokeMock,
  Channel: class {
    onmessage: (event: unknown) => void = () => {};
    constructor() {
      channels.push(this);
    }
  },
}));

import * as chat from "../src/lib/chat";
import { errorMessage, messages } from "../src/lib/messages";
import commandsRs from "../src-tauri/src/chat/commands.rs?raw";
import libRs from "../src-tauri/src/lib.rs?raw";
import fixtures from "./fixtures/chat-contract.json";

const calls: { command: string; args: Record<string, unknown> | undefined }[] = [];
const camel = (name: string): string => name.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());

function registered(): string[] {
  const start = libRs.indexOf("generate_handler![");
  const end = start + libRs.slice(start).indexOf("])");
  return [...libRs.slice(start, end).matchAll(/chat::commands::(\w+)/g)].map((m) => m[1]);
}

/** Parâmetros (camelCase) de um comando, sem os injetados (`State`). */
function commandParams(name: string): string[] {
  const match = new RegExp(`pub (?:async )?fn ${name}\\(([^)]*)\\)`).exec(commandsRs);
  expect(match, `comando ${name} em chat/commands.rs`).not.toBeNull();
  return [...match![1].matchAll(/^\s*(\w+):\s*([^,]+),?$/gm)]
    .filter((m) => !/^State\b/.test(m[2].trim()))
    .map((m) => camel(m[1]));
}

beforeEach(() => {
  calls.length = 0;
  channels.length = 0;
  invokeMock.mockReset();
  invokeMock.mockImplementation(async (command: string, args?: Record<string, unknown>) => {
    calls.push({ command, args });
    return null;
  });
});

describe("comandos de chat (3.1.1)", () => {
  const cases: [string, () => Promise<unknown>, string[]][] = [
    ["conversation_list", () => chat.conversationList({ projectId: 3, limit: 100, offset: 0 }), ["projectId", "limit", "offset"]],
    ["conversation_create", () => chat.conversationCreate(3, "Título"), ["projectId", "title"]],
    ["conversation_get", () => chat.conversationGet(1), ["conversationId"]],
    ["conversation_messages", () => chat.conversationMessages(1, { limit: 100, offset: 0 }), ["conversationId", "limit", "offset"]],
    ["conversation_drop", () => chat.conversationDrop(1), ["conversationId"]],
    ["chat_stop", () => chat.chatStop(1), ["conversationId"]],
    ["assistant_availability_get", () => chat.assistantAvailabilityGet(), []],
    ["assistant_notice_get", () => chat.assistantNoticeGet(), []],
    ["assistant_notice_accept", () => chat.assistantNoticeAccept(2), ["version"]],
    ["assistant_provider_set", () => chat.assistantProviderSet("ollama"), ["provider"]],
  ];

  it.each(cases)("%s: registrado e com os parâmetros do núcleo", async (command, run, params) => {
    expect(registered()).toContain(command);
    expect(commandParams(command).sort()).toEqual([...params].sort());
    await run();
    expect(calls).toHaveLength(1);
    expect(calls[0].command).toBe(command);
    expect(Object.keys(calls[0].args ?? {}).sort()).toEqual([...params].sort());
  });

  it("chat_send: registrado, com onEvent em Channel e os eventos entregues na ordem", async () => {
    expect(registered()).toContain("chat_send");
    expect(commandParams("chat_send").sort()).toEqual(["content", "conversationId", "onEvent"]);
    const seen: chat.ChatEvent[] = [];
    invokeMock.mockImplementation(async (command: string, args?: Record<string, unknown>) => {
      calls.push({ command, args });
      const channel = args?.onEvent as { onmessage: (e: unknown) => void };
      channel.onmessage(fixtures.events.message_started);
      channel.onmessage(fixtures.events.text_delta);
      return { final_received: false };
    });
    const end = await chat.chatSend(1, "Quantos documentos?", (event) => seen.push(event));
    expect(end).toEqual({ final_received: false });
    expect(calls[0].args).toMatchObject({ conversationId: 1, content: "Quantos documentos?" });
    expect(channels).toHaveLength(1);
    expect(seen.map((e) => e.kind)).toEqual(["message_started", "text_delta"]);
  });

  it("o título em branco é omitido e o escopo 'todos' envia projectId nulo", async () => {
    await chat.conversationCreate(null, "   ");
    expect(calls[0].args).toEqual({ projectId: null });
    await chat.conversationCreate(5, "  Meu título ");
    expect(calls[1].args).toEqual({ projectId: 5, title: "Meu título" });
  });

  it("a lista sem opções não envia argumentos opcionais", async () => {
    await chat.conversationList();
    expect(calls[0].args).toEqual({});
  });

  it("nenhum comando chamado carrega token nem caminho", async () => {
    for (const [, run] of cases) await run();
    for (const { args } of calls) {
      const keys = Object.keys(args ?? {}).join(" ").toLowerCase();
      expect(keys).not.toMatch(/token|path|authorization/);
    }
  });

  it("devolve a saída do núcleo sem transformar", async () => {
    invokeMock.mockResolvedValueOnce({ conversations: [fixtures.conversation] });
    expect(await chat.conversationList()).toEqual({ conversations: [fixtures.conversation] });
  });
});

describe("erros do chat (3.1.1, decisões 1.3.2 e 1.3.3)", () => {
  it("rejeição vira AppError e código desconhecido vira io", async () => {
    invokeMock.mockRejectedValueOnce({ code: "conversationBusy", detail: null });
    await expect(chat.chatStop(1)).rejects.toEqual({ code: "conversationBusy", detail: null });
    invokeMock.mockRejectedValueOnce("boom");
    await expect(chat.chatStop(1)).rejects.toEqual({ code: "io", detail: null });
    invokeMock.mockRejectedValueOnce({ code: "inventado", detail: "x" });
    await expect(chat.chatStop(1)).rejects.toEqual({ code: "io", detail: null });
  });

  it("422 e demais códigos do contrato mostram a message em português da API", () => {
    const error = {
      code: "apiError" as const,
      detail: null,
      api: { status: 422, code: "validation_failed", message: "A pergunta é inválida." },
    };
    expect(chat.chatErrorMessage(error)).toBe("A pergunta é inválida.");
    const busy = { ...error, api: { status: 409, code: "conversation_busy", message: "Esta conversa já está gerando." } };
    expect(chat.chatErrorMessage(busy)).toBe("Esta conversa já está gerando.");
    expect(chat.isConversationBusy(busy)).toBe(true);
  });

  it("FR-044: falhas de transporte usam a mensagem do catálogo, não o texto da API", () => {
    const cases: Array<[number, string, string]> = [
      [401, "app_token_invalid", messages.chatErrorFallback_app_token_invalid],
      [503, "assistant_not_configured", messages.chatErrorFallback_assistant_not_configured],
      [503, "database_unavailable", messages.chatErrorFallback_database_unavailable],
      [503, "index_test_scope", messages.chatErrorFallback_index_test_scope],
    ];
    for (const [status, code, expected] of cases) {
      const error = { code: "apiError" as const, detail: null, api: { status, code, message: "texto da API que não deve aparecer" } };
      expect(chat.chatErrorMessage(error), code).toBe(expected);
    }
  });

  it("código de API fora do contrato do chat cai na mensagem genérica, sem texto da API", () => {
    const error = { code: "apiError" as const, detail: null, api: { status: 500, code: "novo_codigo", message: "texto de fora" } };
    expect(chat.chatErrorMessage(error)).toBe(messages.apiGenericError);
  });

  it("404 not_found é reconhecido e 409 project_archived também", () => {
    const gone = { code: "apiError" as const, detail: null, api: { status: 404, code: "not_found", message: "Não existe." } };
    expect(chat.isChatNotFound(gone)).toBe(true);
    expect(chat.isChatNotFound({ code: "notFound", detail: null })).toBe(false);
    const archived = { code: "apiError" as const, detail: null, api: { status: 409, code: "project_archived", message: "Arquivado." } };
    expect(chat.isProjectArchived(archived)).toBe(true);
    expect(chat.isProjectArchived({ code: "projectArchived", detail: null })).toBe(true);
  });

  it("erros locais usam o catálogo e apiUnavailable fala dos serviços locais", () => {
    expect(chat.chatErrorMessage({ code: "generationLimit", detail: null })).toBe(errorMessage("generationLimit", "settings"));
    expect(chat.chatErrorMessage({ code: "validationFailed", detail: null })).toBe(errorMessage("validationFailed", "settings"));
    expect(chat.chatErrorMessage({ code: "apiUnavailable", detail: null })).toBe(messages.chatApiUnavailable);
  });
});

describe("constantes de borda", () => {
  it("o limite de pergunta e de título seguem o contrato e a página fica dentro de 1..500", () => {
    expect(chat.MAX_CONTENT_CHARS).toBe(4000);
    expect(chat.MAX_TITLE_CHARS).toBe(200);
    expect(chat.CHAT_PAGE_SIZE).toBeGreaterThanOrEqual(1);
    expect(chat.CHAT_PAGE_SIZE).toBeLessThanOrEqual(500);
  });
});
