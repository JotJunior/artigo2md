# artigo2md

Converte PDFs — artigos científicos, livros, diretrizes, capítulos — em **Markdown**, no seu
próprio computador. Nada é enviado para a internet e não há custo por página.

Cada PDF é **inspecionado** antes (páginas escaneadas, tabelas, fórmulas), vai para o
**motor mais adequado**, e o resultado passa por uma **avaliação de qualidade**. Se ficou
ruim (por exemplo, o artigo cita "Tabela 2" e nenhuma tabela saiu), o próximo motor é tentado
automaticamente e o melhor resultado é mantido.

## Motores

| Motor | Licença | Papel | Peso | Instalação |
|---|---|---|---|---|
| [Docling](https://github.com/docling-project/docling) (IBM) | MIT | Principal: 2 colunas, tabelas estruturadas, OCR em páginas escaneadas (no Mac, OCR nativo da Apple) | pesado (~1–2 GB de modelos) | incluído |
| [MarkItDown](https://github.com/microsoft/markitdown) (Microsoft) | MIT | Último recurso para PDFs de texto corrido | leve | incluído |
| [pymupdf4llm](https://github.com/pymupdf/pymupdf4llm) | AGPL-3.0 | Reserva rápida: menos de 1 s por artigo, bom em 2 colunas | leve (~30 MB) | opcional: `uv sync --extra pymupdf` |
| [MinerU](https://github.com/opendatalab/MinerU) 3.x | AGPL-3.0 | Fórmulas e layouts complexos | pesado (vários GB) | opcional: ver abaixo |

Os motores AGPL são **opcionais** — nunca dependência obrigatória — por isso o projeto
continua MIT. A interface mostra essa tabela com o que está instalado em cada máquina.

Medição num artigo da JAMA Psychiatry (10 páginas, 2 colunas) num Mac mini M-series:

| Motor | Tempo | Tabelas estruturadas |
|---|---|---|
| Docling | 13 s | 10 |
| pymupdf4llm | 7 s | 4 |
| MinerU | 208 s (inclui carregar modelos) | 7 (em HTML) |
| MarkItDown | 1,5 s | não estrutura; transforma o layout em pseudo-tabelas |

## Instalação

Requer [uv](https://docs.astral.sh/uv/) e ~3 GB livres (modelos do Docling, baixados na
primeira conversão; depois disso o Docling não consulta mais o Hugging Face). Testado em macOS com Apple Silicon e Linux.

```bash
git clone https://github.com/JotJunior/artigo2md.git
cd artigo2md
uv sync --extra pymupdf          # ou só `uv sync`, sem o motor opcional pymupdf4llm
uv run artigo2md doctor
```

> Usa o Claude Code? Abra a pasta do projeto e peça: **"instale e teste este projeto"**.
> O `CLAUDE.md` tem o roteiro completo.

## Uso

**Interface web** (legado; o caminho recomendado é o [app desktop](#app-desktop)):

```bash
uv run artigo2md serve --open
```

Abre `http://localhost:8777`. Arraste PDFs ou uma pasta inteira; acompanhe a fila, veja o
Markdown, baixe um `.md` ou todos num `.zip`. Os arquivos ficam em `~/artigo2md-dados`.

Para acessar de outra máquina da sua rede (ex.: um servidor em casa via Tailscale):
`uv run artigo2md serve --host 0.0.0.0`. Não há senha — não exponha à internet aberta.

**Memória.** Os modelos ocupam de 1 a 2 GB de RAM depois de carregados (o MinerU, mais ~2 GB
enquanto converte). Por isso as conversões rodam num processo auxiliar que **se encerra
sozinho após 5 minutos sem uso**: em lote ele fica carregado e rápido; parado, a interface
volta a ocupar ~40 MB. Ajuste com `--idle-timeout SEGUNDOS` (`0` = nunca descarregar, bom
para quem converte o dia todo numa máquina com RAM de sobra). O rodapé da interface mostra
se o conversor está carregado.

**Placa de vídeo (NVIDIA).** Docling e MinerU usam a GPU sozinhos se o PyTorch a reconhecer.
Se outro programa estiver ocupando a memória da placa e faltar espaço, a conversão é refeita
no processador automaticamente (mais lenta, mas não falha); o relatório mostra o motor como
`docling+cpu` ou `mineru+cpu`. Antes de chamar o MinerU, o artigo2md descarrega os modelos do
Docling para liberar a placa.

**Linha de comando:**

```bash
uv run artigo2md convert artigo.pdf                     # → ./markdown/artigo.md
uv run artigo2md convert ~/Artigos -o ~/Artigos-md      # pasta inteira, recursivo; a saída repete as subpastas
uv run artigo2md convert livro.pdf -e docling --report  # força o motor e grava relatório
```

Motores: `auto` (padrão), `docling`, `pymupdf`, `mineru`, `markitdown`. Arquivos já
convertidos são pulados (use `--overwrite` para refazer).

Outros subcomandos: `doctor` (diagnóstico), `worker` e `embed-worker` (seções
[Fila de conversão](#fila-de-conversão-worker) e [Índice e busca](#índice-e-busca-do-acervo)) e, só no macOS,
`models status|download` (confere ou baixa os modelos do Docling no cache do Hugging Face; `--json` é o formato
que o app desktop usa).

## App desktop

O **app desktop** é o caminho recomendado de uso: um aplicativo para macOS com Apple Silicon (Tauri 2) que
organiza projetos de PDFs, controla a infraestrutura local e mostra o Markdown convertido. Tudo roda no seu
computador. A interface web (`artigo2md serve`) continua funcionando, mas é legado.

**O que o app tem hoje.** Na faixa de ícones, em cima: **Projetos**, **Arquivos** e **Assistente**; embaixo:
**Infraestrutura**, **Compartilhamento** e **Configurações**. O painel de processamento de um projeto tem as abas
**Fila**, **Histórico do documento**, **Exportar** e **Índice**.

- **Projetos e processamento**: organiza PDFs em projetos, envia as conversões para a fila e mostra o Markdown, o
  histórico de cada documento e a exportação.
- **Índice**: indexa o projeto para a busca do assistente ("Indexar amostra", depois "Indexar o restante", com
  confirmação), tenta de novo os documentos que falharam, lista os documentos do índice por estado e pode indexar
  automaticamente os documentos novos. Detalhes em [Índice e busca do acervo](#índice-e-busca-do-acervo).
- **Assistente**: conversa com o acervo, com a lista de conversas (inclusive as que chegaram pelo gateway externo),
  o PDF de origem aberto ao lado na página do trecho citado, propostas de ação que só executam com "Confirmar" e o
  custo de cada resposta. Veja [O assistente do acervo](#o-assistente-do-acervo-o-que-sai-da-máquina).
- **Infraestrutura**: diagnostica o Docker, sobe e para a stack, prepara imagens e modelos na primeira execução e
  controla os workers de conversão e o worker de embeddings.
- **Compartilhamento**: abas **Túnel**, **Tokens** e **Registros** do gateway externo do chat (desligado por padrão);
  veja [Gateway externo do chat](#gateway-externo-do-chat-opcional-feature-chat-gateway).

**Pré-requisitos** (os mesmos da tela "Infraestrutura" do app, detalhados em [`desktop/README.md`](desktop/README.md)):

- este repositório clonado, com a pasta indicada em **Configurações > Infraestrutura > Pasta do repositório do
  artigo2md**;
- [`uv`](https://docs.astral.sh/uv/) instalado;
- Docker com o plugin `docker compose`;
- os modelos de conversão preparados pelo passo "Preparar modelos" do app;
- para o índice e o assistente: as dependências de indexação instaladas no repositório
  (`uv sync --extra embeddings`, feito fora do app) e os modelos preparados pelo passo "Preparar modelos de
  indexação" do app.

**Instalação pelo `.dmg`.** Ainda não há release publicada no GitHub (tarefa 9.4 de `docs/specs/desktop-release/`):
por enquanto o `.dmg` é gerado localmente (veja "Gerar o `.dmg`" abaixo). Quando houver release, baixe o `.dmg`,
abra o arquivo e arraste o `artigo2md` para o atalho de Aplicativos. Antes de abrir o app, confira a integridade do
arquivo com `shasum -a 256 <arquivo>.dmg` e compare com a SHA-256 das notas da release (e com o commit de origem,
também pelo repositório do projeto). A SHA-256 prova integridade, não autoria: o app tem assinatura ad hoc, sem
identidade de desenvolvedor da Apple e sem notarização.

**Primeira abertura (Gatekeeper).** O macOS tende a recusar um app sem desenvolvedor identificado na primeira
abertura. O caminho já observado para o `.app` (**Ajustes do Sistema > Privacidade e Segurança > Abrir Mesmo
Assim**) está em [`desktop/README.md`](desktop/README.md). Os passos exatos para o `.dmg` baixado, no segundo
Mac, estão **pendentes de observação** (tarefa 9.3 de `docs/specs/desktop-release/`) e não são afirmados aqui. Não
desabilite o Gatekeeper globalmente.

**Testes do desktop.** Em `desktop/`: `npm ci`; depois, em `desktop/src-tauri`, `cargo test --locked` e, em
`desktop/`, `npm test`, nessa ordem. O teste ponta a ponta com a stack é opt-in e usa Docker:
`ARTIGO2MD_STACK=1 cargo test --test e2e_flow -- --ignored` (em `desktop/src-tauri`).

**Gerar o `.dmg`.** Em um Mac com Apple Silicon, em `desktop/`: `npm ci` e `npm run build:dmg`. O comando imprime
o caminho, a SHA-256 e o commit de origem do `.dmg`. Detalhes em [`desktop/README.md`](desktop/README.md).

### O assistente do acervo: o que sai da máquina

O app tem uma aba **Assistente** para conversar com o acervo (perguntas sobre os documentos já convertidos e indexados).
Conversão, OCR, inspeção, embeddings, índice e busca continuam 100% locais. O assistente é a **exceção A do princípio I**
da [constitution](docs/constitution.md): só usa um modelo remoto depois de você configurar a **sua** chave e aceitar o aviso
abaixo. Spec em [`docs/specs/desktop-chat/`](docs/specs/desktop-chat/).

**Claude Haiku (remoto, pela API da Anthropic).** Só funciona com a sua chave e com o aviso aceito. O aviso é o texto
que o app mostra (a API o devolve em `GET /v1/assistant/notice`, versão 1). A redação, sem paráfrase, é esta:

*O que sai da máquina*

- a pergunta que você digitou
- o histórico da conversa
- os trechos dos documentos recuperados do índice local para responder

*O que fica na máquina*

- o arquivo original dos documentos
- o Markdown completo de qualquer documento

Aprovado pelo operador em 2026-12-08, sem mudança de redação. Se o texto mudar um dia, a versão do aviso sobe e o app
pede novo aceite.

**Ollama (local, opcional).** Se você instalar o Ollama e escolher o modelo local, **nada sai da máquina**: a API
alcança o Ollama do seu próprio Mac em `host.docker.internal`. O app só verifica se ele está instalado, em execução e
com modelos; não instala nem baixa nada.

**Arquivo original e Markdown completo: nunca saem.** Nenhum dos dois é enviado a serviço externo em nenhum modo. O
que o modelo remoto recebe de um documento são só os trechos recuperados do índice local para responder a pergunta.

**Visualizador de PDF: local.** O visualizador de PDF do assistente (abrir a página de origem de um trecho citado) lê
o arquivo no próprio computador e não faz nenhuma requisição de rede. Ele está entregue: abre o PDF ao lado da
conversa, na página do trecho citado.

**Chave e custo.** A chave é guardada no Keychain do macOS e nunca vai a arquivo, banco nem log. O app mostra o custo
real de cada resposta e da conversa, calculado a partir do uso que a API da Anthropic devolve, ou "desconhecido"
quando não dá para calcular, nunca um valor estimado. Mais detalhes na seção
[Assistente (camada de LLM)](#assistente-camada-de-llm).

## Como o motor é escolhido (`-e auto`)

1. PDF com muitas fórmulas **e** MinerU instalado → MinerU primeiro.
2. Senão → Docling (com OCR ligado se houver páginas escaneadas).
3. Se a nota ficar abaixo de 65/100 → pymupdf4llm → MinerU → MarkItDown, pulando os que não
   estão instalados. pymupdf4llm e MarkItDown não fazem OCR, então são pulados em PDFs
   totalmente escaneados.
4. Fica o resultado de maior nota entre os que têm texto. Se nenhum motor devolver texto, a
   conversão termina com erro e nenhum arquivo é gravado.

A nota cai quando: o PDF cita tabelas e nenhuma foi estruturada (−45); o Markdown tem menos
de 100 caracteres por página (−35); a saída tem menos da metade do texto nativo do PDF (−20).
Tabelas contam tanto em Markdown quanto em HTML. Um Markdown vazio ou só com espaços recebe nota 0.

## Motor opcional MinerU

Não vem incluído (licença AGPL e vários GB de modelos). Instale à parte, de forma que o
comando `mineru` fique no PATH — o artigo2md detecta sozinho:

```bash
uv tool install "mineru[core]>=3.4,<4" --with six
uv run artigo2md doctor       # deve mostrar MinerU: ok
```

Os modelos (~3 GB) são baixados na primeira conversão. Se o `mineru` estiver em outro lugar,
aponte com `ARTIGO2MD_MINERU=/caminho/para/mineru`.

Por que essas restrições:

- **Só a linha 3.x.** O MinerU 4 virou um serviço em segundo plano com processamento local
  desligado por padrão e telemetria ligada; o artigo2md recusa a 4.x e explica no `doctor`.
- **`--with six`.** O MinerU 3.4.5 usa o pacote `six` sem declará-lo; sem ele, toda conversão
  falha com uma mensagem enganosa sobre o `torch`.
- O artigo2md roda o MinerU sempre com `MINERU_TELEMETRY_DISABLED=1`.

## Infraestrutura local (versão desktop)

Opcional: a conversão (`convert`) e a interface web continuam funcionando sem nada disto. Para a versão
desktop, `stack/` traz uma infraestrutura local em containers (Docker): **Postgres**, **RabbitMQ** (com o
painel de gestão habilitado na imagem, mas não publicado por padrão) e a **API do app** (`project-api`: projetos, fontes, documentos, conversões, eventos ao
vivo, resultado e exportação, além do `GET /health`). Tudo roda só na sua máquina: as portas são
publicadas apenas em `127.0.0.1` e nenhum serviço envia dados para fora.

```bash
cp stack/.env.example stack/.env     # edite o stack/.env: troque as duas senhas e defina ARTIGO2MD_DATA_DIR
sh stack/up.sh                       # sobe tudo e espera ficar saudável (até 2 min)
uv run artigo2md doctor              # a seção "Infraestrutura" mostra os três serviços
sh stack/down.sh                     # derruba; os dados (volumes) são mantidos
sh stack/down.sh --apagar-dados      # derruba e APAGA os dados (pede que você digite "apagar")
```

- **Senhas**: 12 ou mais caracteres, sem `$`, diferentes do valor de exemplo (`troque-esta-senha`). O
  `up.sh` confere o `stack/.env` antes de chamar o Docker e cita só o nome da variável, nunca o valor.
  As credenciais só valem na primeira inicialização dos volumes; para trocá-las depois, use
  `--apagar-dados`. Em automação, `sh stack/down.sh --apagar-dados --sim` apaga sem perguntar (sem
  terminal interativo e sem `--sim`, nada é apagado).
- **Pasta de dados (`ARTIGO2MD_DATA_DIR`, obrigatória)**: caminho absoluto de uma pasta que já existe, sem
  link simbólico no caminho. O `up.sh` compara com o caminho real (`pwd -P`) e recusa, em português, se a
  variável estiver ausente, vazia, relativa, inexistente, não for uma pasta ou diferir dele. É a **única**
  pasta que a API enxerga (montada em `/data` no container) e onde os workers gravam o Markdown. **Use
  exatamente o mesmo caminho em `artigo2md worker --data-dir`**: se divergirem, o caminho do Markdown informado
  pelo worker cai fora da pasta da API e o job termina `failed` com a mensagem "O Markdown foi gravado fora da
  pasta de dados da API. Confira se o --data-dir do worker é o mesmo caminho de ARTIGO2MD_DATA_DIR em
  stack/.env."
- **Já tinha um `stack/.env`?** Ele não tem `ARTIGO2MD_DATA_DIR`, então o `up.sh` recusa subir até você
  acrescentar a linha (copie o bloco de `stack/.env.example`). Os volumes e as senhas continuam valendo, e o
  `down.sh` não exige a variável.
- **Origem do app (CORS)**: a API só aceita chamadas de navegador vindas de `tauri://localhost` (a origem do
  app desktop); outra `Origin` recebe `403` e um `Host` que não seja `127.0.0.1` ou `localhost` recebe `400`.
  Para desenvolver o app, defina `ARTIGO2MD_API_ALLOW_DEV_ORIGIN=1` (acrescenta a origem do servidor de
  desenvolvimento `localhost:1420`). A lista é fixa: não há variável para trocá-la. Clientes sem `Origin`
  (curl, o app nativo) não dependem disso.
- **Autenticação parcial (risco aceito)**: as rotas do assistente (`/v1/assistant/*`), das conversas e da gestão
  dos tokens do gateway exigem o token do app (`Authorization: Bearer`, `ARTIGO2MD_API_APP_TOKEN`, gerado pelo
  `up.sh`), e o canal interno do gateway exige a credencial interna. As demais rotas (projetos, fontes, documentos,
  jobs, resultados, índice e busca) seguem sem login (uso monousuário, só em `127.0.0.1`): **qualquer processo
  local** do seu computador pode chamá-las e ler ou apagar projetos; a política de origem só protege contra
  páginas web. Não publique a porta fora do loopback.
- **Contrato da API**: rotas, corpos, status e erros em `docs/specs/project-api/contracts/http-api.md` (fluxo
  ao vivo em `live-events.md`). A documentação interativa (`/docs`, `/redoc`, `/openapi.json`) fica desligada.
  `GET /v1/status` informa se a consumidora de eventos está conectada (o app avisa "consumidor parado");
  `GET /health` só diz que o processo está vivo.
- **Portas** (mude no `stack/.env` se alguma estiver ocupada; o `up.sh` avisa e sai com código 4):
  Postgres `5432`, RabbitMQ `5672`, API `8778`. O painel do RabbitMQ (`15672`) **não é publicado por
  padrão**: para abri-lo pelo terminal, rode `sh stack/up.sh --management-panel` (só então o `up.sh`
  mostra a URL do painel e a porta vem de `ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT` no `stack/.env`). O `doctor` lê as mesmas portas (variável de ambiente, depois o arquivo indicado em
  `ARTIGO2MD_STACK_ENV`, depois `./stack/.env`, depois o padrão).
- **Imagens**: a primeira execução baixa as imagens oficiais e constrói `artigo2md-api:local`; depois
  nada é baixado nem reconstruído sem pedido explícito: `sh stack/up.sh --atualizar-imagens` (com a
  stack derrubada) é o único caminho para baixar imagens novas.
- **Códigos de saída do `up.sh`**: 0 ok, 2 parâmetros inválidos, 3 Docker indisponível, 4 porta
  ocupada, 5 serviço não ficou saudável.
- **Licenças** dos componentes (serviços, imagens e dependências da API): `stack/THIRD_PARTY_LICENSES.md`.

**Ordem de uso** (para `desktop-projects` e `desktop-processing`): 1) defina `ARTIGO2MD_DATA_DIR` e suba a
stack (`sh stack/up.sh`); 2) suba o worker com o mesmo caminho (`uv run artigo2md worker --data-dir <mesmo
caminho>`, seção "Fila de conversão"); 3) abra o app, que fala com a API em `127.0.0.1`, na porta
`ARTIGO2MD_API_PORT` (padrão `8778`). Sem o worker, os jobs ficam na fila e a API continua respondendo.

Riscos aceitos desta primeira versão (decisões registradas em `docs/specs/container-stack/research.md`):

- as credenciais ficam visíveis em `docker inspect` para quem já controla o Docker desta máquina
  (stack local de um só usuário);
- as imagens são escolhidas por tag, sem fixar digest (as tags podem mudar entre atualizações; risco aceito M11 do plano de `desktop-stack-control`);
- os modelos do Docling baixados pelo app desktop usam a revisão que o próprio Docling usa (`main` para o heron, `v2.3.0` para o TableFormer), que pode mudar no repositório de origem; fixar um SHA faria a conversão offline não achar `refs/main` no cache (risco aceito M12 do plano de `desktop-stack-control`);
- o painel do RabbitMQ não tem proteção contra DNS rebinding (a API base tem). Por isso ele fica fora da
  publicação padrão; o risco volta só com o opt-in `sh stack/up.sh --management-panel`. Um painel aberto
  pelo terminal com a stack no ar fecha no próximo `sh stack/up.sh` sem a opção (o `up.sh` recria o
  RabbitMQ sem ele) ou com `sh stack/down.sh` (que remove os containers, inclusive o iniciado com o opt-in, e
  mantém os volumes); no app, "Parar infraestrutura" faz o mesmo que o `down.sh`. O app desktop nunca liga o
  opt-in;
- Postgres e RabbitMQ seguem os padrões das imagens oficiais, com `no-new-privileges` como único
  endurecimento adicional (a API roda sem privilégios, com sistema de arquivos somente leitura);
- o `doctor` fecha a conexão logo após o handshake de protocolo, o que pode deixar uma linha de
  "conexão encerrada" nos registros do Postgres e do RabbitMQ.

**Pelo app desktop**: a entrada "Infraestrutura" do app (`desktop/`, veja `desktop/README.md`) faz o mesmo sem
terminal: diagnostica o Docker, inicia e para a infraestrutura, prepara na primeira execução as imagens, os
modelos de conversão e os modelos de indexação, e inicia e para o pool de workers de conversão e o worker de
embeddings. Pré-requisitos: `uv`, Docker com o plugin `docker compose` e esta pasta do repositório indicada em
Configurações. O app cria o `stack/.env` com senhas geradas (e completa um `stack/.env` antigo com a credencial
interna do gateway antes de chamar o Compose), nunca publica o painel do RabbitMQ e, ao parar a infraestrutura,
desliga antes o túnel do gateway, se estiver ligado.

Testes: `uv run pytest` roda sem Docker; com Docker disponível,
`ARTIGO2MD_STACK=1 uv run pytest tests/test_stack_integration.py tests/test_desktop_stack_integration.py` sobe uma
cópia isolada da stack (projeto Compose, portas e senhas próprios) e a derruba ao final. O segundo arquivo cobre o
ciclo do app (subir, worker, parar, subir de novo com os dados) e roda também o teste Rust de roundtrip com a API
(precisa do `cargo`).

### Gateway externo do chat (opcional; feature `chat-gateway`)

Deixa quem você autorizar conversar, **só para leitura**, com projetos do seu acervo por HTTP, sem expor o resto da API. Contratos em
`docs/specs/chat-gateway/contracts/` (`gateway-external-http.md`, o canal externo; `gateway-local-http.md`, a gestão dos tokens
pelo app; `gateway-engine-http.md`, o canal interno).

- **Serviço `gateway`**: sobe junto com a stack (`sh stack/up.sh`), usa a mesma imagem da API, roda sem privilégios e com sistema de
  arquivos somente leitura, e **não publica porta nenhuma**: só a rede do Compose o alcança. Não tem acesso ao Postgres, ao RabbitMQ,
  ao token do app nem à chave do LLM; só fala HTTP com a API usando uma credencial interna.
- **Credencial interna (`ARTIGO2MD_GATEWAY_ENGINE_KEY`)**: o `up.sh` a gera na primeira subida (64 caracteres hexadecimais, sem imprimi-la),
  a grava no `stack/.env` com permissão `0600` e nunca a sobrescreve. **Para rotacionar**: apague a linha (ou troque o valor) no
  `stack/.env`, rode `sh stack/down.sh` e depois `sh stack/up.sh`; a `api` e o `gateway` são recriados com o valor novo. Nunca a versione.
- **Tokens de acesso**: são emitidos por você (no app, em **Compartilhamento > Tokens**, ou pelas rotas de gestão da API, autorizadas
  pelo token do app), com validade, teto de custo e a lista de projetos liberados; o valor aparece uma única vez, na emissão. A revogação
  fica na mesma aba, e **Compartilhamento > Registros** mostra o registro de acessos (sem conteúdo). Das variáveis `ARTIGO2MD_GATEWAY_*`,
  o `compose.yaml` só repassa a credencial interna e o endereço fixo da API para o gateway (`ARTIGO2MD_GATEWAY_API_URL`); as outras (limites
  de pedidos, de gerações simultâneas, validade e teto máximos, origens liberadas de navegador) são lidas pelos serviços, mas valem os
  padrões do código (`src/artigo2md/api/settings.py` e `src/artigo2md/gateway/config.py`).
- **Túnel opcional (perfil `tunnel`, desligado por padrão)**: o `cloudflared` (Apache-2.0, imagem fixada por digest) só existe com
  `--profile tunnel`; sem o perfil nada dele sobe e nenhuma porta é publicada fora de `127.0.0.1`. Ele fica numa rede (`edge`) onde só há
  ele e o `gateway`, e o destino público do túnel (`http://gateway:8000`) é configurado na **sua conta Cloudflare** (túnel nomeado, gerenciado
  remotamente). O token do túnel é seu: coloque-o num arquivo **fora do git**, aponte `ARTIGO2MD_TUNNEL_TOKEN_FILE` (no `stack/.env`) para o
  caminho absoluto dele e o Compose o monta **somente leitura** no contêiner (o `cloudflared` o lê por `TUNNEL_TOKEN_FILE`; nunca vai para a
  linha de comando nem para variável de ambiente). Sem a variável, o perfil se recusa a subir com a mensagem de caminho ausente. Para ligar e
  desligar, use o Compose com o perfil, por exemplo
  `docker compose --project-directory stack --env-file stack/.env -f stack/compose.yaml --profile tunnel up --detach cloudflared` e
  `... --profile tunnel stop cloudflared`. **`sh stack/down.sh` não leva o perfil e não derruba o `cloudflared`: pare-o antes.**
  No app, **Compartilhamento > Túnel** faz isso sem terminal: escolhe o arquivo do token do túnel ("Configurar o túnel", com um guia da
  Cloudflare), liga o túnel só depois do diálogo de privacidade, desliga-o e oferece "Cortar todo acesso externo"; a barra de status
  avisa quando o acesso externo está ligado, e Configurações define o que fazer ao sair do app com o túnel ligado.
- **Aviso de privacidade (constitution, Princípio I, Exceção B)**: com o túnel ligado, a borda da Cloudflare e quem opera o túnel enxergam o
  conteúdo das perguntas, das respostas e dos trechos que passam por ele; a confidencialidade em trânsito depende dessa borda e o trecho
  `cloudflared` -> `gateway` usa HTTP na rede `edge`. Ligue o túnel só se aceitar isso.
- **Testes**: `uv run pytest` cobre tudo sem Docker e sem rede (`tests/test_gateway_*.py`, com provedor e banco falsos). O roundtrip contra a
  stack real é opt-in: `ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 uv run pytest tests/test_gateway_stack_integration.py` (projeto Compose isolado,
  nunca sobe o perfil `tunnel`). **Subir o túnel real (conta Cloudflare) é conferência manual do operador** e não faz parte de `uv run pytest`.

### Persistência (camada `artigo2md.store`)

O pacote `artigo2md.store` guarda projetos, fontes, documentos, jobs, tentativas, resultados e o histórico no
Postgres da stack local, com migrações versionadas em SQL (`src/artigo2md/store/migrations/`, de `0001_initial` a
`0007_gateway`), e também os mapas de página, o índice, as conversas do assistente e os dados do gateway. Só a API
(`project-api`) o usa: `convert`, `serve`, `doctor`, o worker, o `embed-worker` e o serviço `gateway` não o importam
nem exigem o driver `asyncpg`.

- **Conexão**: lê `ARTIGO2MD_POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD` e `POSTGRES_DB` (variável de
  ambiente, depois o arquivo de `ARTIGO2MD_STACK_ENV`, depois `./stack/.env`). A variável opcional
  `ARTIGO2MD_POSTGRES_HOST` aceita só `127.0.0.1` (padrão), `::1`, `localhost` ou `postgres` (nome do serviço
  na rede da stack); qualquer outro valor é recusado antes de abrir a conexão. Não precisa constar do
  `stack/.env.example`.
- **Testes de integração**: com a stack no ar e o `stack/.env` preenchido,
  `ARTIGO2MD_DB_TESTS=1 uv run --extra dev --extra pymupdf pytest -k store` roda os cenários contra um banco
  temporário `artigo2md_test_<16 hex>`, criado e apagado pelo próprio teste (o usuário do `stack/.env` precisa
  poder criar bancos). O banco real não é lido nem alterado. Sem a variável, esses testes ficam `SKIPPED` e o
  resto da suíte roda sem Docker.

## Fila de conversão (worker)

Opcional, como a stack: `convert` e `serve` não carregam nada disto. O `artigo2md worker` é um processo
nativo (fora do Docker, para usar o OCR da Apple e a GPU) que consome jobs do RabbitMQ da stack, converte cada
PDF com os mesmos motores e grava o Markdown em `--data-dir/<job_id>/`. Ele só fala com `127.0.0.1`.

```bash
uv sync --extra queue                # pika e psutil; só o worker precisa deles
sh stack/up.sh                       # a stack de cima tem de estar no ar
mkdir -p ~/artigo2md-fila
uv run artigo2md worker --data-dir ~/artigo2md-fila
```

Com a API do app (`project-api`) no ar, `--data-dir` precisa ser o mesmo caminho absoluto de
`ARTIGO2MD_DATA_DIR` no `stack/.env` (o caminho real, sem link simbólico, o mesmo que o `up.sh` aceitou).

As credenciais do RabbitMQ vêm de `RABBITMQ_DEFAULT_USER` e `RABBITMQ_DEFAULT_PASS` no ambiente ou, na falta
delas, de `ARTIGO2MD_STACK_ENV` e de `./stack/.env`; a porta segue a mesma ordem do `doctor`. Se o RabbitMQ
estiver fora do ar, o worker avisa e tenta de novo, sem encerrar. `SIGINT`/`SIGTERM` encerram com calma: o job
em andamento tem `--shutdown-timeout` segundos para terminar; depois disso ele volta à fila.

| Opção | Padrão | Para quê |
|---|---|---|
| `--data-dir PASTA` | obrigatória | pasta (já existente e gravável) onde o Markdown é gravado |
| `--workers N` | 4 | conversões simultâneas (cada uma é um processo próprio, com os modelos na RAM) |
| `--min-free-memory MB` | 4822 | memória livre mínima para iniciar mais um conversor; abaixo disso o job espera |
| `--retry-delay SEG` | 30 | espera antes de uma nova tentativa depois de falha passageira |
| `--max-attempts N` | 3 | tentativas por job, a primeira incluída (1 = sem nova tentativa) |
| `--idle-timeout SEG` | 300 | descarrega o conversor ocioso (0 = nunca), como no `serve` |
| `--shutdown-timeout SEG` | 30 | prazo para o job em andamento ao encerrar |
| `--conversion-timeout SEG` | 0 | limite por conversão (0 = sem limite; valor de 1800 s ou mais é recusado, pois 30 min é o prazo do broker) |

Códigos de saída: `0` encerrado por `SIGINT`/`SIGTERM`; `1` defeito inesperado do worker; `2` erro de uso
(opção ausente ou inválida, `--data-dir` inexistente); `3` extra `queue` não instalado; `4` credenciais
ausentes ou recusadas pelo broker; `5` fila ou exchange já existente com configuração diferente (nada é alterado).

**Memória — leia antes de aumentar `--workers`.** Os padrões `--workers 4` e `--min-free-memory 4822` vêm
de uma medição, não de um palpite, e valem só para as condições dela
([`ram-measurement.md`](docs/specs/conversion-queue/ram-measurement.md)): um lote sintético de 24 páginas
(texto nativo, escaneado e com tabelas), motor `auto`, num único Mac de 64 GiB. Naquela máquina, o maior
consumo observado de um conversor foi 4018 MB, e quatro conversores juntos chegaram a 14055 MB. O
`--min-free-memory` é esse maior pico com uma margem de 1,20. Por isso o padrão de `--workers` não passa de 4,
o maior pool medido. PDFs maiores ou de outros perfis podem pedir mais; em máquinas com menos RAM, ajuste os
dois valores (menos `--workers`, `--min-free-memory` acima do consumo de um conversor). A proteção de RAM adia
conversores quando falta memória livre, mas não substitui esse ajuste. O processo principal do worker não
carrega os motores; só os processos filhos de conversão carregam.

Os testes do worker rodam em `uv run pytest` sem Docker (com um canal AMQP falso); com a stack no ar,
`ARTIGO2MD_STACK=1 uv run pytest tests/test_jobqueue_integration.py` exercita um broker real. O formato das
mensagens e a topologia estão em `docs/specs/conversion-queue/contracts/`.

## Índice e busca do acervo

O acervo convertido pode ser indexado e pesquisado, 100% no seu computador: o texto sai do Markdown de cada documento,
é cortado em trechos por página e vira dois índices no Postgres da stack, um por palavra exata e outro por sentido
(vetores de embeddings), combinados na busca e reordenados por um segundo modelo. Nada é enviado a serviço externo.

**Status honesto (o que existe hoje).** O índice e a busca são rotas HTTP da API local
(`/v1/projects/{id}/index...` e `POST /v1/projects/{id}/search`; contrato em
`docs/specs/document-index/contracts/http-index.md`). No app desktop, a aba **Índice** do painel de processamento pede
a indexação (amostra, restante ou tudo), tenta de novo os documentos que falharam, lista os documentos do índice e
liga a indexação automática dos documentos novos (feature `desktop-index`). **Não há tela de busca direta**: no app, a
busca é usada pelo assistente (ferramenta `search_passages`); fora dele, pela API. A busca só responde com a qualidade
garantida em português e inglês; outros idiomas funcionam sem garantia de qualidade.

**Instalação.** O worker de embeddings precisa do extra `embeddings` (pesado: traz o PyTorch):

```bash
uv sync --extra dev --extra queue --extra embeddings
uv run artigo2md embed-worker --download-models   # único comando que acessa a rede: baixa e confere os modelos
uv run artigo2md embed-worker                     # consome os lotes de indexação e as buscas, só com o cache local
```

O `embed-worker` usa o RabbitMQ da stack em `127.0.0.1` (com a stack no ar, como o worker de conversão), carrega os
modelos do cache local, sem rede, e recusa iniciar com pesos ausentes ou alterados. `--min-free-memory` (padrão 3238 MB,
medido; `0` desliga o portão), `--retry-delay` (padrão 30 s) e `--max-attempts` (padrão 3) são ajustáveis. A imagem do
Postgres da stack passou a ser a do pgvector: ao atualizar uma stack existente, faça `sh stack/down.sh` (sem apagar os
dados) e depois `sh stack/up.sh --atualizar-imagens`; os dados são preservados e a migração 0005 habilita a extensão
numa única transação.

**Segurança dos dados.** Apagar o índice ou reconstruí-lo, e excluir um projeto que tenha índice, exigem uma confirmação
de uso único (cabeçalhos `X-Index-Removal-*`; ver o contrato): a trava protege contra acidente, não contra um programa
malicioso local. Os testes de integração com Docker só rodam em um projeto Compose isolado (`artigo2md-it-<hex>`) e nunca
tocam a stack em uso. Medições e calibrações estão em `docs/specs/document-index/*-measurement.md`.

## Assistente (camada de LLM)

A camada `artigo2md.llm` (`src/artigo2md/llm/`) é o único ponto por onde o assistente do acervo fala com um modelo
de linguagem. Ela vive na imagem da API da `stack/` e só é importada pela API: `convert`, `serve`, `doctor` e
`worker` nunca a carregam. Conversão, OCR, embeddings, índice e busca continuam 100% locais; esta camada é a
exceção A do princípio I da constitution. Spec e contratos em `docs/specs/llm-providers/`.

**O que sai da máquina e o que não sai.** No modo remoto (Claude Haiku pela API da Anthropic, destino fixo
`api.anthropic.com`), saem somente a pergunta digitada, o histórico da conversa e os trechos dos documentos
recuperados do índice local para responder. Não saem o arquivo original dos documentos nem o Markdown completo de
qualquer documento. O pedido só é feito depois de a pessoa aceitar o aviso (versão do aviso em
`src/artigo2md/llm/notice.py`); sem aceite ou sem chave a camada recusa antes de abrir qualquer conexão. A tela do
aviso e a da chave estão no app desktop (seção [O assistente do acervo](#o-assistente-do-acervo-o-que-sai-da-máquina)); esta camada entrega o que elas usam.

**Motor de conversa (`artigo2md.api.chat`, feature `chat-engine`).** As conversas ficam no Postgres e as respostas
chegam ao vivo, com cancelamento (uma resposta cortada fica marcada como interrompida). O modelo consulta o acervo por
ferramentas de leitura (`search_passages`, `get_collection_stats`, `get_neighbor_passage`); o servidor confere cada
citação contra os trechos recuperados e os números contra os dados estruturados. Em conversa completa, o modelo pode
ainda propor uma ação (`propose_action`), que só vira trabalho depois que você a confirma; conversas do gateway
externo são sempre só de leitura, sem propostas. Contratos em `docs/specs/chat-engine/contracts/`.

**Onde a chave vive.** A chave da Anthropic é da própria pessoa. No app ela fica no Keychain do macOS e é entregue
à API por loopback (`127.0.0.1`) com o token do app; na API ela existe só em memória. Nunca é gravada em arquivo, no
banco, em log, em argumento de processo nem em variável de ambiente persistida. O token do app
(`ARTIGO2MD_API_APP_TOKEN`) é gerado pelo `sh stack/up.sh` na primeira subida e vai para o `stack/.env` com
permissão 0600; não o versione.

**Custo por mensagem.** O custo é calculado a partir do uso que a própria API da Anthropic devolve em cada
resposta e da tabela de preços `src/artigo2md/llm/pricing.json`, cujas entradas registram a fonte oficial e a data.
Quando o uso é parcial, o modelo está fora da tabela ou a faixa de serviço não tem preço registrado, o custo sai
como "desconhecido" ou "indisponível", nunca como um valor estimado. No modo local o custo é zero (`local_zero`).

**Modo local (Ollama).** O Ollama é opcional. O app só verifica se ele está instalado, em execução e com modelos
(Configurações > Assistente local), mostra os passos oficiais para chegar lá e deixa escolher o modelo local; não
inicia, não baixa e não instala nada. A API alcança o Ollama do seu Mac em `host.docker.internal`, na porta 11434 (a padrão) ou na que você
informar no campo "Porta do Ollama" das Configurações (só a porta; o endereço é fixo e não pode ser trocado; a API usa a nova
porta depois de reiniciar a infraestrutura; a variável `ARTIGO2MD_OLLAMA_PORT` em `stack/.env` guarda o valor). Mantenha o
Ollama só neste computador (`127.0.0.1`); o projeto não pede nem orienta expô-lo à rede. O diagnóstico consulta só a
porta configurada: se o Ollama estiver aberto em outra, o app mostra "instalado e parado" e lembra de conferir a porta. Se o
runtime de containers não alcançar o Ollama, o modo local fica indisponível, com a mensagem em português.

**Variáveis de ambiente.** Ajustes da API (todas opcionais): `ARTIGO2MD_LLM_CONNECT_TIMEOUT_S` (padrão 10),
`ARTIGO2MD_LLM_READ_TIMEOUT_S` (60), `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` (200000) e `ARTIGO2MD_LLM_MAX_TOKENS_CAP`
(teto de `max_tokens`: padrão e máximo 16384, a variável só pode baixá-lo; o `max_tokens` padrão do pedido é 4096). Opt-in de testes que exigem recursos reais: `ARTIGO2MD_STACK=1` (stack no ar, inclusive o
roundtrip das rotas do assistente em `tests/test_api_assistant.py`) e, em `desktop/src-tauri`,
`ARTIGO2MD_KEYCHAIN=1` (teste do Keychain real, pede acesso ao Keychain). `ARTIGO2MD_ANTHROPIC=1` com a chave do
operador em `ANTHROPIC_API_KEY` roda `tests/test_llm_anthropic_real.py` contra a API real (pedido simples, streaming e
ferramenta; só `api.anthropic.com`; com `-s`, imprime o `usage` e o custo). `ARTIGO2MD_OLLAMA=1`, descrita em
`docs/specs/llm-providers/quickstart.md` (cenário 13), é para a conferência manual do operador; nenhum teste
automatizado a lê hoje.

**Aviso sobre diagnóstico.** `ARTIGO2MD_LLM_DEBUG=1` liga o logger `artigo2md.llm.debug`, que **grava o conteúdo**
dos pedidos e das respostas (com a chave sempre mascarada) no log do container, e o runtime de containers guarda
esse log. Vem desligado; ligue só para investigar um problema e desligue depois.

## Desenvolvimento

```bash
uv sync --extra dev --extra pymupdf --extra queue   # + --extra embeddings para o embed-worker (pesado: PyTorch)
uv run pytest                       # rápido
ARTIGO2MD_SLOW=1 uv run pytest      # inclui o teste real com Docling (baixa modelos)
ARTIGO2MD_STACK=1 uv run pytest tests/test_stack_integration.py   # integração com Docker
ARTIGO2MD_STACK=1 uv run pytest tests/test_jobqueue_integration.py   # worker com RabbitMQ real
```

Os testes com Docker só falam com um projeto Compose isolado (`artigo2md-it-<hex>`), nunca com a stack em uso; os de
banco também pedem `ARTIGO2MD_DB_TESTS=1`. App desktop: em `desktop/src-tauri`, `cargo test --locked`, e depois, em
`desktop/`, `npm test` (veja [Testes do desktop](#app-desktop)). O CI (`.github/workflows/tests.yml`) roda o `pytest`
e os testes do app desktop.

## Licença

MIT. Os motores mantêm suas próprias licenças; pymupdf4llm e MinerU (AGPL) são opcionais e
não são distribuídos com este projeto.
