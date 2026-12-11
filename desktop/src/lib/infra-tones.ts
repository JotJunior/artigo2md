// Tom de cada bloco da infraestrutura (sem problemas, atenção, com problema, parado, pendente), usado nas abas,
// na visão geral e na barra de status. O tom escolhe um ícone de forma própria e um texto: o estado nunca
// depende só da cor (FR-042 c). Nada aqui inventa estado: tudo deriva do retrato lido do núcleo.

import type { IconName } from "./icons";
import { messages } from "./messages";
import type {
  DataDirStatus,
  EmbedWorkerState,
  FirstRunStep,
  InfraSnapshot,
  RepoStatus,
  RuntimeOverall,
  RuntimeState,
  ServiceState,
  StepState,
  WorkerPoolState,
} from "./types";

export type Tone = "ok" | "warn" | "bad" | "idle" | "pending";

export const TONE_ICONS: Record<Tone, IconName> = {
  ok: "statusOk",
  warn: "warning",
  bad: "statusFailed",
  idle: "statusIdle",
  pending: "statusPending",
};

export const toneLabels: Record<Tone, string> = {
  ok: messages.toneOk,
  warn: messages.toneWarn,
  bad: messages.toneBad,
  idle: messages.toneIdle,
  pending: messages.tonePending,
};

/** Entre vários tons, vale o mais grave; "parado" e "pendente" só aparecem quando ninguém está pior. */
const SEVERITY: Tone[] = ["ok", "idle", "pending", "warn", "bad"];

export function worstTone(tones: Tone[]): Tone {
  return tones.reduce<Tone>((worst, tone) => (SEVERITY.indexOf(tone) > SEVERITY.indexOf(worst) ? tone : worst), "ok");
}

export function serviceTone(state: ServiceState): Tone {
  switch (state) {
    case "healthy":
      return "ok";
    case "starting":
      return "warn";
    case "unhealthy":
      return "bad";
    case "stopped":
      return "idle";
  }
}

export function poolTone(state: WorkerPoolState): Tone {
  switch (state) {
    case "running":
      return "ok";
    case "starting":
    case "stopping":
      return "warn";
    case "crashed":
    case "orphanFound":
      return "bad";
    case "stopped":
      return "idle";
  }
}

/** Worker de embeddings: mesmo critério do pool; o tom nunca entra no indicador resumido (FR-001). */
export function embedWorkerTone(state: EmbedWorkerState): Tone {
  switch (state) {
    case "running":
    case "adopted":
      return "ok";
    case "starting":
    case "stopping":
      return "warn";
    case "crashed":
    case "orphanFound":
      return "bad";
    case "stopped":
      return "idle";
  }
}

export function runtimeTone(overall: RuntimeOverall): Tone {
  if (overall === "ready") return "ok";
  return overall === "stopped" ? "warn" : "bad";
}

export function runtimeEntryTone(state: RuntimeState): Tone {
  return state === "running" ? "ok" : state === "stopped" ? "warn" : "idle";
}

export function repoTone(status: RepoStatus): Tone {
  return status === "ok" ? "ok" : "bad";
}

export function dataDirTone(status: DataDirStatus): Tone {
  return status === "ok" ? "ok" : "bad";
}

export function stepTone(state: StepState): Tone {
  switch (state) {
    case "done":
      return "ok";
    case "downloading":
      return "warn";
    case "failed":
      return "bad";
    case "pending":
      return "pending";
  }
}

export function firstRunTone(steps: FirstRunStep[]): Tone {
  return worstTone(steps.map((step) => stepTone(step.state)));
}

/** Serviços como um bloco: o pior entre eles; o consumidor de eventos desconectado pede atenção. */
export function servicesTone(snapshot: InfraSnapshot): Tone {
  const tones = snapshot.services.map((service) => serviceTone(service.state));
  if (snapshot.consumerConnected === false) tones.push("warn");
  return worstTone(tones);
}

export function foldersTone(snapshot: InfraSnapshot): Tone {
  return worstTone([repoTone(snapshot.repo.status), dataDirTone(snapshot.dataDir.status)]);
}
