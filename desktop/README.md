# artigo2md desktop

App desktop macOS (Apple Silicon) do artigo2md, o caminho recomendado de uso do projeto (a interface web `artigo2md serve` é legado): janela com faixa de ícones à esquerda (as áreas do app), painel
lateral com a árvore, barra de status com o estado dos serviços, área "Arquivos" (árvore somente leitura de
uma pasta escolhida e visualizador de Markdown com tabelas GFM, fórmulas LaTeX e imagens locais), tela
"Infraestrutura", áreas "Projetos" e "Compartilhamento" e configurações. Feita com Tauri 2 (núcleo Rust) e Svelte 5 + TypeScript. Specs,
planos e decisões: `docs/specs/desktop-shell/` (o app em si), `docs/specs/desktop-stack-control/` (a tela
"Infraestrutura") e `docs/specs/desktop-projects/` (área "Projetos").

**Rede**: a área "Arquivos" não usa rede. A área "Projetos" conversa só com a API local da stack, em
`127.0.0.1:<porta>` (a porta é `ARTIGO2MD_API_PORT` do `stack/.env`, padrão `8778`, editável em Configurações >
Infraestrutura), e só pelo núcleo Rust (`reqwest`, sem proxy e sem seguir redirecionamento). Nenhuma conexão sai da
máquina, exceto os downloads de imagens Docker e de modelos que você confirma na primeira execução da tela
"Infraestrutura"; a CSP da interface fica restrita a `'self'` e `blob:`, sem `connect-src` para a API, sem origem
remota e sem permissões de plugin. Nada é enviado a serviço externo.

A CLI, a interface web e a suíte Python (`src/artigo2md/`, `tests/`) não são alteradas por esta pasta.

## Pré-requisitos

- macOS 11.0 ou mais novo, somente Apple Silicon (arm64). Intel e binário universal estão fora desta feature.
- Rust 1.90 ou mais novo (testado com `rustc` 1.100.0), instalado pelo `rustup`; depois `. "$HOME/.cargo/env"`.
- Node.js e npm (testado com Node 24.22.2 e npm 11.19.1; `vite` 8 pede Node `^20.19.0 || >=22.12.0`).
- Instalar as dependências do front, sempre com o lockfile: `npm ci` (em `desktop/`).

## Infraestrutura (tela "Infraestrutura")

A entrada "Infraestrutura" da faixa de ícones abre a tela organizada em abas (Visão geral, Docker, Serviços, Workers,
Pastas, Primeira execução e Detalhes técnicos) e controla, sem terminal, a infraestrutura local do repositório
(`stack/`: Postgres, RabbitMQ e API do app) e o pool de workers de conversão (`artigo2md worker`). Ela:

- diagnostica o runtime Docker (Docker Desktop, OrbStack ou colima, com o Docker Compose) e, se faltar, mostra o
  guia de instalação;
- inicia e para a infraestrutura (`stack/up.sh` e `stack/down.sh`; os dados nos volumes são mantidos) e mostra o
  estado de cada serviço;
- na primeira execução, lista o que será baixado (imagens e modelos de conversão) e só baixa depois da sua
  confirmação; cria o `stack/.env` com senhas geradas (as senhas nunca aparecem na tela nem no registro do app);
- inicia e para o pool de workers e encerra os workers ao fechar o app.
- inicia, para e reinicia o **worker de embeddings** do índice (`artigo2md embed-worker`, na aba Workers), com estado,
  últimas linhas de saída, aviso de memória insuficiente e oferta de parar ou manter um worker órfão de uma sessão
  anterior; ele depende das dependências de indexação do repositório (`uv sync --extra embeddings`, feito fora do app) e
  é encerrado, junto com o grupo de processos de inferência, ao fechar o app;
- na lista da primeira execução, tem a etapa **Modelos de indexação** (`artigo2md embed-worker --download-models`): mostra
  o que será baixado e só baixa depois da sua confirmação; o worker roda depois sempre offline, só com o cache local.

Pré-requisitos desta tela, além dos do app: o repositório do artigo2md clonado (indique a pasta em
**Configurações > Pasta do repositório**), `uv` (https://docs.astral.sh/uv/) e Docker com o plugin `docker compose`.
O painel de gestão do RabbitMQ não é publicado; só o terminal (`sh stack/up.sh --management-panel`) o abre. Detalhes
da infraestrutura: seção "Infraestrutura local (versão desktop)" do `README.md` da raiz.

## Área "Projetos" (spec `docs/specs/desktop-projects/`)

Exige a stack do projeto no ar (`sh stack/up.sh`, ver `stack/`, ou a tela "Infraestrutura"); sem ela a tela explica que os serviços locais não estão
acessíveis e oferece "Tentar de novo". Permite criar, renomear, arquivar e desarquivar projetos; adicionar pasta ou
arquivo PDF a um projeto (indicando no lugar ou copiando para `<pasta de dados>/sources/<id>/`; a pasta de dados e a porta da API vêm da configuração da infraestrutura: `dataDir` de `stack-settings.json`, espelho de
`ARTIGO2MD_DATA_DIR`, e `ARTIGO2MD_API_PORT` do `stack/.env`; não há configuração própria); ver a árvore dos documentos com o status de cada um; abrir o Markdown do resultado
vigente; e acionar "Processar" no projeto ou em um documento (sempre com o motor `auto`). O app não tem comando de
exclusão, de escolha de motor, de cancelamento nem de acompanhamento de fila.

## Aba "Índice" do projeto (spec `docs/specs/desktop-index/`)

No painel de processamento do projeto aberto, a aba **Índice** mostra o índice do acervo como a API o devolve (sem
recalcular nada): aptos, indexados, com falha, pendentes, em andamento, desatualizados, não aptos, ausentes, total,
trechos pesquisáveis e o modelo vigente (nome e revisão). Enquanto há pedido em curso e a aba está visível, o status é
relido a cada 2 s `[PROPOSTA]`; se a API não responder, o app diz "Sem resposta" e não apresenta o último valor como
atual. Em projeto arquivado, o status continua legível e as ações ficam desabilitadas com a explicação.

- **Indexar amostra**: o app consulta a proposta da API ("amostra de N documentos entre M aptos"), pede a amostra sem
  corpo e mostra o resultado e a estimativa da carga completa como "estimativa, não garantia". Projeto pequeno
  (`is_full_load`) indexa tudo sem o passo de confirmação.
- **Indexar o restante**: abre a confirmação explícita com o resumo da amostra, a estimativa e, havendo falha, a taxa e os
  documentos falhos; cancelar ou fechar não envia nada.
- **Tentar de novo os que falharam**: para todos ou para até 100 selecionados na lista de documentos (com filtro por
  estado e paginação).
- **Indexar automaticamente os documentos novos**: grava a escolha pela API e mostra o valor devolvido por ela.
- Com o worker de embeddings do app parado, o app avisa que não há como confirmar um consumidor da fila e só envia o pedido
  depois de "Indexar mesmo assim". O caminho dos documentos aparece só na tela, nunca no registro do app.

Mudanças dinâmicas (estado do worker, andamento do pedido, "sem resposta", download dos modelos, resultado das ações) são
anunciadas ao leitor de tela em português; a verificação com VoiceOver é manual (`docs/specs/desktop-index/quickstart.md`,
cenário 9).

## Assistente local (spec `docs/specs/llm-providers/`)

**Configurações > Assistente local** mostra se o Ollama, o modelo de linguagem local opcional do assistente, está pronto
neste computador. O app só verifica, em `http://127.0.0.1:<porta>` (porta 11434 por padrão, ou a do campo abaixo) e em até 5 s; não inicia, não baixa e não instala
nada e não abre navegador. A seção mostra:

- o campo "Porta do Ollama": só a porta (inteiro de 1 a 65535, padrão 11434); o endereço é sempre `127.0.0.1` e não
  pode ser trocado. A porta fica em `stack/.env` (`ARTIGO2MD_OLLAMA_PORT`) e a API a usa depois de reiniciar a
  infraestrutura. O diagnóstico consulta só essa porta: com ela sem resposta e o executável presente, mostra "instalado
  e parado" e lembra de conferir a porta;
- o estado do diagnóstico: não instalado, instalado e parado, em execução sem modelos, pronto ou sem resposta
  esperada, com o runtime de containers em uso e se o container da API alcança o Ollama (a falha da consulta à stack
  não apaga o resultado local);
- a lista de modelos com as capacidades (ferramentas e streaming) e o seletor do modelo local, habilitado só quando
  o estado é "pronto" (grava `local_model` por `PUT /v1/assistant/settings`);
- o passo do guia que corresponde à situação, com fonte oficial; endereços e comandos ficam em campo
  somente-leitura com botão "Copiar";
- o botão "Verificar de novo"; a verificação também roda quando a janela volta ao foco, sem atualização por intervalo.

Comandos Tauri do assistente (código em `src-tauri/src/assistant/`, saídas em `snake_case`): `assistant_key_save`,
`assistant_key_remove`, `assistant_key_status`, `ollama_diagnose`, `ollama_guide`, `assistant_settings_get`,
`assistant_local_model_set`, `assistant_ollama_port_get` e `assistant_ollama_port_set`. Nenhuma saída devolve a chave da Anthropic, que fica no Keychain do macOS; a tela de
chave e o aviso são da feature `desktop-chat`. O teste do Keychain real é opt-in e pede acesso ao Keychain:
`ARTIGO2MD_KEYCHAIN=1 cargo test` em `src-tauri`.

## Área "Compartilhamento" (spec `docs/specs/desktop-sharing/`)

Controla o acesso externo ao chat pelo gateway da stack, sem terminal, com as abas **Túnel**, **Tokens** e **Registros**
(código em `src-tauri/src/sharing/` e nos componentes de `src/components/`). O acesso externo é opcional e fica desligado
por padrão: o app nunca liga o túnel ao abrir, ao iniciar a infraestrutura nem ao reabrir.

- **Túnel**: mostra o estado (desligado, ligando, ligado, com problema) e liga ou desliga o serviço `cloudflared` do perfil
  `tunnel` do Compose. Ligar exige antes o aviso de privacidade (o operador do túnel, a Cloudflare, enxerga o conteúdo
  trafegado). O arquivo do token do túnel, da sua conta Cloudflare, fica fora do repositório: o app só guarda o caminho em
  `ARTIGO2MD_TUNNEL_TOKEN_FILE` (`stack/.env`) e nunca lê, exibe nem registra o conteúdo. A tela traz um guia estático de
  configuração da Cloudflare (endereços como texto, sem abrir o navegador) e o campo do endereço público, só texto.
- **Tokens**: emite (rótulo, projetos, validade e teto de custo), lista e revoga tokens do gateway. O valor do token aparece
  uma única vez, na janela de emissão, e nada o grava.
- **Registros**: acessos de cada token (inclui o IP de origem de quem acessou; o aviso fica visível), com opção de apagar.
- **Cortar todo acesso externo**: desliga o túnel e revoga todos os tokens de uma vez, depois de confirmação; o resultado
  de cada parte é mostrado, e uma parte que falha nunca é dada como feita.
- **Saída do app com o túnel ligado**: o app pergunta se deve desligar o túnel (preferência em **Configurações**: perguntar
  a cada vez, sempre desligar e sair, sempre sair sem desligar). "Parar infraestrutura" na tela "Infraestrutura" também
  desliga o túnel antes de derrubar a stack.
- **Assistente**: a lista de conversas marca as conversas externas, com o rótulo do token, e filtra por origem.

**Rede**: o app só abre conexão em `127.0.0.1` (API local e comandos do Docker); quem fala com a Cloudflare é o contêiner
`cloudflared`. Nenhum comando devolve o token do app, o conteúdo do arquivo do túnel nem a credencial interna do gateway.
O roundtrip contra a API real é opt-in, em projeto Compose isolado e sem o perfil `tunnel`:
`ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 uv run pytest tests/test_sharing_desktop_roundtrip.py` (que roda
`src-tauri/tests/sharing_roundtrip.rs`). O túnel real, com a sua conta Cloudflare, é conferência manual
(`docs/specs/desktop-sharing/quickstart.md`).

## Comandos (em `desktop/`)

| Para | Comando |
|------|---------|
| Rodar em desenvolvimento | `npm run tauri dev` (porta 1420) |
| Testes da interface (vitest + jsdom) | `npm test` |
| Testes do núcleo Rust | `cd src-tauri && cargo test` |
| Verificar vulnerabilidades | `npm audit` e `cargo audit` (em `src-tauri/`) |
| **Gerar o `.app` (comando único)** | `npm run tauri build -- --bundles app --target aarch64-apple-darwin` |
| Gerar o `.app` e verificar a assinatura | `npm run build:app` (o mesmo build, seguido de `npm run verify:app`) |
| Só verificar a assinatura do `.app` já gerado | `npm run verify:app` (`codesign --verify --deep --strict`; sai com erro se a assinatura estiver quebrada) |
| **Gerar o `.dmg`** (e verificar) | `npm run build:dmg` (veja "Build do `.dmg`" abaixo) |

Rode `cargo test` antes de `npm test`: ele grava `src-tauri/target/contract-samples.json`, que o
`tests/contract.test.ts` compara com `src/lib/types.ts` (sem o arquivo, esse teste é pulado).

**Ordem dos testes**: `cd src-tauri && cargo test`, depois `npm test`, depois `npm run build`; o gate do operador na raiz
do repositório é `uv run pytest`. Nenhum desses comandos precisa da stack: os testes Rust do cliente usam um servidor
HTTP mínimo em `127.0.0.1:0` e os da interface substituem `invoke`.

**Roundtrip com a stack real** (`src-tauri/tests/api_roundtrip.rs`, quickstart Cenário 12): pulado sem a variável. Com a
stack no ar, em `src-tauri/`:

```sh
ARTIGO2MD_STACK=1 ARTIGO2MD_DATA_DIR=<pasta de dados do host montada na stack> \
  [ARTIGO2MD_API_PORT=<porta, padrão 8778>] cargo test --test api_roundtrip
```

O teste cria um projeto de nome único, registra uma pasta no lugar com dois PDFs temporários e uma cópia em
`<pasta de dados>/sources/<id>/`, lista os documentos, aciona "Processar" e arquiva/desarquiva, conferindo as chaves de
cada objeto recebido contra `docs/specs/project-api/contracts/http-api.md`. Ao final deixa o projeto arquivado e remove
a cópia. `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT` são lidos do ambiente do próprio teste, nunca de `stack/.env`.

## Build do `.app`

O comando único acima roda `npm run build` (Vite, saída em `desktop/dist/`) e depois o build do Tauri em modo
release, só arm64. O pacote sai em:

```
desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/macos/artigo2md.app
```

(sem `--target`, no mesmo Mac Apple Silicon a saída é `desktop/src-tauri/target/release/bundle/macos/artigo2md.app`).
O build não exige conta de desenvolvedor da Apple: `bundle.macOS.signingIdentity` é `"-"` em
`src-tauri/tauri.conf.json`, a identidade **ad hoc** do `codesign` (sem certificado, sem identidade de
desenvolvedor, sem notarização). Ela sela o bundle inteiro: `codesign -dv` mostra `Signature=adhoc`,
`Info.plist entries=14` e `Sealed Resources version=2`, e `codesign --verify --deep --strict` passa. Sem isso
(só a assinatura ad hoc do linker no executável, `Info.plist=not bound`, `Sealed Resources=none`) o macOS
recusa o `.app` em quarentena como "danificado", sem a opção de abrir mesmo assim. Não há notarização.

`npm run build:app` gera o `.app` e roda `npm run verify:app` logo depois; se a assinatura sair quebrada, o
comando termina com erro (contra um `.app` só com a assinatura do linker, a verificação falha com
"code has no resources but signature indicates they must be present").

### Abrir um `.app` sem assinatura (Gatekeeper)

Um `.app` gerado na própria máquina abre direto. Um `.app` recebido por download ou cópia leva o atributo de
quarentena, e o Gatekeeper não abre um app sem assinatura de desenvolvedor identificado na primeira tentativa.
Para liberar:

1. Tente abrir o `artigo2md.app` (duplo clique); o macOS recusa e avisa.
2. Abra **Ajustes do Sistema > Privacidade e Segurança** e use **Abrir Mesmo Assim** para o `artigo2md`.
3. Abra o app de novo e confirme o pedido do macOS.

Esse caminho depende da assinatura ad hoc válida do bundle (item acima): o `.app` anterior, com a assinatura
quebrada, foi recusado pelo macOS como "danificado", sem a opção **Abrir Mesmo Assim** (observação do operador,
tarefa 6.1.4). Com o bundle assinado (cópia assinada com `codesign --force --deep -s -`, equivalente ao build
atual), o operador abriu o app pelo caminho do Gatekeeper (`AppTranslocation` observado). Os nomes exatos dos
botões e a ordem das telas variam com a versão do macOS e não foram reproduzidos por esta documentação; em caso
de divergência vale a documentação da Apple da sua versão.

### SHA-256 do `.app` gerado

Um `.app` é uma pasta; a verificação usa o executável e um manifesto (SHA-256 de cada arquivo, em ordem de
caminho, e depois o SHA-256 dessa lista). Valores do build de 2026-11-26 08:28 (macOS arm64, Rust 1.100.0,
worktree `desktop-shell`, com a correção do Worker de renderização da tarefa 9.2.1 e a assinatura ad hoc do
bundle da tarefa 10.1.1; o hash do executável mudou porque a assinatura ad hoc passa a ser a do bundle):

```
executável  Contents/MacOS/artigo2md-desktop  1f387adc525f0996e30549c9a18c395818bf02ee1b3bfe00c96cc51c5b793922
manifesto   (hash da lista de hashes)          a64ffdcfb7e9fe33950278a71432949133f20048e1620fcd64b8a63a9e8bd1b2
```

Para conferir um `.app` que você recebeu:

```sh
cd artigo2md.app
shasum -a 256 Contents/MacOS/artigo2md-desktop
find . -type f | LC_ALL=C sort | xargs shasum -a 256 | shasum -a 256
```

O build **não é reprodutível bit a bit entre pastas diferentes** (o mesmo código gerado em outra pasta ou sem
`--target` produziu um executável com outro hash). Por isso o hash só vale para o artefato publicado junto
com ele; quem gera o próprio `.app` calcula o próprio hash.

## Build do `.dmg`

`npm run build:dmg` (em `desktop/`, só em Mac Apple Silicon) gera o `.app` e o `.dmg` pelo bundler do Tauri, roda
`verify:app`, monta o `.dmg` só para leitura, verifica a assinatura do app **de dentro** do `.dmg` e confere o
conteúdo do volume. Termina com erro, em português, se faltar `npm`, `cargo`, `codesign`, `hdiutil`, `shasum` ou
`git` no `PATH`, se o Mac não for arm64 ou se qualquer verificação falhar; se terminar bem, imprime o caminho, a
SHA-256 e o commit de origem (`git rev-parse HEAD` no momento do build, com aviso se há mudança não commitada).

Antes do primeiro uso: `npm ci` (em `desktop/`) e `~/.cargo/bin` no `PATH` (`. "$HOME/.cargo/env"`).

Saída observada no primeiro build real (macOS arm64, 2026-12-01):

```
desktop/src-tauri/target/aarch64-apple-darwin/release/bundle/dmg/artigo2md_<versão>_aarch64.dmg
```

O volume tem só `artigo2md.app`, o atalho `Applications` e a entrada oculta `.VolumeIcon.icns`. O script tolera
só as entradas ocultas já observadas (`TOLERATED_HIDDEN` em `scripts/build-dmg.sh`): outra entrada oculta reprova
o build, com mensagem que diz como conferi-la e registrá-la.

**Passo do Finder.** O bundler arruma os ícones do volume por AppleScript, que controla o Finder e depende da
permissão de automação do macOS. Numa sessão em que ninguém responde a esse pedido (observado na primeira
execução), o passo expira com `Finder obteve um erro: Esgotou-se o tempo limite do AppleEvent. (-1712)` e o build
reprova. Conceda a permissão de automação do Finder ao terminal que roda o comando (**Ajustes do Sistema >
Privacidade e Segurança > Automação**; o texto exato do pedido e dos nomes de tela não foi observado) ou rode
`CI=true npm run build:dmg`, que pula esse ajuste estético: o conteúdo do `.dmg` é o mesmo.

### Instalar pelo `.dmg` e abrir (Gatekeeper)

1. Confira a integridade (abaixo) **antes** de contornar qualquer aviso do macOS.
2. Abra o `.dmg` e arraste o `artigo2md` para o atalho `Applications`.
3. Na primeira abertura valem os passos da seção "Abrir um `.app` sem assinatura (Gatekeeper)" acima.

**Pendente de observação (tarefa 9.3 de `docs/specs/desktop-release/`, segundo Mac Apple Silicon que nunca teve o
app):** os nomes exatos de botões e a ordem das telas do macOS ao abrir o app copiado de um `.dmg` baixado. Esta
documentação não os afirma. Observação já feita: ao copiar o app do volume montado de um `.dmg` marcado com
`com.apple.quarantine`, a cópia ganha o atributo de quarentena (`0083;00000000;;`; teste com valor sintético). Não
desabilite o Gatekeeper globalmente.

### Integridade do `.dmg` e publicação

A SHA-256 prova integridade (o arquivo não foi corrompido nem trocado), **não autoria**: a assinatura ad hoc não
identifica o autor. Confira a soma e o commit de origem também pelo repositório do projeto, não só pela página de
download:

```sh
shasum -a 256 <arquivo>.dmg
```

O build **não é reprodutível**: dois builds do mesmo código produziram `.dmg` com SHA-256 diferentes. A SHA-256 vale
só para o arquivo publicado, e nenhuma SHA de build fica gravada no repositório: ela vai nas notas da release.

A publicação é **manual**, feita pelo operador por uma release do GitHub (comandos conferidos contra `gh release
create --help` e `gh release download --help`):

1. `npm run build:dmg` no commit a publicar; anote o caminho, a SHA-256 e o commit impressos.
2. Crie a release com o `.dmg` anexado e a SHA-256 e o commit de origem nas notas, apontando o commit de origem:
   `gh release create <tag> <caminho-do-dmg> --title "<título>" --notes-file <arquivo-de-notas> --target <commit>`
   (`--draft` cria como rascunho para conferir antes de publicar).
3. Baixe o `.dmg` publicado (`gh release download <tag> --pattern '*.dmg' --dir <pasta>`) e confira
   `shasum -a 256` contra as notas.

## Licenças das dependências (FR-037, Princípio II)

Relatório por pacote, reproduzível dos lockfiles (detalhes e fontes em `docs/specs/desktop-shell/research.md`
R9.6 e R9.8; registro nominal em `docs/specs/desktop-shell/plan.md`, "Licenças transitivas registradas"):

- **cargo** (`cargo metadata --format-version 1 --filter-platform aarch64-apple-darwin --locked`, em
  `src-tauri/`): 246 pacotes no grafo macOS arm64, **sem GPL/AGPL**. Permissivas MIT/Apache/BSD/Zlib/Unlicense
  (com opção MIT)/0BSD/CC0; 18 crates Unicode-3.0 (família `icu_*`); 5 crates MPL-2.0 (`cssparser`,
  `cssparser-macros`, `dtoa-short`, `option-ext`, `selectors`), transitivos do Tauri e sem modificação,
  aceitos pela constitution 1.2.0.
  Com `reqwest =0.13.5` (feature `desktop-projects`, cliente HTTP só para `127.0.0.1`) o grafo passa de 246 para 272
  pacotes (+26; 273 contando o próprio app, todos MIT e/ou Apache-2.0; lista em `docs/specs/desktop-projects/plan.md`, "Licenças verificadas na
  implementação"), conferido com o mesmo comando `cargo metadata`.
- **npm** (`package-lock.json`): 166 entradas (35 de produção), **sem GPL/AGPL**; MIT, Apache-2.0, BSD-2/3,
  ISC, 0BSD, BlueOak-1.0.0, PSF-2.0 (`argparse`, via `markdown-it`), `dompurify` usada sob Apache-2.0 e
  `lightningcss` (MPL-2.0, só ferramenta de build, não entra no `.app`).
- **Vulnerabilidades**: `cargo audit` sem vulnerabilidades (3 avisos de pacotes que não entram no build macOS);
  `npm audit` com 2 achados de severidade baixa na cópia aninhada de `katex` dentro de
  `@vscode/markdown-it-katex`, tratados em `research.md` R9.8 (o app usa o `katex` direto, e a cópia afetada não
  vai no pacote).

## Segurança (resumo)

- CSP de produção em `src-tauri/tauri.conf.json` (`app.security.csp`): sem origem remota e sem `'unsafe-inline'`;
  o teste `tests/security-config.test.ts` falha se aparecer origem remota.
- Capabilities (`src-tauri/capabilities/default.json`): só a janela `main`, sem permissão de plugin, de diálogo
  nem de arquivos. Todo acesso a disco passa pelos comandos do lado Rust, confinados à pasta aberta.
- "Projetos": o `ApiClient` (`src-tauri/src/api_client.rs`) monta só `http://127.0.0.1:<porta>`, ignora variáveis de
  proxy, não segue redirecionamento, limita o tamanho das respostas e usa timeouts; nenhum componente usa `{@html}`
  (`tests/security-config.test.ts`); a `message` da API é exibida como texto.
- HTML bruto do Markdown é exibido como texto; o HTML renderizado passa por DOMPurify com lista explícita de tags
  e atributos; links externos ficam inativos; imagens remotas nunca são carregadas.
