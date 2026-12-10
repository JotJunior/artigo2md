// Regras de entrada do formulário de emissão de token (feature desktop-sharing, tarefa 6.1; FR-018, FR-019, FR-023).
// Funções puras: nada aqui fala com a rede nem guarda estado. O teto é tratado SEMPRE como texto (nunca vira número,
// FR-023); os limites superiores de validade e de teto não existem aqui, a recusa da API os define (FR-019).

/** Limites do rótulo do contrato (`gateway-local-http.md`, "Códigos de erro"; espelho de `LABEL_MAX_CHARS` do núcleo). */
export const LABEL_MIN_CHARS = 1;
export const LABEL_MAX_CHARS = 200;

/** Campos do formulário, na ordem em que aparecem. */
export const ISSUE_FIELDS = ["label", "projectIds", "expiresAt", "costCapUsd"] as const;
export type IssueField = (typeof ISSUE_FIELDS)[number];

/** Nome do campo no corpo da API (`gateway-local-http.md`, `POST /v1/gateway/tokens`) para o campo do formulário. */
export const API_FIELD_TO_FORM: Readonly<Record<string, IssueField>> = {
  label: "label",
  project_ids: "projectIds",
  expires_at: "expiresAt",
  cost_cap_usd: "costCapUsd",
};

export type LabelProblem = "empty" | "length" | "control";

export type LabelCheck = { ok: true; value: string } | { ok: false; problem: LabelProblem };

/** Rótulo aparado de 1 a 200 caracteres (pontos de código), sem caractere de controle. */
export function checkLabel(raw: string): LabelCheck {
  const value = raw.trim();
  const length = Array.from(value).length;
  if (length < LABEL_MIN_CHARS) return { ok: false, problem: "empty" };
  if (length > LABEL_MAX_CHARS) return { ok: false, problem: "length" };
  // eslint-disable-next-line no-control-regex
  if (/[\u0000-\u001f\u007f-\u009f]/.test(value)) return { ok: false, problem: "control" };
  return { ok: true, value };
}

export type CostCapProblem = "empty" | "format" | "thousands" | "zero";

export type CostCapCheck = { ok: true; value: string } | { ok: false; problem: CostCapProblem };

/**
 * Teto digitado em pt-BR ou com ponto: dígitos, separador decimal opcional (vírgula ou ponto) e 1 a 6 casas depois
 * dele, sem milhar. A vírgula vira ponto COMO TEXTO (sem passar por número, para não perder casas nem inventar
 * dígitos). O formato enviado é o do contrato: ao menos um dígito antes do ponto, sem sinal, expoente nem espaço.
 */
export function checkCostCap(raw: string): CostCapCheck {
  const text = raw.trim();
  if (text === "") return { ok: false, problem: "empty" };
  const commas = (text.match(/,/g) ?? []).length;
  const dots = (text.match(/\./g) ?? []).length;
  // Mais de um separador (ou os dois juntos) é o jeito de escrever milhar ("1.000,50"): recusado, não adivinhado.
  if (commas + dots > 1) return { ok: false, problem: "thousands" };
  if (!/^\d+(?:[.,]\d{1,6})?$/.test(text)) return { ok: false, problem: "format" };
  const value = text.replace(",", ".");
  if (!/[1-9]/.test(value)) return { ok: false, problem: "zero" };
  return { ok: true, value };
}

export type ExpiryProblem = "empty" | "invalid" | "past";

export type ExpiryCheck = { ok: true; value: string } | { ok: false; problem: ExpiryProblem };

function pad(value: number, width = 2): string {
  return String(Math.abs(value)).padStart(width, "0");
}

/** Deslocamento do fuso de uma data em `+HH:MM` ou `-HH:MM` (positivo a leste de UTC). */
export function formatUtcOffset(date: Date): string {
  const east = -date.getTimezoneOffset();
  const sign = east >= 0 ? "+" : "-";
  return `${sign}${pad(Math.trunc(east / 60))}:${pad(east % 60)}`;
}

const LOCAL_INPUT = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/;

/**
 * Valor de `<input type="datetime-local">` (data e hora NO FUSO LOCAL do sistema) para ISO-8601 com o deslocamento
 * desse fuso (`2026-12-31T18:00:00-03:00`). Recusa data inexistente (inclusive hora que não existe na troca de
 * horário de verão) e instante que não está no futuro.
 */
export function checkExpiry(raw: string, now: Date): ExpiryCheck {
  const text = raw.trim();
  if (text === "") return { ok: false, problem: "empty" };
  const match = LOCAL_INPUT.exec(text);
  if (match === null) return { ok: false, problem: "invalid" };
  const [year, month, day, hour, minute] = match.slice(1).map(Number) as [number, number, number, number, number];
  const instant = new Date(year, month - 1, day, hour, minute, 0, 0);
  const sameParts =
    instant.getFullYear() === year &&
    instant.getMonth() === month - 1 &&
    instant.getDate() === day &&
    instant.getHours() === hour &&
    instant.getMinutes() === minute;
  if (!sameParts) return { ok: false, problem: "invalid" };
  if (instant.getTime() <= now.getTime()) return { ok: false, problem: "past" };
  return { ok: true, value: `${match[1]}-${match[2]}-${match[3]}T${match[4]}:${match[5]}:00${formatUtcOffset(instant)}` };
}

/** Fuso mostrado no formulário: nome da zona do sistema (quando houver) e o deslocamento de agora. */
export function timeZoneNote(now: Date): string {
  let zone = "";
  try {
    zone = Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";
  } catch {
    zone = "";
  }
  const offset = formatUtcOffset(now);
  return zone === "" ? `UTC${offset}` : `${zone} (UTC${offset})`;
}

/** Projetos liberados sem repetição, na ordem em que foram marcados. */
export function uniqueProjectIds(ids: readonly number[]): number[] {
  return Array.from(new Set(ids));
}

/** Nome do campo citado pela mensagem da API (`O campo <nome> ...`, só o nome, nunca o valor); `null` se não cita. */
export function apiFieldFromMessage(message: string): IssueField | null {
  const match = /^O campo ([a-z_]+)\b/.exec(message.trim());
  if (match === null) return null;
  const name = match[1]!;
  return Object.hasOwn(API_FIELD_TO_FORM, name) ? (API_FIELD_TO_FORM[name] as IssueField) : null;
}
