// Textos em português da aba "Índice" do projeto (desktop-index, FR-016 a FR-031, FR-033, FR-035). Chaves em inglês,
// textos em português do Brasil. Tudo o que a API devolve em português (`message` de documento e de erro, `label` da
// estimativa) é mostrado como veio e nunca passa por aqui. Rótulos de estado do worker e da etapa de modelos ficam em
// `messages.ts`; erros da API, em `index-errors.ts`.

import { formatBytes, formatTime } from "./messages";
import { INDEX_DOCUMENT_STATES, type IndexCounts, type IndexPhase } from "./types";

export const indexMessages = {
  tabIndex: "Índice",
  sectionTitle: "Índice do projeto",
  refresh: "Atualizar",

  // Status honesto (FR-016, FR-017)
  noneIndexed: "Nenhum documento indexado.",
  noEligibleProgress: "Nenhum documento apto para indexar.",
  noSearchableChunks: "Nenhum trecho pesquisável.",
  modelLabel: "Modelo vigente",
  chunksLabel: "Trechos pesquisáveis",
  autoLabel: "Indexação automática",
  fullLoadConfirmedLabel: "Carga completa confirmada em",
  fullLoadNotConfirmed: "A carga completa ainda não foi confirmada.",
  loading: "Lendo o status do índice…",

  // Sem resposta (FR-018)
  noResponse: "Sem resposta",
  noResponseRecovered: "A API voltou a responder.",
  staleValuesNote: "Os números abaixo são da última leitura e podem não ser os atuais.",
  startInfra: "Inicie a infraestrutura pelo painel de infraestrutura.",

  // Projeto arquivado (FR-020)
  archived: "Projeto arquivado",
  archivedExplanation: "O projeto está arquivado: o status segue legível, mas indexar, tentar de novo e alterar a configuração estão desabilitados.",

  // Ações e motivos de ação desabilitada (FR-027)
  actionIndexSample: "Indexar amostra",
  actionIndexRest: "Indexar o restante",
  actionIndexAll: "Indexar",
  actionRetryFailed: "Tentar de novo os que falharam",
  disabledArchived: "O projeto está arquivado.",
  disabledNoEligible: "O projeto não tem documentos aptos para indexar.",
  disabledNoEligibleHint: "Os documentos não aptos precisam ser reprocessados antes.",
  disabledSampleRunning: "Há uma amostra em andamento. Aguarde o fim dela.",
  disabledFullLoadRunning: "A carga completa está em andamento. Aguarde o fim dela.",
  disabledRequestRunning: "Há um pedido de indexação em andamento. Aguarde o fim dele.",
  disabledNoFailed: "Nenhum documento falhou.",
  disabledBusy: "Enviando o pedido…",
  disabledComplete: "Todos os documentos aptos já foram indexados.",

  // Amostra (FR-023 a FR-025, FR-028)
  sampleFullLoadExplanation: "Todos os documentos aptos serão indexados, porque o projeto é pequeno.",
  sampleRunning: "Amostra em andamento: ainda não há resultado final.",
  sampleResultTitle: "Resultado da amostra",
  sampleDocuments: "Documentos da amostra",
  sampleIndexed: "Indexados",
  sampleFailed: "Com falha",
  sampleFailureRate: "Taxa de falha",
  sampleTime: "Tempo medido",
  sampleBytes: "Bytes medidos",
  sampleChunks: "Trechos medidos",
  estimateTitle: "Estimativa da carga completa",
  estimateNote: "estimativa, não garantia",
  estimateDocuments: "Documentos restantes",
  estimateTime: "Tempo estimado",
  estimateBytes: "Volume estimado",
  // A API só filtra a lista de documentos por `state` (http-index.md): a lista traz os falhos do projeto, não só os da amostra.
  failedDocumentsHeading: "Documentos com falha no índice do projeto",

  // Carga completa (FR-026, US5-6)
  confirmTitle: "Indexar o restante do projeto",
  confirmBody: "Os documentos fora da amostra só serão indexados se você confirmar agora.",
  confirmButton: "Indexar o restante",
  cancel: "Cancelar",
  sampleChanged: "A amostra mudou desde a última leitura. Confira o novo resultado e confirme de novo.",

  // Aviso sem consumidor da fila (FR-022)
  noConsumerTitle: "Não há como confirmar um consumidor da fila de indexação",
  noConsumerBody:
    "O worker de embeddings do app não está em execução e a API não informa se outro consumidor está ativo. Sem consumidor, a indexação termina com falha, que pode ser tentada de novo. Inicie o worker pelo painel de infraestrutura, ou continue se você o executa fora do app.",
  indexAnyway: "Indexar mesmo assim",

  // Lista de documentos (FR-019, FR-029)
  documentsTitle: "Documentos do índice",
  filterLabel: "Filtrar por estado",
  filterAll: "Todos os estados",
  emptyList: "Nenhum documento neste filtro.",
  previousPage: "Página anterior",
  nextPage: "Próxima página",
  attemptsLabel: "Tentativas",
  failedAtLabel: "Falhou em",
  reasonLabel: "Motivo",
  retrySelected: "Tentar de novo os selecionados",
  selectionTooLarge: "Selecione no máximo 100 documentos por pedido.",
  selectionTooLargeHint: "Para mais de 100, use a ação que tenta de novo todos os que falharam.",
  retryAll: "Tentar de novo os que falharam",
  retrySelectedNone: "Marque os documentos com falha que deseja tentar de novo.",
  selectionLabel: "Documentos selecionados para nova tentativa",
  stateColumn: "Estado",
  listError: "Não foi possível ler a lista de documentos.",
  listLoading: "Lendo a lista de documentos…",
  selectDocument: "Selecionar documento",
  unknownState: "Estado não reconhecido",

  // Opção automática (FR-030)
  autoOption: "Indexar automaticamente os documentos novos",
  autoBeforeFullLoad: "Esta escolha só passa a valer depois que a carga completa for confirmada.",
  autoSaveFailed: "Não foi possível gravar a escolha; o valor anterior foi mantido.",

  // Resultado de cada ação (FR-035e) e erros sem texto da API
  actionFailed: "Não foi possível concluir a ação do índice.",
  requestInProgress: "Pedido de indexação em andamento",
  requestDone: "Pedido de indexação concluído.",
} as const;

export const indexPhaseLabels: Record<IndexPhase, string> = {
  noEligible: "Nenhum documento apto",
  sampleReady: "Pronto para indexar a amostra",
  sampleRunning: "Amostra em andamento",
  fullLoadReady: "Amostra concluída; falta indexar o restante",
  fullLoadRunning: "Carga completa em andamento",
  complete: "Índice completo",
  archived: "Projeto arquivado",
};

export const indexCountLabels: Record<keyof IndexCounts, string> = {
  total: "Total",
  eligible: "Aptos",
  indexed: "Indexados",
  failed: "Com falha",
  pending: "Pendentes",
  inProgress: "Em andamento",
  outdated: "Desatualizados",
  notEligible: "Não aptos",
  absent: "Ausentes",
};

const REQUEST_KIND_LABELS: Record<string, string> = {
  sample: "Amostra",
  full_load: "Carga completa",
  document: "Indexação de documento",
  retry: "Nova tentativa",
  auto: "Indexação automática",
  rebuild: "Reconstrução do índice",
};

const DOCUMENT_STATE_LABELS: Record<(typeof INDEX_DOCUMENT_STATES)[number], string> = {
  indexed: "Indexado",
  failed: "Com falha",
  pending: "Pendente",
  in_progress: "Em andamento",
  outdated: "Desatualizado",
  not_eligible: "Não apto",
  absent: "Ausente",
};

const NOT_ELIGIBLE_REASON_LABELS: Record<string, string> = {
  no_result: "sem conversão concluída",
  no_page_map: "sem mapa de páginas",
  page_map_unavailable: "mapa de páginas indisponível",
};

/** Tipo do pedido em curso; valor novo da API cai em "Pedido de indexação em andamento" (tolerância a valor novo). */
export function indexRequestKindLabel(kind: string): string {
  return REQUEST_KIND_LABELS[kind] ?? indexMessages.requestInProgress;
}

export function indexRequestProgressText(kind: string, done: number, total: number): string {
  return `${indexRequestKindLabel(kind)}: ${done} de ${total}`;
}

/** Rótulo do estado de um documento; estado que a interface não conhece não é inventado nem escondido. */
export function indexDocumentStateLabel(state: string): string {
  return (DOCUMENT_STATE_LABELS as Record<string, string>)[state] ?? indexMessages.unknownState;
}

/** Motivo de um documento não apto; `reason` desconhecido vira texto vazio (a `message` da API explica). */
export function indexNotEligibleReasonLabel(reason: string | null): string {
  return reason === null ? "" : (NOT_ELIGIBLE_REASON_LABELS[reason] ?? "");
}

/** "X de Y aptos indexados"; sem aptos não há porcentagem nem fração (FR-017). */
export function indexProgressText(counts: Pick<IndexCounts, "indexed" | "eligible">): string {
  if (counts.eligible === 0) return indexMessages.noEligibleProgress;
  return `${counts.indexed} de ${counts.eligible} aptos indexados`;
}

export function indexChunksText(chunks: number): string {
  if (chunks === 0) return indexMessages.noSearchableChunks;
  return chunks === 1 ? "1 trecho pesquisável" : `${chunks} trechos pesquisáveis`;
}

export function indexModelText(name: string, revision: string): string {
  return `${name} (revisão ${revision})`;
}

export function indexNoResponseText(lastOkAt: Date | null): string {
  if (lastOkAt === null) return indexMessages.noResponse;
  return `${indexMessages.noResponse}. Última leitura às ${formatTime(lastOkAt.toISOString())}.`;
}

export function indexSampleProposalText(size: number, eligible: number): string {
  return `Será indexada uma amostra de ${size} ${size === 1 ? "documento" : "documentos"} entre ${eligible} aptos.`;
}

/** Duração legível (segundos → "45 s", "3 min 20 s", "1 h 5 min"). */
export function formatDurationSeconds(seconds: number): string {
  const total = Math.max(0, Math.round(seconds));
  if (total < 60) return `${total} s`;
  const minutes = Math.floor(total / 60);
  if (total < 3600) return `${minutes} min ${total % 60} s`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

/** Taxa de falha 0..1 → "12,5%". */
export function formatFailureRate(rate: number): string {
  return `${(rate * 100).toLocaleString("pt-BR", { maximumFractionDigits: 1 })}%`;
}

export function indexBytesText(bytes: number): string {
  return formatBytes(bytes);
}

/** Estimativa da carga completa: o `label` da API, seguido de "estimativa, não garantia" (FR-025). */
export function indexEstimateHeading(label: string): string {
  return `${label} (${indexMessages.estimateNote})`;
}

export function indexPageRangeText(offset: number, shown: number, total: number): string {
  if (total === 0 || shown === 0) return indexMessages.emptyList;
  return `Mostrando ${offset + 1} a ${offset + shown} de ${total}`;
}

export function indexSelectedText(count: number): string {
  return count === 1 ? "1 documento selecionado" : `${count} documentos selecionados`;
}

export function indexFailureWarningText(rate: number, failed: number): string {
  return `${failed} ${failed === 1 ? "documento falhou" : "documentos falharam"} na amostra (taxa de falha ${formatFailureRate(rate)}). A decisão continua sendo sua.`;
}

export function indexAutoStateText(on: boolean): string {
  return on ? "ligada" : "desligada";
}

// ---- anúncios ao leitor de tela (FR-035) ----

export function indexProgressAnnouncement(kind: string, done: number, total: number): string {
  return `${indexRequestProgressText(kind, done, total)}.`;
}

export function indexActionAnnouncement(kind: "sample" | "fullLoad" | "retry" | "auto", count: number, autoOn = false): string {
  switch (kind) {
    case "sample":
      return `Pedido de amostra enviado para ${count} ${count === 1 ? "documento" : "documentos"}.`;
    case "fullLoad":
      return `Pedido de carga completa enviado para ${count} ${count === 1 ? "documento" : "documentos"}.`;
    case "retry":
      return `Nova tentativa pedida para ${count} ${count === 1 ? "documento" : "documentos"}.`;
    case "auto":
      return `Indexação automática ${indexAutoStateText(autoOn)}.`;
  }
}
