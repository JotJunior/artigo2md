// Tarefas 9.3.1 a 9.3.3 (desktop-index): acessibilidade e português das telas novas do índice (FR-033, FR-035, SC-008).
// Rótulo acessível em cada controle, nenhum estado só por cor, teclado nos diálogos (Tab preso, Esc, foco de volta) e
// regiões ao vivo conforme a política de 1.2; texto visível sem inglês. A verificação com VoiceOver é manual (9.3.4).

import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { flushSync } from "svelte";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const api = vi.hoisted(() => ({
  getIndexStatus: vi.fn(),
  getIndexSample: vi.fn(),
  listIndexDocuments: vi.fn(),
  getIndexSampleProposal: vi.fn(),
  requestIndexSample: vi.fn(),
  retryIndexDocuments: vi.fn(),
  confirmIndexFullLoad: vi.fn(),
  setIndexAuto: vi.fn(),
}));
vi.mock("../src/lib/api", () => api);

import IndexPanel from "../src/components/IndexPanel.svelte";
import {
  indexCountLabels,
  indexMessages,
  indexPhaseLabels,
  indexDocumentStateLabel,
} from "../src/lib/index-messages";
import {
  downloadFailureMessages,
  embedExitReasonMessages,
  embedWorkerMessages,
  embedWorkerStateLabels,
  indexModelsMessages,
} from "../src/lib/messages";
import { projectsState } from "../src/lib/projects.svelte";
import { DEFAULT_SETTINGS, settings } from "../src/lib/settings.svelte";
import { INDEX_DOCUMENT_STATES, type IndexDocument, type IndexStatus, type ProjectSummary, type SampleResult } from "../src/lib/types";
import { Harness } from "./ui-helpers";

const active: ProjectSummary = { id: 1, name: "Projeto", status: "active", createdAt: "t", updatedAt: "t" };
const h = new Harness();

const status: IndexStatus = {
  projectId: 1,
  embeddingModel: { name: "modelo-teste", revision: "rev-1", dimension: 768 },
  counts: { total: 12, eligible: 10, indexed: 5, failed: 3, pending: 2, inProgress: 0, outdated: 0, notEligible: 2, absent: 0 },
  searchableChunks: 40,
  autoIndex: false,
  fullLoadConfirmedAt: null,
  currentRequest: null,
};
const sample: SampleResult = {
  requestId: 7,
  finished: true,
  documents: 5,
  indexed: 3,
  failed: 2,
  failureRate: 0.4,
  measured: { seconds: 30, bytes: 2048, chunks: 40 },
  fullLoadEstimate: { label: "Estimativa derivada do medido", documents: 5, seconds: 90, bytes: 4096 },
};
const doc = (id: number, state: string, over: Partial<IndexDocument> = {}): IndexDocument => ({
  documentId: id,
  path: `pasta/doc-${id}.pdf`,
  state,
  reason: null,
  message: null,
  attempts: 0,
  failedAt: null,
  indexedJobId: null,
  chunkCount: 0,
  ...over,
});

async function settle(): Promise<void> {
  for (let i = 0; i < 5; i += 1) {
    await vi.advanceTimersByTimeAsync(0);
    flushSync();
  }
}

const main = () => h.target.querySelector<HTMLButtonElement>("[data-index-main-action]")!;
const dialog = () => h.target.querySelector<HTMLElement>('[role="dialog"]');

async function mountPanel(workerState: "running" | "stopped" = "running"): Promise<void> {
  h.render(IndexPanel, { visible: true, onGone: vi.fn(), infraStore: { snapshot: { embedWorker: { state: workerState } } } });
  await settle();
}

beforeEach(() => {
  vi.useFakeTimers();
  h.setup();
  for (const fn of Object.values(api)) fn.mockReset();
  api.getIndexStatus.mockResolvedValue(status);
  api.getIndexSample.mockResolvedValue(sample);
  api.listIndexDocuments.mockResolvedValue({
    documents: [
      doc(1, "indexed"),
      doc(2, "failed", { attempts: 2, failedAt: "2026-12-10T11:00:00Z", message: "Falha ao gerar vetores." }),
      doc(3, "not_eligible", { reason: "no_result", message: "Ainda não tem conversão concluída." }),
      doc(4, "in_progress"),
      doc(5, "pending"),
    ],
    total: 5,
    limit: 100,
    offset: 0,
  });
  projectsState.close();
  projectsState.open(active);
  settings.init({ ...DEFAULT_SETTINGS });
});
afterEach(() => {
  h.teardown();
  vi.useRealTimers();
});

/** Nome acessível aproximado: `aria-label`, texto, `<label>` que envolve ou associado por `for`. */
function accessibleName(element: HTMLElement): string {
  const label = element.getAttribute("aria-label");
  if (label !== null && label.trim() !== "") return label.trim();
  const text = (element.textContent ?? "").trim();
  if (text !== "") return text;
  const wrapping = element.closest("label");
  if (wrapping !== null && (wrapping.textContent ?? "").trim() !== "") return wrapping.textContent!.trim();
  const id = element.getAttribute("id");
  const associated = id === null ? null : h.target.querySelector(`label[for="${id}"]`);
  return (associated?.textContent ?? "").trim();
}

describe("rótulos acessíveis em português (9.3.1)", () => {
  it("cada botão, caixa de marcação e seletor da aba tem nome acessível", async () => {
    await mountPanel();
    const controls = Array.from(h.target.querySelectorAll<HTMLElement>("button, input, select"));
    expect(controls.length).toBeGreaterThan(6);
    for (const control of controls) expect(accessibleName(control), control.outerHTML.slice(0, 120)).not.toBe("");
    // a caixa de um documento com falha carrega o caminho no rótulo
    const box = h.target.querySelector<HTMLInputElement>('[data-document-id="2"] input[type="checkbox"]')!;
    expect(box.getAttribute("aria-label")).toBe(`${indexMessages.selectDocument}: pasta/doc-2.pdf`);
  });

  it("nenhum estado depende só de cor: cada documento e contagem traz o texto do estado", async () => {
    await mountPanel();
    for (const row of Array.from(h.target.querySelectorAll<HTMLElement>("[data-document-id]"))) {
      const state = row.getAttribute("data-document-state")!;
      expect(row.textContent, state).toContain(indexDocumentStateLabel(state));
    }
    for (const count of Array.from(h.target.querySelectorAll("[data-index-count]"))) {
      expect(count.querySelector("dt")!.textContent!.trim()).not.toBe("");
      expect(count.querySelector("dd")!.textContent!.trim()).not.toBe("");
    }
    // a fase e o aviso de falha também são texto
    expect(h.target.querySelector("[data-index-phase]")!.textContent!.trim()).not.toBe("");
  });

  it("os diálogos têm papel, título e descrição associados", async () => {
    await mountPanel("stopped");
    main().click();
    await settle();
    for (const box of [dialog()!]) {
      expect(box.getAttribute("aria-modal")).toBe("true");
      for (const attr of ["aria-labelledby", "aria-describedby"]) {
        const target = box.getAttribute(attr)!;
        expect(h.target.querySelector(`#${target}`), attr).not.toBeNull();
      }
    }
  });

  it("nenhum componente novo do índice usa {@html}", () => {
    const dir = join(__dirname, "..", "src", "components");
    const files = readdirSync(dir).filter((name) => name.startsWith("Index") && name.endsWith(".svelte"));
    expect(files.length).toBeGreaterThanOrEqual(6);
    for (const name of files) expect(readFileSync(join(dir, name), "utf8"), name).not.toContain("{@html");
  });
});

describe("teclado, foco e regiões ao vivo (9.3.2)", () => {
  it("o aviso do worker: Tab fica preso no diálogo, Esc fecha e o foco volta ao botão que abriu", async () => {
    await mountPanel("stopped");
    main().focus();
    main().click();
    await settle();
    const box = dialog()!;
    const buttons = Array.from(box.querySelectorAll<HTMLButtonElement>("button"));
    expect(buttons.map((b) => b.textContent!.trim())).toEqual(["Cancelar", "Indexar mesmo assim"]);
    expect(document.activeElement).toBe(buttons[0]);
    buttons[1]!.focus();
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "Tab", bubbles: true, cancelable: true }));
    expect(document.activeElement).toBe(buttons[0]);
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await settle();
    expect(dialog()).toBeNull();
    expect(document.activeElement).toBe(main());
    expect(api.requestIndexSample).not.toHaveBeenCalled();
  });

  it("a confirmação da carga completa tem a mesma gestão de foco", async () => {
    await mountPanel("running");
    main().focus();
    main().click();
    await settle();
    const box = dialog()!;
    expect(box.querySelector("#index-full-load-title")).not.toBeNull();
    expect(box.contains(document.activeElement)).toBe(true);
    box.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    await settle();
    expect(dialog()).toBeNull();
    expect(document.activeElement).toBe(main());
    expect(api.confirmIndexFullLoad).not.toHaveBeenCalled();
  });

  it("região educada (status, polite) e de alerta (alert) seguem a política; o texto de progresso não é ao vivo", async () => {
    await mountPanel();
    const politeRegion = h.target.querySelector('[data-announcer="polite"]')!;
    expect(politeRegion.getAttribute("role")).toBe("status");
    expect(politeRegion.getAttribute("aria-live")).toBe("polite");
    expect(politeRegion.getAttribute("aria-atomic")).toBe("true");
    for (const live of Array.from(h.target.querySelectorAll("[aria-live], [role='status'], [role='alert']"))) {
      expect(live.querySelector("[data-index-progress], [data-index-request], [data-index-count]")).toBeNull();
    }
  });
});

describe("português do Brasil (9.3.3)", () => {
  /** Palavras de inglês que não existem em português nem são termos técnicos aceitos na interface. */
  const ENGLISH = /\b(the|and|with|failed|error|loading|retry|please|click|stopped|running|started|sample|index|cancel|confirm|save|delete)\b/i;

  function strings(source: unknown): string[] {
    if (typeof source === "string") return [source];
    if (typeof source === "object" && source !== null) return Object.values(source).flatMap(strings);
    return [];
  }

  it("mensagens do índice, do worker de embeddings e do download dos modelos não trazem inglês", () => {
    const all = [
      indexMessages,
      indexPhaseLabels,
      indexCountLabels,
      embedWorkerStateLabels,
      embedExitReasonMessages,
      embedWorkerMessages,
      indexModelsMessages,
      downloadFailureMessages,
      INDEX_DOCUMENT_STATES.map((state) => indexDocumentStateLabel(state)),
    ].flatMap(strings);
    expect(all.length).toBeGreaterThan(80);
    for (const text of all) {
      // nomes de comando e de variável (`embeddings`, `HF_ENDPOINT`) ficam fora da checagem de palavras soltas
      const words = text.replace(/`[^`]*`/g, "").replace(/\b[A-Z_]{3,}\b/g, "");
      expect(words, text).not.toMatch(ENGLISH);
    }
  });

  it("o texto renderizado da aba, com lista, amostra e diálogos, não traz inglês nem chave técnica", async () => {
    await mountPanel();
    const shown = h.target.textContent!;
    expect(shown).not.toMatch(ENGLISH);
    for (const raw of ["in_progress", "not_eligible", "full_load", "invalid_transition", "undefined", "null", "[object"]) {
      expect(shown, raw).not.toContain(raw);
    }
  });
});
