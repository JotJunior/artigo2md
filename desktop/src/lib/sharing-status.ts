// Leituras puras do retrato da infraestrutura para a área "Compartilhamento": o tom do estado do túnel e o motivo de a
// infraestrutura não estar pronta (FR-004, FR-037). Nada aqui inventa estado: tudo deriva do retrato lido do núcleo.

import type { Tone } from "./infra-tones";
import { messages, runtimeMessage } from "./messages";
import type { InfraSnapshot, TunnelState, TunnelStatus } from "./types";

/** Tom do estado do túnel: "ligado" pede atenção (o acesso externo está aberto), nunca "ok" silencioso. */
export function tunnelTone(state: TunnelState): Tone {
  switch (state) {
    case "off":
      return "idle";
    case "starting":
      return "pending";
    case "on":
      return "warn";
    case "problem":
      return "bad";
  }
}

/**
 * O retrato inicial do núcleo (antes da primeira rodada do temporizador) vem com `runtime.checkedAt` vazio: nada foi
 * sondado ainda (FR-001). Ele não é uma leitura e nunca pode virar "ligado" nem "desligado" na interface.
 */
export function infraUnverified(snapshot: InfraSnapshot | null): boolean {
  return snapshot !== null && snapshot.runtime.checkedAt === "";
}

/** O túnel lido do retrato, ou `null` enquanto ainda não houve leitura (sem retrato ou retrato inicial). */
export function readTunnel(snapshot: InfraSnapshot | null): TunnelStatus | null {
  return snapshot === null || infraUnverified(snapshot) ? null : snapshot.tunnel;
}

export type InfraBlockKind = "checking" | "runtime" | "stopped" | "partial";

export interface InfraBlock {
  kind: InfraBlockKind;
  /** Motivo em português para mostrar na área. */
  text: string;
}

/**
 * Por que a infraestrutura não está pronta para o compartilhamento, ou `null` quando está. Antes da primeira leitura
 * diz que verifica, sem afirmar que está parada; sem Docker usa o motivo do runtime.
 */
export function infraBlock(snapshot: InfraSnapshot | null): InfraBlock | null {
  if (snapshot === null || infraUnverified(snapshot)) return { kind: "checking", text: messages.sharingInfraChecking };
  if (snapshot.runtime.overall !== "ready") return { kind: "runtime", text: runtimeMessage(snapshot.runtime) };
  if (snapshot.summary === "stopped") return { kind: "stopped", text: messages.sharingInfraStopped };
  if (snapshot.summary === "partial") return { kind: "partial", text: messages.sharingInfraPartial };
  return null;
}

/** A API local está saudável e o Docker pronto: a gestão de tokens e o registro de acessos podem consultá-la. */
export function apiHealthy(snapshot: InfraSnapshot | null): boolean {
  return snapshot !== null && snapshot.runtime.overall === "ready" && snapshot.services.some((item) => item.service === "api" && item.state === "healthy");
}
