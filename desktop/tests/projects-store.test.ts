// Tarefa 6.2.6 (FR-022): resposta de outro projeto ou de geração antiga é descartada; estado só em memória.

import { describe, expect, it, vi } from "vitest";
import { ProjectsStore } from "../src/lib/projects.svelte";
import type { ProjectSummary } from "../src/lib/types";

const project = (id: number, status = "active"): ProjectSummary => ({
  id,
  name: `P${id}`,
  status,
  createdAt: "t",
  updatedAt: "t",
});

const store = () => new ProjectsStore({ discardSelection: vi.fn(async () => undefined) });

describe("ProjectsStore (FR-022)", () => {
  it("descarta a resposta de geração antiga do mesmo projeto", () => {
    const s = store();
    s.open(project(1));
    const first = s.newTicket();
    const second = s.newTicket();
    expect(s.isCurrent(first)).toBe(false);
    expect(s.isCurrent(second)).toBe(true);
  });

  it("descarta a resposta pendente ao trocar de projeto e ao fechar", () => {
    const s = store();
    s.open(project(1));
    const ticket = s.newTicket();
    s.open(project(2));
    expect(s.isCurrent(ticket)).toBe(false);
    const other = s.newTicket();
    s.close();
    expect(s.isCurrent(other)).toBe(false);
  });

  it("só `active` é gravável; arquivado e valor desconhecido não", () => {
    const s = store();
    s.open(project(1));
    expect(s.isWritable).toBe(true);
    s.update(project(1, "archived"));
    expect(s.isWritable).toBe(false);
    s.update(project(1, "algo-novo"));
    expect(s.isWritable).toBe(false);
  });

  it("pastas expandidas e 'Mostrar arquivados' vivem em memória e a expansão zera ao abrir outro projeto", () => {
    const s = store();
    s.open(project(1));
    s.toggleExpanded("s1");
    expect(s.expanded.has("s1")).toBe(true);
    s.showArchived = true;
    s.open(project(2));
    expect(s.expanded.size).toBe(0);
    expect(s.showArchived).toBe(true);
    expect(JSON.stringify(localStorage)).toBe("{}");
  });

  it("soltar sem projeto ativo aberto descarta a seleção e explica (FR-019)", () => {
    const discard = vi.fn(async () => undefined);
    const s = new ProjectsStore({ discardSelection: discard });
    s.handleSignal({ type: "enter", selection: null });
    expect(s.dragActive).toBe(false);
    s.handleSignal({ type: "drop", selection: { selectionId: "sel-9", items: [], ignored: [] } });
    expect(discard).toHaveBeenCalledWith("sel-9");
    expect(s.dropNotice).toContain("Nada foi registrado");
  });

  it("com um tratador ativo, o arraste destaca e o soltar entrega a seleção", () => {
    const s = store();
    const handler = vi.fn();
    s.setDropHandler(handler);
    s.handleSignal({ type: "enter", selection: null });
    expect(s.dragActive).toBe(true);
    s.handleSignal({ type: "leave", selection: null });
    expect(s.dragActive).toBe(false);
    const selection = { selectionId: "sel-1", items: [], ignored: [] };
    s.handleSignal({ type: "drop", selection });
    expect(handler).toHaveBeenCalledWith(selection);
    expect(s.dropNotice).toBeNull();
  });

  it("soltar durante uma operação em andamento descarta a seleção", () => {
    const discard = vi.fn(async () => undefined);
    const s = new ProjectsStore({ discardSelection: discard });
    const handler = vi.fn();
    s.setDropHandler(handler);
    s.pending = true;
    s.handleSignal({ type: "drop", selection: { selectionId: "sel-2", items: [], ignored: [] } });
    expect(handler).not.toHaveBeenCalled();
    expect(discard).toHaveBeenCalledWith("sel-2");
  });
});
