// Ícones da interface: um caminho SVG por ícone, em grade de 16 px, desenhado só com traço.
// Ficam embutidos no pacote (nenhum recurso remoto, nenhuma dependência nova) e herdam a cor do texto.
// O componente `Icon.svelte` desenha o caminho; os que são preenchidos (play, stop) usam `filled`.

const FILE = "M4 1.75h5L12.25 5v8.25a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V2.75a1 1 0 0 1 1-1zM9 1.75V5h3.25";
const CIRCLE = "M2 8a6 6 0 1 0 12 0A6 6 0 0 0 2 8z";
const WINDOW = "M2.5 2.75h11a1 1 0 0 1 1 1v8.5a1 1 0 0 1-1 1h-11a1 1 0 0 1-1-1v-8.5a1 1 0 0 1 1-1z";

export const ICONS = {
  // Navegação
  folder: "M1.75 4.25v8a1 1 0 0 0 1 1h10.5a1 1 0 0 0 1-1v-6a1 1 0 0 0-1-1H8L6.4 3.25H2.75a1 1 0 0 0-1 1z",
  files:
    "M5.5 1.75h4l3 3v6.5a1 1 0 0 1-1 1h-6a1 1 0 0 1-1-1v-8.5a1 1 0 0 1 1-1zM9.5 1.75v3h3M4.5 4.5h-1a1 1 0 0 0-1 1v7.75a1 1 0 0 0 1 1H9a1 1 0 0 0 1-1v-1",
  activity: "M1.75 8h2.5l2-4.5 3.5 9 2-4.5h2.5",
  server:
    "M3 2.5h10a1 1 0 0 1 1 1V6a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V3.5a1 1 0 0 1 1-1zM3 9h10a1 1 0 0 1 1 1v2.5a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1zM4.6 4.75h.01M4.6 11.25h.01",
  sliders:
    "M2 4h6.5M11.5 4H14M2 8h1.5M6.5 8H14M2 12h7.5M12.5 12H14M8.5 4a1.5 1.5 0 1 0 3 0a1.5 1.5 0 0 0-3 0zM3.5 8a1.5 1.5 0 1 0 3 0a1.5 1.5 0 0 0-3 0zM9.5 12a1.5 1.5 0 1 0 3 0a1.5 1.5 0 0 0-3 0z",
  // Assistente: balão de conversa; pulso e elo (inteiro/partido) distinguem estados por forma, não só por cor
  chat: "M2.5 3.25h11a1 1 0 0 1 1 1v6.5a1 1 0 0 1-1 1H8L5 13.75v-3H2.5a1 1 0 0 1-1-1v-6.5a1 1 0 0 1 1-1z",
  pulse: "M1.75 8h2l1.5-3.5 2.5 7 1.75-5 1 1.5h3.75",
  linkSolid: "M6.5 9.5l3-3M5.75 7.25l-.9.9a2.5 2.5 0 0 0 3.5 3.5l.9-.9M10.25 8.75l.9-.9a2.5 2.5 0 0 0-3.5-3.5l-.9.9",
  linkBroken:
    "M6 10l-.9.9a2.5 2.5 0 0 1-3.5-3.5l.9-.9M10 6l.9-.9a2.5 2.5 0 0 1 3.5 3.5l-.9.9M7 5.25V3.5M5.25 7H3.5M9 10.75v1.75M10.75 9h1.75",
  panelLeft: `${WINDOW}M6 2.75v10.5`,
  panelBottom: `${WINDOW}M1.5 9.5h13`,

  // Ações
  play: "M5 3.2v9.6a.4.4 0 0 0 .62.34l7.3-4.8a.4.4 0 0 0 0-.68l-7.3-4.8A.4.4 0 0 0 5 3.2z",
  stop: "M4.5 3.5h7a1 1 0 0 1 1 1v7a1 1 0 0 1-1 1h-7a1 1 0 0 1-1-1v-7a1 1 0 0 1 1-1z",
  refresh: "M13.25 8a5.25 5.25 0 1 1-1.54-3.71M13.25 2.5v3h-3",
  plus: "M8 3v10M3 8h10",
  minus: "M3.5 8h9",
  search: "M2.5 7a4.5 4.5 0 1 0 9 0a4.5 4.5 0 0 0-9 0zM10.4 10.4 13.5 13.5",
  pencil: "M2.5 13.5l.75-3.1 7.6-7.6a1.25 1.25 0 0 1 1.77 0l.58.58a1.25 1.25 0 0 1 0 1.77l-7.6 7.6z",
  archive: "M2 3h12v3H2zM3 6v6.25a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6M6.5 9h3",
  unarchive: "M2 3h12v3H2zM3 6v6.25a1 1 0 0 0 1 1h8a1 1 0 0 0 1-1V6M8 12V8.25M6.25 10 8 8.25 9.750 10",
  export: "M8 10V2.5M4.75 5.75 8 2.5l3.25 3.25M2.5 10v2.25a1 1 0 0 0 1 1h9a1 1 0 0 0 1-1V10",
  download: "M8 2.5v7.75M4.75 7.25 8 10.5l3.25-3.25M2.5 13.25h11",
  close: "M4 4l8 8M12 4l-8 8",
  chevronRight: "M6 3.5 10.5 8 6 12.5",
  chevronDown: "M3.5 6 8 10.5 12.5 6",
  chevronLeft: "M10 3.5 5.5 8 10 12.5",
  chevronUp: "M3.5 10 8 5.5 12.5 10",

  // Árvore e arquivos
  file: FILE,
  fileText: `${FILE}M5.5 8.25h5M5.5 10.75h5`,
  link: "M6.75 9.25a2.75 2.75 0 0 0 3.9 0l2.1-2.1a2.75 2.75 0 0 0-3.9-3.9l-.7.7M9.25 6.75a2.75 2.75 0 0 0-3.9 0l-2.1 2.1a2.75 2.75 0 0 0 3.9 3.9l.7-.7",

  // Estado (formas diferentes: o estado nunca depende só da cor)
  statusIdle: "M2.5 8a5.5 5.5 0 1 0 11 0a5.5 5.5 0 0 0-11 0z",
  statusPending: `${CIRCLE}M8 4.75V8l2.25 1.4`,
  statusRunning: "M8 2a6 6 0 1 0 6 6M8 8h.01",
  statusOk: `${CIRCLE}M5.4 8.2l1.8 1.8 3.4-3.8`,
  statusFailed: `${CIRCLE}M6 6l4 4M10 6l-4 4`,
  statusCancelled: `${CIRCLE}M3.8 3.8l8.4 8.4`,
  statusUnknown: `${CIRCLE}M6.4 6.3a1.7 1.7 0 1 1 2.4 1.6c-.5.3-.8.6-.8 1.2M8 11.3h.01`,
  warning: "M8 2.4 14.2 13.2H1.8zM8 6.6v3M8 11.3h.01",

  // Infraestrutura
  grid: "M2.5 2.5H7V7H2.5zM9 2.5h4.5V7H9zM2.5 9H7v4.5H2.5zM9 9h4.5v4.5H9z",
  box: "M8 1.75 13.5 4.8v6.4L8 14.25 2.5 11.2V4.8zM2.5 4.8 8 7.9l5.5-3.1M8 7.9v6.35",
  database:
    "M3 4c0-1.1 2.2-2 5-2s5 .9 5 2-2.2 2-5 2-5-.9-5-2zM3 4v8c0 1.1 2.2 2 5 2s5-.9 5-2V4M3 8c0 1.1 2.2 2 5 2s5-.9 5-2",
  queue: "M2.5 3.25h11M2.5 6.4h11M2.5 9.6h11M2.5 12.75h6.5",
  api: "M5.5 4 2 8l3.5 4M10.5 4 14 8l-3.5 4M9 3 7 13",
  cpu: "M5 4h6a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zM6.5 1.75V4M9.5 1.75V4M6.5 12v2.25M9.5 12v2.25M1.75 6.5H4M1.75 9.5H4M12 6.5h2.25M12 9.5h2.25",
  terminal: `${WINDOW}M4.5 6l2.25 2L4.5 10M8.5 10.25h3`,

  // Compartilhamento externo: três nós ligados
  share:
    "M12.25 5.25a1.75 1.75 0 1 0 0-3.5 1.75 1.75 0 0 0 0 3.5zM3.75 9.75a1.75 1.75 0 1 0 0-3.5 1.75 1.75 0 0 0 0 3.5zM12.25 14.25a1.75 1.75 0 1 0 0-3.5 1.75 1.75 0 0 0 0 3.5zM5.3 6.9l5.4-2.8M5.3 9.1l5.4 2.8",
} as const;

export type IconName = keyof typeof ICONS;
