// Tarefas 7.2.2a, 7.2.7, 7.2.8 e 7.3.6: detalhe do projeto, adicionar fontes, relatório e "Processar".

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getProjectTree: vi.fn(),
  pickSource: vi.fn(),
  discardSelection: vi.fn(),
  addSelection: vi.fn(),
  cancelOperation: vi.fn(),
  refreshSource: vi.fn(),
  enqueueProject: vi.fn(),
  enqueueDocument: vi.fn(),
  readProjectMarkdown: vi.fn(),
  readMarkdown: vi.fn(),
  readImage: vi.fn(),
  resolveLink: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import ModeDialog from "../src/components/ModeDialog.svelte";
import ProjectDetail from "../src/components/ProjectDetail.svelte";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import type { AddedSource, ProjectSummary, ProjectTree, SelectionInfo } from "../src/lib/types";
import { FakeWorker, Harness, tick } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const archived: ProjectSummary = { ...active, status: "archived" };
const emptyTree: ProjectTree = { projectId: 1, sources: [], notProcessedCount: 0 };
const treeWith = (over: Partial<ProjectTree> = {}, sourceOver: Record<string, unknown> = {}): ProjectTree => ({
  projectId: 1,
  notProcessedCount: 1,
  sources: [
    {
      sourceId: 5,
      kind: "folder",
      mode: "in_place",
      displayName: "pasta",
      canRefresh: true,
      children: [{ type: "document", name: "a.pdf", relativePath: "a.pdf", documentId: 9, status: "not_processed", hasResult: false, missingOnDisk: false }],
      ...sourceOver,
    },
  ],
  ...over,
});
const selection: SelectionInfo = {
  selectionId: "sel-1",
  items: [{ displayName: "pasta", kind: "folder" }],
  ignored: ["notas.txt"],
};
const added = (over: Partial<AddedSource> = {}): AddedSource => ({
  displayName: "pasta",
  registered: true,
  noPdf: false,
  created: 2,
  existing: 1,
  rejected: [],
  nonUtf8Skipped: 0,
  symlinksIgnored: 0,
  inaccessible: [],
  copyFailures: [],
  copiedUnregistered: false,
  cancelled: false,
  error: null,
  ...over,
});
const apiError = (status: number, code: string, message: string) => ({ code: "apiError", detail: null, api: { status, code, message } });

const h = new Harness();
const props = () => ({ onBack: vi.fn(), onOpenSettings: vi.fn(), onGone: vi.fn() });

beforeEach(() => {
  h.setup();
  vi.stubGlobal("Worker", FakeWorker);
  for (const fn of Object.values(api)) fn.mockReset();
  api.getProjectTree.mockResolvedValue(emptyTree);
  api.discardSelection.mockResolvedValue(undefined);
  projectsState.close();
  projectsState.dropNotice = null;
  projectsState.dragActive = false;
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.unstubAllGlobals();
});

describe("ProjectDetail (US2, FR-008, FR-018, FR-019)", () => {
  it("projeto ativo sem fontes: explica e oferece Adicionar pasta e arquivo (1.2.1)", async () => {
    h.render(ProjectDetail, props());
    await tick();
    expect(h.target.textContent).toContain("ainda não tem pastas nem arquivos");
    expect(h.button("Adicionar pasta…")).toBeDefined();
    expect(h.button("Adicionar arquivo…")).toBeDefined();
  });

  it("projeto arquivado: nenhuma ação de adicionar, atualizar pasta ou processar (FR-008)", async () => {
    projectsState.open(archived);
    api.getProjectTree.mockResolvedValue(treeWith());
    h.render(ProjectDetail, props());
    await tick();
    expect(h.target.textContent).toContain("Projeto arquivado");
    for (const text of ["Adicionar pasta…", "Adicionar arquivo…", "Processar"]) expect(h.button(text)).toBeUndefined();
    expect(h.target.textContent).not.toContain("Atualizar pasta");
  });

  it("ModeDialog sem modo pré-selecionado; cancelar descarta a seleção sem erro", async () => {
    api.pickSource.mockResolvedValue(selection);
    h.render(ProjectDetail, props());
    await tick();
    h.button("Adicionar pasta…")!.click();
    await tick();
    const dialog = h.target.querySelector('[role="dialog"]')!;
    expect(api.pickSource).toHaveBeenCalledWith("folder");
    expect(dialog.querySelector("input:checked")).toBeNull();
    expect(dialog.textContent).toContain("Indicar no lugar");
    expect(dialog.textContent).toContain("Copiar para o projeto");
    expect(dialog.textContent).toContain("notas.txt");
    expect(api.addSelection).not.toHaveBeenCalled();
    Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent === "Cancelar")!.click();
    await tick();
    expect(api.discardSelection).toHaveBeenCalledWith("sel-1");
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(h.target.querySelector('[role="alert"]')).toBeNull();
  });

  it("cancelar o diálogo nativo (null) não abre nada", async () => {
    api.pickSource.mockResolvedValue(null);
    h.render(ProjectDetail, props());
    await tick();
    h.button("Adicionar arquivo…")!.click();
    await tick();
    expect(api.pickSource).toHaveBeenCalledWith("file");
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
  });

  it("indicar no lugar: progresso 'n de total', ações travadas durante a operação e relatório ao final", async () => {
    api.pickSource.mockResolvedValue(selection);
    let finish!: (value: unknown) => void;
    api.addSelection.mockImplementation((_p: number, _s: string, _m: string, onProgress: (p: unknown) => void) => {
      onProgress({ phase: "copying", done: 3, total: 10 });
      return new Promise((resolve) => (finish = resolve));
    });
    h.render(ProjectDetail, props());
    await tick();
    h.button("Adicionar pasta…")!.click();
    await tick();
    h.button("Indicar no lugar")!.click();
    await tick();
    expect(api.addSelection).toHaveBeenCalledWith(1, "sel-1", "in_place", expect.any(Function));
    expect(h.target.textContent).toContain("Copiando: 3 de 10");
    expect(h.button("Adicionar pasta…")!.disabled).toBe(true);
    expect(h.button("Adicionar arquivo…")!.disabled).toBe(true);
    // FR-047: durante a cópia há o botão de cancelar a operação (dec-042)
    expect(h.button("Cancelar operação")).toBeDefined();
    finish({
      sources: [
        added({
          rejected: [{ relativePath: "x.pdf", message: "Arquivo recusado." }],
          copyFailures: [{ relativePath: "y.pdf", reason: "noSpace" }],
          copiedUnregistered: true,
        }),
      ],
      ignored: ["notas.txt"],
    });
    await tick();
    const report = h.target.querySelector(".operation-report")!.textContent!;
    expect(report).toContain("2 novos");
    expect(report).toContain("1 já estavam no projeto");
    expect(report).toContain("x.pdf: Arquivo recusado.");
    expect(report).toContain("y.pdf: sem espaço em disco");
    // Fonte registrada com documento recusado: o aviso fala só das cópias dos recusados (FR-016).
    expect(report).toContain("As cópias dos documentos recusados ficaram na pasta de dados sem registro");
    expect(report).toContain("Configurações");
    expect(report).not.toContain("As cópias feitas ficaram");
    expect(report).toContain("1 ignorados");
    expect(api.getProjectTree).toHaveBeenCalledTimes(2); // reconsulta após a operação (FR-024)
    expect(h.button("Adicionar pasta…")!.disabled).toBe(false);
    // Terminada a operação, o botão some.
    expect(h.button("Cancelar operação")).toBeUndefined();
  });

  it("cancelar (FR-047): botão só durante listagem e cópia, sai da fase Registrando, pede o cancelamento e o relatório avisa", async () => {
    api.pickSource.mockResolvedValue(selection);
    let onProgress!: (p: unknown) => void;
    let finish!: (v: unknown) => void;
    api.addSelection.mockImplementation((_p: number, _s: string, _m: string, cb: (p: unknown) => void) => {
      onProgress = cb;
      return new Promise((resolve) => (finish = resolve));
    });
    api.cancelOperation.mockResolvedValue(true);
    h.render(ProjectDetail, props());
    await tick();
    // Antes de qualquer operação não há botão.
    expect(h.button("Cancelar operação")).toBeUndefined();
    h.button("Adicionar pasta…")!.click();
    await tick();
    h.button("Indicar no lugar")!.click();
    await tick();
    // Listando: botão visível e operável por teclado (botão nativo, na ordem de foco).
    onProgress({ phase: "listing", done: 100, total: null });
    await tick();
    const cancel = h.button("Cancelar operação")!;
    expect(cancel).toBeDefined();
    expect(cancel.tabIndex).toBe(0);
    // Registrando: o registro, uma vez iniciado, termina; sem botão.
    onProgress({ phase: "registering", done: 1, total: 3 });
    await tick();
    expect(h.button("Cancelar operação")).toBeUndefined();
    onProgress({ phase: "copying", done: 1, total: 3 });
    await tick();
    h.button("Cancelar operação")!.click();
    await tick();
    expect(api.cancelOperation).toHaveBeenCalledTimes(1);
    // Pedido enviado: o botão fica desabilitado com o texto "Cancelando…" (sem segundo pedido).
    const waiting = h.button("Cancelando…")!;
    expect(waiting.disabled).toBe(true);
    waiting.click();
    expect(api.cancelOperation).toHaveBeenCalledTimes(1);
    finish({
      sources: [added({ registered: false, created: 0, existing: 0, cancelled: true, copiedUnregistered: true })],
      ignored: [],
      cancelled: true,
    });
    await tick();
    const report = h.target.querySelector(".operation-report")!.textContent!;
    expect(report).toContain("Operação cancelada");
    expect(report).toContain("nada deste item foi registrado");
    expect(report).not.toContain("Não foi registrada");
    expect(report).toContain("ficaram na pasta de dados sem registro");
    // Trava liberada: dá para adicionar de novo e o botão de cancelar sumiu.
    expect(h.button("Cancelar operação")).toBeUndefined();
    expect(h.button("Cancelando…")).toBeUndefined();
    expect(h.button("Adicionar pasta…")!.disabled).toBe(false);
    expect(projectsState.pending).toBe(false);
  });

  it("'Atualizar pasta' também pode ser cancelada; 'Processar' não tem cancelamento", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    let finish!: (v: unknown) => void;
    api.refreshSource.mockImplementation((_p: number, _s: number, cb: (p: unknown) => void) => {
      cb({ phase: "listing", done: 10, total: null });
      return new Promise((resolve) => (finish = resolve));
    });
    api.cancelOperation.mockResolvedValue(true);
    let finishJob!: (v: unknown) => void;
    api.enqueueProject.mockImplementation(() => new Promise((resolve) => (finishJob = resolve)));
    h.render(ProjectDetail, props());
    await tick();
    h.button("Atualizar pasta")!.click();
    await tick();
    h.button("Cancelar operação")!.click();
    await tick();
    expect(api.cancelOperation).toHaveBeenCalledTimes(1);
    finish(added({ registered: false, created: 0, existing: 0, cancelled: true }));
    await tick();
    expect(h.target.querySelector(".operation-report")!.textContent).toContain("Operação cancelada");
    // Enfileirar processamento não é a operação cancelável: nenhum botão de cancelar.
    h.button("Processar")!.click();
    await tick();
    expect(h.button("Cancelar operação")).toBeUndefined();
    finishJob({ enqueued: 1, skipped: [], failed: [] });
    await tick();
  });

  it("erro do núcleo na cópia (dataDirUnavailable) leva a Configurações", async () => {
    api.pickSource.mockResolvedValue(selection);
    api.addSelection.mockRejectedValue({ code: "dataDirUnavailable", detail: null });
    h.render(ProjectDetail, props());
    await tick();
    h.button("Adicionar pasta…")!.click();
    await tick();
    h.button("Copiar para o projeto")!.click();
    await tick();
    // FR-021: a pasta vem da configuração da infraestrutura; o núcleo recusa a cópia (nada é copiado).
    expect(h.target.textContent).toContain("pasta de dados não existe");
    expect(h.button("Ir para Configurações")).toBeDefined();
  });

  it("soltar itens com projeto ativo abre o ModeDialog; destaque durante o arraste (FR-018)", async () => {
    h.render(ProjectDetail, props());
    await tick();
    projectsState.handleSignal({ type: "enter", selection: null });
    await tick();
    expect(h.target.querySelector(".drop-zone")!.textContent).toContain("Solte aqui");
    projectsState.handleSignal({ type: "drop", selection });
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).not.toBeNull();
    expect(h.target.querySelector(".drop-zone")).toBeNull();
  });

  it("soltar com projeto arquivado aberto não registra nada e explica (FR-019)", async () => {
    projectsState.open(archived);
    h.render(ProjectDetail, props());
    await tick();
    projectsState.handleSignal({ type: "drop", selection });
    await tick();
    expect(h.target.querySelector('[role="dialog"]')).toBeNull();
    expect(api.discardSelection).toHaveBeenCalledWith("sel-1");
    expect(projectsState.dropNotice).toContain("Nada foi registrado");
  });

  it("'Atualizar pasta' só em fonte pasta no lugar; fonte copiada recebe explicação (1.3.1)", async () => {
    const data = treeWith();
    data.sources.push({ sourceId: 6, kind: "folder", mode: "copied", displayName: "copia", canRefresh: false, children: [] });
    api.getProjectTree.mockResolvedValue(data);
    api.refreshSource.mockResolvedValue(added());
    h.render(ProjectDetail, props());
    await tick();
    // A ação fica na própria linha da fonte, na árvore; a fonte copiada explica o motivo na dica.
    const refreshButtons = Array.from(h.target.querySelectorAll<HTMLButtonElement>(".tree-refresh"));
    expect(refreshButtons).toHaveLength(1);
    expect(refreshButtons[0]!.getAttribute("aria-label")).toBe("Atualizar pasta: pasta");
    const notes = Array.from(h.target.querySelectorAll<HTMLElement>(".tree-note"));
    expect(notes.map((n) => n.title)).toEqual(["", "Pasta copiada: não é possível atualizar a partir do original."]);
    refreshButtons[0]!.click();
    await tick();
    expect(api.refreshSource).toHaveBeenCalledWith(1, 5, expect.any(Function));
    expect(h.target.querySelector(".operation-report")).not.toBeNull();
  });
});

describe("ProjectDetail: 'Atualizar pasta' com a pasta removida do disco", () => {
  it("o relatório fala da pasta da fonte, não da última pasta aberta na tela Arquivos", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    api.refreshSource.mockResolvedValue(
      added({ registered: false, created: 0, existing: 0, error: { code: "folderUnavailable", detail: null } }),
    );
    h.render(ProjectDetail, props());
    await tick();
    h.button("Atualizar pasta")!.click();
    await tick();
    const alert = h.target.querySelector('.operation-report [role="alert"]')!;
    expect(alert.textContent!.trim()).toBe("Esta pasta não está mais disponível no disco.");
    expect(h.target.textContent).not.toContain("A última pasta aberta");
  });
});

describe("ProjectDetail: descarte de respostas (FR-022, 8.1.4)", () => {
  it("a árvore de um projeto anterior, que chega depois da troca de projeto, é descartada", async () => {
    let late!: (tree: ProjectTree) => void;
    api.getProjectTree
      .mockReturnValueOnce(new Promise((resolve) => (late = resolve)))
      .mockResolvedValue({ projectId: 2, sources: [], notProcessedCount: 0 });
    h.render(ProjectDetail, props());
    await tick();
    projectsState.open({ ...active, id: 2, name: "Outro" });
    await tick();
    late(treeWith());
    await tick();
    expect(h.target.querySelector(".tree-row")).toBeNull();
    expect(h.target.textContent).toContain("ainda não tem pastas nem arquivos");
  });
});

describe("ProjectDetail: Processar (US7, FR-030, FR-034, FR-035, SC-010)", () => {
  it("desabilitado com explicação quando não há documento não processado", async () => {
    h.render(ProjectDetail, props());
    await tick();
    expect(h.button("Processar")!.disabled).toBe(true);
    expect(h.target.textContent).toContain("Não há documentos para processar");
  });

  it("habilitado com documento não processado; mostra contagens e reconsulta a árvore", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    api.enqueueProject.mockResolvedValue({
      enqueued: 2,
      skipped: Array.from({ length: 22 }, (_, i) => ({ documentId: i + 1, message: `pulado ${i + 1};` })),
      failed: Array.from({ length: 21 }, (_, i) => ({ documentId: i + 101, errorSummary: `falha ${i + 1};` })),
    });
    h.render(ProjectDetail, props());
    await tick();
    const button = h.button("Processar")!;
    expect(button.disabled).toBe(false);
    button.click();
    await tick();
    expect(api.enqueueProject).toHaveBeenCalledWith(1);
    const text = h.target.textContent!.replace(/\s+/g, " ");
    expect(text).toContain("2 enfileirados; 22 ignorados pela API; 21 com falha");
    // FR-042: as 20 primeiras mensagens de cada lista e "e mais N" para o resto.
    expect(text).toContain("pulado 1;");
    expect(text).toContain("pulado 20;");
    expect(text).not.toContain("pulado 21;");
    expect(text).toContain("e mais 2.");
    expect(text).toContain("falha 20;");
    expect(text).not.toContain("falha 21;");
    expect(text).toContain("e mais 1.");
    expect(api.getProjectTree).toHaveBeenCalledTimes(2);
  });

  it("o botão fica travado durante o pedido e nada é repetido sozinho", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    let finish!: (v: unknown) => void;
    api.enqueueProject.mockReturnValue(new Promise((resolve) => (finish = resolve)));
    h.render(ProjectDetail, props());
    await tick();
    h.button("Processar")!.click();
    await tick();
    expect(h.buttonStarting("Processando")!.disabled).toBe(true);
    finish({ enqueued: 1, skipped: [], failed: [] });
    await tick();
    expect(api.enqueueProject).toHaveBeenCalledTimes(1);
  });

  it("erros 404, 409 e 503 do pedido do projeto aparecem em português", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    api.enqueueProject.mockRejectedValueOnce(apiError(409, "active_job_exists", "Já existe um job ativo."));
    const p = props();
    h.render(ProjectDetail, p);
    await tick();
    h.button("Processar")!.click();
    await tick();
    expect(h.target.querySelector('[role="alert"]')!.textContent).toBe("Já existe um job ativo.");
    api.enqueueProject.mockRejectedValueOnce(apiError(503, "broker_unavailable", "Fila indisponível."));
    h.button("Processar")!.click();
    await tick();
    expect(h.target.querySelector('[role="alert"]')!.textContent).toBe("Fila indisponível.");
    api.enqueueProject.mockRejectedValueOnce(apiError(404, "not_found", "Projeto não encontrado."));
    h.button("Processar")!.click();
    await tick();
    expect(p.onGone).toHaveBeenCalled();
  });

  it("'Processar' por documento: status do job; 503 informa que o job ficou falho e pode ser enfileirado de novo", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    h.render(ProjectDetail, props());
    await tick();
    h.target.querySelector<HTMLElement>(".tree-row")!.click(); // expande a fonte
    await tick();
    api.enqueueDocument.mockResolvedValueOnce({ jobStatus: "pending", failedToQueue: false });
    h.target.querySelector<HTMLButtonElement>('.file-tree [role="group"] button')!.click();
    await tick();
    expect(api.enqueueDocument).toHaveBeenCalledWith(9);
    // FR-034: o status do job aparece com o rótulo em português, nunca com o valor cru da API.
    expect(h.target.textContent).toContain("Status do job: Na fila");
    expect(h.target.textContent).not.toContain("pending");
    api.enqueueDocument.mockRejectedValueOnce(apiError(503, "broker_unavailable", "Fila indisponível."));
    h.target.querySelector<HTMLButtonElement>('.file-tree [role="group"] button')!.click();
    await tick();
    expect(h.target.textContent).toContain("pode ser enfileirado de novo");
  });

  it("não existe seletor de motor, tentar de novo, reprocessar, histórico nem painel de fila (FR-035)", async () => {
    api.getProjectTree.mockResolvedValue(treeWith());
    h.render(ProjectDetail, props());
    await tick();
    expect(h.target.textContent).not.toMatch(/motor|Tentar de novo|Reprocessar|Histórico|Fila de/i);
    expect(h.target.querySelector("select")).toBeNull();
  });
});

describe("ModeDialog (FR-012, FR-041, tarefa 7.2.2a)", () => {
  it("foco inicial no primeiro controle, Esc cancela e o foco volta ao controle que abriu", () => {
    const opener = document.createElement("button");
    document.body.append(opener);
    opener.focus();
    const onCancel = vi.fn();
    h.render(ModeDialog, { selection, onChoose: vi.fn(), onCancel });
    const buttons = h.target.querySelectorAll<HTMLButtonElement>("button");
    expect(document.activeElement).toBe(buttons[0]);
    buttons[0]!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    h.teardown();
    expect(document.activeElement).toBe(opener);
    opener.remove();
    h.setup();
  });

  it("escolher um modo chama onChoose com o valor do contrato", () => {
    const onChoose = vi.fn();
    h.render(ModeDialog, { selection, onChoose, onCancel: vi.fn() });
    h.button("Copiar para o projeto")!.click();
    h.button("Indicar no lugar")!.click();
    expect(onChoose.mock.calls.map((c) => c[0])).toEqual(["copied", "in_place"]);
  });
});
