// Tarefa 6.2.4 (SC-007): os seis status e o desconhecido têm rótulo e marca distintos.

import { describe, expect, it } from "vitest";
import { DOCUMENT_STATUSES, statusDisplay } from "../src/lib/project-status";

describe("project-status (FR-006, SC-007)", () => {
  it("cada um dos seis status tem rótulo em português", () => {
    const labels = DOCUMENT_STATUSES.map((s) => statusDisplay(s).label);
    expect(labels).toEqual(["Não processado", "Na fila", "Processando", "Concluído", "Falhou", "Cancelado"]);
  });

  it("os seis status e o desconhecido têm rótulos distintos e marcas distintas (não dependem só de cor)", () => {
    const all = [...DOCUMENT_STATUSES, "valor-novo-da-api"].map((s) => statusDisplay(s));
    expect(new Set(all.map((d) => d.label)).size).toBe(7);
    expect(new Set(all.map((d) => d.mark)).size).toBe(7);
  });

  it("valor desconhecido ou ausente vira 'Status desconhecido'", () => {
    expect(statusDisplay("qualquer").label).toBe("Status desconhecido");
    expect(statusDisplay(undefined).label).toBe("Status desconhecido");
    expect(statusDisplay("").label).toBe("Status desconhecido");
  });
});
