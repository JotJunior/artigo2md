// Tarefa 6.2.4 (desktop-index, FR-033): o catálogo novo (worker de embeddings, etapa de modelos e aba "Índice") não tem
// chave vazia nem termo técnico em inglês. A lista de proibidos é a mesma de `infra.test.ts` e `sharing-messages.test.ts`.

import { describe, expect, it } from "vitest";
import {
  EMBEDDINGS_EXTRA_COMMAND,
  downloadFailureMessages,
  downloadFailureText,
  embedExitReasonMessages,
  embedWorkerAnnouncement,
  embedWorkerAriaLabel,
  embedWorkerMessages,
  embedWorkerStateLabels,
  indexModelsCurrentText,
  indexModelsMessages,
  indexModelsProgressText,
  indexModelsVerifiedText,
} from "../src/lib/messages";
import {
  formatDurationSeconds,
  formatFailureRate,
  indexActionAnnouncement,
  indexAutoStateText,
  indexChunksText,
  indexCountLabels,
  indexDocumentStateLabel,
  indexEstimateHeading,
  indexFailureWarningText,
  indexMessages,
  indexModelText,
  indexNoResponseText,
  indexNotEligibleReasonLabel,
  indexPageRangeText,
  indexPhaseLabels,
  indexProgressAnnouncement,
  indexProgressText,
  indexRequestKindLabel,
  indexRequestProgressText,
  indexSampleProposalText,
  indexSelectedText,
} from "../src/lib/index-messages";
import {
  DOWNLOAD_FAILURES,
  EMBED_EXIT_REASONS,
  EMBED_WORKER_STATES,
  INDEX_DOCUMENT_STATES,
  INDEX_PHASES,
  INDEX_REQUEST_KINDS,
  type FirstRunStep,
} from "../src/lib/types";

const ENGLISH_TECHNICAL = /\b(the|failed|error|exception|stderr|stdout|exit code|undefined|null|timeout|refused|not found|invalid)\b/i;

function check(label: string, text: string): void {
  expect(text.trim(), label).not.toBe("");
  expect(text, label).not.toMatch(ENGLISH_TECHNICAL);
}

function checkTable(name: string, table: Record<string, string>): void {
  for (const [key, text] of Object.entries(table)) check(`${name}.${key}`, text);
}

describe("catálogo do índice em português (6.2)", () => {
  it("objetos de chaves: nenhuma chave vazia nem inglês técnico", () => {
    checkTable("embedWorkerMessages", embedWorkerMessages);
    checkTable("indexModelsMessages", indexModelsMessages);
    checkTable("indexMessages", indexMessages);
  });

  it("estado do worker de embeddings: os quatro rótulos da spec e todo estado do contrato", () => {
    expect(embedWorkerStateLabels.stopped).toBe("parado");
    expect(embedWorkerStateLabels.starting).toBe("iniciando");
    expect(embedWorkerStateLabels.running).toBe("em execução");
    expect(embedWorkerStateLabels.crashed).toBe("parado de forma inesperada");
    for (const state of EMBED_WORKER_STATES) {
      check(`estado ${state}`, embedWorkerStateLabels[state]);
      check(`aria ${state}`, embedWorkerAriaLabel(state));
      check(`anúncio ${state}`, embedWorkerAnnouncement(state));
    }
  });

  it("todo motivo de saída do worker tem mensagem; a falta do extra traz o comando copiável", () => {
    for (const reason of EMBED_EXIT_REASONS) check(`motivo ${reason}`, embedExitReasonMessages[reason]);
    expect(embedExitReasonMessages.embeddingsExtraMissing).toContain(EMBEDDINGS_EXTRA_COMMAND);
    expect(EMBEDDINGS_EXTRA_COMMAND).toBe("uv sync --extra embeddings");
    expect(embedExitReasonMessages.modelsUnavailable.toLowerCase()).toContain("modelos indisponíveis");
  });

  it("toda falha de download tem mensagem; diskFull cita quanto falta quando se sabe", () => {
    for (const failure of DOWNLOAD_FAILURES) {
      check(`falha ${failure}`, downloadFailureMessages[failure]);
      check(`texto ${failure}`, downloadFailureText(failure, 2_500_000_000));
    }
    expect(downloadFailureText("diskFull", 2_500_000_000)).toContain("2,5 GB");
    expect(downloadFailureText("diskFull", null)).toBe(downloadFailureMessages.diskFull);
    expect(downloadFailureText("noNetwork", 10)).toBe(downloadFailureMessages.noNetwork);
    expect(downloadFailureMessages.registryUnavailable).toContain("pasta do repositório");
  });

  it("etapa de modelos: preparados diz que é o último download concluído pelo app", () => {
    expect(indexModelsMessages.done).toContain("último download concluído pelo app");
    const step = { itemsDone: 1, itemsTotal: 2 } as FirstRunStep;
    check("progresso", indexModelsProgressText(step));
    check("baixando", indexModelsCurrentText("Alibaba-NLP/gte-multilingual-base"));
    check("conferido", indexModelsVerifiedText("Alibaba-NLP/gte-multilingual-base"));
  });

  it("fases, contagens, tipos de pedido e estados de documento: todos com rótulo", () => {
    for (const phase of INDEX_PHASES) check(`fase ${phase}`, indexPhaseLabels[phase]);
    checkTable("indexCountLabels", indexCountLabels);
    expect(Object.keys(indexCountLabels).sort()).toEqual(
      ["absent", "eligible", "failed", "inProgress", "indexed", "notEligible", "outdated", "pending", "total"],
    );
    for (const kind of INDEX_REQUEST_KINDS) check(`pedido ${kind}`, indexRequestKindLabel(kind));
    for (const state of INDEX_DOCUMENT_STATES) check(`documento ${state}`, indexDocumentStateLabel(state));
    for (const reason of ["no_result", "no_page_map", "page_map_unavailable"]) {
      check(`motivo ${reason}`, indexNotEligibleReasonLabel(reason));
    }
  });

  it("valor novo da API não quebra nem some: pedido genérico e estado não reconhecido", () => {
    expect(indexRequestKindLabel("tipo_novo")).toBe("Pedido de indexação em andamento");
    expect(indexDocumentStateLabel("estado_novo")).toBe("Estado não reconhecido");
    expect(indexNotEligibleReasonLabel("motivo_novo")).toBe("");
    expect(indexNotEligibleReasonLabel(null)).toBe("");
  });

  it("frases de status são honestas: sem aptos não há fração; zero trechos é dito", () => {
    expect(indexProgressText({ indexed: 0, eligible: 0 })).toBe("Nenhum documento apto para indexar.");
    expect(indexProgressText({ indexed: 3, eligible: 10 })).toBe("3 de 10 aptos indexados");
    expect(indexProgressText({ indexed: 0, eligible: 4 })).toBe("0 de 4 aptos indexados");
    expect(indexProgressText({ indexed: 0, eligible: 0 })).not.toContain("%");
    expect(indexChunksText(0)).toBe("Nenhum trecho pesquisável.");
    expect(indexChunksText(1)).toBe("1 trecho pesquisável");
    expect(indexChunksText(12)).toBe("12 trechos pesquisáveis");
    expect(indexMessages.noneIndexed).toBe("Nenhum documento indexado.");
  });

  it("textos montados por função continuam em português", () => {
    const samples: string[] = [
      indexRequestProgressText("sample", 2, 5),
      indexProgressAnnouncement("full_load", 10, 40),
      indexModelText("modelo", "abc"),
      indexNoResponseText(null),
      indexNoResponseText(new Date("2026-12-11T12:00:00Z")),
      indexSampleProposalText(5, 40),
      indexSampleProposalText(1, 1),
      indexEstimateHeading("estimativa derivada do medido"),
      indexPageRangeText(0, 100, 250),
      indexPageRangeText(0, 0, 0),
      indexSelectedText(1),
      indexSelectedText(3),
      indexFailureWarningText(0.4, 2),
      indexFailureWarningText(0.2, 1),
      indexAutoStateText(true),
      indexAutoStateText(false),
      indexActionAnnouncement("sample", 5),
      indexActionAnnouncement("fullLoad", 1),
      indexActionAnnouncement("retry", 2),
      indexActionAnnouncement("auto", 0, true),
      formatDurationSeconds(45),
      formatDurationSeconds(200),
      formatDurationSeconds(3900),
      formatFailureRate(0.125),
    ];
    for (const [i, text] of samples.entries()) check(`amostra ${i}`, text);
  });

  it("a estimativa nunca é apresentada como garantia (FR-025)", () => {
    expect(indexEstimateHeading("estimativa derivada do medido")).toContain("estimativa, não garantia");
    expect(indexMessages.estimateNote).toBe("estimativa, não garantia");
  });

  it("formatações de duração e taxa", () => {
    expect(formatDurationSeconds(0)).toBe("0 s");
    expect(formatDurationSeconds(45.4)).toBe("45 s");
    expect(formatDurationSeconds(200)).toBe("3 min 20 s");
    expect(formatDurationSeconds(3900)).toBe("1 h 5 min");
    expect(formatFailureRate(0)).toBe("0%");
    expect(formatFailureRate(0.125)).toBe("12,5%");
  });

  it("o aviso de falta de consumidor orienta o painel e não impede quem roda o worker por fora (FR-022)", () => {
    expect(indexMessages.noConsumerBody).toContain("painel de infraestrutura");
    expect(indexMessages.noConsumerBody).toContain("fora do app");
    expect(indexMessages.indexAnyway).toBe("Indexar mesmo assim");
  });

  it("projeto arquivado explica e a opção automática antes da carga completa explica quando vale", () => {
    expect(indexMessages.archivedExplanation).toContain("arquivado");
    expect(indexMessages.autoBeforeFullLoad).toContain("carga completa");
  });
});
