# Feature Specification: Fechamento da versão desktop (desktop-release)

**Feature**: `desktop-release`
**Created**: 2026-12-01
**Status**: Em execução, aguardando o operador (decisões block-001 a block-004 aplicadas; tarefas automatizáveis das FASES 1 a 8 e 10.1 concluídas; E2E com Docker verde em 2026-12-01 (tarefa 9.1); pendem as tarefas manuais 9.2 a 9.5 e as hipóteses H-12 a H-14 (7.6 a 7.8), que dependem do primeiro PR e do CI)

> **Origem**: item 9 do roadmap da versão desktop macOS (fonte: `docs/roadmap.md`), com base no briefing 2.0 e na constitution 1.2.0 (fonte: `docs/briefing.md`) (fonte: `docs/constitution.md`). Depende de `desktop-stack-control`, `desktop-projects` e `desktop-processing` (fonte: `docs/roadmap.md`, coluna "depende-de"), que já existem neste repositório (fonte: `docs/specs/desktop-stack-control/`, `docs/specs/desktop-projects/`, `docs/specs/desktop-processing/`).
>
> **Regra de veracidade (Constitution V)**: nomes de arquivos, comandos, variáveis e números desta spec só aparecem quando têm fonte no repositório, citada ao lado. O que não tem fonte está nas perguntas de clarificação, nunca como valor suposto. Rotas, campos e estados da API só valem como estão em `docs/specs/project-api/contracts/http-api.md`.
>
> **Estado de partida (fontes verificadas)**:
> - O build gera só o `.app`, para Apple Silicon: `bundle.targets = ["app"]`, `signingIdentity: "-"` (assinatura ad hoc) e `minimumSystemVersion: "11.0"` (fonte: `desktop/src-tauri/tauri.conf.json`); o comando é `npm run build:app` (fonte: `desktop/package.json`). A documentação diz "Não há notarização nem `.dmg`" (fonte: `desktop/README.md`, seção "Build do `.app`").
> - O Gatekeeper já tem instruções para o `.app` ("Abrir um `.app` sem assinatura") (fonte: `desktop/README.md`); a `desktop-shell` deixou as instruções de distribuição por `.dmg` para esta feature (fonte: `docs/specs/desktop-shell/spec.md`, FR-027).
> - O CI roda só `uv run pytest`, em `ubuntu-latest` e `macos-latest`, em cada pull request e em cada push no `main` (fonte: `.github/workflows/tests.yml`). Os testes do desktop (`npm test` com vitest e `cargo test` em `desktop/src-tauri/`, fonte: `desktop/README.md`, seção "Comandos") não rodam no CI.
> - Existem testes opt-in com a stack real, atrás de `ARTIGO2MD_STACK=1`: `tests/test_desktop_stack_integration.py` (subir, `GET /v1/status`, worker, parar, subir de novo), `desktop/src-tauri/tests/api_roundtrip.rs` (projeto, fonte no lugar e copiada, listagem, "Processar", arquivar) e `desktop/src-tauri/tests/processing_roundtrip.rs` (leitura de jobs, histórico, exportação) (fontes: cabeçalho de cada arquivo). Nenhum deles percorre sozinho o fluxo completo do item 9.
> - O app hoje depende de uma "pasta do repositório" indicada pela pessoa e do ambiente `uv` local: o pool de workers inicia por `<uv> run --no-sync --project <repo> artigo2md worker` (fonte: `desktop/src-tauri/src/stack/pool.rs`, cabeçalho do módulo), o app cria e reescreve o `stack/.env` dentro dessa pasta (fonte: `desktop/README.md`, seção "Infraestrutura"; `desktop/src-tauri/src/stack/config.rs`) e a `desktop-stack-control` MUST NOT empacotar stack, worker e ambiente no `.app`, deixando isso para esta feature (fonte: `docs/specs/desktop-stack-control/spec.md`, FR-016 e "Clarifications", block-001). Os pré-requisitos da tela "Infraestrutura" já documentados são o repositório clonado (indicado em **Configurações > Pasta do repositório**), o `uv` e o Docker com o plugin `docker compose` (fonte: `desktop/README.md`, seção "Infraestrutura"). **Esta feature mantém essa regra** (decisão do operador, block-003, que reviu a opção B do block-001; ver "Clarifications"): o `.dmg` contém só o `.app`.
> - O briefing dizia que o destino do `serve` legado "será decidido no fim da migração (informado pelo operador)" (fonte: `docs/briefing.md`, tabela de stack, linha "Frontend (legado)"); o operador decidiu nesta execução (block-002): marcar como obsoleto.
>
> **Fora de escopo**: remover o `serve` (o operador escolheu marcar como obsoleto); empacotar no `.app` a `stack/`, o código do worker ou o ambiente Python (block-003; continua valendo o FR-016 da `desktop-stack-control`); empacotar modelos de conversão e os motores opcionais (pymupdf, MinerU); assinatura com identidade de desenvolvedor e notarização (pós-MVP, fonte: `docs/specs/desktop-shell/spec.md`, US4, "Why this priority"); Intel, binário universal, Windows e Linux (fonte: `desktop/README.md`, "Pré-requisitos"; `docs/specs/desktop-stack-control/spec.md`, "Fora de escopo"); instalar ou empacotar o runtime Docker (é pré-requisito, fonte: `docs/briefing.md`, seção 5); atualização automática do app; workflow de release e automação de publicação do `.dmg` (dec-036); atualização do `docs/briefing.md` (dec-039); novas funções de conversão, projetos ou processamento.
>
> **Decisões de infraestrutura**: N/A (esta feature não cria agendamento, rotação de chaves, refresh de token, multi-réplica nem backup; ela empacota, testa e documenta o que as features anteriores entregam).

## Clarifications

### Session 2026-12-01

- Q: Quais etapas do fluxo ponta a ponta são automatizadas e quais ficam em roteiro manual? → A: Opção A. O teste automatizado cobre tudo que passa pela API, pela stack, pelo banco e pelo núcleo do app; o roteiro manual (FR-008) cobre só os cliques e a renderização da janela. Não se acrescenta ferramenta de automação da janela (nenhuma existe no repositório: busca em `desktop/package.json`, `desktop/src-tauri/Cargo.toml` e `desktop/README.md`); se o operador quiser a opção B, ela vira feature própria, com licença permissiva verificada (Constitution II). A renderização do Markdown (FR-005) é conferida pelo teste automatizado até a entrega do conteúdo ao visualizador (comparação com o arquivo gravado) e pelos testes existentes do renderizador em `desktop/tests/`; o aspecto visual na janela fica no roteiro manual. (dec-005, operacional, score 2)
- Q: O `.dmg` inclui a stack, o worker e o ambiente `uv`, ou continua exigindo o repositório clonado? → A (histórico, **revista pelo block-003**): opção B, resposta do operador ao block-001: "B: empacotar tudo — o .dmg deve empacotar stack/, o codigo do worker e o ambiente uv dentro do app". (block-001, decisão estrutural, eixo arquitetura; dec-006, dec-008 e dec-011.) Essa resposta foi aplicada na onda-003 e **revertida** na revisão abaixo; dec-011 e dec-012 foram invalidadas (dec-023, dec-024).
- Q (revisão, block-003, 2026-12-01): o ambiente Python embutido redistribuiria binários nativos LGPL/GPL que vêm dentro de wheels do Docling (FFmpeg em `opencv-python-headless`, GEOS em `shapely`, libgfortran/libgcc/libquadmath em `scipy`), o que a Constitution II proíbe como obrigatório. Como seguir? → A: Opção C, resposta do operador: "C: rever o block-001 — nao embutir o ambiente Python no .dmg; o .dmg contem so o .app, com uv, Docker e o repositorio clonado como pre-requisitos documentados". O `.dmg` contém só o `.app`; o repositório clonado (indicado em **Configurações > Pasta do repositório**), o `uv` e o Docker com o plugin `docker compose` continuam pré-requisitos documentados, como já são (fonte: `desktop/README.md`, "Infraestrutura"), e volta a valer o FR-016 da `desktop-stack-control` como está, sem nota de revisão naquela spec. (block-003; dec-021, dec-022.) Aplicado em US2, FR-013, FR-030 a FR-037 (removidos), nas bordas, em Key Entities e em SC-004, SC-009 e SC-010. A evidência de licenças levantada fica como registro histórico em `research.md`.
- Q: Qual o destino do `serve` legado? → A: Marcar como obsoleto, resposta do operador: "o comando artigo2md serve continua funcionando, com aviso em português apontando o app desktop". O operador não declarou outro motivo além da escolha; as consequências levantadas e a recomendação do agente (reversível, coerente com o app desktop como produto principal) estão no registro do block-002. (block-002; dec-007 e dec-009.) Aplicado em US5, FR-022 a FR-027 e nas bordas.
- Q (sem efeito desde o block-003): quais extras do `pyproject.toml` entram no ambiente embutido? → A: só `dependencies` e o extra `queue` (dec-012, invalidada por dec-024: não há mais ambiente embutido).
- Q (sem efeito desde o block-003): o que acontece com a configuração "Pasta do repositório" e com o `stack/.env` de quem já usa o app? → Não se aplica: a configuração continua obrigatória e o `stack/.env` continua na pasta do repositório, como hoje (fonte: `desktop/README.md`, "Infraestrutura").

## User Scenarios & Testing

### User Story 1 - Provar o fluxo completo do início ao fim (Priority: P1)

A pessoa responsável pela entrega roda o teste ponta a ponta e confirma que o fluxo inteiro funciona: subir a stack pelo app, criar um projeto, adicionar uma pasta de PDFs, processar em paralelo, conferir o histórico gravado no banco de dados da stack e abrir o Markdown no visualizador. Se qualquer etapa falhar, o teste diz qual.

**Why this priority**: Cada feature anterior foi testada isoladamente; esta é a única prova de que elas funcionam juntas (fonte: `docs/roadmap.md`, justificativa do item 9: "Valida a integração de todas as features").

**Independent Test**: Com Docker pronto e a variável `ARTIGO2MD_STACK=1`, rodar o teste ponta a ponta numa máquina limpa (sem projetos prévios) e conferir que ele percorre as seis etapas do fluxo e termina verde; rodá-lo sem a variável e conferir que é pulado sem tocar a rede.

**Acceptance Scenarios**:

1. **Given** Docker pronto, sem stack no ar e uma pasta com PDFs de teste, **When** o teste ponta a ponta roda, **Then** ele sobe a stack pelo mesmo caminho que o app usa (sobre uma cópia isolada dos arquivos da stack do checkout, tarefa 1.2), cria um projeto, registra a pasta de PDFs e aciona o processamento de todos os documentos (cobre FR-001, FR-002)
2. **Given** vários PDFs válidos enfileirados (em número maior que o de workers: no mínimo 3 com 2 workers, mais 1 inválido de propósito; tarefa 1.4) e o pool de workers em execução, **When** o processamento corre, **Then** o teste confirma que mais de um job esteve em andamento ao mesmo tempo e que todos terminaram com resultado (cobre FR-003)
3. **Given** o processamento concluído, **When** o teste confere o histórico, **Then** ele lê o banco de dados da stack e confirma, para cada documento, a tentativa, o motor usado e o resultado gravados, coerentes com o que a API devolve (cobre FR-004)
4. **Given** um documento convertido, **When** o teste abre o resultado, **Then** o Markdown é entregue ao visualizador e renderizado, e a etapa falha se o conteúdo estiver vazio ou for diferente do arquivo gravado (cobre FR-005)
5. **Given** o teste terminado, com sucesso ou com falha, **When** se inspeciona a máquina, **Then** a stack e os workers iniciados pelo teste foram parados e os dados do teste não ficaram misturados aos dados reais da pessoa (cobre FR-006)
6. **Given** a variável `ARTIGO2MD_STACK` ausente, **When** a suíte roda, **Then** o teste ponta a ponta é pulado com o motivo explícito e não acessa Docker nem rede (cobre FR-007)
7. **Given** as etapas que só existem na interface (clicar em "Iniciar infraestrutura", criar o projeto pela tela, ver o Markdown renderizado), **When** a pessoa responsável executa o roteiro manual de aceitação, **Then** cada etapa tem um passo, um resultado esperado e um campo de registro do resultado observado (cobre FR-008) (Resolvido em `## Clarifications`, Q1: opção A.)

---

### User Story 2 - Instalar o app a partir de um `.dmg` não assinado (Priority: P2)

Uma pessoa recebe o arquivo `.dmg`, abre-o, arrasta o app e consegue abri-lo mesmo sem assinatura de desenvolvedor, seguindo instruções claras em português para o Gatekeeper. O `.dmg` contém só o `.app`: o repositório clonado, o `uv` e o Docker continuam pré-requisitos documentados, como já são hoje (decisão do operador, block-003).

**Why this priority**: É a entrega ao usuário final (fonte: `docs/roadmap.md`, item 9). Depende de o fluxo da story 1 funcionar, mas pode ser gerada e testada à parte.

**Independent Test**: Gerar o `.dmg` com um único comando documentado, copiá-lo para um segundo Mac Apple Silicon que nunca teve o app (dec-038; com os pré-requisitos documentados), conferir a quarentena, abrir o app seguindo só o texto das instruções, indicar a pasta do repositório e iniciar a infraestrutura e os workers pelo próprio app.

**Acceptance Scenarios**:

1. **Given** o repositório com as dependências instaladas num Mac Apple Silicon, **When** a pessoa roda o comando único documentado para o pacote de distribuição, **Then** sai um `.dmg` em caminho documentado, contendo o app já com assinatura ad hoc válida (cobre FR-009, FR-010)
2. **Given** o `.dmg` gerado, **When** a pessoa o abre, **Then** vê o app e o destino para onde arrastá-lo, e o app copiado passa na verificação de assinatura que o projeto já usa (`codesign --verify --deep --strict`, fonte: `desktop/package.json`, script `verify:app`) (cobre FR-010)
3. **Given** um `.dmg` recebido por download (com quarentena), **When** a pessoa tenta abrir o app e segue as instruções, **Then** consegue abri-lo pelo caminho do Gatekeeper descrito, e o texto não promete nome de botão ou ordem de telas que não tenham sido observados, manda conferir a SHA-256 antes de contornar o aviso e nunca recomenda desabilitar o Gatekeeper globalmente (tarefa 2.9; cobre FR-011)
4. **Given** o `.dmg` publicado numa release do GitHub (dec-036), **When** outra pessoa quer conferir a integridade, **Then** a soma SHA-256 e o commit de origem estão nas notas da release, a documentação traz o comando para conferi-la (`shasum -a 256 <arquivo>.dmg`) e remete às notas da release, e diz que a soma prova integridade e não autoria (a assinatura ad hoc não identifica o autor; conferir a soma e o commit também pelo repositório do projeto, não só pela página de download) e que o build não é reprodutível bit a bit entre pastas (fonte: `desktop/README.md`, "SHA-256 do `.app` gerado") (cobre FR-012)
5. **Given** a documentação de instalação e a tela "Infraestrutura", **When** a pessoa as lê, **Then** encontra como pré-requisitos o repositório clonado (indicado em **Configurações > Pasta do repositório**), o `uv` e o Docker com o plugin `docker compose`, e os modelos de conversão como baixados por ela no passo "Preparar modelos" (cobre FR-013)
6. **Given** o `.dmg` gerado, **When** se lista o seu conteúdo, **Then** ele traz só o app e o destino para onde arrastá-lo (cenário 2), sem `stack/`, código do worker nem ambiente Python (cobre FR-013)

Cenários 7 a 11 da versão anterior (ambiente embutido, inventário de licenças do pacote, relocação, pacote somente leitura, migração do `stack/.env` e tamanho do pacote embutido): **removidos pela revisão block-003**.

---

### User Story 3 - Rodar os testes do desktop no CI (Priority: P3)

Quem abre um pull request vê, junto com o `pytest`, os testes do desktop (interface e núcleo Rust) rodando automaticamente e falhando o PR quando algo quebra.

**Why this priority**: Evita regressão do app depois do fechamento; é independente das stories 1 e 2 (fonte: `docs/roadmap.md`, item 9: "incluir os testes do desktop no CI").

**Independent Test**: Abrir um pull request de teste com uma falha proposital num teste do desktop e conferir que o CI reprova; reverter a falha e conferir que passa.

**Acceptance Scenarios**:

1. **Given** um pull request, **When** o CI roda, **Then** os testes da interface e os do núcleo Rust do desktop rodam além do `pytest`, e a suíte Python continua rodando como hoje (cobre FR-014, FR-015)
2. **Given** um teste do desktop falhando, **When** o CI roda, **Then** o PR é reprovado com o nome do teste visível no resultado (cobre FR-014)
3. **Given** o CI, **When** os testes do desktop rodam, **Then** eles não exigem Docker, a stack nem a internet para modelos, e os testes opt-in com a stack real seguem fora do CI (cobre FR-016)
4. **Given** o CI configurado, **When** se compara com a ordem documentada de testes (`cargo test` antes de `npm test`, fonte: `desktop/README.md`), **Then** a ordem do CI respeita essa dependência (cobre FR-017)

---

### User Story 4 - Documentação coerente com o produto fechado (Priority: P4)

Quem lê o `README.md` e o `CLAUDE.md` encontra o app desktop descrito como produto, com instalação, pré-requisitos, como abrir pelo Gatekeeper, como testar e como gerar o `.dmg`, sem contradições com o que existe.

**Why this priority**: Sem isso o app entregue não é descobrível nem instalável por outra pessoa; mas só faz sentido depois das decisões das stories 1 a 2 e 5.

**Independent Test**: Uma pessoa que nunca viu o projeto segue o README do zero e chega ao app aberto e à stack no ar sem consultar outra fonte.

**Acceptance Scenarios**:

1. **Given** o `README.md`, **When** a pessoa procura o app desktop, **Then** encontra uma seção que descreve o que é, os pré-requisitos, a instalação pelo `.dmg`, a abertura pelo Gatekeeper e o link para o `desktop/README.md` (cobre FR-018)
2. **Given** o `CLAUDE.md`, **When** o Claude Code lê o mapa do código, **Then** vê o `desktop/`, a `stack/`, a API e a camada de persistência descritos, além dos módulos já listados, e o roteiro "Quando o usuário pedir para instalar" cobre também o desktop (cobre FR-019) (fonte do estado atual: `CLAUDE.md` lista `pdfscan`, `engines`, `router`, `cli`, `web`, `worker` e `jobqueue`, e não cita `desktop/`, `stack/`, `api/` nem `store/`)
3. **Given** o `desktop/README.md` ainda intitulado "esqueleto" e dizendo que não há `.dmg`, **When** esta feature fecha, **Then** o título e as frases defasadas são corrigidas para refletir o produto fechado (cobre FR-020)
4. **Given** qualquer instrução de instalação ou comando citado nos três documentos, **When** se executa o comando em uma máquina de teste, **Then** ele funciona como descrito, ou a divergência é registrada e corrigida (cobre FR-021)

---

### User Story 5 - Marcar o comando `serve` legado como obsoleto (Priority: P5)

Quem roda `artigo2md serve` (interface web antiga) continua tendo a interface funcionando, mas vê um aviso em português de que o comando é legado e de que o produto principal é o app desktop.

**Decisão do operador (block-002, 2026-12-01)**: "Marcar como obsoleto": o comando continua funcionando, com aviso em português apontando o app desktop. As outras opções, manter sem aviso e remover, foram apresentadas com as consequências levantadas no repositório e não foram escolhidas (registro em FR-027).

**Why this priority**: O briefing adiou esta decisão para o fim da migração (fonte: `docs/briefing.md`, linha "Frontend (legado)"); ela é do operador e já foi tomada. É a última story porque só faz sentido sinalizar o legado depois de o app desktop estar fechado.

**Independent Test**: Rodar `artigo2md serve` e conferir o aviso e que a interface sobe como antes; rodar a suíte e conferir que os testes existentes de `serve` e de `web` seguem verdes.

**Acceptance Scenarios**:

1. **Given** a decisão "marcar como obsoleto" registrada, **When** a pessoa roda `artigo2md serve` (com ou sem `--open`, `--port`, `--host`, `--data-dir`), **Then** vê um aviso em português de que o comando é legado e que o app desktop é o caminho recomendado, e a interface web sobe e funciona como antes (cobre FR-022, FR-023)
2. **Given** o aviso, **When** se confere o resto do comportamento, **Then** o código de saída, as opções, a sondagem de porta ocupada e o endereço impresso permanecem os mesmos, e `src/artigo2md/web.py`, `src/artigo2md/static/index.html` e `tests/test_web.py` não têm o comportamento alterado (cobre FR-024)
3. **Given** `README.md` e `CLAUDE.md`, **When** a pessoa os lê, **Then** a interface web aparece descrita como legado, sem ser mais o caminho "recomendado", e o roteiro "Quando o usuário pedir para instalar" deixa de mandar abrir `artigo2md serve --open` como passo final (cobre FR-025)
4. **Given** as specs `docs/specs/web-interface/` e `docs/specs/command-line-interface/`, **When** a feature fecha, **Then** cada uma recebe nota de obsolescência com data e remissão a esta feature, sem apagar o texto histórico (cobre FR-026)
5. **Given** a feature fechada, **When** se procura o registro da decisão, **Then** ele existe em documento da feature com a opção escolhida, a data, a autoria (operador) e a justificativa conforme registrada (cobre FR-027)

---

### Edge Cases

- **Docker ausente ou parado ao rodar o teste ponta a ponta**: o teste falha cedo com mensagem em português que diz o que falta, sem deixar processos (cobre FR-006, FR-007).
- **Porta da stack ocupada por outro programa**: o teste usa configuração isolada (como `tests/test_desktop_stack_integration.py`, que usa pasta temporária, projeto de compose e portas próprios) e não derruba nem altera a stack real da pessoa (cobre FR-006).
- **PDFs de teste**: as fixtures são geradas no próprio teste (o projeto já gera PDFs com `fpdf2`, fonte: `pyproject.toml`, grupo `dev`, e `tests/conftest.py`) e nunca saem da máquina (cobre FR-001; Princípio I).
- **Primeira execução sem modelos de conversão**: o teste ponta a ponta não baixa modelos sem pedido explícito; se faltarem, informa o que preparar em vez de falhar de forma obscura (cobre FR-003, FR-007).
- **Um dos PDFs falha na conversão**: o teste verifica que o histórico registra a falha daquele documento e que os demais terminam; o fluxo não é considerado quebrado por um PDF inválido de propósito (cobre FR-004).
- **Build do `.dmg` em Mac Intel ou sem as ferramentas**: o comando termina com erro em português dizendo o requisito (Apple Silicon, ferramentas) em vez de gerar pacote incompatível (cobre FR-009).
- **`.dmg` gerado com assinatura ad hoc quebrada**: o macOS recusa o app como "danificado" sem a opção de abrir mesmo assim (fonte: `desktop/README.md`); a verificação de assinatura do pacote reprova o build antes da entrega (cobre FR-010).
- **Mac recente com passos do Gatekeeper diferentes**: o texto aponta a documentação da Apple da versão em uso quando os nomes divergirem, como já faz o `desktop/README.md` (cobre FR-011).
- **CI sem Docker**: os testes do desktop rodam sem Docker; os opt-in ficam pulados e isso aparece no resultado, nunca como falso verde silencioso (cobre FR-016).
- **Duração do CI**: o CI compilar o núcleo Rust pode aumentar o tempo; o tempo máximo do job fica definido e os resultados de compilação são reaproveitados quando possível (cobre FR-015) [fonte do limite atual: `timeout-minutes: 30` em `.github/workflows/tests.yml`].
- **Aviso do `serve` e testes existentes**: os testes atuais de `serve` conferem a saída padrão, as opções e a mensagem de porta ocupada em `tests/test_cli.py`; o aviso novo não pode mudar esses contratos (por isso vai para a saída de erro, como os outros avisos do comando, fonte: `src/artigo2md/cli.py`, `cmd_serve`) e ganha teste próprio (cobre FR-023, FR-024). Resolução (tarefa 1.1, CHK019): a única alteração em teste existente é a asserção `err == ""` de `test_serve_does_not_warn_for_local_hosts` (`tests/test_cli.py:559`), que passa a afirmar a ausência do aviso de exposição à rede; ver FR-024.
- **Documentos antigos que descrevem a interface web**: as specs `docs/specs/web-interface/` e `docs/specs/command-line-interface/` recebem nota de obsolescência e não ficam contraditórias com a decisão (cobre FR-026, FR-027).
- **App do `.dmg` sem pasta do repositório indicada, ou sem `uv`**: o app informa em português o que não encontrou e como resolver, sem executar nada, como a `desktop-stack-control` já exige (fonte: `docs/specs/desktop-stack-control/spec.md`, US2, cenário 12); a documentação de instalação lista esses pré-requisitos antes do primeiro uso (cobre FR-013).
- **Versão do app diferente da do repositório clonado**: o app do `.dmg` usa a `stack/` e o worker do repositório que a pessoa indicou; as notas da release do GitHub trazem o commit de origem do `.dmg` (dec-036), para que a pessoa saiba qual versão do repositório usar com ele (cobre FR-012).
- **Bordas do ambiente embutido** (assinatura de binários nativos embutidos, pacote somente leitura, contexto de build da API dentro do pacote, migração do `stack/.env`, motores opcionais fora do pacote): **removidas pela revisão block-003**, porque o `.dmg` não embute mais stack, worker nem ambiente Python.

## Requirements

### Functional Requirements

**Teste ponta a ponta (story 1)**

- **FR-001**: O sistema MUST ter um teste ponta a ponta que percorre, em uma única execução, as seis etapas do fluxo: subir a stack, criar um projeto, adicionar uma pasta de PDFs, processar em paralelo, conferir o histórico no banco de dados da stack e abrir o Markdown no visualizador. Os PDFs de entrada MUST ser gerados pelo próprio teste, sem uso de documentos reais da pessoa nem de serviço externo.
- **FR-002**: O teste MUST subir a stack e o pool de workers pelo mesmo caminho de ciclo de vida que o app usa (`stack/up.sh`, `stack/down.sh` e `artigo2md worker`, fonte: `desktop/README.md`, "Infraestrutura"), e MUST criar o projeto e registrar a pasta pelas operações do núcleo do app e pelos contratos publicados da API (fonte: `docs/specs/project-api/contracts/http-api.md`), sem usar rota, campo ou estado fora deles. Os arquivos da stack do teste MUST ser uma cópia dos arquivos do checkout, alterada apenas no `name:` do `compose.yaml` e no `stack/.env` da cópia (R13.2); `stack/up.sh`, `stack/down.sh` e o código do app MUST NOT mudar, só arquivos da cópia mudam. O ambiente do worker (`<uv> run --no-sync --project`) MUST vir do próprio checkout em que o teste roda, indicado explicitamente no teste.
- **FR-003**: O teste MUST confirmar que o processamento foi paralelo (mais de um job em andamento ao mesmo tempo, observável pelos estados de job e pelo fluxo ao vivo que a API já publica, fonte: `docs/specs/project-api/contracts/live-events.md`) e que todos os documentos válidos terminaram com resultado. "Mais de um job em andamento" pressupõe mais PDFs válidos do que workers: com 2 workers, no mínimo 3 válidos mais 1 inválido de propósito; o valor exato N é a constante única de `tests/make_e2e_pdfs.py` e fica registrada no quickstart (cenário 1.1).
- **FR-004**: O teste MUST conferir o histórico lendo o banco de dados da própria stack (tabelas `projects`, `documents`, `jobs`, `job_attempts`, `job_results` e `history_events`, fonte: `src/artigo2md/store/migrations/0001_initial.sql`), e MUST confirmar que, para cada documento, tentativa, motor e resultado gravados batem com o que a API devolve nas rotas de histórico e de resultado (fonte: `docs/specs/project-api/contracts/http-api.md`).
- **FR-005**: O teste MUST confirmar que o Markdown de um documento convertido chega ao visualizador do app e é renderizado, e MUST falhar se o conteúdo for vazio ou diferir do arquivo gravado na pasta de dados.
- **FR-006**: O teste MUST usar pasta de dados, projeto de compose, portas e credenciais próprios e isolados, MUST parar a stack e os workers que iniciou ao terminar (com sucesso ou falha), e MUST NOT tocar nos dados reais da pessoa. O guarda de limpeza cobre pânico do teste; interrupção externa (`Ctrl-C`, `kill`) pode deixar projeto `artigo2md-e2e-*`, volumes e pasta temporária, e a execução seguinte MUST detectar e remover esses resíduos no início, só os que casam com o padrão gerado pelo teste e passam pela guarda de nome do projeto (plan.md, S-1). A limpeza MUST NOT chamar `down --volumes` sem projeto explícito e conferido.
- **FR-007**: O teste MUST ser opt-in por `ARTIGO2MD_STACK=1`, como os testes de integração existentes; sem a variável, MUST ser pulado com motivo explícito e sem acessar Docker nem rede. Ao falhar, MUST dizer em português qual etapa falhou e o que conferir. Nenhuma mensagem de etapa, log nem saída do teste MUST conter a senha nem a URL de conexão da stack do teste (S-3).
- **FR-008**: O sistema MUST trazer um roteiro manual de aceitação, em português, para as etapas que só existem na janela do app, com passo, resultado esperado e campo de registro por etapa, e o resultado da execução desse roteiro MUST ser registrado pelo operador, sem bloquear o fechamento da feature (dec-037).

**Pacote `.dmg` (story 2)**

- **FR-009**: O sistema MUST gerar o `.dmg` com um único comando documentado, a partir do repositório, para Apple Silicon; em máquina sem o requisito, MUST terminar com erro em português que diz o que falta. O caminho de saída MUST ser documentado.
- **FR-010**: O app dentro do `.dmg` MUST ter assinatura ad hoc válida e o build MUST reprovar se a verificação de assinatura do pacote falhar (a assinatura quebrada faz o macOS recusar o app como "danificado" sem a opção de abrir, fonte: `desktop/README.md`). O `.dmg` MUST NOT usar identidade de desenvolvedor nem notarização.
- **FR-011**: A documentação MUST trazer instruções em português para abrir o app do `.dmg` pelo Gatekeeper, e MUST descrever só passos e nomes de botão que o operador observou numa execução real, indicando a documentação da Apple quando a versão do macOS divergir. A documentação MUST mandar conferir a SHA-256 antes de contornar o aviso do Gatekeeper e MUST NOT recomendar desabilitar o Gatekeeper globalmente. A conferência de quarentena e Gatekeeper é feita num segundo Mac Apple Silicon que nunca teve o app (dec-038), como tarefa manual de aceitação; enquanto não registrada, a documentação marca os passos do Gatekeeper do `.dmg` como pendentes (FR-021).
- **FR-012**: A publicação do `.dmg` é manual, por release do GitHub feita pelo operador (dec-036), com o `.dmg` anexado e a SHA-256 e o commit de origem nas notas da release. "Commit de origem" é a saída de `git rev-parse HEAD` impressa pelo `build:dmg` no momento do build, com aviso quando há mudança não commitada; o commit que contém a documentação é posterior e diferente. A documentação MUST trazer o passo a passo da publicação, o comando para conferir a soma (`shasum -a 256 <arquivo>.dmg`), a remissão às notas da release e o aviso de que o build não é reprodutível bit a bit entre pastas diferentes; a SHA-256 de um build específico MUST NOT ser gravada no repositório. A documentação MUST dizer que a SHA-256 prova integridade e não autoria (a assinatura ad hoc não identifica o autor) e orientar conferir a soma e o commit também pelo repositório do projeto, não só pela página de download.
- **FR-013**: O `.dmg` MUST conter só o app (e o destino para onde arrastá-lo); MUST NOT conter a `stack/`, o código do worker nem ambiente Python. A documentação de instalação MUST apresentar como pré-requisitos, antes do primeiro uso, o repositório clonado (indicado em **Configurações > Pasta do repositório**), o `uv` e o Docker com o plugin `docker compose`, como já documentado (fonte: `desktop/README.md`, "Infraestrutura"), e os modelos de conversão como baixados pela pessoa no passo "Preparar modelos". Continua valendo o FR-016 da `desktop-stack-control` como está. (Decisão do operador, block-003, que reviu a opção B do block-001.)
- **FR-030 a FR-037**: **Removidos (revisão block-003)**. Tratavam do conteúdo embutido no app (stack, contexto de build da API, código e ambiente Python do worker), do início sem a pasta do repositório nem `uv`, dos modelos e do tamanho do pacote embutido, do inventário de licenças do ambiente embutido, da relocação, do pacote somente leitura, da migração do `stack/.env` e da nota de revisão no FR-016 da `desktop-stack-control`. Os números não são reaproveitados, para preservar a rastreabilidade das ondas 003 e 004.

**CI (story 3)**

- **FR-014**: O CI MUST rodar, em cada pull request e em cada push no `main`, os testes da interface (`npm test`) e os do núcleo Rust (`cargo test`) do desktop, e MUST reprovar o PR quando qualquer um falhar, mostrando o nome do teste que falhou.
- **FR-015**: A inclusão MUST manter o job `pytest` atual (mesmos sistemas, mesma instalação com `uv sync --locked`, mesmo timeout) funcionando sem alteração de comportamento, e MUST definir um tempo máximo para o novo job; instalar e compilar MUST usar dependências travadas (`npm ci`, `Cargo.lock`, fonte: `desktop/README.md`).
- **FR-016**: Os testes do desktop no CI MUST NOT exigir, durante a execução, Docker, stack no ar, acesso a modelos de conversão nem chamar serviço externo (a instalação das dependências travadas, `npm ci` e os crates do `Cargo.lock`, é permitida e fica fora deste critério); os testes opt-in com stack real MUST ficar fora do CI e, quando pulados, o resultado MUST mostrar que foram pulados.
- **FR-017**: O CI MUST rodar o `cargo test` antes do `npm test`, porque o segundo compara com um arquivo gerado pelo primeiro (fonte: `desktop/README.md`, "Rode `cargo test` antes de `npm test`").

**Documentação (story 4)**

- **FR-018**: O `README.md` MUST ganhar uma seção intitulada "App desktop" (o aviso do `serve`, R10, remete a esse título) com o que é, pré-requisitos, instalação pelo `.dmg`, abertura pelo Gatekeeper, como rodar os testes e como gerar o `.dmg`, com link para `desktop/README.md`.
- **FR-019**: O `CLAUDE.md` MUST incluir `desktop/`, `stack/`, a API (`src/artigo2md/api/`) e a camada de persistência (`src/artigo2md/store/`) no mapa do código e MUST cobrir o desktop em "Quando o usuário pedir para instalar", sem remover a regra de rodar `uv run pytest` antes de commit nem as regras de licença e de privacidade existentes. A seção "Regras do projeto" MUST ser alinhada à constitution 1.2.0 (licenças permissivas além de MIT/Apache/BSD, serviços locais em loopback, testes do desktop antes de commit que o toca), cumprindo a pendência registrada nos Sync Impact Reports das emendas 1.1.0 e 1.2.0 (fonte: `docs/constitution.md`).
- **FR-020**: O `desktop/README.md` MUST ter o título e as frases defasadas corrigidos ("esqueleto", "Não há notarização nem `.dmg` nesta feature") e MUST documentar o comando do `.dmg`.
- **FR-021**: Todo comando e caminho citado nos documentos atualizados MUST ter sido executado ou conferido contra o repositório, e o que não puder ser verificado MUST aparecer como pendente, nunca como afirmação. O registro da evidência fica em `quickstart.md`, seção 6 ("Conferência de comandos e caminhos").

**Destino do `serve` (story 5)** (decisão do operador, block-002: marcar como obsoleto)

- **FR-022**: O comando `artigo2md serve` MUST continuar funcionando como hoje (opções, código de saída, sondagem de porta, endereço impresso e interface servida) e MUST exibir, ao iniciar, um aviso em português de que é legado e de que o app desktop é o caminho recomendado. O sistema MUST NOT remover `serve`, `src/artigo2md/web.py`, `src/artigo2md/static/index.html` nem seus testes nesta feature.
- **FR-023**: O texto do aviso MUST ser curto, em português, sem prometer nada que o app não faça, e MUST ir para a saída de erro, como os outros avisos do comando, para não alterar o que os testes atuais conferem na saída padrão. O texto exato é definido no `plan` e conferido por teste novo.
- **FR-024**: Os testes existentes de `serve` (`tests/test_cli.py`) e de `web` (`tests/test_web.py`) MUST continuar passando sem perder cobertura, e a feature MUST acrescentar teste do aviso (presença, idioma e saída em que aparece). Resolução (tarefa 1.1, CHK019): a única alteração em teste existente é a asserção `err == ""` de `test_serve_does_not_warn_for_local_hosts` (`tests/test_cli.py:559`, a única do arquivo; busca em `tests/` sem outra ocorrência), que passa a afirmar a ausência do aviso de exposição à rede ("não tem senha", "outras máquinas da rede") e a presença do aviso de legado; hosts locais continuam sem aviso de rede, preservando a intenção do teste (FR-015 do `command-line-interface`), sem perda de cobertura.
- **FR-025**: `README.md` e `CLAUDE.md` MUST descrever a interface web como legado: o `README.md` deixa de marcá-la como "(recomendado)", e o roteiro "Quando o usuário pedir para instalar" do `CLAUDE.md` MUST trocar o passo que manda abrir `artigo2md serve --open` pelo caminho do app desktop (fonte do estado atual: `README.md`, trecho "**Interface web** (recomendado):", linha 49; `CLAUDE.md`, passo 6 do roteiro).
- **FR-026**: As specs `docs/specs/web-interface/` e `docs/specs/command-line-interface/` MUST receber nota de obsolescência com data e remissão a esta feature, sem apagar o texto histórico. As demais specs que citam `serve` (busca registrada: pelo menos 18 arquivos em `docs/specs/`, CHK029) são classificadas como histórico sem contradição ou contraditória; "contraditória" é a que descreve `serve` ou a interface web como caminho atual recomendado sem ressalva, e só as contraditórias recebem remissão de uma linha a esta feature. `docs/roadmap.md` e `docs/briefing.md` são listados mas não editados, exceto remissão no roadmap se contradisser (dec-039 mantém o briefing fora).
- **FR-027**: A decisão do operador MUST ser registrada em documento da feature com a opção escolhida (marcar como obsoleto), a data (2026-12-01), a autoria (operador, block-002), a justificativa conforme registrada (o operador declarou só a escolha; as consequências levantadas e a recomendação do agente constam do bloqueio) e as opções não escolhidas.

**Transversais**

- **FR-028**: Nada desta feature MUST enviar documentos ou dados a serviço externo; todas as mensagens ao usuário MUST estar em português; dependências novas, se houver, MUST ter licença permissiva (MIT, Apache ou BSD) verificada em fonte oficial e registrada (fonte: `docs/constitution.md`, Princípios I a III).
- **FR-029**: Antes de dar a feature por concluída, os testes do projeto MUST estar verdes: `uv run pytest` na raiz, `cargo test` e `npm test` em `desktop/` (fonte: `docs/constitution.md`, Princípio IV; `desktop/README.md`, "Ordem dos testes"). Como condição de fechamento (dec-037), MUST haver também uma execução verde do teste ponta a ponta com `ARTIGO2MD_STACK=1` na máquina do operador, registrada no `quickstart.md` (seção 1, "Registro da execução").

### Key Entities

- **Teste ponta a ponta**: execução automatizada, opt-in, do fluxo completo; entradas: PDFs gerados, configuração isolada; saída: veredito por etapa.
- **Roteiro manual de aceitação**: lista de passos de interface com resultado esperado e resultado observado, registrada pelo operador.
- **Pacote `.dmg`**: arquivo de distribuição não assinado que contém só o app com assinatura ad hoc; tem soma SHA-256 e commit de origem publicados nas notas da release do GitHub (dec-036), nunca gravados no repositório. Não traz stack, worker, ambiente Python, modelos nem Docker: esses vêm do repositório clonado e dos pré-requisitos documentados.
- **Decisão do `serve`**: registro da escolha do operador (marcar como obsoleto, 2026-12-01), da justificativa conforme registrada e do efeito aplicado.

## Success Criteria

### Measurable Outcomes

- **SC-001**: O teste ponta a ponta percorre 6 de 6 etapas do fluxo em uma única execução verde e, em caso de falha, aponta a etapa em 100% das falhas.
- **SC-002**: Em 100% das execuções do teste ponta a ponta, nenhum processo de worker, container da stack do teste ou arquivo temporário do teste resta ao final, e os dados reais da pessoa permanecem intactos. Verificação: antes e depois do teste, comparam-se (a) containers e volumes do projeto real `artigo2md` (nomes e ids não mudam), (b) `git status --porcelain` do checkout (H-16) e (c) a listagem da pasta de dados real da pessoa quando existir, cujo caminho é lido da configuração do app e não suposto; e a pasta temporária do teste deixa de existir. O guarda cobre pânico; interrupção externa é tratada na execução seguinte (FR-006).
- **SC-003**: Um único comando gera o `.dmg` e, em 100% das gerações, a verificação de assinatura do app dentro dele passa; com assinatura quebrada o build reprova em 100% dos casos, exercitado pelo cenário 3.6 do quickstart.
- **SC-004**: Uma pessoa com o `.dmg`, a documentação e os pré-requisitos documentados (repositório clonado, `uv` e Docker) abre o app em Mac Apple Silicon, indica a pasta do repositório e inicia a infraestrutura e os workers sem consultar outra fonte; o operador confirma isso num segundo Mac Apple Silicon que nunca teve o app, com quarentena aplicada (dec-038).
- **SC-005**: 100% dos pull requests passam a executar os testes do desktop além do `pytest`, e uma falha proposital num teste do desktop reprova o PR.
- **SC-006**: 100% dos comandos e caminhos citados em `README.md`, `CLAUDE.md` e `desktop/README.md` conferem com o repositório, e 0 ocorrências de "esqueleto" ou de "Não há … `.dmg`" restam como afirmação atual.
- **SC-007**: O `serve` continua funcionando, exibe o aviso de legado em 100% das execuções, a decisão do operador fica registrada, e a suíte completa fica verde.
- **SC-008**: O teste ponta a ponta não usa serviço externo, verificável por construção: as portas da stack do teste ficam em `127.0.0.1` (`stack/compose.yaml:5,17,36,81`), o worker roda com `HF_HUB_OFFLINE=1` (`exec.rs:55-58`), o teste não faz pull de imagem nem download de modelo (as pré-condições falham cedo) e os PDFs são gerados localmente; nenhum documento é enviado a serviço externo.
- **SC-009**: A raiz do volume do `.dmg` gerado tem só o app e o destino de arrastar; entradas ocultas criadas pelo bundler são listadas na saída do build, registradas depois do primeiro build real (H-9) e toleradas só as observadas; 0 entradas, visíveis ou ocultas, apontam para `stack/`, código do worker ou ambiente Python (regra testável em `contracts/build-dmg.md`, passo 4; revisão block-003; substitui o critério anterior de tamanho do pacote embutido).
- **SC-010**: **Removido (revisão block-003)**: tratava do inventário de licenças do ambiente embutido, que deixou de existir.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste repositório, então não há capability ativa a alterar; esta feature só acrescenta teste, empacotamento, CI e documentação sobre o que as features anteriores entregaram (a eventual alteração do `serve` depende de decisão do operador) — feature-00c, 2026-12-01
