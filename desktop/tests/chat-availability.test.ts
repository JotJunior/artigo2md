// Tarefas 6.5.1 a 6.5.4 (desktop-chat): disponibilidade do assistente (`state = unavailable`, cada código de `missing`) e
// erros de transporte do envio (stack fora do ar, 401, 503, `tools_not_supported`) com mensagem do catálogo, atalho e
// rascunho mantido. FR-019, FR-039, FR-044. Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AvailabilityNotice from "../src/components/AvailabilityNotice.svelte";
import Composer from "../src/components/Composer.svelte";
import { AssistantGateStore, MISSING_CODES, missingFix, type GateClient } from "../src/lib/assistant-gate.svelte";
import { chatErrorMessage, chatErrorShortcut, type Availability } from "../src/lib/chat";
import { ChatStore, ConversationView, type ChatClient } from "../src/lib/chat.svelte";
import { messages } from "../src/lib/messages";
import type { AppError } from "../src/lib/types";
import { Harness, tick } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

function unavailable(missing: string[], extra: Partial<Availability> = {}): Availability {
  return {
    provider: "anthropic",
    state: "unavailable",
    missing,
    message: "Mensagem em português da API.",
    remote: { credential_present: true, notice_accepted: true },
    local: { reachable: null, model_present: null },
    ...extra,
  };
}

function gateWith(value: Availability | AppError): AssistantGateStore {
  const client: GateClient = {
    assistantAvailabilityGet: vi.fn(async () => {
      if ("code" in value) throw value;
      return value;
    }),
    assistantNoticeGet: vi.fn(async () => ({ version: 1, leaves_machine: [], stays_local: [], accepted: true, accepted_at: null })),
    assistantNoticeAccept: vi.fn(),
    assistantKeyStatus: vi.fn(async () => ({ present: true, suffix: "abcd", delivered: true })),
  };
  return new AssistantGateStore(client);
}

async function mountNotice(value: Availability | AppError) {
  const store = gateWith(value);
  await store.refresh();
  const onOpenInfra = vi.fn();
  const onOpenSettings = vi.fn();
  const root = h.render(AvailabilityNotice, { store, onOpenInfra, onOpenSettings });
  await tick();
  return { store, root, onOpenInfra, onOpenSettings };
}

describe("estado unavailable (6.5.1)", () => {
  it.each(MISSING_CODES)("código %s: mostra a message da API e o caminho de correção, sem liberar o envio", async (code) => {
    const { store, root } = await mountNotice(unavailable([code]));
    expect(root.querySelector(".availability-message")!.textContent).toBe("Mensagem em português da API.");
    const item = root.querySelector(`li[data-code="${code}"]`)!;
    expect(item.textContent).toContain(missingFix(code));
    expect(missingFix(code)).not.toBe(messages.availabilityFix_unknown);
    expect(store.blockReason).not.toBeNull();
  });

  it("vários códigos aparecem juntos e um código desconhecido recebe o texto genérico", async () => {
    const { root } = await mountNotice(unavailable(["credential_not_delivered", "codigo_novo"]));
    expect(root.querySelectorAll(".availability-missing li")).toHaveLength(2);
    expect(root.querySelector('li[data-code="codigo_novo"]')!.textContent).toContain(messages.availabilityFix_unknown);
  });

  it("os atalhos levam às Configurações (chave, guia local) ou à infraestrutura (configuração ilegível)", async () => {
    const a = await mountNotice(unavailable(["credential_not_delivered"]));
    a.root.querySelector<HTMLButtonElement>(".availability-shortcut")!.click();
    expect(a.onOpenSettings).toHaveBeenCalledTimes(1);
    expect(a.onOpenInfra).not.toHaveBeenCalled();
    h.teardown();
    h.setup();
    const b = await mountNotice(unavailable(["settings_unreadable"]));
    b.root.querySelector<HTMLButtonElement>(".availability-shortcut")!.click();
    expect(b.onOpenInfra).toHaveBeenCalledTimes(1);
  });

  it("aviso não aceito não tem atalho: o aceite fica no próprio aviso", async () => {
    const { root } = await mountNotice(unavailable(["notice_not_accepted"]));
    expect(root.querySelector('li[data-code="notice_not_accepted"] button')).toBeNull();
  });

  it("disponível: nada é mostrado", async () => {
    const { root } = await mountNotice(unavailable([], { state: "ready" }));
    expect(root.querySelector(".availability-unavailable")).toBeNull();
    expect(root.querySelector(".availability-error")).toBeNull();
  });

  it("Ollama indisponível bloqueia o envio com o motivo da API", async () => {
    const store = gateWith(unavailable(["local_provider_not_ready"], { provider: "ollama" }));
    await store.refresh();
    expect(store.blockReason).toBe("unavailable");
    expect(store.blockText).toBe(messages.chatBlockedUnavailable);
  });
});

const api = (status: number, code: string, message = ""): AppError => ({ code: "apiError", detail: null, api: { status, code, message } });

describe("erros de transporte (6.5.2, 6.5.4)", () => {
  const cases: Array<[string, AppError, "infra" | "settings"]> = [
    ["stack fora do ar", { code: "apiUnavailable", detail: null }, "infra"],
    ["401 app_token_invalid", api(401, "app_token_invalid"), "infra"],
    ["503 assistant_not_configured", api(503, "assistant_not_configured"), "infra"],
    ["503 database_unavailable", api(503, "database_unavailable"), "infra"],
    ["503 index_test_scope", api(503, "index_test_scope"), "infra"],
    ["503 assistant_unavailable (tools_not_supported)", api(503, "assistant_unavailable"), "settings"],
  ];

  it.each(cases)("%s: mensagem do catálogo e atalho certo", (_name, error, target) => {
    expect(chatErrorShortcut(error)).toBe(target);
    expect(chatErrorMessage(error)).not.toBe(messages.apiGenericError);
    expect(chatErrorMessage(error).length).toBeGreaterThan(10);
  });

  it("a message em português da API prevalece quando existe", () => {
    expect(chatErrorMessage(api(503, "assistant_unavailable", "O modelo local escolhido não aceita ferramentas."))).toBe(
      "O modelo local escolhido não aceita ferramentas.",
    );
  });

  it("erros sem atalho não oferecem nenhum", () => {
    expect(chatErrorShortcut(api(409, "conversation_busy"))).toBeNull();
    expect(chatErrorShortcut(api(422, "validation_failed"))).toBeNull();
    expect(chatErrorShortcut({ code: "io", detail: null })).toBeNull();
  });

  it.each(cases)("%s no campo de pergunta: rascunho mantido, mensagem e botão de atalho", async (_name, error, target) => {
    const chat = new ChatStore({} as ChatClient);
    const view = new ConversationView(1);
    view.draft = "Pergunta que não pode se perder";
    view.lastError = error;
    const onOpenInfra = vi.fn();
    const onOpenSettings = vi.fn();
    const root = h.render(Composer, { store: chat, view, onOpenInfra, onOpenSettings });
    await tick();
    expect(root.querySelector<HTMLTextAreaElement>("textarea")!.value).toBe("Pergunta que não pode se perder");
    expect(root.querySelector(".composer-help .field-error")!.textContent).toBe(chatErrorMessage(error));
    root.querySelector<HTMLButtonElement>(".composer-shortcut")!.click();
    expect(target === "infra" ? onOpenInfra : onOpenSettings).toHaveBeenCalledTimes(1);
    expect(target === "infra" ? onOpenSettings : onOpenInfra).not.toHaveBeenCalled();
    expect(view.draft).toBe("Pergunta que não pode se perder");
  });

  it("falha ao ler a disponibilidade (stack fora do ar) mostra a mensagem do catálogo, o atalho e permite verificar de novo", async () => {
    const { store, root, onOpenInfra } = await mountNotice({ code: "apiUnavailable", detail: null });
    expect(root.querySelector(".availability-error")!.textContent).toContain(messages.chatApiUnavailable);
    expect(store.blockReason).toBe("infra"); // Edge Case Stack fora do ar: campo e lista bloqueados (10.10)
    root.querySelector<HTMLButtonElement>(".availability-shortcut")!.click();
    expect(onOpenInfra).toHaveBeenCalledTimes(1);
    expect(root.querySelector(".availability-recheck")).not.toBeNull();
  });
});
