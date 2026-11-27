// Catálogo único de textos da interface (FR-003, Princípio III). Chaves em inglês, textos em
// português do Brasil. Os textos literais da spec e as decisões de desenho estão em
// docs/specs/desktop-shell/data-model.md (§Catálogo de mensagens).

import type { Appearance, ErrorCode, FontSize, ImageStatus, Warning } from "./types";

export const messages = {
  // Navegação e ações
  navFiles: "Arquivos",
  navSettings: "Configurações",
  openFolder: "Abrir pasta…",
  reload: "Recarregar",
  restoreDefaults: "Restaurar padrões",
  collapseSidebar: "Recolher barra lateral",
  expandSidebar: "Expandir barra lateral",
  resizeSidebar: "Ajustar largura da barra lateral",
  expandFolder: "Expandir pasta",
  collapseFolder: "Recolher pasta",
  dismiss: "Fechar aviso",
  sidebarLabel: "Barra lateral",
  fileTreeLabel: "Árvore de arquivos",
  viewerLabel: "Visualizador de documento",

  // Avisos e erros com texto literal da spec
  lastFolderUnavailable: "A última pasta aberta não está mais disponível",
  permissionDenied: "Sem permissão para ler esta pasta",
  unsupportedFile: "Este tipo de arquivo não pode ser visualizado",
  imageNotFound: "Imagem não encontrada",
  imageRemoteBlocked: "Imagem remota bloqueada",
  imageOutsideFolder: "Imagem fora da pasta aberta",
  imageUnsupportedFormat: "Formato de imagem não suportado",
  fileNotFound: "Arquivo não encontrado",
  linkOutsideFolder: "Link fora da pasta aberta",
  largeFile: "Arquivo grande: a renderização pode demorar",
  notText: "Não foi possível ler este arquivo como texto",
  settingsReset: "Não foi possível ler as configurações salvas; os padrões foram restaurados",

  // Erros sem texto literal na spec (decisões de projeto, tarefa 2.1.1)
  fileTooLarge: "Arquivo grande demais para ser aberto (limite de 50 MB)",
  imageTooLarge: "Imagem grande demais para ser exibida (limite de 20 MB)",
  invalidSettings: "Configuração inválida; nenhuma alteração foi salva",
  invalidPort: "Porta inválida: informe um número inteiro de 1 a 65535; nenhuma alteração foi salva",
  invalidDataDir:
    "Pasta de dados não aceita: escolha uma pasta que permita gravação, que não seja a raiz do disco nem a sua pasta pessoal; a configuração anterior foi mantida",
  ioError: "Não foi possível concluir a operação por um erro de leitura ou gravação",
  imageReadError: "Não foi possível ler a imagem",
  folderUnavailable: "A pasta não está disponível",
  renderError: "Não foi possível renderizar este documento; ele é mostrado como texto",
  // Rótulo do detalhe técnico mostrado junto do aviso acima, para diagnóstico (tarefa 9.1.2)
  technicalDetail: "Detalhe técnico",

  // Estados de interface (tarefas 2.1.2 e 2.1.3)
  noFolderOpen: "Nenhuma pasta aberta",
  emptyFolder: "Esta pasta não tem arquivos visíveis",
  noFileSelected: "Selecione um arquivo Markdown na árvore para visualizá-lo",
  loadingTree: "Carregando…",
  loadingDocument: "Carregando documento…",
  loadingImage: "Carregando imagem…",

  // Rótulos de controle (tarefa 2.1.4)
  appearanceLabel: "Aparência",
  appearanceSystem: "Seguir o sistema",
  appearanceLight: "Claro",
  appearanceDark: "Escuro",
  fontSizeLabel: "Tamanho do texto",
  fontSizeSmall: "Pequeno",
  fontSizeMedium: "Médio",
  fontSizeLarge: "Grande",
  symlinkBadge: "Atalho",
  symlinkNotFollowed: "Atalho não expandido",
  externalLinkInactive: "Links externos estão desativados",

  // ---- desktop-projects (tarefa 6.1.3) ----
  navProjects: "Projetos",
  projectsTitle: "Projetos",
  projectsLabel: "Lista de projetos",
  loadingProjects: "Carregando projetos…",
  loadingProjectFiles: "Carregando arquivos…",
  openingResult: "Abrindo resultado…",
  noProjects: "Nenhum projeto ainda. Crie o primeiro para começar.",
  newProject: "Novo projeto",
  projectNameLabel: "Nome do projeto",
  create: "Criar",
  cancel: "Cancelar",
  rename: "Renomear",
  save: "Salvar",
  archive: "Arquivar",
  unarchive: "Desarquivar",
  open: "Abrir",
  back: "Voltar para os projetos",
  refresh: "Atualizar",
  showArchived: "Mostrar arquivados",
  archivedMark: "Arquivado",
  archivedProjectNote: "Projeto arquivado: somente leitura.",
  nameRequired: "Informe um nome para o projeto.",
  apiRetry: "Tentar de novo",
  apiUnavailableHint: "Confira se a stack está no ar e a porta em Configurações.",
  projectGone: "O projeto não existe mais.",
  archiveTitle: "Arquivar projeto",
  archiveWarning: "Os processamentos que ainda não terminaram serão cancelados. Deseja arquivar este projeto?",
  confirm: "Confirmar",
  close: "Fechar",
  projectsNotFinishedCancelled: "processamentos cancelados",
  addFolder: "Adicionar pasta…",
  addFile: "Adicionar arquivo…",
  refreshFolder: "Atualizar pasta",
  copiedSourceNoRefresh: "Pasta copiada: não é possível atualizar a partir do original.",
  projectEmpty: "Este projeto ainda não tem pastas nem arquivos. Use “Adicionar pasta…” ou “Adicionar arquivo…”.",
  projectEmptyArchived: "Este projeto arquivado não tem pastas nem arquivos.",
  modeTitle: "Como adicionar?",
  modeInPlace: "Indicar no lugar",
  modeCopied: "Copiar para o projeto",
  modeInPlaceHint: "O arquivo continua onde está; o projeto só guarda a indicação.",
  modeCopiedHint: "Uma cópia vai para a pasta de dados e o original não é alterado.",
  selectionItems: "Itens escolhidos",
  selectionIgnored: "Ignorados (não são pasta nem PDF)",
  operationReport: "Resultado da operação",
  operationRunning: "Operação em andamento",
  progressListing: "Listando arquivos",
  progressCopying: "Copiando",
  progressRegistering: "Registrando",
  reportCreated: "novos",
  reportExisting: "já estavam no projeto",
  reportRejected: "recusados pela API",
  reportIgnored: "ignorados",
  reportNonUtf8: "com nome ilegível (não UTF-8) ignorados",
  reportSymlinks: "atalhos ignorados",
  reportInaccessible: "sem permissão de leitura",
  reportCopyFailures: "falhas de cópia",
  reportNoPdf: "Nenhum PDF encontrado nesta pasta.",
  reportNotRegistered: "Não foi registrada.",
  cancelOperation: "Cancelar operação",
  cancelling: "Cancelando…",
  reportCancelled:
    "Operação cancelada. O que já estava registrado antes do pedido continua no projeto; o item em andamento e os seguintes não foram registrados.",
  reportCancelledItem: "Cancelada: nada deste item foi registrado.",
  reportCopiedUnregistered: "As cópias feitas ficaram na pasta de dados sem registro.",
  copyReasonPermissionDenied: "sem permissão",
  copyReasonNoSpace: "sem espaço em disco",
  copyReasonNotFound: "arquivo não encontrado",
  copyReasonOutsideFolder: "fora da pasta escolhida",
  copyReasonIo: "erro de leitura ou gravação",
  dataDirNeeded: "Para copiar é preciso escolher a pasta de dados em Configurações.",
  goToSettings: "Ir para Configurações",
  registerCopyFailedHint: "As cópias ficaram na pasta de dados sem registro; confira a pasta em Configurações.",
  dropZoneActive: "Solte aqui para adicionar ao projeto",
  dropUnavailable:
    "Soltar arquivos só funciona com um projeto ativo aberto. Nada foi registrado.",
  dropBusy: "Há uma operação em andamento. Nada foi registrado; solte de novo quando ela terminar.",
  process: "Processar",
  processing: "Processando…",
  nothingToProcess: "Não há documentos para processar",
  processEnqueued: "enfileirados",
  processSkipped: "ignorados pela API",
  processFailed: "com falha",
  processManySkipped: "e mais",
  processDocumentJob: "Status do job",
  processDocumentFailedToQueue: "O job ficou registrado como falho e pode ser enfileirado de novo.",
  noResultYet: "Ainda não há resultado para este documento.",
  currentStatus: "Status atual",
  noSelection: "Selecione um documento do projeto para ver o resultado.",
  imageUnavailableInProject: "Imagem não disponível para resultados de projetos",
  fileMissingOnDisk: "Arquivo não encontrado no disco",
  unknownKind: "Tipo desconhecido",
  unknownMode: "Modo desconhecido",
  kindFolder: "pasta",
  kindFile: "arquivo",
  modeInPlaceLabel: "no lugar",
  modeCopiedLabel: "copiada",
  projectTreeLabel: "Árvore do projeto",
  statusUnknown: "Status desconhecido",
  statusNotProcessed: "Não processado",
  statusPending: "Na fila",
  statusRunning: "Processando",
  statusSucceeded: "Concluído",
  statusFailed: "Falhou",
  statusCancelled: "Cancelado",
  apiGenericError: "Não foi possível concluir a operação nos serviços locais.",
  apiOriginNotAllowed: "O aplicativo não foi aceito pela API.",
  apiNoResult: "Ainda não há resultado.",
  apiPathNotAllowed: "Arquivo não encontrado.",

  // Configurações (tarefa 6.3.1)
  apiPortLabel: "Porta da API local",
  apiPortHint: "Número de 1 a 65535 (padrão 8778).",
  savePort: "Salvar porta",
  dataDirLabel: "Pasta de dados",
  dataDirNone: "Nenhuma pasta de dados escolhida.",
  pickDataDir: "Escolher pasta de dados…",
  dataDirGone: "A pasta de dados deixou de existir ou não está acessível; escolha-a de novo.",
} as const;

/** Texto de `apiUnavailable`: cita a porta em uso quando conhecida (project-api-usage.md). */
export function apiUnavailableAt(port?: number): string {
  const where = port !== undefined ? ` em 127.0.0.1:${port}` : "";
  return `Os serviços locais não estão acessíveis${where}. ${messages.apiUnavailableHint}`;
}

/** Progresso de uma operação de adicionar: "Copiando: 3 de 10"; sem total (listagem), só a contagem. */
export function progressText(phase: "listing" | "copying" | "registering", done: number, total: number | null): string {
  const label =
    phase === "listing" ? messages.progressListing : phase === "copying" ? messages.progressCopying : messages.progressRegistering;
  return total === null ? `${label}: ${done}` : `${label}: ${done} de ${total}`;
}

export type MessageKey = keyof typeof messages;

export function t(key: MessageKey): string {
  return messages[key];
}

/** Contexto em que o erro ocorreu: muda o texto de `notFound`, `outsideFolder` e `tooLarge`. */
export type ErrorContext = "folder" | "document" | "image" | "link" | "settings";

/** Texto em português para um código de erro (contracts/commands.md §Erros). */
export function errorMessage(code: ErrorCode, context: ErrorContext = "document"): string {
  switch (code) {
    case "noFolderOpen":
      return messages.noFolderOpen;
    case "folderUnavailable":
      return context === "folder" ? messages.folderUnavailable : messages.lastFolderUnavailable;
    case "permissionDenied":
      return messages.permissionDenied;
    case "notFound":
      return context === "image" ? messages.imageNotFound : messages.fileNotFound;
    case "outsideFolder":
      return context === "image" ? messages.imageOutsideFolder : messages.linkOutsideFolder;
    case "notMarkdown":
      return messages.unsupportedFile;
    case "notText":
      return messages.notText;
    case "unsupportedFormat":
      return messages.imageUnsupportedFormat;
    case "tooLarge":
      return context === "image" ? messages.imageTooLarge : messages.fileTooLarge;
    case "invalidSettings":
      return messages.invalidSettings;
    case "invalidPort":
      return messages.invalidPort;
    case "invalidDataDir":
      return messages.invalidDataDir;
    case "apiUnavailable":
      return apiUnavailableAt();
    case "apiError":
      return messages.apiGenericError;
    case "dataDirMissing":
      return messages.dataDirNeeded;
    case "dataDirUnavailable":
      return messages.dataDirGone;
    case "operationInProgress":
      return "Já há uma operação de adicionar em andamento; aguarde a conclusão.";
    case "selectionExpired":
      return "A seleção expirou; escolha a pasta ou o arquivo de novo.";
    case "invalidName":
      return messages.nameRequired;
    case "projectArchived":
      return messages.archivedProjectNote;
    case "io":
      return context === "image" ? messages.imageReadError : messages.ioError;
  }
}

/** Aviso mostrado no lugar da imagem, por status (data-model.md §ImageReference). */
export function imageStatusMessage(status: ImageStatus): string {
  switch (status) {
    case "loading":
      return messages.loadingImage;
    case "loaded":
      return "";
    case "remoteBlocked":
      return messages.imageRemoteBlocked;
    case "notFound":
      return messages.imageNotFound;
    case "outsideFolder":
      return messages.imageOutsideFolder;
    case "unsupportedFormat":
      return messages.imageUnsupportedFormat;
    case "tooLarge":
      return messages.imageTooLarge;
    case "readError":
      return messages.imageReadError;
    case "projectUnavailable":
      return messages.imageUnavailableInProject;
  }
}

export function warningMessage(warning: Warning): string {
  return warning === "settingsReset" ? messages.settingsReset : messages.lastFolderUnavailable;
}

export const appearanceLabels: Record<Appearance, string> = {
  system: messages.appearanceSystem,
  light: messages.appearanceLight,
  dark: messages.appearanceDark,
};

export const fontSizeLabels: Record<FontSize, string> = {
  small: messages.fontSizeSmall,
  medium: messages.fontSizeMedium,
  large: messages.fontSizeLarge,
};
