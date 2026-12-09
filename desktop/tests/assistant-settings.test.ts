// Tarefa 6.2.6 (llm-providers, FR-019..FR-021; checklists/ux.md CHK068-CHK077): `AssistantSettings.svelte` em
// jsdom com o módulo `assistant` simulado. Cobre as cinco situações do diagnóstico, carregamento, falha,
// reverificação (botão e foco da janela), cópia, seletor de modelo e navegação por teclado.
// Nenhum IPC, Ollama ou rede reais.

import { flushSync, mount, unmount } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  ollamaDiagnose: vi.fn(),
  ollamaGuide: vi.fn(),
  assistantSettingsGet: vi.fn(),
  assistantLocalModelSet: vi.fn(),
  assistantOllamaPortGet: vi.fn(),
  assistantOllamaPortSet: vi.fn(),
  parseOllamaPort: (text: string): number | null => {
    const t = text.trim();
    if (!/^[0-9]{1,5}$/.test(t)) return null;
    const n = Number(t);
    return n >= 1 && n <= 65535 ? n : null;
  },
  toAssistantError: (raw: unknown) => raw,
  assistantErrorMessage: (error: { code: string }) =>
    error.code === "apiUnavailable" ? "Não foi possível consultar o assistente da stack." : "Erro genérico.",
}));
vi.mock("../src/lib/assistant", () => api);

import AssistantSettings from "../src/components/AssistantSettings.svelte";
import type { GuideStep, OllamaDiagnosis, OllamaState } from "../src/lib/assistant";
import { messages } from "../src/lib/messages";

const tick = async (n = 8): Promise<void> => {
  for (let i = 0; i < n; i += 1) {
    await new Promise((resolve) => setTimeout(resolve, 0));
    flushSync();
  }
};

let target: HTMLElement;
let instance: Record<string, unknown> | null = null;

const text = (): string => target.textContent ?? "";
const button = (label: string): HTMLButtonElement => {
  const found = Array.from(target.querySelectorAll<HTMLButtonElement>("button")).find((b) => b.textContent!.trim() === label);
  if (!found) throw new Error(`botão não encontrado: ${label}`);
  return found;
};

const model = (name: string, tools: "supported" | "unsupported" | "unknown" = "supported") => ({
  name,
  tools,
  streaming: "supported" as const,
});

function diagnosis(state: OllamaState, over: Partial<OllamaDiagnosis> = {}): OllamaDiagnosis {
  return {
    state,
    port: 11434,
    models: state === "ready" ? [model("gemma4:e2b"), model("llama3.2:3b", "unknown")] : [],
    runtime: "dockerDesktop",
    container_reachable: null,
    stack_query_failed: false,
    ...over,
  };
}

const STEPS: Record<string, GuideStep> = {
  requirement: { id: "requirement", title: "Conferir se o seu Mac atende ao requisito", body: "Requisito.", copyable: [], source_url: "https://docs.ollama.com/macos" },
  install: { id: "install", title: "Instalar o Ollama", body: "Baixe o instalador.", copyable: ["https://ollama.com/download/Ollama.dmg"], source_url: "https://ollama.com/download" },
  start: { id: "start", title: "Iniciar o Ollama", body: "Abra o aplicativo.", copyable: [], source_url: "https://docs.ollama.com/quickstart" },
  get_model: { id: "get_model", title: "Obter um modelo", body: "Baixe um modelo.", copyable: ["ollama pull <modelo>"], source_url: "https://docs.ollama.com/quickstart" },
  check_port: { id: "check_port", title: "Conferir a porta do Ollama", body: "Confira a porta.", copyable: [], source_url: "https://docs.ollama.com/faq" },
  unreachable: { id: "unreachable", title: "O Ollama não respondeu como esperado", body: "Confira.", copyable: [], source_url: "https://docs.ollama.com/faq" },
};
const GUIDE: Record<OllamaState, string[]> = {
  not_installed: ["requirement", "install", "start", "get_model"],
  installed_stopped: ["start", "check_port", "get_model"],
  running_no_models: ["get_model"],
  ready: [],
  unreachable: ["unreachable"],
};

function mockDiagnosis(d: OllamaDiagnosis): void {
  api.ollamaDiagnose.mockResolvedValue(d);
  api.ollamaGuide.mockImplementation(async (state: OllamaState) => GUIDE[state].map((id) => STEPS[id]));
}

async function render(): Promise<void> {
  instance = mount(AssistantSettings, { target }) as Record<string, unknown>;
  flushSync();
  await tick();
}

beforeEach(() => {
  target = document.createElement("div");
  document.body.appendChild(target);
  for (const fn of [api.ollamaDiagnose, api.ollamaGuide, api.assistantSettingsGet, api.assistantLocalModelSet, api.assistantOllamaPortGet, api.assistantOllamaPortSet]) fn.mockReset();
  api.assistantOllamaPortGet.mockResolvedValue({ port: 11434, default_port: 11434, editable: true });
  api.assistantSettingsGet.mockResolvedValue({ provider: "ollama", remote_model: "modelo-remoto-de-teste", local_model: null, notice_accepted: true });
  Object.defineProperty(navigator, "clipboard", { value: { writeText: vi.fn(async () => undefined) }, configurable: true });
});

afterEach(() => {
  if (instance) unmount(instance);
  instance = null;
  target.remove();
});

describe("AssistantSettings: as cinco situações (6.2.1)", () => {
  const cases: [OllamaState, string[]][] = [
    ["not_installed", ["Conferir se o seu Mac atende ao requisito", "Instalar o Ollama", "Iniciar o Ollama", "Obter um modelo"]],
    ["installed_stopped", ["Iniciar o Ollama", "Conferir a porta do Ollama", "Obter um modelo"]],
    ["running_no_models", ["Obter um modelo"]],
    ["unreachable", ["O Ollama não respondeu como esperado"]],
    ["ready", []],
  ];
  for (const [state, titles] of cases) {
    it(`${state}: mostra o estado e só os passos do guia da situação`, async () => {
      mockDiagnosis(diagnosis(state));
      await render();
      expect(text()).toContain(messages[`assistantState_${state}` as const]);
      const shown = Array.from(target.querySelectorAll(".assistant-steps strong")).map((n) => n.textContent);
      expect(shown).toEqual(titles);
      expect(api.ollamaGuide).toHaveBeenCalledWith(state, null);
      if (state === "ready") expect(text()).toContain(messages.assistantReadyNote);
    });
  }

  it("ready: lista os modelos com as capacidades", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    const items = Array.from(target.querySelectorAll(".assistant-model-list li")).map((li) => li.textContent!.replace(/\s+/g, " ").trim());
    expect(items[0]).toContain("gemma4:e2b");
    expect(items[0]).toContain("ferramentas: sim");
    expect(items[1]).toContain("llama3.2:3b");
    expect(items[1]).toContain("ferramentas: desconhecido");
  });

  it("mostra o runtime e o alcance do container", async () => {
    mockDiagnosis(diagnosis("ready", { container_reachable: false }));
    await render();
    expect(text()).toContain("Docker Desktop");
    expect(target.querySelector(".assistant-probe")!.textContent).toBe(messages.assistantProbeUnreachable);
  });
});

describe("AssistantSettings: carregamento e falha (6.2.2, CHK075)", () => {
  it("enquanto o diagnóstico roda mostra o indicador e anuncia em aria-live", async () => {
    api.ollamaDiagnose.mockReturnValue(new Promise(() => undefined));
    await render();
    expect(target.querySelector(".assistant-loading")!.getAttribute("aria-busy")).toBe("true");
    expect(target.querySelector("[aria-live='polite']")!.textContent).toBe(messages.assistantLoading);
    expect(button(messages.assistantRechecking).disabled).toBe(true);
  });

  it("falha da consulta mostra a mensagem em português em role=alert", async () => {
    api.ollamaDiagnose.mockRejectedValue({ code: "apiUnavailable" });
    await render();
    const alert = target.querySelector("[role='alert']")!;
    expect(alert.textContent).toBe("Não foi possível consultar o assistente da stack.");
    expect(target.querySelector("[aria-live='polite']")!.textContent).toContain("Não foi possível consultar");
    expect(button(messages.assistantRecheck).disabled).toBe(false);
  });

  it("falha só da consulta à stack mantém o resultado local visível", async () => {
    mockDiagnosis(diagnosis("ready", { stack_query_failed: true }));
    await render();
    expect(text()).toContain(messages.assistantStackQueryFailed);
    expect(text()).toContain("gemma4:e2b");
    expect(text()).toContain(messages.assistantState_ready);
    expect(target.querySelector(".assistant-probe")!.textContent).toBe(messages.assistantProbeUnreachable);
  });

  it("falha de uma nova verificação não apaga o resultado anterior", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    api.ollamaDiagnose.mockRejectedValue({ code: "apiUnavailable" });
    button(messages.assistantRecheck).click();
    await tick();
    expect(text()).toContain("Não foi possível consultar o assistente da stack.");
    expect(text()).toContain("gemma4:e2b");
  });
});

describe("AssistantSettings: reverificação (6.2.2, CHK076)", () => {
  it("o botão Verificar de novo refaz o diagnóstico e atualiza o estado", async () => {
    mockDiagnosis(diagnosis("installed_stopped"));
    await render();
    expect(text()).toContain(messages.assistantState_installed_stopped);
    mockDiagnosis(diagnosis("ready"));
    button(messages.assistantRecheck).click();
    await tick();
    expect(api.ollamaDiagnose).toHaveBeenCalledTimes(2);
    expect(text()).toContain(messages.assistantState_ready);
    expect(target.querySelector("[aria-live='polite']")!.textContent).toBe(messages.assistantState_ready);
  });

  it("verifica de novo quando a janela volta ao foco e não há atualização por intervalo", async () => {
    vi.useFakeTimers({ toFake: ["setInterval"] });
    try {
      mockDiagnosis(diagnosis("installed_stopped"));
      await render();
      expect(api.ollamaDiagnose).toHaveBeenCalledTimes(1);
      window.dispatchEvent(new Event("focus"));
      await tick();
      expect(api.ollamaDiagnose).toHaveBeenCalledTimes(2);
      vi.advanceTimersByTime(10 * 60_000);
      await tick();
      expect(api.ollamaDiagnose).toHaveBeenCalledTimes(2);
    } finally {
      vi.useRealTimers();
    }
  });

  it("ao desmontar deixa de ouvir o foco da janela", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    unmount(instance!);
    instance = null;
    window.dispatchEvent(new Event("focus"));
    await tick();
    expect(api.ollamaDiagnose).toHaveBeenCalledTimes(1);
  });

  it("uma verificação em andamento não dispara outra", async () => {
    api.ollamaDiagnose.mockReturnValue(new Promise(() => undefined));
    await render();
    window.dispatchEvent(new Event("focus"));
    await tick();
    expect(api.ollamaDiagnose).toHaveBeenCalledTimes(1);
  });
});

describe("AssistantSettings: cópia (6.2.3)", () => {
  it("endereços e comandos ficam em campo somente-leitura com rótulo e botão Copiar", async () => {
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    const inputs = Array.from(target.querySelectorAll<HTMLInputElement>(".assistant-copy input"));
    expect(inputs.map((i) => i.value)).toEqual(["https://ollama.com/download/Ollama.dmg", "ollama pull <modelo>"]);
    for (const input of inputs) {
      expect(input.readOnly).toBe(true);
      expect(target.querySelector(`label[for='${input.id}']`)).not.toBeNull();
    }
    expect(target.querySelectorAll("a").length).toBe(0);
  });

  it("Copiar grava o texto na área de transferência e avisa", async () => {
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    button(messages.assistantCopy).click();
    await tick();
    expect(navigator.clipboard.writeText).toHaveBeenCalledWith("https://ollama.com/download/Ollama.dmg");
    expect(target.querySelector(".assistant-copy-notice")!.textContent).toBe(messages.assistantCopied);
  });

  it("sem área de transferência avisa para copiar à mão", async () => {
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    (navigator.clipboard.writeText as ReturnType<typeof vi.fn>).mockRejectedValueOnce(new Error("negado"));
    button(messages.assistantCopy).click();
    await tick();
    expect(target.querySelector(".assistant-copy-notice")!.textContent).toBe(messages.assistantCopyFailed);
  });

  it("nada é aberto nem executado: sem links e sem window.open", async () => {
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    expect(target.querySelectorAll("a[href]").length).toBe(0);
    expect(open).not.toHaveBeenCalled();
    open.mockRestore();
  });
});

describe("AssistantSettings: seletor de modelo local (6.2.4)", () => {
  const select = (): HTMLSelectElement => target.querySelector<HTMLSelectElement>("#assistant-local-model")!;

  it("fica habilitado só com o estado ready e traz os modelos diagnosticados", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    expect(select().disabled).toBe(false);
    expect(Array.from(select().options).map((o) => o.value)).toEqual(["", "gemma4:e2b", "llama3.2:3b"]);
  });

  for (const state of ["not_installed", "installed_stopped", "running_no_models", "unreachable"] as const) {
    it(`fica desabilitado em ${state}`, async () => {
      mockDiagnosis(diagnosis(state));
      await render();
      expect(select().disabled).toBe(true);
      expect(text()).toContain(messages.assistantModelSelectDisabled);
    });
  }

  it("mostra o modelo já gravado e grava a escolha por assistant_local_model_set", async () => {
    api.assistantSettingsGet.mockResolvedValue({ provider: "ollama", remote_model: "modelo-remoto-de-teste", local_model: "gemma4:e2b", notice_accepted: true });
    mockDiagnosis(diagnosis("ready"));
    api.assistantLocalModelSet.mockResolvedValue({ local_model: "llama3.2:3b" });
    await render();
    expect(select().value).toBe("gemma4:e2b");
    select().value = "llama3.2:3b";
    select().dispatchEvent(new Event("change", { bubbles: true }));
    await tick();
    expect(api.assistantLocalModelSet).toHaveBeenCalledWith("llama3.2:3b");
    expect(text()).toContain(messages.assistantModelSaved);
  });

  it("erro ao gravar mostra a mensagem em português", async () => {
    mockDiagnosis(diagnosis("ready"));
    api.assistantLocalModelSet.mockRejectedValue({ code: "apiUnavailable" });
    await render();
    select().value = "gemma4:e2b";
    select().dispatchEvent(new Event("change", { bubbles: true }));
    await tick();
    expect(target.querySelector("[role='alert']")!.textContent!.trim()).toBe("Não foi possível consultar o assistente da stack.");
  });

  it("configuração ilegível mostra a mensagem sem esconder o diagnóstico", async () => {
    api.assistantSettingsGet.mockRejectedValue({ code: "io" });
    mockDiagnosis(diagnosis("ready"));
    await render();
    expect(text()).toContain("Erro genérico.");
    expect(text()).toContain(messages.assistantState_ready);
  });
});

describe("AssistantSettings: acessibilidade e teclado (6.2.5, CHK074)", () => {
  it("a região aria-live=polite existe e anuncia a mudança de estado", async () => {
    mockDiagnosis(diagnosis("installed_stopped"));
    await render();
    const live = target.querySelector("[aria-live='polite']")!;
    expect(live.getAttribute("role")).toBe("status");
    expect(live.textContent).toBe(messages.assistantState_installed_stopped);
  });

  it("todo controle tem rótulo e a ordem de foco é porta, seletor de modelo, guia, verificar de novo", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    const focusable = Array.from(target.querySelectorAll<HTMLElement>("select, input, button, a[href]"));
    const ids = focusable.map((el) => el.id || el.className.split(" ").find((c) => c === "assistant-recheck") || el.tagName);
    expect(ids[0]).toBe("assistant-ollama-port");
    expect(ids[1]).toBe("BUTTON"); // "Salvar porta"
    expect(ids[2]).toBe("assistant-local-model");
    expect(ids[ids.length - 1]).toBe("assistant-recheck");
    for (const el of focusable.filter((e) => e.tagName !== "BUTTON")) {
      expect(target.querySelector(`label[for='${el.id}']`), el.id).not.toBeNull();
    }
    for (const el of focusable.filter((e) => e.tagName === "BUTTON")) {
      expect((el.textContent ?? "").trim() || el.getAttribute("aria-label")).toBeTruthy();
    }
  });

  it("ordem no documento: seletor antes do guia e botão Verificar de novo por último", async () => {
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    const position = (selector: string): number => {
      const all = Array.from(target.querySelectorAll("*"));
      return all.indexOf(target.querySelector(selector)!);
    };
    expect(position(".assistant-state")).toBeLessThan(position(".assistant-models"));
    expect(position("#assistant-local-model")).toBeLessThan(position(".assistant-guide"));
    expect(position(".assistant-guide")).toBeLessThan(position(".assistant-recheck"));
  });

  it("nenhum elemento tem tabindex positivo (navegação previsível por Tab)", async () => {
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    for (const el of Array.from(target.querySelectorAll("[tabindex]"))) {
      expect(Number(el.getAttribute("tabindex"))).toBeLessThanOrEqual(0);
    }
  });

  it("os botões são alcançáveis e acionáveis por teclado (Enter/Espaço viram clique nativo)", async () => {
    mockDiagnosis(diagnosis("unreachable"));
    await render();
    const recheck = target.querySelector<HTMLButtonElement>(".assistant-recheck")!;
    expect(recheck.tagName).toBe("BUTTON");
    expect(recheck.disabled).toBe(false);
    recheck.focus();
    expect(document.activeElement).toBe(recheck);
  });
});


describe("AssistantSettings: porta do Ollama (8.4.1, dec-047)", () => {
  const portInput = (): HTMLInputElement => target.querySelector<HTMLInputElement>("#assistant-ollama-port")!;
  const saveButton = (): HTMLButtonElement => target.querySelector<HTMLButtonElement>(".assistant-port-save")!;
  const submit = async (): Promise<void> => {
    target.querySelector<HTMLFormElement>(".assistant-port")!.dispatchEvent(new Event("submit", { cancelable: true, bubbles: true }));
    await tick();
  };
  const type = (value: string): void => {
    portInput().value = value;
    portInput().dispatchEvent(new Event("input", { bubbles: true }));
    flushSync();
  };

  it("mostra o campo só da porta, com a porta salva, o rótulo e a ajuda em português (sem campo de endereço)", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    expect(portInput().value).toBe("11434");
    expect(target.querySelector(`label[for='${portInput().id}']`)!.textContent).toBe(messages.assistantPortLabel);
    expect(text()).toContain(messages.assistantPortHelp);
    // O único campo de texto editável do componente é o da porta: nada de host, URL ou endereço.
    expect(target.querySelectorAll("input[type='text']:not([readonly])").length).toBe(1);
    expect(target.querySelector(".assistant-queried")!.textContent).toBe("http://127.0.0.1:11434");
  });

  it("o endereço consultado acompanha a porta do diagnóstico", async () => {
    api.assistantOllamaPortGet.mockResolvedValue({ port: 12345, default_port: 11434, editable: true });
    mockDiagnosis(diagnosis("ready", { port: 12345 }));
    await render();
    expect(portInput().value).toBe("12345");
    expect(target.querySelector(".assistant-queried")!.textContent).toBe("http://127.0.0.1:12345");
  });

  it("valores inválidos são recusados na tela, sem chamar o núcleo", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    for (const bad of ["", "0", "65536", "abc", "11.5", "-1", "127.0.0.1:11434", "host.docker.internal"]) {
      type(bad);
      await submit();
      expect(target.querySelector(".field-error")!.textContent, bad).toBe(messages.assistantPortInvalid);
      expect(portInput().getAttribute("aria-invalid"), bad).toBe("true");
    }
    expect(api.assistantOllamaPortSet).not.toHaveBeenCalled();
  });

  it("salva só o número, avisa que a API precisa reiniciar e refaz o diagnóstico com a nova porta", async () => {
    mockDiagnosis(diagnosis("ready"));
    api.assistantOllamaPortSet.mockResolvedValue({ port: 12345, default_port: 11434, editable: true });
    await render();
    api.ollamaDiagnose.mockResolvedValue(diagnosis("ready", { port: 12345 }));
    type(" 12345 ");
    await submit();
    expect(api.assistantOllamaPortSet).toHaveBeenCalledTimes(1);
    expect(api.assistantOllamaPortSet).toHaveBeenCalledWith(12345);
    expect(api.ollamaDiagnose).toHaveBeenCalledTimes(2);
    expect(target.querySelector(".assistant-port-notice")!.textContent).toBe(messages.assistantPortSaved);
    expect(messages.assistantPortSaved).toContain("reinicie a infraestrutura");
    expect(target.querySelector(".assistant-queried")!.textContent).toBe("http://127.0.0.1:12345");
  });

  it("a mesma porta não chama o núcleo e avisa", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    type("11434");
    await submit();
    expect(api.assistantOllamaPortSet).not.toHaveBeenCalled();
    expect(target.querySelector(".assistant-port-notice")!.textContent).toBe(messages.assistantPortUnchanged);
  });

  it("erro do núcleo vira mensagem em português e a porta digitada continua na tela", async () => {
    mockDiagnosis(diagnosis("ready"));
    api.assistantOllamaPortSet.mockRejectedValue({ code: "operationInProgress" });
    await render();
    type("12345");
    await submit();
    expect(target.querySelector(".field-error")!.textContent).toBe("Erro genérico.");
    expect(portInput().value).toBe("12345");
  });

  it("instalado e parado: a dica manda conferir a porta em Configurações, e só nesse estado", async () => {
    mockDiagnosis(diagnosis("installed_stopped"));
    await render();
    expect(target.querySelector(".assistant-port-hint")!.textContent).toBe(messages.assistantPortStoppedHint);
    expect(messages.assistantPortStoppedHint).toContain("porta");
    const shown = Array.from(target.querySelectorAll(".assistant-steps strong")).map((n) => n.textContent);
    expect(shown).toContain("Conferir a porta do Ollama");
    for (const state of ["not_installed", "running_no_models", "ready", "unreachable"] as const) {
      unmount(instance!);
      instance = null;
      mockDiagnosis(diagnosis(state));
      await render();
      expect(target.querySelector(".assistant-port-hint"), state).toBeNull();
    }
  });

  it("sem o arquivo de parâmetros da infraestrutura o campo fica desligado, com a explicação", async () => {
    api.assistantOllamaPortGet.mockResolvedValue({ port: 11434, default_port: 11434, editable: false });
    mockDiagnosis(diagnosis("not_installed"));
    await render();
    expect(portInput().disabled).toBe(true);
    expect(saveButton().disabled).toBe(true);
    expect(text()).toContain(messages.assistantPortNoEnv);
  });

  it("o texto digitado não é sobrescrito por uma reverificação (foco da janela)", async () => {
    mockDiagnosis(diagnosis("ready"));
    await render();
    type("12345");
    window.dispatchEvent(new Event("focus"));
    await tick();
    expect(portInput().value).toBe("12345");
  });
});
