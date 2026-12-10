// Guia estático de configuração do túnel (feature desktop-sharing, FR-010; docs/specs/desktop-sharing/research.md,
// Decision 3). Conteúdo fixo, sem rede e sem abrir o navegador: só os fatos da tabela da research, cada passo com a fonte
// (endereço como texto copiável) e a data. Páginas da Cloudflare lidas em 2026-12-09; a data de cada fonte da Cloudflare
// é a de atualização da página (`dateModified`); a de cada fonte do repositório é a da conferência. Nomes de menu da
// Cloudflare ficam entre aspas, exatamente como na documentação; nenhum nome de menu, passo ou endereço é presumido.

/** Endereço do destino público no túnel da conta Cloudflare (`README.md`, "Gateway externo do chat"; `stack/compose.yaml`). */
export const SERVICE_URL = "http://gateway:8000";

const CLOUDFLARE = "https://developers.cloudflare.com";
const READ_ON = "2026-12-09";

export interface GuideSource {
  kind: "cloudflare" | "repo";
  /** Endereço da página (Cloudflare) ou arquivo e seção (repositório). */
  reference: string;
  /** `dateModified` da página (Cloudflare) ou data da conferência (repositório). */
  date: string;
}

export interface GuideStep {
  id: string;
  title: string;
  body: string;
  /** Textos que o usuário copia (endereços), mostrados como texto, nunca como link. */
  copyable?: string[];
  sources: GuideSource[];
}

const createTunnel: GuideSource = {
  kind: "cloudflare",
  reference: `${CLOUDFLARE}/cloudflare-one/connections/connect-networks/get-started/create-remote-tunnel/`,
  date: "2026-06-23",
};
const tunnelPermissions: GuideSource = {
  kind: "cloudflare",
  reference: `${CLOUDFLARE}/cloudflare-one/connections/connect-networks/configure-tunnels/remote-tunnel-permissions/`,
  date: "2026-12-03",
};
const runParameters: GuideSource = {
  kind: "cloudflare",
  reference: `${CLOUDFLARE}/cloudflare-one/connections/connect-networks/configure-tunnels/cloudflared-parameters/run-parameters/`,
  date: "2026-04-17",
};
const routing: GuideSource = {
  kind: "cloudflare",
  reference: `${CLOUDFLARE}/cloudflare-one/connections/connect-networks/routing-to-tunnel/`,
  date: "2026-10-15",
};
const readme: GuideSource = { kind: "repo", reference: "README.md, seção “Gateway externo do chat”", date: READ_ON };
const compose: GuideSource = { kind: "repo", reference: "stack/compose.yaml, serviço cloudflared", date: READ_ON };
const spec: GuideSource = { kind: "repo", reference: "docs/specs/desktop-sharing/spec.md, FR-009 e FR-010", date: READ_ON };

export const SHARING_GUIDE: readonly GuideStep[] = [
  {
    id: "create-tunnel",
    title: "Criar um túnel nomeado na sua conta Cloudflare",
    body:
      "No painel da Cloudflare, abra “Networking” > “Tunnels” e escolha “Create a tunnel”. Dê um nome ao túnel. " +
      "Para publicar o endereço depois, é preciso já ter um site (domínio) adicionado à sua conta Cloudflare.",
    sources: [createTunnel],
  },
  {
    id: "no-install",
    title: "Não instale o conector no seu Mac",
    body:
      "Se o painel da Cloudflare oferecer um comando para instalar o conector, não o execute: o conector (cloudflared) " +
      "já roda num contêiner da infraestrutura do app.",
    sources: [readme, compose],
  },
  {
    id: "copy-token",
    title: "Copiar o token do túnel",
    body:
      "Abra “Networking” > “Tunnels”, selecione o túnel, a aba “Overview” e o cartão “Tunnel token” (ele vem mascarado por " +
      "padrão e começa com eyJ). Quem tem acesso a esse token consegue rodar o túnel: trate-o como uma senha.",
    sources: [tunnelPermissions],
  },
  {
    id: "save-token-file",
    title: "Guardar o token num arquivo fora da pasta do repositório",
    body:
      "Cole o token num arquivo de texto guardado fora da pasta do repositório do artigo2md. O app nunca abre, mostra nem " +
      "copia o conteúdo desse arquivo: ele só registra o caminho, e o Docker monta o arquivo somente para leitura. A leitura " +
      "do token por arquivo exige o cloudflared 2025.4.0 ou posterior, e a versão da infraestrutura (2026.12.0) atende.",
    sources: [readme, runParameters, compose],
  },
  {
    id: "pick-file",
    title: "Indicar o arquivo no app",
    body:
      "Use o botão “Escolher arquivo…” desta tela. O app confere que o caminho é absoluto, que o arquivo existe, é comum, " +
      "não está vazio, pode ser lido e está fora do repositório, e então registra só o caminho.",
    sources: [spec],
  },
  {
    id: "publish-route",
    title: "Ligar o túnel e publicar o endereço",
    body:
      "Com o túnel ligado pelo app, volte à Cloudflare: no túnel, abra a aba “Routes” > “Add route” > “Published application”. " +
      "Preencha o subdomínio, escolha o “Domain” na lista, o caminho (opcional) e, em “Service URL”, o destino abaixo. " +
      "Publicar não exige o plano pago do Access, e qualquer pessoa na internet alcança o endereço publicado; por isso quem " +
      "controla o acesso são os tokens que você emite no app.",
    copyable: [SERVICE_URL],
    sources: [createTunnel, routing, readme],
  },
  {
    id: "rotate-token",
    title: "Se suspeitar de vazamento do token do túnel",
    body:
      "Quem tem o token do túnel pode rodá-lo. Na suspeita de vazamento, troque o token na Cloudflare, em “Rotate token” " +
      "(isso desconecta as réplicas existentes do túnel), e atualize o arquivo indicado no app. O corte do app (“Cortar todo " +
      "acesso externo”) desliga o túnel e revoga os tokens do gateway, mas não invalida o token do túnel.",
    sources: [tunnelPermissions],
  },
];
