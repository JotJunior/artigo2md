// Anúncios ao leitor de tela da aba "Índice" (desktop-index, FR-035 b/c/e, política da tarefa 1.2 `[PROPOSTA]`): o
// progresso lido por consulta NÃO é reanunciado a cada ciclo de 2 s. Região educada recebe texto só em mudança de estado
// do pedido (começou, terminou), em marcos de 25% e na conclusão, com intervalo mínimo de 10 s entre anúncios de
// progresso; "sem resposta" e retomada entram na mesma região; erros de ação e de leitura sem valor anterior vão à região
// de alerta. Função pura: recebe a memória do ciclo anterior e devolve a nova; quem decide a região é o componente.

import { indexMessages, indexProgressAnnouncement } from "./index-messages";
import type { IndexStatus } from "./types";

/** Marcos de progresso (25%, 50%, 75%) e intervalo mínimo entre anúncios de progresso: parâmetros de desenho `[PROPOSTA]`. */
export const PROGRESS_MILESTONE_STEP = 0.25;
export const PROGRESS_MIN_INTERVAL_MS = 10_000;

export interface IndexAnnounceMemory {
  /** Alguma leitura já terminou (com valor ou com erro): a primeira não é "mudança" e não é anunciada. */
  seen: boolean;
  requestId: number | null;
  requestKind: string | null;
  /** Último marco já anunciado do pedido corrente (0 = nenhum; 1 = 25%, 2 = 50%, 3 = 75%). */
  milestone: number;
  lastProgressAt: number | null;
  noResponse: boolean;
  error: string | null;
}

export interface IndexAnnounceInput {
  status: IndexStatus | null;
  noResponse: boolean;
  error: string | null;
  /** Relógio em milissegundos (injetável para teste). */
  now: number;
}

export interface IndexAnnouncements {
  polite: string[];
  alert: string[];
  memory: IndexAnnounceMemory;
}

export function initialAnnounceMemory(): IndexAnnounceMemory {
  return { seen: false, requestId: null, requestKind: null, milestone: 0, lastProgressAt: null, noResponse: false, error: null };
}

/** Marco de 25% atingido por `done` sobre `total` (só abaixo de 100%: a conclusão tem anúncio próprio). */
function milestoneOf(done: number, total: number): number {
  if (total <= 0 || done >= total) return 0;
  return Math.floor(done / total / PROGRESS_MILESTONE_STEP);
}

export function indexAnnouncements(memory: IndexAnnounceMemory, input: IndexAnnounceInput): IndexAnnouncements {
  const polite: string[] = [];
  const alert: string[] = [];
  const { status, noResponse, error, now } = input;
  const next: IndexAnnounceMemory = { ...memory };
  const request = status?.currentRequest ?? null;
  const first = !memory.seen;

  // (c) "sem resposta" e retomada: só com um valor anterior que deixou de ser atual; sem valor, o erro vai ao alerta.
  const hasValue = status !== null;
  if (!first && hasValue && noResponse !== memory.noResponse) {
    polite.push(noResponse ? indexMessages.noResponse : indexMessages.noResponseRecovered);
  }
  next.noResponse = noResponse;

  // (b) Estado e progresso do pedido de indexação: só com leitura atual (nada de anúncio sobre valor velho).
  if (status !== null && !noResponse) {
    if (request === null) {
      if (!first && memory.requestId !== null) polite.push(indexMessages.requestDone);
      next.requestId = null;
      next.requestKind = null;
      next.milestone = 0;
      next.lastProgressAt = null;
    } else if (request.id !== memory.requestId) {
      if (!first && memory.requestId !== null) polite.push(indexMessages.requestDone);
      if (!first) polite.push(indexProgressAnnouncement(request.kind, request.done, request.total));
      next.requestId = request.id;
      next.requestKind = request.kind;
      next.milestone = milestoneOf(request.done, request.total);
      next.lastProgressAt = now;
    } else {
      const milestone = milestoneOf(request.done, request.total);
      const interval = memory.lastProgressAt === null ? Infinity : now - memory.lastProgressAt;
      if (milestone > memory.milestone && interval >= PROGRESS_MIN_INTERVAL_MS) {
        polite.push(indexProgressAnnouncement(request.kind, request.done, request.total));
        next.milestone = milestone;
        next.lastProgressAt = now;
      }
    }
  }

  // (e) Erros: ação recusada ou leitura sem valor anterior vão à região de alerta; erro de leitura com valor anterior é
  // "sem resposta" (acima), na região educada.
  const shownAsNoResponse = noResponse && hasValue;
  if (error !== null && error !== memory.error && !shownAsNoResponse) alert.push(error);
  next.error = error;

  // "Lida" = alguma leitura terminou (com valor ou com erro); o estado de carregando ainda não é uma leitura.
  next.seen = memory.seen || status !== null || error !== null;
  return { polite, alert, memory: next };
}
