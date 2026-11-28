// Tarefas 8.2.0 e 8.2.6: Viewer no modo `projectResult` (FR-027 a FR-029, FR-037).

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  readMarkdown: vi.fn(),
  readProjectMarkdown: vi.fn(),
  readImage: vi.fn(),
  resolveLink: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import Viewer from "../src/components/Viewer.svelte";
import type { ViewerSource } from "../src/lib/types";
import { FakeWorker, Harness, tick } from "./ui-helpers";

const result = (content: string) => ({ documentId: 9, content, sizeBytes: content.length, isLarge: false });
const source = (over: Record<string, unknown> = {}): ViewerSource => ({
  kind: "projectResult",
  documentId: 9,
  name: "a.pdf",
  status: "succeeded",
  hasResult: true,
  ...over,
}) as ViewerSource;
const apiError = (status: number, code: string, message: string) => ({ code: "apiError", detail: null, api: { status, code, message } });

const h = new Harness();
beforeEach(() => {
  h.setup();
  vi.stubGlobal("Worker", FakeWorker);
  for (const fn of Object.values(api)) fn.mockReset();
});
afterEach(() => {
  h.teardown();
  vi.unstubAllGlobals();
});

const mountProject = (over: Record<string, unknown> = {}, extra: Record<string, unknown> = {}) =>
  h.render(Viewer, { path: null, onNavigate: vi.fn(), source: source(over), ...extra });

describe("Viewer projectResult (FR-027 a FR-029)", () => {
  it("com resultado: lê o Markdown do documento, mostra 'Abrindo resultado…' antes e renderiza", async () => {
    let finish!: (v: unknown) => void;
    api.readProjectMarkdown.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    mountProject();
    expect(h.target.textContent).toContain("Abrindo resultado…");
    finish(result("# Título\n\n| a | b |\n|---|---|\n| 1 | 2 |"));
    await tick();
    expect(api.readProjectMarkdown).toHaveBeenCalledWith(9);
    expect(api.readMarkdown).not.toHaveBeenCalled();
    expect(h.target.querySelector("h1")!.textContent).toBe("Título");
    expect(h.target.querySelector("table")).not.toBeNull();
    expect(h.target.querySelector(".viewer-path")!.textContent).toBe("a.pdf");
  });

  it("'Recarregar' busca o Markdown vigente de novo", async () => {
    api.readProjectMarkdown.mockResolvedValue(result("um"));
    mountProject();
    await tick();
    h.button("Recarregar")!.click();
    await tick();
    expect(api.readProjectMarkdown).toHaveBeenCalledTimes(2);
  });

  it("sem resultado: mostra o status e não chama a leitura; 'Processar' só para não processado (US4-2)", async () => {
    const onProcess = vi.fn();
    mountProject({ status: "not_processed", hasResult: false }, { canProcess: true, onProcess });
    await tick();
    expect(api.readProjectMarkdown).not.toHaveBeenCalled();
    expect(h.target.textContent).toContain("Ainda não há resultado");
    expect(h.target.textContent).toContain("Status atual: Não processado");
    h.button("Processar")!.click();
    expect(onProcess).toHaveBeenCalledWith(9);
  });

  it("sem resultado em documento já na fila: sem botão Processar", async () => {
    mountProject({ status: "pending", hasResult: false }, { canProcess: true, onProcess: vi.fn() });
    await tick();
    expect(h.target.textContent).toContain("Status atual: Na fila");
    expect(h.button("Processar")).toBeUndefined();
  });

  it("imagem relativa mostra o aviso sem chamar read_image; imagem remota bloqueada", async () => {
    api.readProjectMarkdown.mockResolvedValue(result("![fig](img/a.png)\n\n![x](https://exemplo.com/a.png)"));
    mountProject();
    await tick(10);
    const text = h.target.textContent!;
    expect(text).toContain("Imagem não disponível para resultados de projetos");
    expect(text).toContain("Imagem remota bloqueada");
    expect(api.readImage).not.toHaveBeenCalled();
  });

  it("imagem remota e link externo não geram nenhuma conexão (SC-006, 9.1.3)", async () => {
    const fetchSpy = vi.fn();
    vi.stubGlobal("fetch", fetchSpy);
    const xhr = vi.fn();
    vi.stubGlobal("XMLHttpRequest", xhr);
    api.readProjectMarkdown.mockResolvedValue(result("![r](https://exemplo.com/a.png)\n\n[ext](https://exemplo.com)"));
    mountProject();
    await tick(10);
    expect(h.target.querySelector("img")).toBeNull(); // nenhum <img> com origem remota é criado
    expect(h.target.querySelector("[src], [href]")).toBeNull();
    expect(fetchSpy).not.toHaveBeenCalled();
    expect(xhr).not.toHaveBeenCalled();
    expect(api.readImage).not.toHaveBeenCalled();
    expect(api.resolveLink).not.toHaveBeenCalled();
  });

  it("links relativos e externos ficam inativos: nada é resolvido nem aberto", async () => {
    api.readProjectMarkdown.mockResolvedValue(result("[rel](outro.md) e [ext](https://exemplo.com)"));
    const onNavigate = vi.fn();
    h.render(Viewer, { path: null, onNavigate, source: source() });
    await tick(10);
    for (const element of Array.from(h.target.querySelectorAll<HTMLElement>("[data-md-link], .link-inactive, a"))) {
      element.click();
      element.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true, cancelable: true }));
    }
    expect(api.resolveLink).not.toHaveBeenCalled();
    expect(onNavigate).not.toHaveBeenCalled();
    expect(h.target.querySelector('a[href]')).toBeNull();
  });

  it("HTML bruto aparece como texto, nunca como marcação", async () => {
    api.readProjectMarkdown.mockResolvedValue(result("<b>negrito</b> <script>alert(1)</script>"));
    mountProject();
    await tick(10);
    const body = h.target.querySelector(".markdown-body")!;
    expect(body.querySelector("b")).toBeNull();
    expect(body.querySelector("script")).toBeNull();
    expect(body.textContent).toContain("<b>negrito</b>");
  });

  it.each([
    [403, "path_not_allowed", "Fora da pasta de dados.", "Arquivo não encontrado"],
    [503, "data_dir_unavailable", "Pasta de dados indisponível.", "Pasta de dados indisponível."],
    [404, "no_result", "Sem resultado.", "Ainda não há resultado"],
    [404, "not_found", "Documento não encontrado.", "Documento não encontrado."],
  ])("falha %i %s mostra mensagem em português sem encerrar o app", async (status, code, message, expected) => {
    api.readProjectMarkdown.mockRejectedValue(apiError(status as number, code as string, message as string));
    mountProject();
    await tick();
    const alert = h.target.querySelector('[role="alert"]')!.textContent!;
    expect(alert).toContain(expected as string);
    expect(alert).toContain(message as string);
  });

  it("modo pasta (tela Arquivos) segue lendo por read_markdown", async () => {
    api.readMarkdown.mockResolvedValue({ relativePath: "a.md", content: "# oi", sizeBytes: 4, isLarge: false });
    h.render(Viewer, { path: "a.md", onNavigate: vi.fn() });
    await tick();
    expect(api.readMarkdown).toHaveBeenCalledWith("a.md");
    expect(api.readProjectMarkdown).not.toHaveBeenCalled();
    h.render(Viewer, { path: null, onNavigate: vi.fn(), source: { kind: "folder", path: "b.md" } });
    await tick();
    expect(api.readMarkdown).toHaveBeenCalledWith("b.md");
  });
});
