// Catálogo único de textos da interface (FR-003, Princípio III). Chaves em inglês, textos em
// português do Brasil. Os textos literais da spec e as decisões de desenho estão em
// docs/specs/desktop-shell/data-model.md (§Catálogo de mensagens).

import type {
  AccessMethod,
  AccessOutcome,
  AccessSource,
  Appearance,
  BlockedReason,
  DataDirCheck,
  DataDirStatus,
  DownloadFailure,
  EmbedExitReason,
  EmbedWorkerState,
  ErrorCode,
  ExitPolicy,
  FirstRunStep,
  FontSize,
  ImageStatus,
  OperationKind,
  OperationResult,
  OperationStage,
  RepoCheck,
  RepoStatus,
  RuntimeKind,
  RuntimeReport,
  RuntimeState,
  ServiceName,
  ServiceState,
  StepKind,
  StepState,
  Summary,
  TokenFileStatus,
  TokenState,
  TunnelReason,
  TunnelState,
  Warning,
  WorkerExitReason,
  WorkerPool,
  WorkerPoolState,
} from "./types";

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
  appName: "artigo2md",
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
  ioError: "Não foi possível concluir a operação por um erro de leitura ou gravação",
  imageReadError: "Não foi possível ler a imagem",
  folderUnavailable: "A pasta não está disponível",
  sourceFolderUnavailable: "Esta pasta não está mais disponível no disco.",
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
  reportRejectedCopiesUnregistered:
    "As cópias dos documentos recusados ficaram na pasta de dados sem registro; confira a pasta de dados em Configurações.",
  copyReasonPermissionDenied: "sem permissão",
  copyReasonNoSpace: "sem espaço em disco",
  copyReasonNotFound: "arquivo não encontrado",
  copyReasonOutsideFolder: "fora da pasta escolhida",
  copyReasonIo: "erro de leitura ou gravação",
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
  apiDataDirUnavailableHint: "Confira a pasta de dados na configuração da infraestrutura, em Configurações.",

  addOperationInProgress: "Já há uma operação de adicionar em andamento; aguarde a conclusão.",
  dataDirGone: "A pasta de dados não existe ou não está acessível; confira a pasta de dados na configuração da infraestrutura em Configurações.",

  // Códigos de erro da infraestrutura (contracts/tauri-commands.md, "Error Responses")
  infraError_operationInProgress: "Outra operação da infraestrutura já está em andamento. Aguarde ela terminar.",
  infraError_indexModelsMissing:
    "Os modelos de indexação ainda não foram preparados. Prepare-os na lista da primeira execução antes de iniciar o worker de embeddings.",
  infraError_anotherInstance: "Outra janela do artigo2md já controla a infraestrutura. Use aquela janela para iniciar ou parar.",
  infraError_dockerNotReady: "O Docker ainda não está pronto. Abra o Docker Desktop, o OrbStack ou o colima e tente de novo.",
  infraError_repoInvalid: "A pasta do repositório do artigo2md não passou na verificação. Confira a pasta nas Configurações.",
  infraError_dataDirInvalid: "A pasta de dados não existe, não permite escrita ou não é válida. Escolha outra nas Configurações.",
  infraError_imagesMissing: "As imagens da infraestrutura ainda não foram preparadas. Prepare-as antes de iniciar.",
  infraError_confirmationRequired: "Confirme o download para continuar.",
  infraError_insufficientDisk: "Não há espaço livre suficiente no disco para esta operação.",
  infraError_invalidParams: "Os parâmetros da infraestrutura são inválidos. Revise as Configurações.",
  infraError_dockerUnavailable: "Não foi possível falar com o Docker. Confira se ele está aberto e funcionando.",
  infraError_portInUse: "Uma porta necessária já está em uso por outro programa. Libere a porta ou escolha outra nas Configurações.",
  infraError_serviceUnhealthy: "Um serviço da infraestrutura não ficou saudável a tempo. Veja os detalhes técnicos.",
  infraError_stopFailed: "Não foi possível parar a infraestrutura. Veja os detalhes técnicos e tente de novo.",
  infraError_scriptFailed: "O script de iniciar ou parar a infraestrutura terminou de forma inesperada. Veja os detalhes técnicos; se o problema continuar, confira se a pasta do repositório está íntegra e atualizada.",
  infraError_modelsMissing: "Os modelos de conversão ainda não foram preparados. Prepare-os antes de iniciar os workers.",
  infraError_stackNotRunning: "A infraestrutura não está em execução. Inicie-a antes de iniciar os workers.",
  infraError_workerExited: "Os workers terminaram sozinhos. Veja o motivo no painel.",
  infraError_downloadFailed: "O download falhou. Veja o motivo e tente de novo.",
  infraError_invalidStackSettings: "Algum valor das configurações da infraestrutura é inválido.",
  // desktop-sharing (contracts/tauri-commands.md, "Error Responses"): túnel do compartilhamento externo.
  sharingError_tunnelNotConfigured: "Configure o arquivo do token do túnel antes de ligar.",
  sharingError_tunnelTokenFileInvalid: "O arquivo do token do túnel não pode ser usado. Escolha outro arquivo nas configurações do compartilhamento.",
  sharingError_gatewayUnhealthy: "O túnel depende do gateway no ar. Inicie a infraestrutura.",
  sharingError_tunnelStartFailed:
    "Não foi possível ligar o túnel. Veja os registros com: docker compose -p artigo2md logs cloudflared",
  sharingError_tunnelStopFailed: "Não foi possível desligar o túnel.",
  sharingError_tunnelRunning: "Desligue o túnel antes de trocar o arquivo do token.",
  sharingError_composeProfilesSet:
    "O arquivo stack/.env do repositório tem uma linha COMPOSE_PROFILES, que faria o túnel subir sem o aviso de privacidade. Abra o arquivo, apague essa linha e tente de novo.",
  // desktop-sharing, estados vazios (spec FR-041; texto de interface, revisão final na implementação).
  sharingEmptyTokens: "Nenhum token emitido ainda. Emita um token para liberar projetos do seu acervo a um acesso externo.",
  sharingEmptyTokensAction: "Novo token",
  sharingEmptyRecords: "Este token ainda não teve acessos registrados.",
  sharingEmptyExternalConversations: "Nenhuma conversa externa.",
  sharingEmptyExternalAction: "Mostrar todas",
  sharingEmptyNoActiveProject: "Nenhum projeto ativo para liberar. Crie um projeto antes de emitir um token.",
  sharingEmptyNoActiveProjectAction: "Abrir Projetos",
  // desktop-sharing, área "Compartilhamento": navegação, abas e motivo com a infraestrutura parada (FR-036, FR-037, FR-004).
  navSharing: "Compartilhamento",
  sharingTitle: "Compartilhamento",
  sharingTabsLabel: "Seções do compartilhamento",
  sharingTabTunnel: "Túnel",
  sharingTabTokens: "Tokens",
  sharingTabRecords: "Registros",
  sharingTunnelStateLabel: "Túnel",
  sharingInfraChecking: "Verificando a infraestrutura…",
  sharingInfraStopped: "A infraestrutura está parada. Inicie-a para ligar o túnel e emitir tokens.",
  sharingInfraPartial: "A infraestrutura está só parcialmente no ar. Confira o painel de infraestrutura antes de ligar o túnel ou emitir tokens.",
  sharingOpenInfra: "Abrir a infraestrutura",
  // Painel do túnel (FR-001, FR-002, FR-004, FR-008, FR-011, FR-012).
  sharingStartTunnel: "Ligar túnel",
  sharingStopTunnel: "Desligar túnel",
  sharingCutAll: "Cortar todo acesso externo",
  sharingLastCheck: "Última verificação",
  sharingTunnelOnNote: "O app só confere se o contêiner do túnel está em execução; não testa se clientes de fora conseguem chegar.",
  sharingBlockersTitle: "Para ligar o túnel falta:",
  sharingNeedGateway: "O túnel depende do gateway saudável. Inicie a infraestrutura e espere o gateway ficar saudável.",
  sharingBlockerConfigure: "Configure o arquivo do token do túnel (veja “Configurar o túnel” mais abaixo nesta tela).",
  sharingAlreadyOn: "O túnel já estava ligado.",
  sharingAlreadyOff: "O túnel já estava desligado.",
  sharingStarted: "Pedido de ligar o túnel concluído. O estado acima vem da verificação do app.",
  sharingStopped: "Pedido de desligar o túnel concluído. O estado acima vem da verificação do app.",
  sharingManualCommandLabel: "Para desligar pelo terminal, copie e execute este comando:",
  sharingCopy: "Copiar",
  sharingReminderTitle: "Lembrete de privacidade",
  sharingReminderText:
    "Com o túnel ligado, a Cloudflare enxerga o conteúdo trafegado (perguntas, respostas e trechos citados) e o trecho interno até o gateway usa HTTP. Desligue o túnel ou corte o acesso quando não precisar dele.",
  // Aviso de privacidade antes de cada ligação (FR-002; fonte: docs/roadmap.md, "Avisos obrigatórios", itens (a) e (d)).
  sharingPrivacyTitle: "Antes de ligar o túnel",
  sharingPrivacyIntro: "Ligar o túnel permite que clientes externos com um token usem o assistente do seu acervo. Leia os pontos abaixo.",
  sharingPrivacyPointOperator:
    "O operador do túnel (Cloudflare) enxerga o conteúdo trafegado, isto é, perguntas, respostas e trechos citados.",
  sharingPrivacyPointTransit:
    "A confidencialidade em trânsito depende da borda da Cloudflare, e o trecho entre o cloudflared e o gateway usa HTTP na rede interna do compose.",
  sharingPrivacyPointTokenFile:
    "O arquivo com o token do túnel fica fora do repositório e é montado somente para leitura.",
  sharingPrivacyConfirm: "Ligar túnel",
  // Endereço público informado pelo usuário (FR-008).
  sharingPublicAddressLabel: "Endereço público (informado por você)",
  sharingPublicAddressNote:
    "Este endereço é só uma anotação sua para consulta e cópia: o app não o verifica, não o abre e não garante que ele responda.",
  sharingPublicAddressInvalid: "O endereço deve ter de 1 a 2048 caracteres e não pode conter caracteres de controle.",
  sharingPublicAddressSave: "Salvar endereço",
  sharingPublicAddressCopy: "Copiar endereço",
  sharingPublicAddressSaveFailed: "Não foi possível salvar o endereço.",
  // Assistente indisponível (FR-012).
  sharingAssistantUnavailable: "O assistente está indisponível, então clientes externos serão recusados enquanto isso durar.",
  sharingOpenAssistantSettings: "Abrir configurações do assistente",
  // Configuração do túnel e guia estático (FR-009, FR-010, US6).
  sharingSetupTitle: "Configurar o túnel",
  sharingSetupIntro:
    "O app registra só o caminho do arquivo que contém o token do túnel. Ele nunca abre, mostra nem copia o conteúdo desse arquivo.",
  sharingSetupAgain: "Escolha o arquivo do token do túnel de novo para continuar.",
  sharingTokenFilePath: "Arquivo do token do túnel",
  sharingChooseFile: "Escolher arquivo…",
  sharingChangeFile: "Trocar arquivo…",
  sharingUseFile: "Usar este arquivo",
  sharingFileRegistered: "Arquivo registrado.",
  sharingTokenFileWide: "Este arquivo pode ser lido por outros usuários deste Mac. Considere deixá-lo legível só para você.",
  sharingGuideTitle: "Como configurar o túnel na Cloudflare",
  sharingGuideIntro: "Este guia funciona sem internet: os endereços aparecem como texto para você copiar, e o app não abre o navegador.",
  sharingGuideSource: "Fonte",
  sharingGuidePageUpdated: "página atualizada em",
  sharingGuideChecked: "conferido em",

  // desktop-sharing, formulário de emissão de token (tarefa 6.1; FR-018, FR-019, FR-041). Nenhum limite superior de
  // validade ou de teto aparece aqui: quem o define é a API (FR-019).
  tokenNew: "Novo token",
  tokenFormTitle: "Novo token",
  tokenFormIntro: "Informe todos os campos. A validade e o teto não têm valor sugerido: a escolha é sua.",
  tokenFormErrorsTitle: "Corrija os campos abaixo para emitir o token:",
  tokenLabelLabel: "Rótulo",
  tokenLabelHint: "De 1 a 200 caracteres, para você reconhecer o token depois.",
  tokenProjectsLegend: "Projetos liberados",
  tokenProjectsHint: "Marque ao menos um projeto ativo. O token só alcança os projetos marcados.",
  tokenProjectsLoading: "Carregando os projetos ativos…",
  tokenProjectsLoadFailed: "Não foi possível carregar os projetos. Tente de novo.",
  tokenProjectsRetry: "Tentar de novo",
  tokenExpiresLabel: "Validade (data e hora)",
  tokenExpiresHint: "A API recusa uma validade acima do máximo configurado pelo operador; se isso acontecer, o campo é indicado.",
  tokenExpiresZone: "Fuso horário usado",
  tokenCostCapLabel: "Teto de custo (US$)",
  tokenCostCapHint:
    "Use vírgula ou ponto como separador decimal, de 1 a 6 casas, sem separador de milhar (exemplos: 5 ou 5,25). A API recusa um teto acima do máximo configurado; se isso acontecer, o campo é indicado.",
  tokenIssue: "Emitir token",
  tokenIssuing: "Emitindo…",
  tokenErrLabelEmpty: "Rótulo: informe de 1 a 200 caracteres.",
  tokenErrLabelLength: "Rótulo: use no máximo 200 caracteres.",
  tokenErrLabelControl: "Rótulo: não use caracteres de controle.",
  tokenErrProjects: "Projetos liberados: marque ao menos um projeto.",
  tokenErrExpiresEmpty: "Validade: informe a data e a hora.",
  tokenErrExpiresInvalid: "Validade: a data e a hora informadas não existem.",
  tokenErrExpiresPast: "Validade: informe um momento no futuro.",
  tokenErrCostEmpty: "Teto de custo: informe um valor em dólares.",
  tokenErrCostFormat: "Teto de custo: use só dígitos, com vírgula ou ponto e de 1 a 6 casas decimais (por exemplo 5 ou 5,25).",
  tokenErrCostThousands: "Teto de custo: não use separador de milhar; escreva só um separador decimal.",
  tokenErrCostZero: "Teto de custo: o valor precisa ser maior que zero.",
  tokenRefusedGeneric: "A API recusou o pedido. Confira os campos e envie de novo; o formulário foi mantido.",
  tokenIssueUnknown:
    "Não foi possível confirmar se o token foi emitido. Confira a lista de tokens antes de emitir de novo, para não criar dois.",
  // desktop-sharing, janela do valor do token (tarefa 6.2; FR-020, SC-004). O app não promete limpar a área de
  // transferência (risco residual aceito pelo dono do produto, block-002 item 3), então nenhum texto fala disso.
  tokenRevealTitle: "Valor do token emitido",
  tokenRevealWarning:
    "Este valor aparece uma única vez. Depois de fechar esta janela não será possível vê-lo de novo; para ter outro acesso será preciso emitir outro token.",
  tokenRevealValueLabel: "Valor do token",
  tokenRevealCopy: "Copiar valor",
  tokenRevealCopied: "Valor copiado.",
  tokenRevealCopyFailed: "Não foi possível copiar. Selecione o valor acima e copie com o teclado.",
  tokenRevealClose: "Fechar",
  tokenRevealUncopiedTitle: "Fechar sem copiar o valor?",
  tokenRevealUncopiedText: "Você ainda não copiou o valor. Se fechar agora, ele não poderá ser visto de novo.",
  tokenRevealBack: "Voltar e copiar",
  tokenRevealCloseAnyway: "Fechar sem copiar",
  tokensNeedApi: "A gestão de tokens precisa da API no ar. Inicie a infraestrutura para emitir e listar tokens.",
  // desktop-sharing, lista de tokens, custo e revogação (tarefa 6.3; FR-021 a FR-024, FR-030, FR-041a, FR-044).
  tokenListLabel: "Tokens emitidos",
  tokenListLoading: "Carregando os tokens…",
  tokenListLoadFailed: "Não foi possível carregar os tokens.",
  tokenListRetry: "Tentar de novo",
  tokenListRefresh: "Atualizar lista",
  tokenLoadMore: "Carregar mais",
  tokenLoadingMore: "Carregando…",
  tokenColLabel: "Rótulo",
  tokenColState: "Estado",
  tokenColProjects: "Projetos",
  tokenColExpires: "Validade",
  tokenColLastUsed: "Último uso",
  tokenColCost: "Custo",
  tokenColActions: "Ações",
  tokenCreatedAt: "criado em",
  tokenRevokedAt: "revogado em",
  tokenNeverUsed: "nunca usado",
  tokenProjectUnavailable: "Projeto indisponível",
  tokenNoProjects: "nenhum projeto",
  tokenCostNote:
    "O custo calculado não soma as respostas sem custo calculado: elas são contadas à parte, contra o limite em vigor.",
  tokenBudgetReturnNote:
    "Apagar uma conversa externa de um token devolve orçamento a ele: reduz o custo calculado e a contagem de respostas sem custo calculado.",
  tokenRevoke: "Revogar",
  tokenRevoking: "Revogando…",
  tokenRevokeConfirm: "Revogar token",
  tokenRevokeTitle: "Revogar este token?",
  tokenRevokeText: "O token deixa de valer na hora e as gerações em andamento dele são encerradas. Revogar não se desfaz: para ter acesso de novo é preciso emitir outro token.",
  tokenShowRecords: "Ver registros",
  // desktop-sharing, registro de acessos (tarefa 6.4; FR-025 a FR-027, FR-041b, SC-009).
  recordsTitle: "Registro de acessos",
  recordsTokenLabel: "Token",
  recordsPickToken: "Escolha um token para ver os acessos.",
  recordsNoTokens: "Nenhum token emitido ainda. O registro de acessos aparece depois que você emitir um token.",
  recordsIpNotice:
    "Este registro guarda o IP de quem acessa, que é dado pessoal de terceiros. Trate-o com cuidado.",
  recordsUnrecognizedNote:
    "Acessos com token não reconhecido não aparecem aqui e não são apagados por esta ação: o registro mostra só os acessos de tokens que o app conhece.",
  recordsLoading: "Carregando o registro de acessos…",
  recordsLoadFailed: "Não foi possível carregar o registro de acessos.",
  recordsRetry: "Tentar de novo",
  recordsRefresh: "Atualizar registro",
  recordsLoadMore: "Carregar mais",
  recordsLoadingMore: "Carregando…",
  recordsColWhen: "Data e hora",
  recordsColMethod: "Método",
  recordsColRoute: "Rota",
  recordsColStatus: "Status",
  recordsColOutcome: "Resultado",
  recordsColOrigin: "Origem (IP)",
  recordsColRepeats: "Repetições",
  recordsColSource: "Canal",
  recordsNoOrigin: "não informada",
  recordsClear: "Apagar registro",
  recordsClearing: "Apagando…",
  recordsClearTitle: "Apagar o registro de acessos deste token?",
  recordsClearIpWarning:
    "O registro guarda o IP de quem acessou (dado pessoal de terceiros). Ao apagar, esses IPs deixam de existir no app.",
  recordsClearPermanent: "Apagar é definitivo: os registros não podem ser recuperados.",
  recordsClearUnaffected: "O token e o custo dele não mudam: só o registro de acessos é apagado.",
  recordsClearConfirm: "Apagar registro",
  recordsCleared: "O registro de acessos deste token foi apagado. O token e o custo dele não foram alterados.",
  // desktop-sharing, corte de todo acesso externo (tarefa 6.5; FR-007, FR-014 a FR-017, FR-042, US3).
  cutIndicator: "Acesso externo ligado",
  cutIndicatorAria: "Acesso externo ligado. Acione para cortar todo acesso externo.",
  cutTitle: "Cortar todo acesso externo?",
  cutConfirmText: "O túnel será desligado e todos os tokens ativos serão revogados, com as gerações em andamento encerradas.",
  cutIrreversible: "A revogação dos tokens não se desfaz: para ter acesso de novo será preciso emitir novos tokens e ligar o túnel.",
  cutConfirm: "Cortar acesso",
  cutRunning: "Cortando o acesso externo…",
  cutResultTitle: "Resultado do corte",
  cutCompleteTitle: "Corte completo: sem acesso externo.",
  cutNothingToCut: "Já não havia acesso externo: o túnel estava desligado e nenhum token estava ativo.",
  cutIncompleteTitle: "Corte incompleto: ainda pode haver acesso externo.",
  cutPartTunnel: "Túnel",
  cutPartTokens: "Tokens",
  cutTunnelStopped: "Túnel desligado.",
  cutTunnelAlreadyOff: "O túnel já estava desligado.",
  cutTunnelFailed: "Não foi possível desligar o túnel. Para desligar pelo terminal, copie e execute este comando:",
  cutTunnelFailedNote: "Sem o gateway alcançável pelo túnel, nenhum token vale.",
  cutTunnelBusy: "Outra operação em andamento impediu desligar o túnel, então ele não foi alterado. Tente de novo quando ela terminar.",
  cutTunnelWaiting: "Aguardando o início da operação…",
  cutTokensRevoking: "Revogando os tokens e encerrando as gerações em andamento…",
  cutTokensFailed: "Não foi possível revogar os tokens agora. Tente de novo quando a API estiver no ar.",
  cutTokensNone: "Nenhum token estava ativo.",
  cutRetry: "Tentar de novo",
  cutClose: "Fechar",
  cutNotRelit: "Nenhuma parte é religada sozinha: o túnel só volta a ligar por uma ação sua, e os tokens revogados não voltam.",
  cutCloudflareNote:
    "O corte não invalida o token do túnel da Cloudflare, que pertence à sua conta. Se suspeitar de vazamento, troque-o na Cloudflare (Rotate token) e atualize o arquivo indicado no app.",
  cutFailedGeneric: "Não foi possível cortar o acesso agora.",

  // --- Infraestrutura: navegação, indicador e painel (FR-025 a FR-029, FR-042) ---
  navInfra: "Infraestrutura",
  infraTitle: "Infraestrutura",
  infraIntro: "Aqui você acompanha o Docker, os serviços locais e os workers de conversão. Tudo roda só neste Mac.",
  infraIndicatorLabel: "Estado da infraestrutura",
  infraRegionLabel: "Painel da infraestrutura",
  infraStatusRegion: "Avisos da infraestrutura",
  recheck: "Verificar novamente",
  notCheckedYet: "ainda não verificado",
  readError: "Não foi possível ler o estado da infraestrutura agora. O app tenta de novo sozinho.",
  readOnlyNotice:
    "Outra janela do artigo2md controla a infraestrutura. Esta janela só mostra o estado; iniciar e parar ficam desativados.",
  sectionDocker: "Docker",
  sectionRepo: "Pasta do repositório",
  sectionDataDir: "Pasta de dados",
  sectionServices: "Serviços",
  sectionPool: "Workers de conversão",
  sectionActions: "Ações",
  addressLabel: "Endereço local",
  verifiedAt: "verificado às",
  openGuide: "Abrir o guia de instalação",
  showStartSteps: "Ver como iniciar",
  consumerStopped: "Consumidor de eventos parado",
  consumerStoppedHint: "A API está no ar, mas o consumidor de eventos dos workers está desconectado.",
  poolClosing: "Encerrando workers…",
  poolMemoryWarning:
    "O número de workers é maior do que a memória deste Mac comporta. Reduza-o em Configurações para evitar lentidão.",
  poolOrphanFound: "Foi encontrado um grupo de workers deixado por uma sessão anterior do app. O que fazer com ele?",
  poolAdopted: "Grupo de workers de uma sessão anterior, retomado sem mensagens.",
  poolStop: "Parar",
  poolKeep: "Continuar usando",
  noWorkerLines: "Nenhuma mensagem dos workers ainda.",
  showTechnical: "Ver detalhes técnicos",
  hideTechnical: "Ocultar detalhes técnicos",
  noTechnical: "Não há detalhes técnicos desta operação.",
  technicalLabel: "Detalhes técnicos da última operação",
  startInfra: "Iniciar infraestrutura",
  stopInfra: "Parar infraestrutura",
  startWorkers: "Iniciar workers",
  stopWorkers: "Parar workers",
  restartWorkers: "Reiniciar workers",
  working: "Em andamento…",
  checking: "Verificando a infraestrutura…",
  dismissNotice: "Fechar aviso",
  stackStarted: "Infraestrutura no ar.",
  stackAlreadyRunning: "A infraestrutura já estava no ar.",
  stackStopped: "Infraestrutura parada.",
  stackAlreadyStopped: "A infraestrutura já estava parada.",
  stackIsRunning: "A infraestrutura já está no ar.",
  stackIsStopped: "A infraestrutura já está parada.",
  workersStarted: "Workers em execução.",
  workersAlreadyRunning: "Os workers já estavam em execução.",
  workersStoppedNotice: "Workers parados.",
  workersAlreadyStopped: "Os workers já estavam parados.",
  imagesNeededForStart: "Antes de iniciar, é preciso preparar as imagens da infraestrutura. Veja a aba Primeira execução.",
  modelsNeededForWorkers: "Os modelos de conversão ainda não foram preparados. Use “Preparar modelos” na aba Primeira execução.",

  // --- Primeira execução (FR-030 a FR-036) ---
  firstRunTitle: "Primeira execução",
  firstRunIntro:
    "Na primeira vez, é preciso baixar as imagens da infraestrutura e os modelos de conversão. A internet só é usada nesta etapa.",
  firstRunAllDone: "As imagens e os modelos já estão preparados. Nenhum download será pedido.",
  stepImages: "Imagens da infraestrutura",
  stepModels: "Modelos de conversão",
  stepIndexModels: "Modelos de indexação",
  approxSizeLabel: "Tamanho aproximado",
  internetOnlyHere: "A internet é necessária só nesta etapa.",
  locationLabel: "Onde ficam os arquivos",
  prepareImages: "Preparar imagens",
  prepareModels: "Preparar modelos",
  retryDownload: "Tentar de novo",
  resumeDownload: "Retomar",
  confirmDownload: "Baixar agora",
  cancelDownload: "Cancelar",
  confirmTitle: "Confirmar o download",
  progressNoResponse: "Sem resposta: nada mudou nos últimos segundos.",
  progressWaiting: "Aguardando o primeiro retorno do download…",
  lastUpdate: "última atualização às",

  // --- Guia de instalação do Docker (FR-004 a FR-006) ---
  guideTitle: "Guia de instalação do Docker",
  guideIntro:
    "O artigo2md precisa de um runtime Docker. Compare as três opções, escolha uma e siga os passos. Todo o conteúdo deste guia está dentro do app e funciona sem internet. Os endereços aparecem como texto para você copiar: o app não abre o navegador, não baixa e não executa nenhum instalador.",
  guideChoose: "Escolher",
  guideChosen: "Escolhido",
  guideBack: "Voltar",
  guideNext: "Próximo passo",
  guideFinish: "Concluir",
  guideChangeRuntime: "Escolher outro runtime",
  guideClose: "Fechar o guia",
  guideSource: "Fonte oficial",
  guideCopy: "Copiar",
  guideCopied: "Copiado",
  guideCopyFailed: "Não foi possível copiar. Selecione o texto e copie manualmente.",
  guideWatching: "O artigo2md confere sozinho, a cada poucos segundos, se o Docker ficou pronto.",
  guideReady: "Docker pronto. O guia terminou.",
  guideGoToInfra: "Ir para a infraestrutura",
  guideUnavailablePrefix: "Indisponível neste Mac",
  guideMacosNeeds: "exige macOS",
  guideMacosOrNewer: "ou mais novo",
  guideDockerSupportNote:
    "O Docker Desktop suporta a versão atual do macOS e as duas anteriores. Confira a página oficial do Docker Desktop.",
  guideHomebrewFollow: "Depois de instalar, siga a instrução que o próprio Homebrew mostra ao final para registrar o plugin do Compose.",

  // --- Configurações da infraestrutura (FR-013, FR-016, FR-019) ---
  stackSettingsTitle: "Infraestrutura",
  stackSettingsLoading: "Carregando as configurações da infraestrutura…",
  stackSettingsLoadFailed: "Não foi possível ler as configurações da infraestrutura.",
  stackSettingsEnvInvalid:
    "O arquivo de parâmetros da infraestrutura (stack/.env, na pasta do repositório) tem um valor inválido: uma chave repetida, o caractere “$” ou uma porta inválida. Corrija o arquivo e tente de novo.",
  stackSettingsRetry: "Tentar de novo",
  repoFolderLabel: "Pasta do repositório do artigo2md",
  dataDirLabel: "Pasta de dados",
  folderNotSet: "Nenhuma pasta indicada",
  chooseFolder: "Escolher pasta…",
  changeFolder: "Trocar pasta…",
  workersLabel: "Número de workers",
  workersHelp: "Número inteiro, maior ou igual a 1. Padrão: 4.",
  minFreeLabel: "Memória livre mínima (MB)",
  minFreeHelp: "Número inteiro, maior ou igual a 0. Padrão: 4822.",
  advancedSettings: "Configurações avançadas",
  portsHelp:
    "As portas valem na próxima vez que a infraestrutura for iniciada. Os serviços ficam acessíveis somente neste Mac (127.0.0.1).",
  portsDefaultsNote: "O arquivo de parâmetros ainda não existe: são mostradas as portas padrão e elas serão usadas na primeira inicialização.",
  portPostgres: "Porta do banco de dados (Postgres)",
  portRabbitmq: "Porta da fila de trabalhos (RabbitMQ)",
  portApi: "Porta da API",
  saveStackSettings: "Salvar",
  stackSettingsSaved: "Configurações da infraestrutura salvas.",
  workersInvalid: "O número de workers deve ser um número inteiro maior ou igual a 1.",
  minFreeInvalid: "A memória livre mínima deve ser um número inteiro maior ou igual a 0.",
  portInvalid: "deve ser um número inteiro entre 1 e 65535.",
  stackSettingsBusy: "Há uma operação da infraestrutura em andamento. Aguarde para trocar pastas ou salvar.",

  // --- Moldura do app: faixa de ícones, painel lateral, barra de status e abas ---
  stripeLabel: "Áreas do app",
  statusBarLabel: "Barra de status",
  statusNoProject: "Nenhum projeto aberto",
  statusWorkers: "Workers",
  projectPaneTitle: "Projeto",
  openDocumentsLabel: "Documentos abertos",
  closeTab: "Fechar aba",
  dismissToast: "Dispensar",
  expandProcessing: "Abrir o painel de processamento",
  collapseProcessing: "Recolher o painel de processamento",
  processingTabsLabel: "Áreas do processamento",
  queueTab: "Fila",
  exportTab: "Exportar",
  historyNoSelection: "Selecione um documento para ver o histórico dele.",

  // --- Lista de projetos ---
  searchProjects: "Buscar projeto",
  projectFilterLabel: "Filtro de projetos",
  filterActive: "Ativos",
  filterArchived: "Arquivados",
  columnName: "Nome",
  columnUpdated: "Atualizado em",
  columnCreated: "Criado em",
  noProjectsFound: "Nenhum projeto com esse nome.",
  noArchivedProjects: "Nenhum projeto arquivado.",

  // --- Infraestrutura em abas ---
  infraTabsLabel: "Blocos da infraestrutura",
  tabOverview: "Visão geral",
  tabWorkers: "Workers",
  tabFolders: "Pastas",
  tabTechnical: "Detalhes técnicos",
  columnComponent: "Componente",
  columnState: "Estado",
  columnDetail: "Detalhe",
  workerLinesTitle: "Mensagens dos workers",
  technicalEmpty: "Os detalhes técnicos aparecem depois de uma operação de iniciar ou parar.",
  changeInSettings: "Alterar em Configurações",
  toneOk: "sem problemas",
  toneWarn: "atenção",
  toneBad: "com problema",
  toneIdle: "parado",
  tonePending: "pendente",

  // Assistente local (llm-providers; contracts/desktop-assistant.md "Tela mínima")
  assistantTitle: "Assistente local",
  assistantIntro:
    "Mostra se o Ollama está pronto neste computador. O artigo2md só verifica: não inicia, não baixa e não instala nada.",
  assistantLoading: "Verificando o Ollama…",
  assistantStackQueryFailed: "Não foi possível consultar o assistente da stack.",
  assistantRecheck: "Verificar de novo",
  assistantRechecking: "Verificando…",
  assistantState_not_installed: "O Ollama não está instalado neste computador.",
  assistantState_installed_stopped: "O Ollama está instalado, mas não está em execução.",
  assistantState_running_no_models: "O Ollama está em execução, mas ainda não há modelos baixados.",
  assistantState_ready: "O Ollama está pronto, com modelos disponíveis.",
  assistantState_unreachable: "O Ollama não respondeu como esperado.",
  assistantPortTitle: "Porta do Ollama",
  assistantPortLabel: "Porta do Ollama",
  assistantPortHelp:
    "Só a porta: o endereço é sempre 127.0.0.1, neste computador. Use a porta em que o Ollama atende (a padrão é 11434). O app consulta só essa porta.",
  assistantPortQueried: "Endereço consultado",
  assistantPortInvalid: "A porta precisa ser um número inteiro de 1 a 65535.",
  assistantPortSave: "Salvar porta",
  assistantPortSaving: "Salvando…",
  assistantPortSaved:
    "Porta salva. Para a API usar a nova porta, reinicie a infraestrutura; o diagnóstico acima já usa a nova porta.",
  assistantPortUnchanged: "A porta já é essa.",
  assistantPortNoEnv:
    "A porta fica gravada no arquivo de parâmetros da infraestrutura, que ainda não existe. Inicie a infraestrutura uma vez e volte aqui; até lá vale a porta padrão.",
  assistantPortStoppedHint:
    "Se o Ollama já está aberto, confira se a porta acima é a mesma em que ele atende.",
  assistantProbeLabel: "Alcance a partir do container da API",
  assistantProbeReachable: "alcançável a partir do runtime",
  assistantProbeUnreachable: "não alcançável a partir do runtime",
  assistantProbeUnknown: "não verificado (a stack está fora do ar)",
  assistantRuntimeLabel: "Runtime de containers",
  assistantModelsTitle: "Modelos disponíveis",
  assistantNoModels: "Nenhum modelo baixado.",
  assistantToolsLabel: "ferramentas",
  assistantStreamingLabel: "streaming",
  assistantToolsSupported: "sim",
  assistantToolsUnsupported: "não",
  assistantToolsUnknown: "desconhecido",
  assistantStreamingSupported: "sim",
  assistantModelSelectLabel: "Modelo local em uso",
  assistantModelSelectNone: "Escolha um modelo",
  assistantModelSelectDisabled: "A escolha do modelo fica disponível quando o Ollama está pronto.",
  assistantModelSaved: "Modelo local salvo.",
  assistantSettingsUnreadable: "Não foi possível ler a configuração do assistente.",
  assistantGuideTitle: "Como deixar o modo local pronto",
  assistantGuideSource: "Fonte oficial",
  assistantCopy: "Copiar",
  assistantCopied: "Copiado.",
  assistantCopyFailed: "Não foi possível copiar; selecione o texto e use Cmd+C.",
  assistantReadyNote: "Nada a fazer: o modo local está pronto.",

  // Assistente do acervo (chat): aba, conversas e mensagens (feature desktop-chat; research Decision 13 a 17)
  navAssistant: "Assistente",
  chatTitle: "Assistente do acervo",
  chatConversationsLabel: "Conversas",
  chatMessagesLabel: "Mensagens da conversa",
  chatNewConversation: "Nova conversa",
  chatNoConversations: "Nenhuma conversa ainda. Crie uma para perguntar sobre os seus documentos.",
  chatNoActiveProject: "Nenhum projeto ativo. Crie um projeto e adicione documentos para conversar com o acervo.",
  chatOpenProjects: "Abrir Projetos",
  chatOpenProject: "Abrir o projeto",
  chatNoSelection: "Escolha uma conversa na lista ou crie uma nova.",
  chatScopeAll: "Todos os projetos",
  chatScopeLabel: "Escopo",
  chatTitleLabel: "Título (opcional)",
  chatTitleInvalid: "O título precisa ter de 1 a 200 caracteres.",
  chatCreate: "Criar conversa",
  chatCreateCancel: "Cancelar",
  chatCreateFailed: "Não foi possível criar a conversa.",
  chatRefreshList: "Atualizar",
  chatProjectsLoading: "Carregando os projetos…",
  chatProjectsError: "Não foi possível ler a lista de projetos.",
  chatTitleHelp: "Em branco, a lista mostra o nome do escopo e a data.",
  chatScopeArchivedSuffix: "arquivado",
  chatCostNone: "sem custo calculado",
  chatCostLocalZero: "local, sem custo",
  chatDismiss: "Fechar aviso",
  chatCreating: "Criando…",
  chatFilterLabel: "Filtrar por projeto",
  chatFilterAll: "Todos os projetos",
  // desktop-sharing, origem da conversa (FR-028 a FR-030, FR-041(c)).
  // desktop-sharing, saída do app com o túnel ligado (FR-013, FR-042; textos do diálogo nativo de `sharing/exit.rs`).
  exitAskTitle: "Túnel externo ligado",
  exitAskText: "O túnel de acesso externo está ligado. Deseja desligá-lo antes de sair?",
  exitUnconfirmedTitle: "Túnel externo possivelmente ligado",
  exitUnconfirmedText:
    "Não foi possível confirmar se o túnel de acesso externo está ligado: o estado dele não pôde ser lido agora. Ele pode estar ligado. Deseja tentar desligá-lo antes de sair?",
  exitKeepsOnNote: "Saindo sem desligar, o acesso externo continua ligado, mesmo com o app fechado.",
  exitStopAndExit: "Desligar e sair",
  exitWithoutStopping: "Sair sem desligar",
  exitStopping: "Desligando o túnel…",
  exitFailedTitle: "Não foi possível desligar o túnel",
  exitFailedText: "O acesso externo continua ligado. Para desligar à mão, rode no terminal:",
  exitFailedNoCommand: "O acesso externo continua ligado. Tente desligar o serviço cloudflared pelo Docker.",
  exitRetry: "Tentar de novo",
  exitAnyway: "Sair assim mesmo",
  exitDecideFailed: "Não foi possível enviar a escolha. Tente de novo.",
  // desktop-sharing, preferência de saída (FR-013(b)): Configurações e área "Compartilhamento".
  exitPolicyTitle: "Ao sair do app com o túnel ligado",
  exitPolicyHint:
    "Vale ao fechar a janela e ao encerrar o app pelos caminhos normais. Se o app for encerrado à força (queda de energia, processo morto), o túnel pode continuar ligado.",
  exitPolicyLoadFailed: "Não foi possível ler a preferência de saída.",
  exitPolicyCurrentLabel: "Ao sair do app com o túnel ligado:",
  exitPolicyWhere: "Mude em Configurações.",
  chatOriginFilterLabel: "Filtrar por origem",
  chatOriginAll: "Todas as origens",
  chatOriginApp: "Só do app",
  chatOriginExternal: "Só externas",
  chatOriginByToken: "Por token",
  chatOriginUnknownToken: "Token sem rótulo conhecido",
  chatOriginMark: "externa",
  chatOriginMarkAria: "Conversa externa",
  chatOriginLoadingAll: "Carregando todas as conversas para filtrar…",
  chatOriginPartial: "Resultado parcial: nem todas as conversas foram carregadas. Use \"Atualizar\" para tentar de novo.",
  chatNoAppConversations: "Nenhuma conversa do app.",
  chatLoadMoreConversations: "Carregar mais conversas",
  chatLoadEarlier: "Carregar anteriores",
  chatLoadingEarlier: "Carregando…",
  chatGoToEnd: "Ir para o fim",
  chatConversationGone: "Esta conversa não existe mais.",
  chatGeneratingBadge: "gerando",
  chatGeneratingAria: "Gerando resposta",
  chatStatusGenerating: "Assistente gerando",
  chatStatusGeneratingAria: "O assistente está gerando uma resposta",
  chatProviderInProgress: "Em andamento com",
  chatLoading: "Carregando…",
  chatListError: "Não foi possível carregar as conversas.",
  chatMessagesError: "Não foi possível carregar as mensagens.",
  chatRetryRefresh: "Tentar atualizar",
  chatApiUnavailable: "Os serviços locais não estão acessíveis. Suba a infraestrutura e tente de novo.",
  chatReadOnlyArchived: "Este projeto está arquivado: a conversa fica só para leitura.",

  // Apagar conversa
  chatDeleteTitle: "Apagar conversa",
  chatDeleteConfirm: "Apagar",
  chatDeleteCancel: "Cancelar",
  chatDeleteBody:
    "A conversa, as suas mensagens, os trechos, as citações e as propostas serão apagados. Os jobs já criados continuam.",
  chatDeleted: "Conversa apagada: as mensagens, os trechos e as propostas dela foram apagados. Os jobs já criados continuam.",
  chatDeleteAction: "Apagar conversa",
  chatDeleteFailed: "Não foi possível apagar a conversa.",
  chatDeleteBusy: "Esta conversa está gerando uma resposta. Pare a geração antes de apagar.",

  // Campo de pergunta (FR-009)
  chatComposerLabel: "Pergunta ao assistente",
  chatComposerPlaceholder: "Pergunte sobre os documentos do acervo",
  chatSend: "Enviar",
  chatStop: "Parar",
  chatStopping: "Parando…",
  chatQuestionEmpty: "Escreva uma pergunta antes de enviar.",
  chatQuestionTooLong: "A pergunta passa de 4000 caracteres. Encurte o texto e envie de novo.",
  chatQuestionControlChars: "A pergunta tem caracteres de controle que não são aceitos. Remova-os e envie de novo.",
  chatSendDisabledBusy: "Esta conversa está gerando uma resposta.",

  // Estado da mensagem (FR-015)
  chatRoleUser: "Você",
  chatRoleAssistant: "Assistente",
  chatMessageGenerating: "Gerando a resposta…",
  chatMessageCompleted: "Resposta concluída",
  chatMessageInterrupted: "Resposta interrompida: o texto abaixo é parcial.",
  chatMessageError: "A resposta terminou com erro.",
  chatMessageIncomplete: "Resposta incompleta: o texto abaixo pode estar cortado.",
  chatMessageUnknownStatus: "Estado da resposta desconhecido.",
  chatConnectionInterrupted: "Conexão interrompida",
  chatConnectionInterruptedHint: "A conexão com a resposta foi interrompida. O texto parcial continua visível até a conversa ser atualizada.",
  chatAnnouncementStarted: "O assistente começou a responder.",
  chatAnnouncementFinished: "O assistente terminou a resposta.",
  chatAnnouncementStopped: "A resposta foi interrompida.",
  chatAnnouncementFailed: "A resposta terminou com erro.",
  // Citações e numerais (FR-023 a FR-029; decisões 1.2.3 e 1.5.4): "referência" nunca é "verificada" nem "confirmada".
  chatCitationsTitle: "Referências desta resposta",
  chatCitationDocument: "Documento",
  chatCitationProject: "Projeto",
  chatCitationPage: "Página",
  chatCitationPassage: "Trecho recuperado",
  chatCitationVerifiedLabel: "Referência ao trecho recuperado",
  chatCitationVerifiedNote:
    "Este trecho foi recuperado nesta conversa. A referência só indica de onde ele veio: conferir se ele sustenta a frase é com você.",
  chatCitationUnverifiedLabel: "Referência não encontrada no que foi recuperado",
  chatCitationUnverifiedNote: "Esta referência não corresponde a nenhum trecho recuperado nesta conversa.",
  chatCitationNotPlaced: "referência não posicionada",
  chatCitationNotPlacedNote: "A posição desta referência no texto não pôde ser usada, por isso ela não está marcada na resposta.",
  chatCitationBack: "Voltar ao texto",
  chatCitationOpenPdf: "Abrir PDF",
  pdfSidebarLabel: "PDF aberto ao lado da conversa",
  pdfPassageLabel: "Trecho citado",
  pdfBackToChat: "Voltar à conversa",
  pdfResize: "Ajustar largura do painel de PDF",
  chatCollapseList: "Recolher a lista de conversas",
  chatExpandList: "Mostrar a lista de conversas",
  pdfPanelLabel: "Visualizador de PDF",
  pdfLoading: "Carregando o PDF…",
  pdfPageOf: "Página {page} de {total}",
  pdfPrevious: "Página anterior",
  pdfNext: "Próxima página",
  pdfZoomOut: "Diminuir o zoom",
  pdfZoomIn: "Aumentar o zoom",
  pdfFitWidth: "Ajustar à largura",
  pdfClose: "Fechar o PDF",
  pdfZoomClamped: "O zoom foi reduzido porque esta página é grande demais para ser desenhada por inteiro.",
  pdfPageAdjusted: "A página pedida não existe: o documento tem {total} páginas e a última foi aberta.",
  pdfMissing: "O arquivo PDF não está mais no disco.",
  pdfUnreadable: "Não foi possível ler o arquivo PDF.",
  pdfNotPdf: "O arquivo não é um PDF.",
  pdfTooLarge: "O PDF é grande demais para ser exibido aqui.",
  pdfDocumentUnknown: "O documento não é mais conhecido pelo app.",
  pdfPassword: "Este PDF é protegido por senha e não pode ser exibido aqui.",
  pdfCorrupt: "O arquivo PDF está corrompido e não pôde ser aberto.",
  pdfFailed: "Não foi possível exibir este PDF.",
  chatPageUnknown: "página desconhecida",
  chatDocumentChanged: "O documento mudou desde que o trecho foi recuperado.",
  chatDocumentAbsent: "O documento não está mais disponível no acervo.",
  chatDocumentDeleted: "O documento foi apagado.",
  chatPassageOutdated: "O documento foi alterado depois de indexado: o trecho pode estar desatualizado.",
  chatNumberUnchecked: "não conferido",
  chatNumberUncheckedUnverified: "não está nos dados consultados nem nos trechos recuperados",
  chatNumberUncheckedPassageOnly: "aparece só em texto de trecho recuperado, que não confere números",
  chatNumbersUnplacedTitle: "Números da resposta sem posição no texto",
  // Barra do provedor (FR-017, FR-018, FR-040; decisão 1.1.4).
  chatProviderBarLabel: "Provedor do assistente",
  chatProviderSelectLabel: "Provedor",
  chatProviderAnthropic: "Claude Haiku (Anthropic)",
  chatProviderOllama: "Ollama (local)",
  chatProviderOllamaUnavailable: "indisponível",
  chatProviderModel: "Modelo",
  chatProviderOllamaNotInstalled:
    "O Ollama não está instalado neste Mac. Veja o guia nas Configurações; o app não baixa nada sozinho.",
  chatProviderLocalPrivacy: "Com o Ollama, nada sai da máquina.",
  chatProviderOllamaNoModel:
    "O Ollama está em execução, mas ainda não há modelo baixado. Veja o guia nas Configurações; o app não baixa nada sozinho.",
  chatProviderOllamaNotChecked: "Não foi possível verificar se o Ollama está instalado. Veja as Configurações.",
  chatProviderOllamaNotReady: "O Ollama está instalado, mas ainda não está pronto para responder. Veja as Configurações.",
  chatProviderNextQuestion: "A nova escolha vale a partir da próxima pergunta.",
  chatProviderSetFailed: "Não foi possível trocar o provedor.",
  chatProviderLoadFailed: "Não foi possível ler o provedor do assistente.",
  chatProviderRetry: "Ler o provedor de novo",
  chatProviderOpenSettings: "Abrir Configurações",
  chatProviderLocalSettings: "Modelo local e porta do Ollama",
  chatProviderLoading: "Lendo o provedor…",
  // Custo (FR-020 a FR-022; decisão dec-064): valor só das respostas calculadas; os demais estados à parte.
  chatCostTitle: "Custo da conversa",
  chatCostComputedLabel: "Calculado",
  chatCostLocalLabel: "Local, sem custo",
  chatCostUnknownLabel: "Não calculado (modelo ou preço desconhecido)",
  chatCostUnavailableLabel: "Não calculado (uso de tokens indisponível)",
  chatCostMessageUnknown: "Custo não calculado: o modelo não está na tabela de preços ou o cálculo não pôde ser garantido.",
  chatCostMessageUnavailable: "Custo não calculado: o provedor não devolveu o uso completo de tokens.",
  chatCostMessageOther: "Custo não calculado.",

  // Chave da Anthropic nas Configurações (desktop-chat 6.3; FR-037; contracts/desktop-assistant.md)
  assistantKeyTitle: "Chave da Anthropic (Claude Haiku)",
  assistantKeyIntro:
    "A chave fica guardada no Keychain do macOS e só é entregue à API local do app. Ela nunca é gravada em arquivo, banco nem log, e não aparece de novo depois de guardada.",
  assistantKeyLabel: "Chave da API da Anthropic",
  assistantKeySave: "Guardar chave",
  assistantKeySaving: "Guardando…",
  assistantKeySaved: "Chave guardada com segurança.",
  assistantKeyEmpty: "Cole a chave antes de guardar.",
  assistantKeyPresent: "Chave guardada, terminada em",
  assistantKeyAbsent: "Nenhuma chave guardada.",
  assistantKeyDelivered: "Entregue ao assistente.",
  assistantKeyNotDelivered: "Ainda não entregue à API: a entrega acontece quando a infraestrutura estiver no ar.",
  assistantKeyStatusFailed: "Não foi possível ler o estado da chave.",
  assistantKeyRemove: "Remover chave",
  assistantKeyRemoveTitle: "Remover a chave da Anthropic",
  assistantKeyRemoveBody: "A chave será apagada do Keychain e da API local. Para perguntar ao Claude Haiku de novo será preciso guardar uma chave.",
  assistantKeyRemoveConfirm: "Remover",
  assistantKeyRemoving: "Removendo…",
  assistantKeyRemoved: "Chave removida.",

  // Aviso do Princípio I e disponibilidade (desktop-chat 6.4 e 6.5; FR-019, FR-038, FR-039, FR-044)
  assistantNoticeTitle: "Aviso antes de usar o Claude Haiku",
  assistantNoticeLeaves: "O que sai da máquina",
  assistantNoticeStays: "O que fica na máquina",
  assistantNoticeAccept: "Aceitar o aviso",
  assistantNoticeAccepting: "Registrando o aceite…",
  assistantNoticeAcceptedOn: "Aviso aceito",
  assistantNoticeNewVersion: "O aviso mudou e precisa de um novo aceite.",
  assistantNoticeLoadFailed: "Não foi possível ler o aviso.",
  assistantNoticeAcceptFailed: "Não foi possível registrar o aceite.",
  chatBlockedNotice: "Aceite o aviso para perguntar ao Claude Haiku.",
  chatBlockedKey: "Guarde a chave da Anthropic nas Configurações para perguntar ao Claude Haiku.",
  chatBlockedUnavailable: "O assistente não está disponível agora; veja o motivo acima.",
  availabilityTitle: "Assistente indisponível",
  availabilityRecheck: "Verificar de novo",
  availabilityChecking: "Verificando…",
  availabilityLoadFailed: "Não foi possível consultar a disponibilidade do assistente.",
  availabilityFix_credential_not_delivered:
    "A chave da Anthropic não está entregue ao assistente. Guarde a chave em Configurações; se ela já está guardada, suba a infraestrutura para entregá-la.",
  availabilityFix_notice_not_accepted: "O aviso ainda não foi aceito. Leia e aceite o aviso acima.",
  availabilityFix_local_provider_not_ready:
    "O Ollama não está pronto ou o modelo local escolhido não está na lista. Veja o guia do modo local em Configurações.",
  availabilityFix_local_provider_unreachable_from_runtime:
    "O Ollama não é alcançado a partir da API local. Confira a porta e o guia do modo local em Configurações.",
  availabilityFix_settings_unreadable:
    "Não foi possível ler a configuração do assistente. Confira a infraestrutura e verifique de novo.",
  availabilityFix_unknown: "Há um motivo de indisponibilidade que este app não conhece; veja a mensagem acima.",
  chatShortcutInfra: "Abrir a infraestrutura",
  chatShortcutSettings: "Abrir as Configurações",
  chatErrorFallback_app_token_invalid: "O app não foi aceito pela API local. Confira a infraestrutura.",
  chatErrorFallback_assistant_not_configured: "A API local ainda não está configurada para o assistente. Confira a infraestrutura.",
  chatErrorFallback_database_unavailable: "O banco de dados da infraestrutura não está acessível. Confira a infraestrutura.",
  chatErrorFallback_index_test_scope: "A infraestrutura está em modo de teste e não atende o acervo real. Confira a infraestrutura.",
  chatErrorFallback_assistant_unavailable: "O assistente não está disponível agora. Veja as Configurações do assistente.",

  // Propostas de ação do assistente (desktop-chat 7.1 e 7.2; FR-030 a FR-032)
  chatProposalTitle: "Proposta do assistente",
  chatProposalKind_convert: "Converter o documento",
  chatProposalKind_reprocess: "Reprocessar o documento",
  chatProposalKindUnknown: "Ação proposta",
  chatProposalDocument: "Documento",
  chatProposalEngine: "Motor",
  chatProposalReasonLabel: "Texto do assistente, não validado",
  chatProposalState_pending: "Aguardando a sua decisão",
  chatProposalState_confirmed: "Você confirmou: o processamento foi pedido",
  chatProposalState_declined: "Recusada",
  chatProposalState_failed: "Não foi executada",
  chatProposalState_unknown: "Estado desconhecido",
  chatProposalConfirm: "Confirmar",
  chatProposalDecline: "Recusar",
  chatProposalWorking: "Enviando…",
  chatProposalFailureLabel: "Motivo",
  chatProposalReadOnly: "Conversa só para leitura: a proposta não pode ser decidida aqui.",
  chatProposalJobLabel: "Processamento",
  chatProposalJobRead: "status lido às",
  chatProposalOpenProcessing: "Abrir o processamento",
  chatOpenProcessingUnavailable: "O projeto deste documento não está entre os projetos ativos; abra-o em Projetos.",
  chatProposalAnnounce_confirmed: "Você confirmou a proposta.",
  chatProposalAnnounce_declined: "Proposta recusada.",
  chatProposalAnnounce_failed: "A proposta não foi executada.",
  chatProposalAnnounceError: "Não foi possível decidir a proposta.",
} as const;

/** Texto de `apiUnavailable`: cita a porta em uso quando conhecida (project-api-usage.md). */
export function apiUnavailableAt(port?: number): string {
  const where = port !== undefined ? ` em 127.0.0.1:${port}` : "";
  return `Os serviços locais não estão acessíveis${where}. ${messages.apiUnavailableHint}`;
}

/** Custo de uma conversa na lista (FR-020): `computed_usd` como valor e as demais contagens à parte, nunca somadas. */
export function chatCostSummary(cost: {
  computed_usd: string;
  computed_messages: number;
  local_zero_messages: number;
  unknown_messages: number;
  unavailable_messages: number;
}): string {
  const parts: string[] = [];
  if (cost.computed_messages > 0) parts.push(`US$ ${cost.computed_usd.replace(".", ",")}`);
  if (cost.local_zero_messages > 0) parts.push(`${cost.local_zero_messages} ${messages.chatCostLocalZero}`);
  const notComputed = cost.unknown_messages + cost.unavailable_messages;
  if (notComputed > 0) parts.push(`${notComputed} ${notComputed === 1 ? "resposta não calculada" : "respostas não calculadas"}`);
  return parts.length === 0 ? messages.chatCostNone : parts.join(" · ");
}

/** Quantas mensagens ainda estão acima da janela mostrada (botão "Carregar anteriores"). */
export function chatEarlierCount(count: number): string {
  return `${count} ${count === 1 ? "mensagem anterior" : "mensagens anteriores"}`;
}

/** Indicação de progresso do `tool_round` (FR-011): só o número da rodada, nunca argumentos nem resultados. */
export function chatToolRoundText(round: number): string {
  return `Consultando o acervo, rodada ${round}`;
}

/** Progresso de uma operação de adicionar: "Copiando: 3 de 10"; sem total (listagem), só a contagem. */
export function addProgressText(phase: "listing" | "copying" | "registering", done: number, total: number | null): string {
  const label =
    phase === "listing" ? messages.progressListing : phase === "copying" ? messages.progressCopying : messages.progressRegistering;
  return total === null ? `${label}: ${done}` : `${label}: ${done} de ${total}`;
}

export type MessageKey = keyof typeof messages;

export function t(key: MessageKey): string {
  return messages[key];
}

/**
 * Contexto em que o erro ocorreu: muda o texto de `folderUnavailable`, `notFound`, `outsideFolder` e
 * `tooLarge`. `source` é a pasta de uma fonte de projeto (adicionar ou "Atualizar pasta").
 */
export type ErrorContext = "folder" | "document" | "image" | "link" | "settings" | "source";

/** Texto em português para um código de erro (contracts/commands.md §Erros). */
export function errorMessage(code: ErrorCode, context: ErrorContext = "document"): string {
  switch (code) {
    case "noFolderOpen":
      return messages.noFolderOpen;
    case "folderUnavailable":
      if (context === "source") return messages.sourceFolderUnavailable;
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
    case "apiUnavailable":
      return apiUnavailableAt();
    case "apiError":
      return messages.apiGenericError;
    case "dataDirUnavailable":
      return messages.dataDirGone;
    case "selectionExpired":
      return "A seleção expirou; escolha a pasta ou o arquivo de novo.";
    case "invalidName":
      return messages.nameRequired;
    case "projectArchived":
      return messages.archivedProjectNote;
    case "keychainUnavailable":
      return "Não foi possível guardar a chave com segurança.";
    case "conversationBusy":
      return "Esta conversa já está gerando uma resposta. Aguarde ou pare antes de perguntar de novo.";
    case "generationLimit":
      return "Há respostas demais sendo geradas ao mesmo tempo. Aguarde uma terminar ou pare uma delas para fazer outra pergunta.";
    case "validationFailed":
      return "A pergunta não é válida. Escreva de 1 a 4000 caracteres, sem caracteres de controle.";
    case "io":
      return context === "image" ? messages.imageReadError : messages.ioError;
    case "operationInProgress":
      return messages.infraError_operationInProgress;
    case "anotherInstance":
      return messages.infraError_anotherInstance;
    case "dockerNotReady":
      return messages.infraError_dockerNotReady;
    case "repoInvalid":
      return messages.infraError_repoInvalid;
    case "dataDirInvalid":
      return messages.infraError_dataDirInvalid;
    case "imagesMissing":
      return messages.infraError_imagesMissing;
    case "confirmationRequired":
      return messages.infraError_confirmationRequired;
    case "insufficientDisk":
      return messages.infraError_insufficientDisk;
    case "invalidParams":
      return messages.infraError_invalidParams;
    case "dockerUnavailable":
      return messages.infraError_dockerUnavailable;
    case "portInUse":
      return messages.infraError_portInUse;
    case "serviceUnhealthy":
      return messages.infraError_serviceUnhealthy;
    case "stopFailed":
      return messages.infraError_stopFailed;
    case "scriptFailed":
      return messages.infraError_scriptFailed;
    case "modelsMissing":
      return messages.infraError_modelsMissing;
    case "stackNotRunning":
      return messages.infraError_stackNotRunning;
    case "workerExited":
      return messages.infraError_workerExited;
    case "downloadFailed":
      return messages.infraError_downloadFailed;
    case "invalidStackSettings":
      return messages.infraError_invalidStackSettings;
    case "tunnelNotConfigured":
      return messages.sharingError_tunnelNotConfigured;
    case "tunnelTokenFileInvalid":
      return messages.sharingError_tunnelTokenFileInvalid;
    case "gatewayUnhealthy":
      return messages.sharingError_gatewayUnhealthy;
    case "tunnelStartFailed":
      return messages.sharingError_tunnelStartFailed;
    case "tunnelStopFailed":
      return messages.sharingError_tunnelStopFailed;
    case "tunnelRunning":
      return messages.sharingError_tunnelRunning;
    case "composeProfilesSet":
      return messages.sharingError_composeProfilesSet;
    case "indexModelsMissing":
      return messages.infraError_indexModelsMissing;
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

// ---------------------------------------------------------------------------------------------
// Infraestrutura: tabelas por enum (o teste de 9.1.4 confere que cada valor tem texto em português)
// e funções de composição de frases.
// ---------------------------------------------------------------------------------------------

export const runtimeNames: Record<RuntimeKind, string> = {
  dockerDesktop: "Docker Desktop",
  orbstack: "OrbStack",
  colima: "colima",
};

export const runtimeStateLabels: Record<RuntimeState, string> = {
  notInstalled: "não instalado",
  stopped: "instalado, parado",
  running: "em execução",
};

export const serviceNames: Record<ServiceName, string> = {
  postgres: "Banco de dados (Postgres)",
  rabbitmq: "Fila de trabalhos (RabbitMQ)",
  api: "API do projeto",
};

/** Nome curto do serviço, usado dentro de frases ("A porta 5432 do Postgres…"). */
export const serviceShortNames: Record<ServiceName, string> = {
  postgres: "Postgres",
  rabbitmq: "RabbitMQ",
  api: "API",
};

export const serviceStateLabels: Record<ServiceState, string> = {
  stopped: "parado",
  starting: "iniciando",
  healthy: "saudável",
  unhealthy: "com problema",
};

export const poolStateLabels: Record<WorkerPoolState, string> = {
  stopped: "parado",
  starting: "iniciando",
  running: "em execução",
  stopping: "encerrando",
  crashed: "parado de forma inesperada",
  orphanFound: "grupo de uma sessão anterior encontrado",
};

export const workerExitReasonMessages: Record<WorkerExitReason, string> = {
  stopped: "Os workers foram encerrados normalmente.",
  failure: "Os workers terminaram por uma falha. Veja as últimas mensagens dos workers.",
  usage: "Os workers recusaram as opções recebidas. Confira se a pasta do repositório está atualizada.",
  queueExtraMissing:
    "Faltam componentes da fila de conversão no ambiente do repositório. Atualize esse ambiente fora do app e tente de novo.",
  credentials:
    "O RabbitMQ recusou as credenciais dos workers, ou elas estão ausentes. Confira o arquivo de parâmetros da infraestrutura.",
  topology: "A configuração da fila é incompatível com a versão dos workers. Atualize o repositório e tente de novo.",
  killed: "Os workers foram encerrados à força pelo sistema.",
  unknown: "Os workers de uma sessão anterior não estão mais em execução.",
};

export const summaryLabels: Record<Summary, string> = {
  healthy: "saudável",
  partial: "parcial",
  stopped: "parada",
};

export const stepNames: Record<StepKind, string> = {
  images: messages.stepImages,
  models: messages.stepModels,
  indexModels: messages.stepIndexModels,
};

export const stepStateLabels: Record<StepState, string> = {
  pending: "pendente",
  downloading: "baixando",
  done: "concluída",
  failed: "falhou",
};

export const stepItemNames: Record<StepKind, string> = {
  images: "imagens",
  models: "modelos",
  indexModels: "modelos de indexação",
};

export const downloadFailureMessages: Record<DownloadFailure, string> = {
  noNetwork: "Sem conexão com a internet. Conecte-se e tente de novo.",
  diskFull: "O disco ficou cheio durante o download. Libere espaço e tente de novo.",
  interrupted: "O download foi interrompido. Tente de novo para retomar.",
  other: "O download falhou por um motivo não identificado. Veja os detalhes técnicos e tente de novo.",
  integrity: "Os arquivos baixados não conferem com o registro de integridade. Tente de novo.",
  endpointRefused: "O endereço de download dos modelos foi alterado no ambiente e o app recusou o download.",
  offlineRefused: "O modo offline do Hugging Face está ligado no ambiente e o app recusou o download.",
  embeddingsExtraMissing: "Faltam as dependências de indexação no repositório. Rode `uv sync --extra embeddings` e tente de novo.",
  registryUnavailable:
    "Não foi possível ler o registro de integridade dos modelos. Confira a pasta do repositório em Configurações; o download não foi oferecido.",
};

/**
 * Motivo da falha de um download; `diskFull` cita quanto falta quando o resultado da operação o traz (FR-015).
 * Sem o valor, cai no texto genérico de `downloadFailureMessages`.
 */
export function downloadFailureText(failure: DownloadFailure, shortfallBytes: number | null = null): string {
  if (failure === "diskFull" && shortfallBytes !== null && shortfallBytes > 0) {
    return `Faltam cerca de ${formatBytes(shortfallBytes)} de espaço livre em disco para baixar os modelos. Libere espaço e tente de novo.`;
  }
  return downloadFailureMessages[failure];
}

// ---- desktop-index: worker de embeddings e etapa de modelos de indexação (FR-004, FR-008, FR-012 a FR-015) ----

/** Comando mostrado como texto copiável quando faltam as dependências de indexação (FR-008); o app nunca o executa. */
export const EMBEDDINGS_EXTRA_COMMAND = "uv sync --extra embeddings";

export const embedWorkerStateLabels: Record<EmbedWorkerState, string> = {
  stopped: "parado",
  starting: "iniciando",
  running: "em execução",
  stopping: "encerrando",
  crashed: "parado de forma inesperada",
  orphanFound: "worker de uma sessão anterior encontrado",
  adopted: "em execução (iniciado numa sessão anterior)",
};

export const embedExitReasonMessages: Record<EmbedExitReason, string> = {
  stopped: "O worker de embeddings foi encerrado normalmente.",
  killed: "O worker de embeddings foi encerrado à força pelo sistema.",
  usage: "O worker de embeddings recusou as opções recebidas. Confira se a pasta do repositório está atualizada.",
  embeddingsExtraMissing: `Faltam as dependências de indexação no ambiente do repositório. Rode \`${EMBEDDINGS_EXTRA_COMMAND}\` fora do app e reinicie o worker.`,
  credentials:
    "O RabbitMQ recusou as credenciais do worker de embeddings, ou elas estão ausentes. Confira o arquivo de parâmetros da infraestrutura.",
  topology: "A configuração das filas do índice é incompatível com a versão do worker. Atualize o repositório e tente de novo.",
  modelsUnavailable:
    "Modelos indisponíveis: os modelos de indexação estão ausentes, foram alterados ou não constam do registro de integridade. Prepare-os de novo na lista da primeira execução.",
  failure: "O worker de embeddings terminou por uma falha. Veja as últimas mensagens do worker.",
  unknown: "O worker de embeddings de uma sessão anterior não está mais em execução.",
};

export function embedWorkerAriaLabel(state: EmbedWorkerState): string {
  return `Worker de embeddings: ${embedWorkerStateLabels[state]}`;
}

/** Anúncio ao leitor de tela de uma mudança de estado do worker de embeddings (FR-035a). */
export function embedWorkerAnnouncement(state: EmbedWorkerState): string {
  return `Worker de embeddings ${embedWorkerStateLabels[state]}.`;
}

export const embedWorkerMessages = {
  title: "Worker de embeddings",
  hint: "Processo que transforma os documentos em vetores para a busca. Iniciado e encerrado por este app.",
  memoryWarning: "A memória livre está baixa para os modelos de indexação. O worker segue em execução e pode ficar lento.",
  start: "Iniciar worker de embeddings",
  restart: "Reiniciar",
  restartLabel: "Reiniciar worker de embeddings",
  stop: "Parar worker de embeddings",
  started: "Worker de embeddings em execução.",
  alreadyRunning: "O worker de embeddings já estava em execução.",
  stoppedNotice: "Worker de embeddings parado.",
  alreadyStopped: "O worker de embeddings já estava parado.",
  closing: "O worker de embeddings está sendo encerrado.",
  adoptedNote: "Este worker foi iniciado numa sessão anterior do app e continua em uso.",
  prepareModels: "Preparar modelos de indexação",
  modelsPendingHint: "Antes de iniciar o worker, prepare os modelos de indexação na lista da primeira execução.",
  verifiedAt: "Verificado às",
  noLines: "O worker de embeddings ainda não emitiu mensagens.",
  keepOrphan: "Continuar usando",
  stopOrphan: "Parar",
  orphanOfferLabel: "Worker de embeddings de uma sessão anterior",
  copied: "Comando copiado.",
  copyFailed: "Não foi possível copiar. Selecione o texto do comando e copie manualmente.",
  orphanFound: "Um worker de embeddings de uma sessão anterior continua em execução. Escolha continuar usando ou parar.",
  deviceLabel: "Dispositivo",
  copyCommand: "Copiar comando",
  commandLabel: "Comando para instalar as dependências de indexação",
  lastLines: "Últimas mensagens do worker de embeddings",
} as const;

/** Etapa "Modelos de indexação" da primeira execução (FR-010 a FR-015). */
export const indexModelsMessages = {
  pending: "Os modelos de indexação ainda não foram preparados.",
  downloading: "Baixando os modelos de indexação…",
  verifying: "Conferindo os arquivos contra o registro de integridade…",
  /** Rótulo do estado da etapa concluída (FR-013): no lugar de "concluída". */
  doneLabel: "preparados",
  done: "Modelos de indexação preparados (último download concluído pelo app).",
  doneNote: "O app não confere o cache: “preparados” é o estado do último download que ele concluiu.",
  failed: "O download dos modelos de indexação falhou.",
  prepare: "Preparar modelos de indexação",
  retry: "Tentar de novo",
  sizeUnknown: "tamanho aproximado indisponível",
  lastMessage: "Última mensagem do download às",
  announceDone: "Modelos de indexação preparados.",
  announceFailed: "O download dos modelos de indexação falhou.",
} as const;

/** Rótulo do estado da etapa: a de modelos de indexação concluída diz "preparados" (FR-013), as demais usam o comum. */
export function stepStateLabel(step: Pick<FirstRunStep, "step" | "state">): string {
  return step.step === "indexModels" && step.state === "done" ? indexModelsMessages.doneLabel : stepStateLabels[step.state];
}

export function indexModelsCurrentText(model: string): string {
  return `Baixando o modelo ${model}…`;
}

export function indexModelsVerifiedText(model: string): string {
  return `Modelo ${model} conferido.`;
}

/** Quantos modelos já foram conferidos, no mesmo molde de `progressText` para a etapa. */
export function indexModelsProgressText(step: FirstRunStep): string {
  return `${step.itemsDone} de ${step.itemsTotal} modelos conferidos`;
}

export const operationKindLabels: Record<OperationKind, string> = {
  startStack: "Iniciando a infraestrutura",
  stopStack: "Parando a infraestrutura",
  startWorkers: "Iniciando os workers",
  stopWorkers: "Parando os workers",
  prepareImages: "Preparando as imagens da infraestrutura",
  prepareModels: "Preparando os modelos de conversão",
  prepareIndexModels: "Preparando os modelos de indexação",
  startTunnel: "Ligando o túnel",
  stopTunnel: "Desligando o túnel",
  cutAccess: "Cortando o acesso externo",
};

export const operationStageMessages: Record<OperationStage, string> = {
  checkingRepo: "Conferindo a pasta do repositório…",
  checkingDataDir: "Conferindo a pasta de dados…",
  ensuringParams: "Preparando os parâmetros da infraestrutura…",
  validatingParams: "Validando os parâmetros…",
  checkingImages: "Conferindo as imagens…",
  pullingImages: "Baixando as imagens da infraestrutura…",
  buildingApi: "Preparando a imagem da API…",
  runningUp: "Iniciando os serviços e aguardando ficarem saudáveis…",
  runningDown: "Parando os serviços…",
  startingWorkers: "Iniciando os workers…",
  stoppingWorkers: "Encerrando os workers com calma…",
  forcingStop: "Forçando o encerramento dos workers…",
  checkingDisk: "Conferindo o espaço livre em disco…",
  downloadingModels: "Baixando os modelos de conversão…",
};

const FAILED_REPO_LIST_LIMIT = 6;

function joinMissing(missing: string[]): string {
  const shown = missing.slice(0, FAILED_REPO_LIST_LIMIT).join(", ");
  return missing.length > FAILED_REPO_LIST_LIMIT ? `${shown} e mais ${missing.length - FAILED_REPO_LIST_LIMIT}` : shown;
}

export function repoMessage(repo: RepoCheck): string {
  const missing = repo.missing.length > 0 ? ` Faltam: ${joinMissing(repo.missing)}.` : "";
  const table: Record<RepoStatus, string> = {
    ok: "A pasta do repositório foi verificada e está pronta.",
    notSet: "Nenhuma pasta do repositório foi indicada. Indique-a em Configurações.",
    missingFolder: "A pasta do repositório indicada não existe mais. Indique-a de novo em Configurações.",
    missingStackFiles: `A pasta indicada não tem os arquivos da infraestrutura (compose e scripts).${missing}`,
    missingProjectFiles: `A pasta indicada não tem os arquivos do projeto necessários para os workers.${missing}`,
    uvNotFound: "O programa uv não foi encontrado neste Mac. Instale-o fora do app e verifique de novo.",
    uvUntrusted:
      "O programa uv foi encontrado neste Mac, mas o artigo2md não pode usá-lo: ele pertence a outra conta de usuário ou pode ser alterado por outras contas. Por segurança, o app só executa programas da sua conta ou do sistema. Peça a quem administra este Mac para reinstalar o uv pela sua conta e depois clique em “Verificar novamente”.",
    uvEnvBroken:
      "O ambiente do uv da pasta indicada não está pronto para iniciar os workers. Prepare-o fora do app e verifique de novo.",
    modelsUnsupported:
      "A pasta do repositório indicada tem uma versão incompatível com este app: falta o comando de preparação de modelos ou o contrato mudou. Atualize o repositório e verifique de novo.",
  };
  return table[repo.status];
}

export const dataDirStatusMessages: Record<DataDirStatus, string> = {
  ok: "A pasta de dados está pronta.",
  missing: "A pasta de dados não existe e não foi possível criá-la. Escolha outra em Configurações.",
  notDirectory: "O caminho da pasta de dados não é uma pasta. Escolha outra em Configurações.",
  notWritable: "Sem permissão de escrita na pasta de dados. Escolha outra em Configurações.",
  notCanonical: "O caminho da pasta de dados passa por um atalho (link simbólico). Escolha outra em Configurações.",
  forbidden: "Esta pasta é ampla demais para guardar os dados. Escolha outra em Configurações.",
};

export function dataDirMessage(check: DataDirCheck): string {
  return dataDirStatusMessages[check.status];
}

/** Situação geral do runtime (FR-002), em frases para pessoa não técnica. */
export function runtimeMessage(report: RuntimeReport): string {
  switch (report.overall) {
    case "ready":
      return report.inUse
        ? `Docker pronto. Em uso: ${runtimeNames[report.inUse]}.`
        : "Docker pronto.";
    case "noRuntime":
      return "Nenhum runtime Docker foi encontrado neste Mac.";
    case "stopped": {
      const installed = report.runtimes.filter((r) => r.state === "stopped").map((r) => runtimeNames[r.kind]);
      return installed.length > 0
        ? `${installed.join(" e ")} ${installed.length > 1 ? "estão instalados" : "está instalado"}, mas não ${installed.length > 1 ? "estão" : "está"} em execução. Abra-${installed.length > 1 ? "os" : "o"} para continuar.`
        : "O runtime Docker está instalado, mas não está em execução.";
    }
    case "composeMissing":
      return "O Docker está em execução, mas falta o Docker Compose. Sem ele, não é possível iniciar a infraestrutura.";
    case "ambiguous":
      return "Mais de um runtime Docker está em execução e não foi possível saber qual está em uso. Feche os que não for usar e verifique de novo.";
    case "dockerUntrusted":
      return "O Docker foi encontrado neste Mac, mas o artigo2md não pode usá-lo: o programa do Docker pertence a outra conta de usuário ou pode ser alterado por outras contas. Por segurança, o app só executa programas da sua conta ou do sistema. Peça a quem administra este Mac para reinstalar o Docker pela sua conta e depois clique em “Verificar novamente”.";
  }
}

export function summaryText(summary: Summary | null): string {
  return summary === null ? "verificando" : summaryLabels[summary];
}

/** Texto visível do indicador da barra lateral: nunca só cor (FR-042 c). */
export function summaryIndicatorText(summary: Summary | null): string {
  return `${messages.navInfra}: ${summaryText(summary)}`;
}

/** Rótulo acessível do indicador (VoiceOver). */
export function summaryAriaLabel(summary: Summary | null): string {
  return `${messages.infraIndicatorLabel}: ${summaryText(summary)}`;
}

export function serviceAriaLabel(service: ServiceName, state: ServiceState): string {
  return `${serviceNames[service]}: ${serviceStateLabels[state]}`;
}

const BYTE_UNITS = ["B", "KB", "MB", "GB", "TB"] as const;

/** Volume legível em português (separador decimal vírgula; unidades de 1000, como o texto "cerca de 3 GB"). */
export function formatBytes(bytes: number): string {
  let value = Math.max(0, bytes);
  let unit = 0;
  while (value >= 1000 && unit < BYTE_UNITS.length - 1) {
    value /= 1000;
    unit += 1;
  }
  const text = unit === 0 ? String(Math.round(value)) : value.toLocaleString("pt-BR", { maximumFractionDigits: 1 });
  return `${text} ${BYTE_UNITS[unit]}`;
}

/** Hora local (pt-BR) de um instante ISO 8601; vazio ou inválido vira "ainda não verificado". */
export function formatTime(iso: string | null): string {
  if (!iso) return messages.notCheckedYet;
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return messages.notCheckedYet;
  return date.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

/**
 * Mensagem principal do resultado de uma operação. Cita serviço, porta, espaço que falta e motivo
 * do download quando o retrato os traz; nunca devolve texto técnico em inglês.
 */
export function operationResultMessage(result: OperationResult): string {
  if (result.ok) return "";
  const code = result.code ?? "scriptFailed";
  const service = result.service as ServiceName | null;
  const name = service && service in serviceShortNames ? serviceShortNames[service] : null;
  switch (code) {
    case "portInUse":
      return result.port !== null && name
        ? `A porta ${result.port} do ${name} está em uso por outro programa. Libere a porta ou troque-a em Configurações, na área avançada.`
        : messages.infraError_portInUse;
    case "serviceUnhealthy":
      return name
        ? `O serviço ${name} não ficou saudável a tempo. Veja os detalhes técnicos.`
        : messages.infraError_serviceUnhealthy;
    case "insufficientDisk":
      return result.shortfallBytes !== null
        ? `Faltam cerca de ${formatBytes(result.shortfallBytes)} de espaço livre em disco. Libere espaço e tente de novo.`
        : messages.infraError_insufficientDisk;
    case "downloadFailed":
      return result.failure ? downloadFailureMessages[result.failure] : messages.infraError_downloadFailed;
    default:
      return errorMessage(code, "document");
  }
}

/** Frase de progresso de um download (FR-032): percentual, ou volume + itens + hora, ou espera. */
export function progressText(step: FirstRunStep): string {
  const items = `${step.itemsDone} de ${step.itemsTotal} ${stepItemNames[step.step]}`;
  if (step.totalBytes !== null && step.totalBytes > 0 && step.downloadedBytes !== null) {
    const percent = Math.min(100, Math.floor((step.downloadedBytes / step.totalBytes) * 100));
    return `${percent}% concluído (${formatBytes(step.downloadedBytes)} de ${formatBytes(step.totalBytes)}) · ${items}`;
  }
  if (step.downloadedBytes === null && step.updatedAt === null) return `${messages.progressWaiting} ${items}`;
  const parts = [step.downloadedBytes !== null ? `${formatBytes(step.downloadedBytes)} baixados` : null, items];
  if (step.updatedAt) parts.push(`${messages.lastUpdate} ${formatTime(step.updatedAt)}`);
  return parts.filter(Boolean).join(" · ");
}

/** Confirmação em português antes de qualquer download (FR-031). */
export function downloadConfirmText(step: FirstRunStep): string {
  const size = step.approxSize === "" ? "" : `${messages.approxSizeLabel}: ${step.approxSize}. `;
  const note = step.step === "indexModels" ? ` ${indexModelsMessages.doneNote}` : "";
  return `Para baixar ${stepNames[step.step].toLowerCase()} é preciso estar conectado à internet, só nesta etapa. ${size}${messages.locationLabel}: ${step.location}.${note} Deseja baixar agora?`;
}

export function poolAriaLabel(pool: WorkerPool): string {
  return `${messages.sectionPool}: ${poolStateLabels[pool.state]}`;
}

/** Rodapé da árvore do projeto: quantos documentos ainda não foram processados. */
export function notProcessedText(count: number): string {
  return count === 1 ? "1 documento não processado" : `${count} documentos não processados`;
}


// ---- desktop-sharing: estados do túnel e do token, motivos e resultados do registro de acessos ----

/** Estado do túnel em texto (FR-001); nunca só cor. */
export const tunnelStateLabels: Record<TunnelState, string> = {
  off: "desligado",
  starting: "ligando",
  on: "ligado",
  problem: "com problema",
};

/** Por que o túnel está "com problema" (ou desligado por falta de Docker); texto de `messages`, nunca dado do sistema. */
export const tunnelReasonMessages: Record<TunnelReason, string> = {
  probeFailed: "Não foi possível verificar o túnel agora. A próxima verificação tenta de novo.",
  gatewayUnhealthy: "O gateway deixou de estar saudável, e o túnel depende dele.",
  containerState: "O contêiner do túnel não está em execução normal.",
  runtimeUnavailable: "O Docker não está disponível, então o túnel não pode ser verificado nem ligado.",
};

/** Resultado da validação do arquivo do token do túnel, um texto próprio por motivo (FR-009, US6). */
export const tokenFileStatusMessages: Record<TokenFileStatus, string> = {
  notConfigured: "Nenhum arquivo do token do túnel foi indicado ainda. Escolha o arquivo para poder ligar o túnel.",
  ok: "Arquivo do token do túnel válido.",
  notAbsolute: "O caminho indicado não é absoluto. Escolha o arquivo pelo seletor.",
  missing: "O arquivo indicado não existe mais. Escolha o arquivo de novo.",
  notRegularFile: "O caminho indicado não é um arquivo comum. Pastas e links simbólicos não são aceitos.",
  empty: "O arquivo indicado está vazio.",
  unreadable: "Este app não tem permissão para ler o arquivo indicado.",
  insideRepo: "O arquivo está dentro da pasta do repositório. Guarde o token do túnel fora dela para que não seja versionado por engano.",
  unsupportedChars:
    "O caminho do arquivo tem caracteres que não podem ser gravados com segurança na configuração: caracteres de controle, $, aspas, # ou espaço no começo ou no fim.",
};

export const tokenStateLabels: Record<TokenState, string> = {
  active: "ativo",
  expired: "expirado",
  revoked: "revogado",
};

/** Motivo de bloqueio de token ativo, com o que fazer para reabilitar (FR-023). */
export const blockedReasonMessages: Record<BlockedReason, string> = {
  cost_cap_reached:
    "Teto de custo atingido: o token está bloqueado. Para reabilitar o acesso, emitir outro token ou apagar conversas externas dele, o que devolve orçamento.",
  unpriced_limit_reached:
    "Limite de respostas sem custo calculado atingido: o token está bloqueado. Para reabilitar o acesso, emitir outro token ou apagar conversas externas dele, o que devolve orçamento.",
};

/**
 * Tradução da lista fechada de `outcome` (22 valores de `docs/specs/chat-gateway/data-model.md`, AccessRecord). Cada
 * texto descreve a situação que a tabela do documento associa ao valor; nada além dela.
 */
export const accessOutcomeLabels: Record<AccessOutcome, string> = {
  accepted: "Pedido atendido",
  token_invalid: "Token ausente, fora do formato ou desconhecido",
  token_expired: "Token expirado",
  token_revoked: "Token revogado",
  project_not_allowed: "Projeto fora do escopo do token, inexistente ou excluído",
  not_found: "Conversa de outro token ou inexistente",
  route_not_found: "Rota ou método que o gateway não tem",
  rate_limited: "Limite de requisições do token atingido",
  origin_blocked: "Origem bloqueada por excesso de recusas",
  cost_cap_reached: "Teto de custo do token atingido",
  unpriced_limit_reached: "Limite de respostas sem custo calculado atingido",
  generation_limit: "Limite de gerações simultâneas atingido",
  origin_not_allowed: "Origem do navegador fora da lista permitida",
  invalid_request: "Pedido malformado",
  validation_failed: "Valor fora da faixa ou campo obrigatório ausente",
  payload_too_large: "Corpo do pedido grande demais",
  unsupported_media_type: "Tipo de conteúdo não aceito",
  conversation_busy: "A conversa já estava gerando uma resposta",
  project_archived: "Projeto arquivado",
  assistant_unavailable: "Assistente ou índice indisponível",
  unavailable: "API ou banco inalcançável",
  internal_error: "Falha interna",
};

export const accessMethodLabels: Record<AccessMethod, string> = {
  GET: "GET",
  POST: "POST",
  PUT: "PUT",
  PATCH: "PATCH",
  DELETE: "DELETE",
  HEAD: "HEAD",
  OPTIONS: "OPTIONS",
  OTHER: "Outro",
};

export const accessSourceLabels: Record<AccessSource, string> = {
  api: "API",
  gateway: "gateway",
};

/** Só chave própria da tabela conta: nomes herdados do protótipo (`constructor`, `toString`) são valor desconhecido. */
function knownLabel(table: Readonly<Record<string, string>>, value: string): string {
  return Object.hasOwn(table, value) ? (table[value] as string) : value;
}

/** Estado do token pelo texto em português; estado novo da API aparece pelo valor original (SC-009). */
export function tokenStateLabel(state: string): string {
  return knownLabel(tokenStateLabels, state);
}

export function blockedReasonMessage(reason: string): string {
  return knownLabel(blockedReasonMessages, reason);
}

/** `outcome` pela tradução; valor fora da lista fechada aparece pelo original, nunca omitido (FR-025, SC-009). */
export function accessOutcomeLabel(outcome: string): string {
  return knownLabel(accessOutcomeLabels, outcome);
}

export function accessMethodLabel(method: string): string {
  return knownLabel(accessMethodLabels, method);
}

export function accessSourceLabel(source: string): string {
  return knownLabel(accessSourceLabels, source);
}

// ---- desktop-sharing: formulário de emissão de token (tarefa 6.1) ----

/** Nome em português do campo do formulário, usado ao citar a recusa da API (cita só o nome, nunca o valor; FR-018). */
export const tokenFieldNames: Record<"label" | "projectIds" | "expiresAt" | "costCapUsd", string> = {
  label: "Rótulo",
  projectIds: "Projetos liberados",
  expiresAt: "Validade",
  costCapUsd: "Teto de custo",
};

export function tokenRefusedField(field: string): string {
  return `A API recusou o campo “${field}”. Corrija esse campo e envie de novo; o restante do formulário foi mantido.`;
}

/** Custo calculado contra o teto, com os decimais exatamente como a API os devolveu (texto, sem converter; FR-023). */
export function tokenCostText(computed: string, cap: string): string {
  return `US$ ${computed} de US$ ${cap}`;
}

export function tokenUnpricedText(count: number, limit: number): string {
  return `${count} de ${limit} respostas sem custo calculado`;
}

export function tokenLocalZeroText(count: number): string {
  return count === 1 ? "1 resposta de custo zero em modelo local" : `${count} respostas de custo zero em modelo local`;
}

export function tokenProjectUnavailableText(id: number): string {
  return `${messages.tokenProjectUnavailable} (id ${id})`;
}

/** Resultado de uma revogação: só o que a API devolveu (quantas gerações em andamento foram encerradas). */
export function tokenRevokedText(label: string, cancelled: number): string {
  const generations =
    cancelled === 0
      ? "nenhuma geração em andamento foi encerrada"
      : cancelled === 1
        ? "1 geração em andamento foi encerrada"
        : `${cancelled} gerações em andamento foram encerradas`;
  return `Token “${label}” revogado: ${generations}.`;
}

/** Data e hora locais (pt-BR) de um instante ISO 8601; valor que não é data aparece pelo original. */
export function formatDateTime(iso: string | null, withSeconds = false): string {
  if (iso === null || iso === "") return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: withSeconds ? "medium" : "short" });
}

/** Tokens revogados e gerações encerradas no corte: só os números que a API devolveu, nunca estimados (FR-015). */
export function cutTokensRevokedText(revoked: number | null, cancelled: number | null): string {
  const tokens = revoked === null ? "quantidade de tokens revogados não informada" : revoked === 1 ? "1 token revogado" : `${revoked} tokens revogados`;
  const generations =
    cancelled === null
      ? "quantidade de gerações encerradas não informada"
      : cancelled === 1
        ? "1 geração em andamento encerrada"
        : `${cancelled} gerações em andamento encerradas`;
  return `${tokens}; ${generations}.`;
}

/** Rótulos da preferência de saída (FR-013(b)); padrão "perguntar a cada vez". */
export const exitPolicyLabels: Record<ExitPolicy, string> = {
  ask: "Perguntar a cada vez",
  stopAndExit: "Sempre desligar e sair",
  exitWithoutStopping: "Sempre sair sem desligar",
};
