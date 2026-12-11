// Anúncios ao leitor de tela das mudanças dinâmicas da infraestrutura desta feature (desktop-index, FR-035,
// política da tarefa 1.2): estado do worker de embeddings e passos do download dos modelos de indexação.
// Função pura: compara dois retratos e devolve o texto em português; quem decide a região ao vivo é o componente.
// Estado e passos vão à região educada; falhas vão à região de alerta. Nada é anunciado na primeira leitura
// (o estado já existente não é "mudança") nem a cada leitura periódica sem mudança.

import {
  downloadFailureText,
  embedExitReasonMessages,
  embedWorkerAnnouncement,
  indexModelsCurrentText,
  indexModelsMessages,
  indexModelsVerifiedText,
} from "./messages";
import type { FirstRunStep, InfraSnapshot } from "./types";

export interface InfraAnnouncements {
  /** Região educada (`role="status"`, `aria-live="polite"`). */
  polite: string[];
  /** Região de alerta (`role="alert"`): falhas. */
  alert: string[];
}

/** Quanto falta de disco, quando o resultado da operação de modelos de indexação o traz (FR-015). */
export function indexModelsShortfall(snapshot: InfraSnapshot | null): number | null {
  const finished = snapshot?.operations.find((operation) => operation.kind === "prepareIndexModels" && operation.result !== null);
  return finished?.result?.shortfallBytes ?? null;
}

/** Texto da falha de um passo de download, com o quanto falta de disco quando a operação o informa. */
export function stepFailureText(step: FirstRunStep, snapshot: InfraSnapshot | null): string | null {
  if (step.failure === null) return null;
  const shortfall = step.step === "indexModels" ? indexModelsShortfall(snapshot) : null;
  return downloadFailureText(step.failure, shortfall);
}

function indexStep(snapshot: InfraSnapshot): FirstRunStep | undefined {
  return snapshot.firstRun.find((step) => step.step === "indexModels");
}

export function infraAnnouncements(previous: InfraSnapshot | null, next: InfraSnapshot): InfraAnnouncements {
  const result: InfraAnnouncements = { polite: [], alert: [] };
  if (previous === null) return result;

  // (a) Estado do worker de embeddings: falha em região de alerta, o resto em região educada.
  const before = previous.embedWorker.state;
  const after = next.embedWorker.state;
  if (before !== after) {
    if (after === "crashed") {
      const reason = next.embedWorker.exitReason;
      const detail = reason !== null ? ` ${embedExitReasonMessages[reason]}` : "";
      result.alert.push(`${embedWorkerAnnouncement(after)}${detail}`);
    } else {
      result.polite.push(embedWorkerAnnouncement(after));
    }
  }

  // (d) Passos do download dos modelos de indexação: modelo em download, conferido, concluído, falhou.
  const was = indexStep(previous);
  const now = indexStep(next);
  if (now !== undefined) {
    if (now.state === "downloading" && now.currentModel !== undefined && now.currentModel !== was?.currentModel) {
      result.polite.push(indexModelsCurrentText(now.currentModel));
    }
    const seen = new Set(was?.verifiedModels ?? []);
    for (const model of now.verifiedModels ?? []) {
      if (!seen.has(model)) result.polite.push(indexModelsVerifiedText(model));
    }
    if (now.state === "done" && was !== undefined && was.state !== "done") {
      result.polite.push(indexModelsMessages.announceDone);
    }
    if (now.state === "failed" && was?.state !== "failed") {
      const reason = stepFailureText(now, next);
      result.alert.push(reason !== null ? `${indexModelsMessages.announceFailed} ${reason}` : indexModelsMessages.announceFailed);
    }
  }
  return result;
}
