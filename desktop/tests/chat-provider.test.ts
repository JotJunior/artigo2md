// Tarefa 6.1.4 (desktop-chat): barra do provedor (US3.1, US3.2, US3.5; FR-017, FR-018, FR-040; decisão 1.1.4) com cliente
// falso: Ollama não instalado, pronto e troca durante outra geração. Nenhum IPC, nenhuma rede.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import AssistantTabHost from "./AssistantTabHost.svelte";
import MessageView from "../src/components/MessageView.svelte";
import ProviderBar from "../src/components/ProviderBar.svelte";
import type { AssistantSettings, OllamaDiagnosis, OllamaState } from "../src/lib/assistant";
import type { Message, Provider, ProviderChoice } from "../src/lib/chat";
import { ProviderStore, type ProviderClient } from "../src/lib/provider.svelte";
import { ChatStore, type ChatClient } from "../src/lib/chat.svelte";
import { ConversationListStore, type ConversationListClient } from "../src/lib/chat-list.svelte";
import type { AppError } from "../src/lib/types";
import fixtures from "./fixtures/chat-contract.json";
import { Harness, readyGate, tick, until } from "./ui-helpers";

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

function diagnosis(state: OllamaState): OllamaDiagnosis {
  return { state, port: 11434, models: [], runtime: null, container_reachable: null, stack_query_failed: false };
}

function fakeClient(options: { provider?: string; state?: OllamaState; localModel?: string | null; setError?: AppError } = {}) {
  const settings: AssistantSettings = {
    provider: options.provider ?? "anthropic",
    remote_model: "modelo-remoto-de-teste",
    local_model: options.localModel ?? null,
    notice_accepted: true,
  };
  const set = vi.fn(async (provider: Provider): Promise<ProviderChoice> => {
    if (options.setError) throw options.setError;
    return { provider, remote_model: "modelo-remoto-de-teste", local_model: options.localModel ?? null };
  });
  const client: ProviderClient = {
    assistantSettingsGet: vi.fn(async () => settings),
    ollamaDiagnose: vi.fn(async () => diagnosis(options.state ?? "ready")),
    assistantProviderSet: set,
  };
  return { client, set };
}

async function mountBar(options: Parameters<typeof fakeClient>[0] = {}, props: Record<string, unknown> = {}) {
  const fake = fakeClient(options);
  const store = new ProviderStore(fake.client);
  const root = h.render(ProviderBar, { store, ...props });
  await until(() => store.settings !== null);
  await tick();
  return { ...fake, store, root };
}

const select = (root: HTMLElement) => root.querySelector<HTMLSelectElement>("select")!;
const optionOf = (root: HTMLElement, value: string) => select(root).querySelector<HTMLOptionElement>(`option[value="${value}"]`)!;

describe("provedor e modelo em uso", () => {
  it("mostra o provedor atual e, no Ollama, o modelo local das configurações", async () => {
    const { root } = await mountBar({ provider: "ollama", localModel: "llama3.2:3b" });
    expect(select(root).value).toBe("ollama");
    expect(root.querySelector(".provider-model")!.textContent).toContain("llama3.2:3b");
  });

  it("US3.2: com o Ollama escolhido a barra diz que nada sai da máquina; com o Claude Haiku não diz", async () => {
    const local = await mountBar({ provider: "ollama", state: "ready" });
    expect(local.root.querySelector(".provider-privacy")!.textContent).toBe("Com o Ollama, nada sai da máquina.");
    h.teardown();
    h.setup();
    const remote = await mountBar({ provider: "anthropic", state: "ready" });
    expect(remote.root.querySelector(".provider-privacy")).toBeNull();
  });

  it("no Claude Haiku mostra o modelo remoto das configurações desde o carregamento, antes de qualquer troca (11.4, FR-017)", async () => {
    const { root, store, set } = await mountBar({ provider: "anthropic", state: "ready" });
    expect(set).not.toHaveBeenCalled();
    expect(store.model).toBe("modelo-remoto-de-teste");
    expect(root.querySelector(".provider-model")!.textContent).toContain("modelo-remoto-de-teste");
  });

  it("depois de uma troca o modelo remoto passa a ser o que a troca devolve", async () => {
    const { root, store } = await mountBar({ provider: "anthropic", state: "ready" });
    select(root).value = "ollama";
    select(root).dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => store.settings!.provider === "ollama");
    select(root).value = "anthropic";
    select(root).dispatchEvent(new Event("change", { bubbles: true }));
    await until(() => store.settings!.provider === "anthropic");
    await tick();
    expect(root.querySelector(".provider-model")!.textContent).toContain("modelo-remoto-de-teste");
  });
});

describe("Ollama só quando instalado (FR-017)", () => {
  it("não instalado: opção desabilitada e rotulada indisponível, com explicação, e a escolha é recusada", async () => {
    const { root, store, set } = await mountBar({ state: "not_installed" });
    const option = optionOf(root, "ollama");
    expect(option.disabled).toBe(true);
    expect(option.textContent).toContain("indisponível");
    expect(root.querySelector(".provider-hint")!.textContent).toContain("não está instalado");
    expect(await store.select("ollama")).toBe(false);
    expect(set).not.toHaveBeenCalled();
  });

  it("em execução mas sem modelo (FR-018): opção desabilitada e rotulada indisponível, com explicação, e a escolha é recusada", async () => {
    const { root, store, set } = await mountBar({ state: "running_no_models" });
    const option = optionOf(root, "ollama");
    expect(option.disabled).toBe(true);
    expect(option.textContent).toContain("indisponível");
    expect(root.querySelector(".provider-hint")!.textContent).toContain("não há modelo baixado");
    expect(await store.select("ollama")).toBe(false);
    expect(set).not.toHaveBeenCalled();
  });

  it("oferece o atalho às Configurações e não baixa nada", async () => {
    const onOpenSettings = vi.fn();
    const { root } = await mountBar({ state: "not_installed" }, { onOpenSettings });
    const shortcut = h.buttonStarting("Modelo local")!;
    expect(shortcut).toBeDefined();
    shortcut.click();
    expect(onOpenSettings).toHaveBeenCalledTimes(1);
    expect(root.textContent).not.toMatch(/baixar agora|download/i);
  });

  it("instalado e pronto: opção habilitada, sem aviso, e a troca chama assistant_provider_set", async () => {
    const { root, store, set } = await mountBar({ state: "ready" });
    expect(optionOf(root, "ollama").disabled).toBe(false);
    expect(root.querySelector(".provider-hint")).toBeNull();
    expect(await store.select("ollama")).toBe(true);
    expect(set).toHaveBeenCalledWith("ollama");
    expect(store.settings!.provider).toBe("ollama");
  });

  it("instalado mas ainda não pronto: oferece o Ollama e explica", async () => {
    const { root } = await mountBar({ state: "installed_stopped" });
    expect(optionOf(root, "ollama").disabled).toBe(false);
    expect(root.querySelector(".provider-hint")!.textContent).toContain("ainda não está pronto");
  });

  it("falha ao trocar mantém o provedor e mostra a mensagem", async () => {
    const { root, store } = await mountBar({ state: "ready", setError: { code: "io", detail: null } });
    expect(await store.select("ollama")).toBe(false);
    expect(store.settings!.provider).toBe("anthropic");
    await tick();
    expect(root.querySelector(".provider-error")!.textContent!.length).toBeGreaterThan(0);
  });
});

describe("troca durante outra geração (decisão 1.1.4)", () => {
  it("a geração em curso mantém o provedor do início e a nova escolha vale para a próxima pergunta", async () => {
    const { root, store } = await mountBar({ state: "ready" }, { inProgress: "anthropic" });
    expect(root.querySelector(".provider-note")).toBeNull();
    await store.select("ollama");
    await tick();
    const note = root.querySelector(".provider-note")!.textContent!;
    expect(note).toContain("Em andamento com Claude Haiku");
    expect(note).toContain("próxima pergunta");
  });
});

describe("provedor e modelo de cada resposta (FR-018)", () => {
  it("mostra provider e model da resposta, não os do provedor global", () => {
    const base = fixtures.assistantMessage as unknown as Message;
    const message: Message = { ...base, provider: "ollama", model: "llama3.2:3b", annotations: null, notices: [] };
    const root = h.render(MessageView, { message });
    const header = root.querySelector(".message-role")!.textContent!;
    expect(header).toContain("Ollama (local)");
    expect(header).toContain("llama3.2:3b");
  });
});

describe("tarefa 12.2.1: a barra relê o provedor e o diagnóstico do Ollama (FR-018)", () => {
  function flaky(first: { settings?: boolean; state?: OllamaState }) {
    const ok = fakeClient({ provider: "anthropic", state: "ready" });
    let calls = 0;
    const state: { failSettings: boolean; ollama: OllamaState } = { failSettings: first.settings ?? false, ollama: first.state ?? "ready" };
    const client: ProviderClient = {
      assistantSettingsGet: vi.fn(async () => {
        calls += 1;
        if (state.failSettings) throw { code: "apiError", detail: null, api: { status: 503, code: "unavailable", message: "x" } } as AppError;
        return ok.client.assistantSettingsGet();
      }),
      ollamaDiagnose: vi.fn(async () => diagnosis(state.ollama)),
      assistantProviderSet: ok.set,
    };
    return { client, state, calls: () => calls };
  }

  it("falha ao abrir: a barra oferece \"Ler o provedor de novo\" e, ao clicar, lê de novo e mostra o provedor", async () => {
    const fake = flaky({ settings: true });
    const store = new ProviderStore(fake.client);
    const root = h.render(ProviderBar, { store });
    await until(() => !store.loading && store.error !== null);
    await tick();
    expect(root.querySelector(".provider-loading")!.textContent).toBe("Não foi possível ler o provedor do assistente.");
    // sem laço: nenhuma releitura sozinha
    await new Promise((resolve) => setTimeout(resolve, 50));
    expect(fake.calls()).toBe(1);
    fake.state.failSettings = false;
    root.querySelector<HTMLButtonElement>(".provider-retry")!.click();
    await until(() => store.settings !== null);
    await tick();
    expect(fake.calls()).toBe(2);
    expect(root.querySelector(".provider-retry")).toBeNull();
    expect(select(root).value).toBe("anthropic");
  });

  it("reload relê o diagnóstico: Ollama instalado depois passa a ser oferecido; leituras simultâneas viram uma só", async () => {
    const fake = flaky({ state: "not_installed" });
    const store = new ProviderStore(fake.client);
    await store.load();
    expect(store.ollamaOffered).toBe(false);
    fake.state.ollama = "ready";
    await Promise.all([store.reload(), store.reload()]);
    expect(store.ollamaOffered).toBe(true);
    expect(fake.calls()).toBe(2);
  });

  it("entrar de novo na aba Assistente relê configurações e diagnóstico pelo AssistantView real", async () => {
    const fake = flaky({ state: "not_installed" });
    const store = new ProviderStore(fake.client);
    const chat = new ChatStore({ conversationMessages: vi.fn(async () => ({ messages: [] })), conversationGet: vi.fn(), chatSend: vi.fn(), chatStop: vi.fn() } as unknown as ChatClient);
    const listClient = { conversationList: vi.fn(async () => ({ conversations: [] })), conversationCreate: vi.fn(), conversationDrop: vi.fn(), listProjects: vi.fn(async () => []) };
    const list = new ConversationListStore(listClient as unknown as ConversationListClient, chat);
    const root = h.render(AssistantTabHost, { store: chat, list, gateStore: readyGate(), providerStore: store });
    await until(() => store.settings !== null);
    await tick();
    expect(fake.calls()).toBe(1);
    expect(root.querySelector(".provider-hint")).not.toBeNull();
    // a pessoa instala o Ollama pelo guia, sai da aba e volta
    fake.state.ollama = "ready";
    const toggle = root.querySelector<HTMLButtonElement>("#toggle-tab")!;
    toggle.click();
    await tick();
    expect(fake.calls()).toBe(1);
    toggle.click();
    await until(() => store.ollamaOffered);
    await tick();
    expect(fake.calls()).toBe(2);
    expect(root.querySelector(".provider-hint")).toBeNull();
  });
});

describe("tarefa 13.1.1: uma releitura não desfaz a troca de provedor feita durante ela (FR-017)", () => {
  it("reload com diagnóstico pendente, troca concluída, diagnóstico resolve: a barra mantém o provedor escolhido e o diagnóstico novo vale", async () => {
    const fake = fakeClient({ provider: "anthropic", state: "ready", localModel: "llama3.2:3b" });
    let release: (value: OllamaDiagnosis) => void = () => undefined;
    const store = new ProviderStore(fake.client);
    await store.load();
    expect(store.settings!.provider).toBe("anthropic");
    // segunda leitura: as configurações voltam já (ainda com o provedor antigo), o diagnóstico fica pendente
    vi.mocked(fake.client.ollamaDiagnose).mockImplementationOnce(() => new Promise<OllamaDiagnosis>((resolve) => (release = resolve)));
    const reading = store.reload();
    await tick();
    expect(store.loading).toBe(true);
    expect(await store.select("ollama")).toBe(true);
    expect(store.settings!.provider).toBe("ollama");
    release(diagnosis("running_no_models"));
    await reading;
    expect(store.loading).toBe(false);
    expect(store.settings!.provider).toBe("ollama");
    expect(store.model).toBe("llama3.2:3b");
    expect(store.diagnosis!.state).toBe("running_no_models");
  });

  it("depois de uma troca, uma nova leitura volta a valer (o servidor é a fonte)", async () => {
    const fake = fakeClient({ provider: "anthropic", state: "ready" });
    const store = new ProviderStore(fake.client);
    await store.load();
    await store.select("ollama");
    await store.reload();
    expect(store.settings!.provider).toBe("anthropic");
  });
});
