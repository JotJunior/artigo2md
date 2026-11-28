// Status de documento da API → rótulo em português e marca visual que não depende só de cor (FR-006, SC-007).

import { messages } from "./messages";

export const DOCUMENT_STATUSES = ["not_processed", "pending", "running", "succeeded", "failed", "cancelled"] as const;
export type KnownDocumentStatus = (typeof DOCUMENT_STATUSES)[number];

export interface StatusDisplay {
  label: string;
  /** Marca textual curta (glifo), distinta por status. */
  mark: string;
  /** Sufixo de classe CSS para a cor; a marca e o rótulo bastam sem a cor. */
  tone: "neutral" | "info" | "success" | "danger" | "muted";
}

const KNOWN: Record<KnownDocumentStatus, StatusDisplay> = {
  not_processed: { label: messages.statusNotProcessed, mark: "○", tone: "neutral" },
  pending: { label: messages.statusPending, mark: "…", tone: "info" },
  running: { label: messages.statusRunning, mark: "▶", tone: "info" },
  succeeded: { label: messages.statusSucceeded, mark: "✓", tone: "success" },
  failed: { label: messages.statusFailed, mark: "✗", tone: "danger" },
  cancelled: { label: messages.statusCancelled, mark: "⊘", tone: "muted" },
};

const UNKNOWN: StatusDisplay = { label: messages.statusUnknown, mark: "?", tone: "neutral" };

export function isKnownStatus(value: string): value is KnownDocumentStatus {
  return (DOCUMENT_STATUSES as readonly string[]).includes(value);
}

/** Valor desconhecido nunca quebra a árvore: vira "Status desconhecido" (FR-023). */
export function statusDisplay(status: string | undefined): StatusDisplay {
  return status !== undefined && isKnownStatus(status) ? KNOWN[status] : UNKNOWN;
}
