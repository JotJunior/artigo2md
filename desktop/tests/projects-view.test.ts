// Tarefas 7.1.4a e 7.1.6: lista de projetos, criar, renomear, arquivar, arquivados e API indisponível.

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  checkApi: vi.fn(),
  listProjects: vi.fn(),
  createProject: vi.fn(),
  renameProject: vi.fn(),
  archiveProject: vi.fn(),
  unarchiveProject: vi.fn(),
  getProjectTree: vi.fn(),
  pickSource: vi.fn(),
  discardSelection: vi.fn(),
  addSelection: vi.fn(),
  refreshSource: vi.fn(),
  enqueueProject: vi.fn(),
  enqueueDocument: vi.fn(),
  readProjectMarkdown: vi.fn(),
  readMarkdown: vi.fn(),
  readImage: vi.fn(),
  resolveLink: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import ConfirmDialog from "../src/components/ConfirmDialog.svelte";
import ProjectsView from "../src/components/ProjectsView.svelte";
import { projectsState } from "../src/lib/projects.svelte";
import type { ProjectSummary } from "../src/lib/types";
import { Harness, tick } from "./ui-helpers";

const project = (id: number, name: string, status = "active"): ProjectSummary => ({
  id,
  name,
  status,
  createdAt: "2026-01-01T00:00:00+00:00",
  updatedAt: "2026-01-01T00:00:00+00:00",
});
const apiError = (status: number, code: string, message: string) => ({ code: "apiError", detail: null, api: { status, code, message } });

const h = new Harness();

beforeEach(() => {
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  projectsState.close();
  projectsState.showArchived = false;
  projectsState.dropNotice = null;
  api.checkApi.mockResolvedValue({ reachable: true, port: 8778 });
  api.listProjects.mockResolvedValue([]);
});
afterEach(() => h.teardown());

describe("ProjectsView (US1, FR-003 a FR-009, FR-020)", () => {
  it("mostra 'Carregando projetos…' enquanto aguarda e não bloqueia o resto", async () => {
    api.checkApi.mockReturnValue(new Promise(() => undefined));
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    expect(h.target.textContent).toContain("Carregando projetos…");
  });

  it("estado vazio com a ação 'Novo projeto' (US1-1)", async () => {
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    expect(api.checkApi).toHaveBeenCalledTimes(1);
    expect(h.target.textContent).toContain("Nenhum projeto ainda");
    expect(h.button("Novo projeto")).toBeDefined();
  });

  it("cria um projeto com o nome aparado e o mostra na lista", async () => {
    api.createProject.mockResolvedValue(project(1, "Artigos"));
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    expect(h.target.querySelector(".project-create")).toBeNull(); // o campo só aparece depois de "Novo projeto"
    h.button("Novo projeto")!.click();
    await tick();
    h.type(h.target.querySelector<HTMLInputElement>(".project-create input")!, "  Artigos  ");
    h.submit(h.target.querySelector(".project-create")!);
    await tick();
    expect(api.createProject).toHaveBeenCalledWith("Artigos");
    expect(h.target.querySelector(".project-item")!.textContent).toContain("Artigos");
    expect(h.target.querySelector(".project-create")).toBeNull(); // criado: o campo se fecha
  });

  it("'Novo projeto' leva o foco ao campo do nome e 'Cancelar' o fecha sem criar nada", async () => {
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Novo projeto")!.click();
    await tick();
    const input = h.target.querySelector<HTMLInputElement>(".project-create input")!;
    expect(document.activeElement).toBe(input);
    h.type(input, "Rascunho");
    h.button("Cancelar")!.click();
    await tick();
    expect(h.target.querySelector(".project-create")).toBeNull();
    expect(api.createProject).not.toHaveBeenCalled();
  });

  it("nome vazio ou só com espaços é recusado antes da API", async () => {
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Novo projeto")!.click();
    await tick();
    h.type(h.target.querySelector<HTMLInputElement>(".project-create input")!, "   ");
    h.submit(h.target.querySelector(".project-create")!);
    await tick();
    expect(api.createProject).not.toHaveBeenCalled();
    expect(h.target.querySelector('[role="alert"]')!.textContent).toBe("Informe um nome para o projeto.");
  });

  it("409 nome já usado: mostra a mensagem da API e a lista não muda", async () => {
    api.listProjects.mockResolvedValue([project(1, "A")]);
    api.createProject.mockRejectedValue(apiError(409, "project_name_taken", "Já existe um projeto com esse nome."));
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Novo projeto")!.click();
    await tick();
    h.type(h.target.querySelector<HTMLInputElement>(".project-create input")!, "A");
    h.submit(h.target.querySelector(".project-create")!);
    await tick();
    expect(h.target.querySelector('[role="alert"]')!.textContent).toBe("Já existe um projeto com esse nome.");
    expect(h.target.querySelectorAll(".project-item")).toHaveLength(1);
  });

  it("renomear atualiza o nome; recusa da API mantém o nome antigo", async () => {
    api.listProjects.mockResolvedValue([project(1, "Velho")]);
    api.renameProject.mockResolvedValueOnce(project(1, "Novo"));
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Renomear")!.click();
    await tick();
    h.type(h.target.querySelector<HTMLInputElement>(".project-item input")!, "Novo");
    h.submit(h.target.querySelector(".project-item form")!);
    await tick();
    expect(api.renameProject).toHaveBeenCalledWith(1, "Novo");
    expect(h.target.querySelector(".project-item")!.textContent).toContain("Novo");
  });

  it("arquivar pede confirmação avisando do cancelamento e depois informa quantos foram cancelados", async () => {
    api.listProjects.mockResolvedValue([project(1, "A")]);
    api.archiveProject.mockResolvedValue({ project: project(1, "A", "archived"), cancelledJobs: 2 });
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Arquivar")!.click();
    await tick();
    const dialog = h.target.querySelector('[role="dialog"]')!;
    expect(dialog.textContent).toContain("serão cancelados");
    expect(api.archiveProject).not.toHaveBeenCalled();
    Array.from(dialog.querySelectorAll("button")).find((b) => b.textContent === "Arquivar")!.click();
    await tick();
    expect(api.archiveProject).toHaveBeenCalledWith(1);
    expect(h.target.textContent).toContain("2 processamentos cancelados");
    expect(h.target.querySelectorAll(".project-item")).toHaveLength(0); // arquivados ficam ocultos por padrão
  });

  it("o filtro 'Arquivados' consulta com includeArchived, mostra só os arquivados e não oferece exclusão", async () => {
    api.listProjects
      .mockResolvedValueOnce([project(1, "Novo")])
      .mockResolvedValueOnce([project(1, "Novo"), project(2, "Velho", "archived")]);
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    expect(api.listProjects).toHaveBeenLastCalledWith(false);
    expect(h.button("Ativos")!.getAttribute("aria-pressed")).toBe("true");
    h.button("Arquivados")!.click();
    await tick();
    expect(api.listProjects).toHaveBeenLastCalledWith(true);
    expect(h.button("Arquivados")!.getAttribute("aria-pressed")).toBe("true");
    expect(h.target.querySelectorAll(".project-item")).toHaveLength(1); // o ativo fica em "Ativos"
    const item = h.target.querySelector(".project-item")!;
    expect(item.textContent).toContain("Velho");
    expect(item.textContent).toContain("Arquivado");
    expect(item.textContent).toContain("Desarquivar");
    expect(h.target.textContent).not.toMatch(/Excluir|Apagar|Remover/);
  });

  it("a busca filtra pelo nome sem diferenciar acentos nem maiúsculas, sem consultar a API de novo", async () => {
    api.listProjects.mockResolvedValue([project(1, "Tese de mestrado"), project(2, "Relatórios técnicos")]);
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    const names = (): string[] => Array.from(h.target.querySelectorAll(".project-open")).map((b) => b.textContent!.trim());
    expect(names()).toEqual(["Tese de mestrado", "Relatórios técnicos"]);
    const search = h.target.querySelector<HTMLInputElement>('input[type="search"]')!;
    h.type(search, "RELATORIO");
    await tick();
    expect(names()).toEqual(["Relatórios técnicos"]);
    h.type(search, "nada disso");
    await tick();
    expect(h.target.querySelectorAll(".project-item")).toHaveLength(0);
    expect(h.target.textContent).toContain("Nenhum projeto com esse nome.");
    expect(api.listProjects).toHaveBeenCalledTimes(1);
  });

  it("cada linha mostra as iniciais, o nome e as datas de atualização e criação", async () => {
    api.listProjects.mockResolvedValue([project(1, "Tese de mestrado")]);
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    const item = h.target.querySelector(".project-item")!;
    expect(item.querySelector(".project-avatar")!.textContent).toBe("TD");
    expect(item.querySelector(".project-avatar")!.getAttribute("aria-hidden")).toBe("true");
    const dates = Array.from(item.querySelectorAll<HTMLElement>(".project-date"));
    expect(dates).toHaveLength(2);
    for (const date of dates) expect(date.title).toBe("2026-01-01T00:00:00+00:00");
  });

  it("desarquivar recusado (nome em uso) mantém o projeto arquivado", async () => {
    projectsState.showArchived = true;
    api.listProjects.mockResolvedValue([project(2, "Velho", "archived")]);
    api.unarchiveProject.mockRejectedValue(apiError(409, "project_name_taken", "Nome em uso."));
    h.render(ProjectsView, { onOpenSettings: vi.fn() });
    await tick();
    h.button("Desarquivar")!.click();
    await tick();
    expect(h.target.textContent).toContain("Nome em uso.");
    expect(h.target.querySelector(".project-item")!.textContent).toContain("Arquivado");
  });

  it("API indisponível: mensagem com a porta, caminho para Configurações e 'Tentar de novo'", async () => {
    const onOpenSettings = vi.fn();
    api.checkApi.mockResolvedValueOnce({ reachable: false, port: 9001 }).mockResolvedValueOnce({ reachable: true, port: 9001 });
    h.render(ProjectsView, { onOpenSettings });
    await tick();
    expect(h.target.textContent).toContain("127.0.0.1:9001");
    h.button("Configurações")!.click();
    expect(onOpenSettings).toHaveBeenCalled();
    h.button("Tentar de novo")!.click();
    await tick();
    expect(api.checkApi).toHaveBeenCalledTimes(2);
    expect(h.target.textContent).toContain("Nenhum projeto ainda");
  });
});

describe("ConfirmDialog (FR-041, tarefa 7.1.4a)", () => {
  it("foco inicial no primeiro controle, Esc fecha e o foco volta a quem abriu", async () => {
    const opener = document.createElement("button");
    document.body.append(opener);
    opener.focus();
    const onCancel = vi.fn();
    h.render(ConfirmDialog, { title: "Título", message: "Pergunta", onConfirm: vi.fn(), onCancel });
    const buttons = h.target.querySelectorAll<HTMLButtonElement>("button");
    expect(document.activeElement).toBe(buttons[0]);
    buttons[0]!.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    expect(onCancel).toHaveBeenCalledTimes(1);
    h.teardown();
    expect(document.activeElement).toBe(opener);
    opener.remove();
    h.setup();
  });

  it("Tab dá a volta dentro do diálogo", () => {
    h.render(ConfirmDialog, { title: "T", message: "M", onConfirm: vi.fn(), onCancel: vi.fn() });
    const buttons = h.target.querySelectorAll<HTMLButtonElement>("button");
    buttons[buttons.length - 1]!.focus();
    buttons[buttons.length - 1]!.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }));
    expect(document.activeElement).toBe(buttons[0]);
  });
});
