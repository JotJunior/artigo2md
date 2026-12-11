// Ação principal única da aba "Índice" (desktop-index, FR-027, FR-022; US4): reflete a fase do índice e vem
// desabilitada, com a explicação em português, quando a API a recusaria. Lógica pura sobre campos da API; nenhuma
// contagem é recalculada. O aviso "Indexar mesmo assim" (FR-022) depende só do estado do worker de embeddings do app.

import { deriveIndexPhase, type SampleState } from "./index.svelte";
import { indexMessages } from "./index-messages";
import type { EmbedWorkerState, IndexPhase, IndexStatus } from "./types";

export type MainActionKind = "sample" | "rest" | "retry";

export interface MainAction {
  kind: MainActionKind;
  label: string;
  /** Texto em português de por que a ação está desabilitada; `null` quando disponível. */
  disabledReason: string | null;
}

export interface MainActionInput {
  archived: boolean;
  status: IndexStatus | null;
  sample: SampleState;
  /** Há outra ação em voo neste painel. */
  busy: boolean;
}

/** Fase sem o filtro de arquivado: a ação continua sendo a da fase, só que desabilitada. */
function underlyingPhase(input: MainActionInput): IndexPhase {
  return deriveIndexPhase({ archived: false, status: input.status, sample: input.sample });
}

export function mainAction(input: MainActionInput): MainAction {
  const phase = underlyingPhase(input);
  let kind: MainActionKind = "sample";
  let label: string = indexMessages.actionIndexSample;
  if (phase === "fullLoadReady" || phase === "fullLoadRunning") {
    kind = "rest";
    label = indexMessages.actionIndexRest;
  } else if (phase === "complete") {
    // Índice completo: o que sobra de ação é tentar de novo os que falharam (US6).
    kind = "retry";
    label = indexMessages.actionRetryFailed;
  }
  return { kind, label, disabledReason: disabledReason(input, phase, kind) };
}

function disabledReason(input: MainActionInput, phase: IndexPhase, kind: MainActionKind): string | null {
  const { status } = input;
  if (input.archived) return indexMessages.disabledArchived;
  if (status === null) return indexMessages.loading;
  if (input.busy) return indexMessages.disabledBusy;
  if (phase === "noEligible") {
    return status.counts.notEligible > 0
      ? `${indexMessages.disabledNoEligible} ${indexMessages.disabledNoEligibleHint}`
      : indexMessages.disabledNoEligible;
  }
  if (phase === "sampleRunning") return indexMessages.disabledSampleRunning;
  if (phase === "fullLoadRunning") return indexMessages.disabledFullLoadRunning;
  // Pedido de outro tipo em curso (nova tentativa, indexação automática, documento): a API recusaria outro.
  if (status.currentRequest !== null) return indexMessages.disabledRequestRunning;
  if (kind === "retry" && status.counts.failed === 0) return noFailedReason(status);
  return null;
}

/**
 * Sem falhos, a frase de índice completo só vale quando os números da API a sustentam: nada pendente, desatualizado nem
 * em andamento (invariante de `http-index.md`: `eligible = indexed + failed + pending + in_progress + outdated`).
 * Com documentos novos ou desatualizados depois da carga completa, o motivo diz só o que é verdade (FR-017).
 */
function noFailedReason(status: IndexStatus): string {
  const { pending, outdated, inProgress } = status.counts;
  return pending === 0 && outdated === 0 && inProgress === 0 ? indexMessages.disabledComplete : indexMessages.disabledNoFailed;
}

/**
 * O aviso "Indexar mesmo assim" deve aparecer? Só `running` (iniciado pelo app) e `adopted` (processo do app adotado)
 * seguem sem aviso; qualquer outro estado, ou retrato indisponível (`null`), avisa (FR-022).
 */
export function workerNeedsWarning(state: EmbedWorkerState | null): boolean {
  return state !== "running" && state !== "adopted";
}
