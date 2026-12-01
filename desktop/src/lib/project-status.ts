// Status de documento da API → rótulo em português e marca visual que não depende só de cor (FR-006, SC-007).

import type { IconName } from "./icons";
import { messages } from "./messages";

export const DOCUMENT_STATUSES = ["not_processed", "pending", "running", "succeeded", "failed", "cancelled"] as const;
export type KnownDocumentStatus = (typeof DOCUMENT_STATUSES)[number];

export interface StatusDisplay {
  label: string;
  /** Marca textual curta (glifo), distinta por status. */
  mark: string;
  /** Ícone de forma própria por status: o desenho basta sem a cor. */
  icon: IconName;
  /** Sufixo de classe CSS para a cor; a marca e o rótulo bastam sem a cor. */
  tone: "neutral" | "info" | "success" | "danger" | "muted";
}

const KNOWN: Record<KnownDocumentStatus, StatusDisplay> = {
  not_processed: { label: messages.statusNotProcessed, mark: "○", icon: "statusIdle", tone: "neutral" },
  pending: { label: messages.statusPending, mark: "…", icon: "statusPending", tone: "info" },
  running: { label: messages.statusRunning, mark: "▶", icon: "statusRunning", tone: "info" },
  succeeded: { label: messages.statusSucceeded, mark: "✓", icon: "statusOk", tone: "success" },
  failed: { label: messages.statusFailed, mark: "✗", icon: "statusFailed", tone: "danger" },
  cancelled: { label: messages.statusCancelled, mark: "⊘", icon: "statusCancelled", tone: "muted" },
};

const UNKNOWN: StatusDisplay = { label: messages.statusUnknown, mark: "?", icon: "statusUnknown", tone: "neutral" };

export function isKnownStatus(value: string): value is KnownDocumentStatus {
  return (DOCUMENT_STATUSES as readonly string[]).includes(value);
}

/** Valor desconhecido nunca quebra a árvore: vira "Status desconhecido" (FR-023). */
export function statusDisplay(status: string | undefined): StatusDisplay {
  return status !== undefined && isKnownStatus(status) ? KNOWN[status] : UNKNOWN;
}
