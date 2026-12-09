// Tarefas 6.3.4 e 6.4.4 (desktop-chat): chave da Anthropic (US4.1, US4.2, US4.5, US4.6; FR-037; SC-008) e aviso do Princípio I
// (US4.3, US4.4; FR-038, FR-048) com clientes falsos. O valor da chave é procurado no DOM, no log e no IPC; o texto do aviso
// aparece exatamente como a API o devolve. Nenhum IPC real, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantKeySettings from "../src/components/AssistantKeySettings.svelte";
import AssistantNotice from "../src/components/AssistantNotice.svelte";
import Composer from "../src/components/Composer.svelte";
import type { KeyState } from "../src/lib/assistant";
import { AssistantGateStore, type GateClient } from "../src/lib/assistant-gate.svelte";
import type { Availability, Notice } from "../src/lib/chat";
import { ChatStore, ConversationView, type ChatClient } from "../src/lib/chat.svelte";
import { messages } from "../src/lib/messages";
import type { AppError } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => {
  h.teardown();
  vi.restoreAllMocks();
});

const SECRET = "sk-ant-api03-SEGREDO-DE-TESTE-0123456789abcdefXYZ";

// ---- Chave ----

function fakeKeyClient(options: { present?: boolean; delivered?: boolean; saveError?: AppError } = {}) {
  let state: KeyState = { present: options.present ?? false, suffix: options.present ? "wxyz" : null, delivered: options.delivered ?? true };
  const calls: Array<{ command: string; args: unknown[] }> = [];
  const client = {
    assistantKeyStatus: vi.fn(async () => {
      calls.push({ command: "assistant_key_status", args: [] });
      return state;
    }),
    assistantKeySave: vi.fn(async (apiKey: string) => {
      calls.push({ command: "assistant_key_save", args: [apiKey] });
      if (options.saveError) throw options.saveError;
      state = { present: true, suffix: apiKey.slice(-4), delivered: true };
      return state;
    }),
    assistantKeyRemove: vi.fn(async () => {
      calls.push({ command: "assistant_key_remove", args: [] });
      state = { present: false, suffix: null, delivered: false };
      return state;
    }),
  };
  return { client, calls };
}

async function mountKey(options: Parameters<typeof fakeKeyClient>[0] = {}) {
  const fake = fakeKeyClient(options);
  const root = h.render(AssistantKeySettings, { client: fake.client });
  await until(() => fake.client.assistantKeyStatus.mock.calls.length > 0);
  await tick();
  return { ...fake, root };
}

const input = (root: HTMLElement) => root.querySelector<HTMLInputElement>("#assistant-key-input")!;

async function typeAndSave(root: HTMLElement, value: string): Promise<void> {
  h.type(input(root), value);
  await tick();
  h.submit(root.querySelector("form")!);
  await tick();
}

describe("chave da Anthropic (6.3)", () => {
  it("o campo é de senha, sem preenchimento automático, e não há chave guardada de início", async () => {
    const { root } = await mountKey();
    expect(input(root).type).toBe("password");
    expect(input(root).getAttribute("autocomplete")).toBe("off");
    expect(root.querySelector(".assistant-key-state")!.textContent).toContain(messages.assistantKeyAbsent);
    expect(root.querySelector(".assistant-key-remove")).toBeNull();
  });

  it("guarda a chave, zera o campo logo depois e mostra só o sufixo", async () => {
    const { root, calls } = await mountKey();
    await typeAndSave(root, SECRET);
    const save = calls.filter((call) => call.command === "assistant_key_save");
    expect(save).toHaveLength(1);
    expect(save[0].args).toEqual([SECRET]);
    expect(input(root).value).toBe("");
    expect(root.querySelector(".assistant-key-suffix")!.textContent).toBe(SECRET.slice(-4));
    expect(root.textContent).toContain(messages.assistantKeySaved);
  });

  it("recusa campo vazio sem chamar o comando", async () => {
    const { root, calls } = await mountKey();
    await typeAndSave(root, "   ");
    expect(calls.some((call) => call.command === "assistant_key_save")).toBe(false);
    expect(root.querySelector(".field-error")!.textContent).toBe(messages.assistantKeyEmpty);
  });

  it("Keychain indisponível: mostra a mensagem do catálogo e zera o campo mesmo assim", async () => {
    const { root } = await mountKey({ saveError: { code: "keychainUnavailable", detail: null } });
    await typeAndSave(root, SECRET);
    expect(root.querySelector(".field-error")!.textContent).toBe("Não foi possível guardar a chave com segurança.");
    expect(input(root).value).toBe("");
    expect(root.querySelector(".assistant-key-state")!.textContent).toContain(messages.assistantKeyAbsent);
  });

  it("chave guardada e ainda não entregue: avisa que a entrega acontece quando a infraestrutura subir", async () => {
    const { root } = await mountKey({ present: true, delivered: false });
    expect(root.querySelector(".assistant-key-state")!.textContent).toContain(messages.assistantKeyNotDelivered);
  });

  it("remover pede confirmação e só então chama o comando", async () => {
    const { root, calls } = await mountKey({ present: true });
    root.querySelector<HTMLButtonElement>(".assistant-key-remove")!.click();
    await tick();
    expect(document.querySelector("[role=dialog]")).not.toBeNull();
    expect(calls.some((call) => call.command === "assistant_key_remove")).toBe(false);
    document.querySelector<HTMLButtonElement>(".dialog .button-primary")!.click();
    await until(() => calls.some((call) => call.command === "assistant_key_remove"));
    await tick();
    expect(root.querySelector(".assistant-key-state")!.textContent).toContain(messages.assistantKeyAbsent);
    expect(root.textContent).toContain(messages.assistantKeyRemoved);
  });

  it("SC-008: o valor da chave não aparece no DOM, no log nem no IPC fora do comando de guardar", async () => {
    const logs: unknown[][] = [];
    for (const method of ["log", "info", "warn", "error", "debug"] as const) {
      vi.spyOn(console, method).mockImplementation((...args: unknown[]) => void logs.push(args));
    }
    const clipboard = vi.fn(async () => undefined);
    Object.defineProperty(navigator, "clipboard", { value: { writeText: clipboard, readText: clipboard }, configurable: true });

    const { root, calls } = await mountKey();
    await typeAndSave(root, SECRET);
    // Falha de guardar também não pode ecoar o valor.
    const failing = fakeKeyClient({ saveError: { code: "keychainUnavailable", detail: null } });
    const second = h.render(AssistantKeySettings, { client: failing.client });
    await tick();
    const secondInput = second.querySelectorAll<HTMLInputElement>("#assistant-key-input")[1];
    h.type(secondInput, SECRET);
    await tick();
    h.submit(second.querySelectorAll("form")[1]);
    await tick();

    const dom = h.target.innerHTML + h.target.textContent + document.body.innerHTML;
    expect(dom).not.toContain(SECRET);
    for (const field of Array.from(h.target.querySelectorAll<HTMLInputElement>("input"))) expect(field.value).not.toContain(SECRET);
    expect(JSON.stringify(logs)).not.toContain(SECRET);
    expect(clipboard).not.toHaveBeenCalled();
    const elsewhere = [...calls, ...failing.calls].filter((call) => call.command !== "assistant_key_save");
    expect(JSON.stringify(elsewhere)).not.toContain(SECRET);
  });
});

// ---- Aviso ----

const NOTICE_V1: Notice = {
  version: 1,
  leaves_machine: ["texto-que-sai A", "texto-que-sai B"],
  stays_local: ["texto-que-fica A"],
  accepted: false,
  accepted_at: null,
};

function availability(extra: Partial<Availability> = {}): Availability {
  return {
    provider: "anthropic",
    state: "ready",
    missing: [],
    message: "",
    remote: { credential_present: true, notice_accepted: true },
    local: { reachable: null, model_present: null },
    ...extra,
  };
}

function fakeGate(options: { notice?: Notice; key?: KeyState; availability?: Availability } = {}) {
  let notice = options.notice ?? NOTICE_V1;
  const accept = vi.fn(async (version: number): Promise<Notice> => {
    if (version !== notice.version) throw { code: "apiError", detail: null, api: { status: 409, code: "invalid_transition", message: "A versão do aviso mudou." } };
    notice = { ...notice, accepted: true, accepted_at: "2026-12-08T12:00:00+00:00" };
    return notice;
  });
  const client: GateClient = {
    assistantAvailabilityGet: vi.fn(async () =>
      options.availability ?? availability({ remote: { credential_present: true, notice_accepted: notice.accepted } }),
    ),
    assistantNoticeGet: vi.fn(async () => notice),
    assistantNoticeAccept: accept,
    assistantKeyStatus: vi.fn(async () => options.key ?? { present: true, suffix: "abcd", delivered: true }),
  };
  return { client, accept, bump: (next: Notice) => (notice = next) };
}

async function mountNotice(options: Parameters<typeof fakeGate>[0] = {}) {
  const fake = fakeGate(options);
  const store = new AssistantGateStore(fake.client);
  await store.refresh();
  const root = h.render(AssistantNotice, { store });
  await tick();
  return { ...fake, store, root };
}

describe("aviso do Princípio I (6.4)", () => {
  it("mostra leaves_machine e stays_local exatamente como a API devolve, sem texto próprio", async () => {
    const { root } = await mountNotice();
    const leaves = Array.from(root.querySelectorAll(".assistant-notice-leaves li")).map((li) => li.textContent);
    const stays = Array.from(root.querySelectorAll(".assistant-notice-stays li")).map((li) => li.textContent);
    expect(leaves).toEqual(NOTICE_V1.leaves_machine);
    expect(stays).toEqual(NOTICE_V1.stays_local);
  });

  it("o aceite envia a version exibida e esconde o aviso", async () => {
    const { root, accept, store } = await mountNotice();
    root.querySelector<HTMLButtonElement>(".assistant-notice-accept")!.click();
    await until(() => store.notice?.accepted === true);
    await tick();
    expect(accept).toHaveBeenCalledWith(1);
    expect(root.querySelector(".assistant-notice")).toBeNull();
    expect(store.blockReason).toBeNull();
  });

  it("versão nova não aceita: pede novo aceite e avisa que o aviso mudou", async () => {
    const { root, store, bump } = await mountNotice({ notice: { ...NOTICE_V1, accepted: true, accepted_at: "2026-12-01T00:00:00+00:00" } });
    expect(root.querySelector(".assistant-notice")).toBeNull();
    bump({ ...NOTICE_V1, version: 2, leaves_machine: ["texto novo"], accepted: false });
    await store.refresh();
    await tick();
    expect(root.querySelector(".assistant-notice")).not.toBeNull();
    expect(root.querySelector(".assistant-notice-changed")!.textContent).toBe(messages.assistantNoticeNewVersion);
    expect(root.querySelector(".assistant-notice-leaves li")!.textContent).toBe("texto novo");
  });

  it("aceite recusado por versão mudada (409) relê o aviso e mostra o texto atual", async () => {
    const { root, store, bump, accept } = await mountNotice();
    bump({ ...NOTICE_V1, version: 2, leaves_machine: ["texto da versão 2"] });
    root.querySelector<HTMLButtonElement>(".assistant-notice-accept")!.click();
    await until(() => accept.mock.calls.length > 0 && !store.accepting);
    await tick();
    expect(root.querySelector(".assistant-notice-error")!.textContent).toBe("A versão do aviso mudou.");
    expect(root.querySelector(".assistant-notice-leaves li")!.textContent).toBe("texto da versão 2");
    expect(store.notice?.accepted).toBe(false);
  });

  it("o texto do aviso não é redefinido pelo app: o catálogo não tem o texto de leaves_machine nem de stays_local", () => {
    const catalog = JSON.stringify(Object.values(messages));
    for (const phrase of ["a pergunta que você digitou", "o histórico da conversa", "o arquivo original dos documentos"]) {
      expect(catalog).not.toContain(phrase);
    }
  });

  it("não aparece para o Ollama (o aceite é só da Exceção A)", async () => {
    const { root } = await mountNotice({ availability: availability({ provider: "ollama" }) });
    expect(root.querySelector(".assistant-notice")).toBeNull();
  });
});

describe("bloqueio de perguntas ao Claude Haiku (6.4.3)", () => {
  const draftFor = (store: AssistantGateStore) => {
    const chat = new ChatStore({} as ChatClient);
    const view = new ConversationView(1);
    view.draft = "Qual é o tema do acervo?";
    const send = vi.spyOn(chat, "send");
    const root = h.render(Composer, { store: chat, view, blockText: store.blockText });
    return { chat, view, send, root };
  };

  it.each([
    ["sem aviso aceito", { notice: NOTICE_V1 }, "notice", messages.chatBlockedNotice],
    [
      "sem chave entregue",
      { notice: { ...NOTICE_V1, accepted: true }, key: { present: true, suffix: "abcd", delivered: false } },
      "key",
      messages.chatBlockedKey,
    ],
    [
      "sem chave guardada",
      { notice: { ...NOTICE_V1, accepted: true }, key: { present: false, suffix: null, delivered: false } },
      "key",
      messages.chatBlockedKey,
    ],
  ] as const)("%s: o envio fica bloqueado, o rascunho é mantido e o motivo aparece", async (_name, options, reason, text) => {
    const fake = fakeGate(options as Parameters<typeof fakeGate>[0]);
    const store = new AssistantGateStore(fake.client);
    await store.refresh();
    expect(store.blockReason).toBe(reason);
    const { view, send, root } = draftFor(store);
    expect(root.querySelector<HTMLButtonElement>("button[type=submit]")!.disabled).toBe(true);
    expect(root.querySelector(".composer-blocked")!.textContent).toBe(text);
    h.submit(root.querySelector("form")!);
    await tick();
    expect(send).not.toHaveBeenCalled();
    expect(view.draft).toBe("Qual é o tema do acervo?");
  });

  it("com chave entregue e aviso aceito nada bloqueia; trocar para o Ollama também libera", async () => {
    const ready = new AssistantGateStore(fakeGate({ notice: { ...NOTICE_V1, accepted: true } }).client);
    await ready.refresh();
    expect(ready.blockReason).toBeNull();
    const local = new AssistantGateStore(
      fakeGate({ notice: NOTICE_V1, key: { present: false, suffix: null, delivered: false }, availability: availability({ provider: "ollama" }) }).client,
    );
    await local.refresh();
    expect(local.blockReason).toBeNull();
  });

  it("falha ao ler só o aviso e a chave não bloqueia: a API decide no envio", async () => {
    const partial = new AssistantGateStore({
      assistantAvailabilityGet: async () => availability(),
      assistantNoticeGet: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantNoticeAccept: async () => NOTICE_V1,
      assistantKeyStatus: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
    });
    await partial.refresh();
    expect(partial.blockReason).toBeNull();
  });

  it("Edge Case Stack fora do ar: a leitura da disponibilidade falha, o campo e a lista ficam bloqueados com a mensagem da infraestrutura e o rascunho fica", async () => {
    const broken = new AssistantGateStore({
      assistantAvailabilityGet: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantNoticeGet: async () => {
        throw { code: "apiUnavailable", detail: null };
      },
      assistantNoticeAccept: async () => NOTICE_V1,
      assistantKeyStatus: async () => ({ present: true, suffix: "abcd", delivered: true }),
    });
    await broken.refresh();
    expect(broken.availabilityError).toBe(messages.chatApiUnavailable);
    expect(broken.blockReason).toBe("infra");
    expect(broken.blockText).toBe(messages.chatApiUnavailable);
    const { view, send, root } = draftFor(broken);
    expect(root.querySelector<HTMLButtonElement>("button[type=submit]")!.disabled).toBe(true);
    expect(root.querySelector(".composer-blocked")!.textContent).toBe(messages.chatApiUnavailable);
    h.submit(root.querySelector("form")!);
    await tick();
    expect(send).not.toHaveBeenCalled();
    expect(view.draft).toBe("Qual é o tema do acervo?");
  });
});
