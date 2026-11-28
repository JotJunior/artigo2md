// Textos em português da área de processamento (FR-003, Constitution III): os literais vêm de
// docs/specs/desktop-processing/spec.md (cenários e FRs). Chaves em inglês, textos em português do Brasil.
// Rótulos de status continuam em `project-status.ts` (reuso, FR-031); erros da API, em `api-errors.ts` /
// `processing-errors.ts`. A `message` recebida da API nunca passa por aqui: é exibida como texto puro.

import { REQUESTED_ENGINES } from "./processing-types";

export const processingMessages = {
  // Abas e seções (FR-005)
  tabFiles: "Arquivos",
  tabProcessing: "Processamento",
  monitorTitle: "Fila de processamento",
  historyTitle: "Histórico do documento",

  // Monitor (US1)
  refresh: "Atualizar",
  retryStream: "Tentar de novo",
  streamInterrupted: "Acompanhamento ao vivo interrompido",
  streamConnecting: "Conectando ao acompanhamento ao vivo…",
  // Projeto inexistente: reusa `messages.projectGone` (messages.ts).
  processingStalled: "O processamento está parado",
  processingStalledHint: "Confira a stack em Infraestrutura.",
  emptyQueue: "Nenhum documento em processamento",
  finishedThisSession: "Finalizados nesta sessão",
  showMore: "Mostrar mais",
  attemptLabel: "Tentativa",

  // Cancelar (US2)
  cancel: "Cancelar",

  // Histórico (US3)
  loadMore: "Carregar mais",
  openMarkdown: "Abrir Markdown",
  currentResult: "Resultado vigente",
  notProcessedYet: "Este documento ainda não foi processado",
  noAttemptsYet: "Sem tentativas ainda",
  noQuality: "Sem nota de qualidade",
  accepted: "aceita",
  notAccepted: "não aceita",

  // Tentar de novo e reprocessar (US4)
  retry: "Tentar de novo",
  reprocess: "Reprocessar…",
  reprocessWithOtherEngine: "Reprocessar com outro motor…",
  process: "Processar",
  documentStatusChanged: "O status do documento mudou.",

  // Exportação (US5)
  exportMarkdown: "Exportar Markdown (.zip)",
  exporting: "Exportando…",
  exportDone: "Exportação concluída",
  nothingToExport: "Nenhum documento convertido para exportar",
  exportReadmeNote:
    "O zip pode conter o arquivo LEIA-ME.txt, que explica os documentos que não entraram.",

  // Painel, monitor e histórico (FR-005..FR-019): rótulos de campos; nada aqui é dado da API.
  tabsLabel: "Áreas do projeto",
  documentFallbackName: "Documento nº",
  engineRequestedLabel: "Motor pedido",
  requestedAtLabel: "Pedido em",
  lastMessageLabel: "Última mensagem",
  warningsLabel: "Avisos",
  cancelling: "Cancelando…",
  cancelConfirmTitle: "Cancelar o processamento",
  cancelConfirmMessage: "O job deste documento será cancelado. Depois disso você poderá tentar de novo.",
  cancelConfirmAction: "Cancelar o job",
  cancelUnavailable: "Este documento não tem mais um job para cancelar.",
  loadingSnapshot: "Carregando os documentos do projeto…",
  timelineTitle: "Linha do tempo",
  jobsTitle: "Jobs",
  noEvents: "Nenhum evento registrado",
  noJobs: "Nenhum job registrado",
  loading: "Carregando…",
  startedAtLabel: "Início",
  finishedAtLabel: "Fim",
  errorLabel: "Erro",
  showAttempts: "Ver tentativas",
  hideAttempts: "Ocultar tentativas",
  attemptsTitle: "Tentativas",
  engineUsedLabel: "Motor usado",
  durationLabel: "Duração",
  scoreLabel: "Nota",
  tablesLabel: "Tabelas encontradas/esperadas",
  charsPerPageLabel: "Caracteres por página",
  eventsPartError: "Não foi possível carregar a linha do tempo.",
  resultPartError: "Não foi possível carregar o resultado vigente.",
  jobsPartError: "Não foi possível carregar os jobs.",
  jobDetailsError: "Não foi possível carregar as tentativas deste job.",

  // Ações sobre o documento (US4)
  engineDialogTitle: "Reprocessar com outro motor",
  engineDialogHint: "Escolha o motor do novo job. Os jobs e resultados anteriores permanecem.",
  engineDialogLabel: "Motor",
  engineDialogConfirm: "Reprocessar",
  requeued: "Novo job pedido; ele aparece no monitor.",
  requeueFailedToQueue: "A fila está fora do ar; o job ficou registrado como falho.",

  // Exportação (US5): resultado e erro
  exportSavedSize: "Tamanho do zip",

  // Erros próprios (processing-errors.ts)
  tooManyStreamsHint: 'Use "Tentar de novo" para reabrir o acompanhamento; "Atualizar" continua disponível.',
  exportInProgress: "Já há uma exportação em andamento; aguarde a conclusão.",
  exportInProgressHint: "Tente de novo daqui a pouco.",
} as const;

export type ProcessingMessageKey = keyof typeof processingMessages;

/** Rótulo de `event_type` do histórico (FR-014); valor fora da lista conhecida cai em "Outro evento" (FR-031). */
export const EVENT_TYPE_LABELS = {
  project_created: "Projeto criado",
  project_renamed: "Projeto renomeado",
  project_archived: "Projeto arquivado",
  project_unarchived: "Projeto desarquivado",
  source_added: "Fonte adicionada",
  document_added: "Documento adicionado",
  job_created: "Job criado",
  job_started: "Job iniciado",
  attempt_started: "Tentativa iniciada",
  attempt_recorded: "Tentativa registrada",
  job_succeeded: "Job concluído",
  job_failed: "Job falhou",
  job_cancelled: "Job cancelado",
} as const satisfies Record<string, string>;

export type KnownEventType = keyof typeof EVENT_TYPE_LABELS;

const UNKNOWN_EVENT_LABEL = "Outro evento";

export function isKnownEventType(value: string): value is KnownEventType {
  return Object.prototype.hasOwnProperty.call(EVENT_TYPE_LABELS, value);
}

export function eventTypeLabel(eventType: string): string {
  return isKnownEventType(eventType) ? EVENT_TYPE_LABELS[eventType] : UNKNOWN_EVENT_LABEL;
}

/**
 * Rótulo de um motor na lista de escolha. A API não informa quais motores estão instalados (L-3), então nada aqui
 * afirma ou deduz isso: só `auto` ganha um nome em português; os demais aparecem como a API os aceita.
 */
export function engineLabel(engine: string): string {
  return engine === "auto" ? "Automático (auto)" : engine;
}

/** Motores oferecidos em "Reprocessar…": exatamente os cinco aceitos pela API (FR-021, FR-025). */
export const ENGINE_CHOICES = REQUESTED_ENGINES.map((engine) => ({ value: engine, label: engineLabel(engine) }));

const dateTimeFormat = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "medium" });
const decimalFormat = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
const MISSING = "—";

/** Data da API (ISO 8601) no fuso local e no formato pt-BR (research Decision 17); ausente ou ilegível vira "—". */
export function formatDateTime(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return MISSING;
  const time = Date.parse(value);
  return Number.isNaN(time) ? MISSING : dateTimeFormat.format(new Date(time));
}

/** Duração em segundos com 1 casa decimal e vírgula pt-BR (`12,3 s`); só a exibição arredonda. */
export function formatSeconds(seconds: number): string {
  return `${decimalFormat.format(seconds)} s`;
}

/** Nota como recebida (faixa 0..100, sem mudar de escala nem arredondar): só o separador decimal vira vírgula. */
export function formatScore(score: number): string {
  return formatReceived(score);
}

/** Número como a API o enviou, só com a vírgula decimal pt-BR (tabelas, caracteres por página). */
export function formatReceived(value: number): string {
  return String(value).replace(".", ",");
}

/** Tamanho em bytes com unidade binária (KiB, MiB, GiB); abaixo de 1 KiB, bytes exatos. */
export function formatBytes(bytes: number): string {
  const units = ["KiB", "MiB", "GiB"];
  if (bytes < 1024) return `${bytes} B`;
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${decimalFormat.format(value)} ${units[unit]}`;
}

/** Aviso de teto dos finalizados: "mostrando os N mais recentes" (research Decision 17). */
export function mostRecentText(shown: number): string {
  return `mostrando os ${shown} mais recentes`;
}

/** Contagem de itens que "Mostrar mais" ainda não exibe. */
export function hiddenCountText(hidden: number): string {
  return hidden === 1 ? "1 item oculto" : `${hidden} itens ocultos`;
}

/** Abas do detalhe do projeto (Decision 15) e navegação por setas, Home e End (padrão ARIA de abas). */
export const PROJECT_TABS = [
  { id: "files", label: processingMessages.tabFiles },
  { id: "processing", label: processingMessages.tabProcessing },
] as const;
export type ProjectTab = (typeof PROJECT_TABS)[number]["id"];

/** Aba que a tecla pede a partir da atual, ou `null` quando a tecla não navega entre abas. */
export function nextTab(current: ProjectTab, key: string): ProjectTab | null {
  const index = PROJECT_TABS.findIndex((tab) => tab.id === current);
  const last = PROJECT_TABS.length - 1;
  switch (key) {
    case "ArrowRight":
      return PROJECT_TABS[index >= last ? 0 : index + 1].id;
    case "ArrowLeft":
      return PROJECT_TABS[index <= 0 ? last : index - 1].id;
    case "Home":
      return PROJECT_TABS[0].id;
    case "End":
      return PROJECT_TABS[last].id;
    default:
      return null;
  }
}

/** Tecla numa aba: setas, Home e End trocam de aba e levam o foco a ela (padrão ARIA de abas). */
export function handleTabKey(event: KeyboardEvent, current: ProjectTab, select: (tab: ProjectTab) => void): void {
  const next = nextTab(current, event.key);
  if (next === null) return;
  event.preventDefault();
  select(next);
}
