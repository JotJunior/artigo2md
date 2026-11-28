// Tarefas 8.1.6, 8.1.7, 8.1.7a e requisitos de 8.1 (FR-022 a FR-026, FR-037, FR-041, FR-043).

import { SvelteSet } from "svelte/reactivity";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ProjectTree from "../src/components/ProjectTree.svelte";
import type { ProjectTree as Tree, TreeNode } from "../src/lib/types";
import { Harness, tick, until } from "./ui-helpers";

const doc = (name: string, id: number, status = "not_processed", over: Partial<TreeNode> = {}): TreeNode => ({
  type: "document",
  name,
  relativePath: name,
  documentId: id,
  status,
  hasResult: status === "succeeded",
  missingOnDisk: false,
  ...over,
});
const folder = (name: string, children: TreeNode[]): TreeNode => ({ type: "folder", name, relativePath: name, children });
const tree = (children: TreeNode[], over: Record<string, unknown> = {}): Tree => ({
  projectId: 1,
  notProcessedCount: 1,
  sources: [{ sourceId: 7, kind: "folder", mode: "in_place", displayName: "pasta", canRefresh: true, children, ...over }],
});

const h = new Harness();
beforeEach(() => h.setup());
afterEach(() => h.teardown());

function props(data: Tree | null, over: Record<string, unknown> = {}) {
  const expanded = new SvelteSet<string>();
  return {
    expanded,
    p: {
      tree: data,
      loading: false,
      error: null,
      selectedDocumentId: null,
      canProcess: true,
      expanded,
      onToggle: vi.fn((key: string) => (expanded.has(key) ? expanded.delete(key) : expanded.add(key))),
      onSelect: vi.fn(),
      onProcess: vi.fn(),
      ...over,
    },
  };
}
const names = () => Array.from(h.target.querySelectorAll(".tree-name")).map((n) => n.textContent);

describe("ProjectTree (FR-022 a FR-026)", () => {
  it("uma raiz por fonte, identificada como pasta ou arquivo e no lugar ou copiada", async () => {
    const data: Tree = {
      projectId: 1,
      notProcessedCount: 0,
      sources: [
        { sourceId: 1, kind: "folder", mode: "in_place", displayName: "p1", canRefresh: true, children: [] },
        { sourceId: 2, kind: "file", mode: "copied", displayName: "a.pdf", canRefresh: false, children: [] },
      ],
    };
    h.render(ProjectTree, props(data).p);
    const notes = Array.from(h.target.querySelectorAll(".tree-note")).map((n) => n.textContent);
    expect(notes).toEqual(["pasta · no lugar", "arquivo · copiada"]);
  });

  it("valores desconhecidos de kind e mode mostram rótulo genérico sem quebrar (FR-043)", () => {
    const data = tree([], { kind: "link", mode: "streamed" });
    h.render(ProjectTree, props(data).p);
    expect(h.target.querySelector(".tree-note")!.textContent).toBe("Tipo desconhecido · Modo desconhecido");
  });

  it("expandir e recolher não consulta a API e só renderiza os filhos das pastas expandidas", async () => {
    const data = tree([folder("sub", [doc("a.pdf", 3)]), doc("b.pdf", 4)]);
    const { p, expanded } = props(data);
    h.render(ProjectTree, p);
    expect(names()).toEqual(["pasta"]);
    h.target.querySelector<HTMLElement>(".tree-row")!.click();
    await tick();
    expect(names()).toEqual(["pasta", "sub", "b.pdf"]); // ordem recebida; a subpasta ainda fechada
    h.target.querySelectorAll<HTMLElement>(".tree-row")[1]!.click();
    await tick();
    expect(names()).toEqual(["pasta", "sub", "a.pdf", "b.pdf"]);
    h.target.querySelector<HTMLElement>(".tree-row")!.click();
    await tick();
    expect(names()).toEqual(["pasta"]);
    expect(expanded.has("s7")).toBe(false);
  });

  it("status por documento com marca e rótulo; ausente no disco mostra o aviso sem esconder o status (FR-025)", async () => {
    const data = tree([doc("a.pdf", 3, "failed", { missingOnDisk: true }), doc("b.pdf", 4, "mystery")]);
    const { p, expanded } = props(data);
    expanded.add("s7");
    h.render(ProjectTree, p);
    const rows = h.target.querySelectorAll('[role="treeitem"][aria-level="2"]');
    expect(rows[0]!.textContent).toContain("Falhou");
    expect(rows[0]!.textContent).toContain("Arquivo não encontrado no disco");
    expect(rows[1]!.textContent).toContain("Status desconhecido");
  });

  it("'Carregando arquivos…' enquanto a consulta não termina (FR-037)", () => {
    h.render(ProjectTree, props(null, { loading: true }).p);
    expect(h.target.textContent).toContain("Carregando arquivos…");
    expect(h.target.querySelector('[role="tree"]')!.getAttribute("aria-busy")).toBe("true");
  });

  it("a mensagem de erro aparece como texto", () => {
    h.render(ProjectTree, props(null, { error: "Falhou <b>x</b>" }).p);
    expect(h.target.querySelector(".tree-error")!.textContent).toBe("Falhou <b>x</b>");
    expect(h.target.querySelector(".tree-error b")).toBeNull();
  });

  it("árvore de 5 000 nós: monta em lotes por quadro e registra o tempo medido (8.1.6)", async () => {
    const docs = Array.from({ length: 5000 }, (_, i) => doc(`d${String(i).padStart(4, "0")}.pdf`, i + 1));
    const { p, expanded } = props(tree(docs));
    expanded.add("s7");
    const start = performance.now();
    h.render(ProjectTree, p);
    const firstFrame = performance.now() - start;
    const firstCount = h.target.querySelectorAll('[role="treeitem"][aria-level="2"]').length;
    expect(firstCount).toBeLessThan(5000); // não monta tudo de uma vez
    await until(() => h.target.querySelectorAll('[role="treeitem"][aria-level="2"]').length === 5000, 20000);
    const total = performance.now() - start;
    // Medição, não afirmação: os valores são lidos do log do teste e registrados no tasks.md.
    console.info(`MEDIDO 5000 nós: primeiro lote ${firstCount} nós em ${firstFrame.toFixed(1)} ms; todos em ${total.toFixed(1)} ms`);
    expect(names()[1]).toBe("d0000.pdf"); // ordem recebida
  }, 30000);
});

describe("ProjectTree: teclado e foco (FR-041, 8.1.7 e 8.1.7a)", () => {
  it("setas, Enter e Espaço operam a árvore só com o teclado", async () => {
    const data = tree([folder("sub", [doc("a.pdf", 3)])]);
    const { p } = props(data);
    h.render(ProjectTree, p);
    const treeEl = h.target.querySelector<HTMLElement>('[role="tree"]')!;
    const press = (key: string) => {
      treeEl.dispatchEvent(new KeyboardEvent("keydown", { key, bubbles: true, cancelable: true }));
    };
    treeEl.focus();
    press("Home"); // foca a raiz
    press("ArrowRight"); // expande a fonte
    await tick();
    press("ArrowDown"); // foca "sub"
    press("ArrowRight"); // expande "sub"
    await tick();
    press("ArrowDown"); // foca a.pdf
    await tick();
    expect(treeEl.getAttribute("aria-activedescendant")).toContain("a_pdf");
    press("Enter");
    expect(p.onSelect).toHaveBeenCalledTimes(1);
    expect(p.onSelect.mock.calls[0]![0]).toMatchObject({ documentId: 3 });
    press(" ");
    expect(p.onSelect).toHaveBeenCalledTimes(2);
    press("ArrowLeft"); // sobe ao pai
    press("ArrowLeft"); // recolhe "sub"
    await tick();
    expect(names()).toEqual(["pasta", "sub"]);
  });

  it("'Processar' só em documento não processado e com permissão; clicar chama o tratador e o foco não se perde", async () => {
    const data = tree([doc("a.pdf", 3), doc("b.pdf", 4, "succeeded")]);
    const { p, expanded } = props(data, {
      onProcess: vi.fn(async () => {
        (document.activeElement as HTMLElement | null)?.blur(); // o botão some quando o status muda
      }),
    });
    expanded.add("s7");
    h.render(ProjectTree, p);
    const buttons = Array.from(h.target.querySelectorAll<HTMLButtonElement>("button"));
    expect(buttons).toHaveLength(1);
    buttons[0]!.focus();
    buttons[0]!.click();
    await tick();
    expect(p.onProcess).toHaveBeenCalledWith(3);
    expect(p.onSelect).not.toHaveBeenCalled(); // o clique no botão não abre o documento
    const treeEl = h.target.querySelector('[role="tree"]')!;
    expect(treeEl.contains(document.activeElement)).toBe(true);
  });

  it("sem permissão (arquivado ou operação em curso) não há botão 'Processar'", () => {
    const { p, expanded } = props(tree([doc("a.pdf", 3)]), { canProcess: false });
    expanded.add("s7");
    h.render(ProjectTree, p);
    expect(h.target.querySelector("button")).toBeNull();
  });
});
