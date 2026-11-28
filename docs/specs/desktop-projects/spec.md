# Feature Specification: Gestão de projetos no app desktop (desktop-projects)

**Feature**: `desktop-projects`
**Created**: 2026-11-26
**Status**: Draft

> **Origem**: item 7 do roadmap da versão desktop macOS (fonte: `docs/roadmap.md`), com base no briefing 2.0 e na constitution 1.2.0 (fonte: `docs/briefing.md`) (fonte: `docs/constitution.md`). Depende de `desktop-shell`, que entrega a janela, a árvore somente leitura de uma pasta local e o visualizador de Markdown (fonte: `docs/specs/desktop-shell/spec.md`, `docs/specs/desktop-shell/contracts/commands.md`, código em `desktop/`), e de `project-api`, que entrega a API HTTP da versão desktop (fonte: `docs/specs/project-api/contracts/http-api.md`, `docs/specs/project-api/contracts/live-events.md`, código em `src/artigo2md/api/`).
>
> **Regra de veracidade (Constitution V)**: nesta spec, rotas, campos, estados, códigos de erro e limites da API só aparecem quando vêm dos contratos publicados da `project-api` ou do código dela neste repositório, e a seção "Contratos da project-api que esta feature consome" cita a fonte de cada um. Tudo o que a feature precisaria e a API **não** expõe está na seção "Lacunas conhecidas", como lacuna explícita ou como pergunta em aberto marcada para a etapa clarify, nunca como contrato suposto.
>
> **Decisões de infraestrutura**: N/A (o app é local e monousuário; sem agendamento, sem rotação de chaves, sem refresh de token, sem multi-réplica, sem backup próprio; a idempotência do registro de documentos é da API, ver FR-011).

## Clarifications

### Session 2026-11-26

- Q: De onde o app obtém a pasta de dados do host (`ARTIGO2MD_DATA_DIR`) e a porta da API (FR-021)? → A: Opção A — configuração do próprio app: a pessoa informa a pasta de dados por diálogo nativo em "Configurações"; a porta padrão é `8778`; sem pasta configurada o app recusa copiar e explica; o app **não** lê o `stack/.env` (respondido pelo operador, block-001 / dec-009). **SUBSTITUÍDA em 2026-11-27 pela dec-052 (configuração única da desktop-stack-control)**: histórico mantido; a regra vigente está na sessão 2026-11-27 abaixo e em FR-021.
- Q: Esta feature deve oferecer a ação de enfileirar o processamento (FR-030)? → A: Opção B — incluir a ação mínima "Processar", por projeto e por documento, **sem** monitor de fila, escolha de motor, cancelar nem reprocessar; tentar de novo também fica de fora, por ser da `desktop-processing` (respondido pelo operador, block-002 / dec-010).

### Session 2026-11-27

Decisão do operador dec-052, que **substitui** a clarificação block-001 / dec-009 da sessão 2026-11-26:

- Q: De onde o app obtém a pasta de dados do host e a porta da API (FR-021), agora que a `desktop-stack-control` existe? → A: **Configuração única** (dec-052, 2026-11-27). A área "Projetos" **não tem configuração própria**: existe uma só Pasta de dados, a `dataDir` de `stack-settings.json` (da `desktop-stack-control`; espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`), escolhida pelo seletor nativo da infraestrutura e editável só em "Configurações" > "Infraestrutura"; a porta da API é `ARTIGO2MD_API_PORT` do `stack/.env`, com o padrão `8778` quando ainda não há `.env` (como a infraestrutura mostra os padrões). Saem desta feature: `apiPort` e `dataDir` no `settings.json` (que volta a `schemaVersion` 1, sem migração), o campo de pasta e o campo de porta em "Configurações", o comando `pick_data_dir` próprio e os códigos de erro `dataDirMissing`, `invalidPort` e `invalidDataDir`. O app passa a **ler** o `stack/.env`, apenas pelo código da `desktop-stack-control` e só `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT`.
- Q: Com a configuração única, a cópia deve ser recusada quando não há pasta configurada ou quando a pasta de dados não existe ou está vazia? → A: **Decisão do operador (dec-057, 2026-11-28, resposta ao block-006)**: o operador ACEITA a regra implementada: recusar a cópia com `dataDirUnavailable` quando a pasta de dados não existe, não é diretório ou tem o valor de caminho vazio, no lugar de recusar "sem pasta configurada" (estado que não existe mais). "Vazia" é o valor do caminho (`fs::canonicalize("")` falha), não a pasta sem arquivos (fonte: `copy.rs`, `prepare_copy_root`).

Respostas do operador ao bloqueio humano block-004 (decisões dec-041 a dec-048), uma por item `{humano}` dos checklists:

- Q: ux CHK013 — cancelar cópia ou listagem em andamento entra no escopo? → A: **incluir** (dec-042; o operador contrariou a recomendação de deixar fora): FR-047, cenários US5-12 a US5-14, comando `cancel_operation` `[PROPOSTA]` em `contracts/commands.md`.
- Q: ux CHK018 — pastas expandidas e "Mostrar arquivados" persistem? → A: **não persistir**; o estado de interface vale só na sessão (dec-043): FR-049, sem código novo.
- Q: ux CHK022 — nível de acessibilidade além de teclado e foco? → A: **manter o nível atual** (teclado, foco e status sem depender só de cor) (dec-044): FR-050, sem código novo.
- Q: ux CHK027 — acabamento visual e densidade da árvore? → A: **manter o acabamento como está** (dec-045): FR-051, sem código novo; o operador ainda não viu as telas na janela real e pode reabrir a decisão depois.
- Q: api CHK021 — a orientação "conferir Configurações" basta quando a pasta de dados diverge da stack? → A: **basta** (dec-046): FR-052, sem código novo.
- Q: security CHK007 — o dono do produto aceita os dois riscos residuais do plan? → A: **aceita** (dec-047): registrado em `plan.md`, seção "Aceite do risco residual", com a data 2026-11-27 e "operador" como quem aceitou.
- Q: security CHK020 — o que entra no log local e por quanto tempo? → A: **log mínimo** (dec-048): só códigos, status e contagens; sem caminhos de PDFs nem a `message` da API; retenção é a que o log do app já tem: FR-048, com teste Rust.

## Contratos da project-api que esta feature consome

Fonte única: `docs/specs/project-api/contracts/http-api.md` ("Regras gerais", "Projetos", "Fontes e documentos", "Jobs", "Resultado, Markdown, histórico e exportação") e, para o comportamento das duas rotas de jobs, o código `src/artigo2md/api/routes/jobs.py`. Nada fora desta tabela pode ser usado por esta feature.

| Necessidade da feature | Operação da API (fonte: http-api.md) | Observações citadas da fonte |
|------------------------|--------------------------------------|------------------------------|
| Listar projetos | `GET /v1/projects?include_archived=false` → `{"projects": [Project]}` | `Project`: `id`, `name`, `status` (`active` ou `archived`), `created_at`, `updated_at` |
| Conferir que o projeto existe e está ativo | `GET /v1/projects/{project_id}` → 200 `Project` ou 404 `not_found` (fonte: `http-api.md`, "Projetos", linha 83; `src/artigo2md/api/routes/projects.py`, `@router.get("/{project_id}")`) | usada antes de copiar ou registrar fontes: 404 vira "o projeto não existe mais" e `status` diferente de `active` vira "projeto arquivado" (FR-008) |
| Criar projeto | `POST /v1/projects` com `{"name": str}` → 201 `Project` | 409 `project_name_taken` se já existe projeto **ativo** com o mesmo nome; 422 `validation_failed` para nome vazio ou longo demais |
| Renomear projeto | `PATCH /v1/projects/{project_id}` com `{"name": str}` → 200 `Project` | mesmas regras de unicidade; mesma chave do próprio projeto só atualiza a grafia |
| Arquivar projeto | `POST /v1/projects/{project_id}/archive` → 200 `{"project": Project, "cancelled_job_ids": [int]}` | cancela os jobs não finais do projeto; libera o nome |
| Desarquivar projeto | `POST /v1/projects/{project_id}/unarchive` → 200 `Project` | 409 se o nome estiver em uso por um projeto ativo |
| Registrar fonte e documentos | `POST /v1/projects/{project_id}/sources` com `{"kind": "folder" ou "file", "mode": "in_place" ou "copied", "path": str, "documents": [str]}` → 201 `{"source": Source, "documents": DocumentOutcomes}` | `DocumentOutcomes` = `created`, `existing`, `rejected` (`path` e `message`); a API não lê o disco |
| Registrar mais documentos numa fonte | `POST /v1/projects/{project_id}/sources/{source_id}/documents` com `{"documents": [str]}` → 200 `DocumentOutcomes` | idempotente por (projeto, caminho) |
| Listar fontes | `GET /v1/projects/{project_id}/sources` → `{"sources": [Source]}` | `Source`: `id`, `project_id`, `kind`, `mode`, `path`, `created_at` |
| Listar documentos com status | `GET /v1/projects/{project_id}/documents` → `{"documents": [DocumentStatus]}` | `DocumentStatus`: `document_id`, `project_id`, `source_id`, `path`, `status` (`not_processed`, `pending`, `running`, `succeeded`, `failed`, `cancelled`), `latest_job_id`, `latest_job_requested_at`, `last_result` (`ResultSummary` ou `null`) |
| Ler o Markdown do resultado vigente | `GET /v1/documents/{document_id}/markdown` → 200 `text/markdown; charset=utf-8` | 404 `no_result` se não há resultado; 404 `not_found` se o arquivo sumiu; 403 `path_not_allowed`; 503 `data_dir_unavailable` |
| Processar todos os documentos não processados de um projeto | `POST /v1/projects/{project_id}/jobs` com `{"engine": "auto", "not_processed": true}` → 202 `{"enqueued": [Job], "skipped": [{"document_id": int, "message": str}], "failed": [Job]}` (fonte: `http-api.md`, "Jobs"; `routes/jobs.py`, `enqueue_project`) | `Job`: `id`, `project_id`, `document_id`, `requested_engine`, `status`, `requested_at`, `started_at`, `finished_at`, `error_summary` (fonte: `http-api.md`, "Representações"). `skipped` só traz documento com job ativo; `failed` = job criado e falho porque a publicação na fila não foi confirmada (`error_summary` em português). Erros: 400 `invalid_request`, 404 `not_found`, 413 `payload_too_large`, 422 `validation_failed`. `engine` é enviado sempre como `"auto"` (valor da lista de `http-api.md`; no código o padrão também é `"auto"`) |
| Processar um documento | `POST /v1/documents/{document_id}/jobs` (o corpo inteiro é opcional; o app não envia `engine`, o padrão da API é `"auto"`) → 202 `Job` (fonte: `http-api.md`, "Jobs"; `routes/jobs.py`, `enqueue_document`) | Erros: 404 `not_found`, 409 `active_job_exists`, 422 `validation_failed`, 503 `broker_unavailable` com o `Job` já falho no campo `job` do corpo de erro. A mesma rota serve para tentar de novo e reprocessar (fonte: `http-api.md`); **esta feature a usa só para documentos com status `not_processed`** (FR-030) |
| Saber se a API está no ar | `GET /health` (contrato `docs/specs/container-stack/contracts/api-health.md`) | resposta 200 com `status` igual a `ok` |

Regras gerais citadas da mesma fonte e que a feature precisa respeitar: o corpo de erro é `{"error": {"code": str, "message": str}}` com `message` em português; caminhos de documento são absolutos, não vazios, sem `\0`, terminam em `.pdf` (sem diferenciar maiúsculas) e têm até 1024 bytes em UTF-8; `kind = "file"` exige `documents` igual a `[path]`; `mode = "copied"` exige `path` e cada documento sob `${ARTIGO2MD_DATA_DIR_HOST}/sources/<project_id>/`, e **o app copia os arquivos para essa pasta antes de chamar a rota**; no `kind = "folder"` os `documents` são os PDFs **que o app listou**; mais de 10 000 caminhos num pedido → 413 `payload_too_large`; a API só aceita `Origin` `tauri://localhost` e `Host` `127.0.0.1` ou `localhost`.

## Lacunas conhecidas (o que a project-api NÃO expõe)

- **L-1 — Pasta de dados do app** (resolvida pela configuração única da `desktop-stack-control`, dec-052, 2026-11-27; **SUBSTITUI** a resolução anterior por configuração própria do app, clarificação block-001 / dec-009, mantida aqui só como histórico): nenhuma rota da API devolve o caminho de host `ARTIGO2MD_DATA_DIR_HOST`, que o app precisa para copiar arquivos no modo "copiar para o projeto". Ele só existe na configuração da stack (`ARTIGO2MD_DATA_DIR` em `stack/.env`, fonte: `stack/.env.example`, `docs/specs/project-api/contracts/configuration.md`). Mesma situação da porta da API (padrão `8778`, variável `ARTIGO2MD_API_PORT`, fonte: `src/artigo2md/infra.py`, `stack/.env.example`). Decisão vigente (dec-052): a área "Projetos" não tem configuração própria; a pasta de dados é a `dataDir` de `stack-settings.json` da `desktop-stack-control` (espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`, editável só em "Configurações" > "Infraestrutura") e a porta é `ARTIGO2MD_API_PORT` do `stack/.env` (padrão `8778` sem `.env`), lidas pelo código da infraestrutura (`get_stack_settings`) pelo módulo `project_config.rs` (FR-021). Como a pasta da área "Projetos" e a da stack saem da mesma fonte, a divergência entre elas deixa de ser esperada; o app continua sem verificar a coincidência com a pasta montada no container e a API recusa o registro quando não coincide (ver FR-016 e o edge case correspondente).
- **L-2 — Imagens e demais arquivos de apoio do Markdown**: a API entrega só o texto do Markdown e o zip de Markdown; imagens e outros assets ficam fora (fonte: `docs/specs/project-api/spec.md`, FR-021, e a clarificação da sessão 2026-11-25). Logo, o resultado aberto pelo app não tem as imagens referenciadas por caminho relativo (ver FR-029).
- **L-3 — Quem enfileira os jobs** (resolvida, clarificação block-002 / dec-010): a API tem rotas para criar jobs (`POST /v1/documents/{document_id}/jobs` e `POST /v1/projects/{project_id}/jobs`), mas nem esta feature nem a `desktop-processing` (fonte: `docs/roadmap.md`, itens 7 e 8) declaravam quem oferece o botão "processar". Decisão: esta feature oferece só a ação mínima "Processar" (FR-030 e US7); monitor de fila, escolha de motor, cancelar, tentar de novo e reprocessar continuam na `desktop-processing`.
- **L-4 — Descobrir quando um status mudou**: a API oferece o fluxo ao vivo por projeto (SSE, fonte: `live-events.md`), mas o roadmap o atribui à `desktop-processing`; aqui os status são consultados sob demanda (FR-024).
- **L-5 — Não existe rota para listar o disco**: a API não enxerga o disco do host (fonte: `docs/roadmap.md`, item 6; `http-api.md`, "Regras de caminho"); toda listagem de pastas e PDFs é do app (FR-010).

## Mudança explícita ao `desktop-shell`

O `desktop-shell` proíbe qualquer conexão de rede do app (fonte: `docs/specs/desktop-shell/spec.md`, FR-015) e confina o acesso a disco a uma única pasta aberta, sem caminho absoluto vindo da interface (fonte: `docs/specs/desktop-shell/contracts/commands.md`, regras gerais). Esta feature **emenda** essas duas regras, e só no necessário: (1) o app passa a poder se conectar **somente** à API local da `project-api` em `127.0.0.1`, o que a constitution já permite para serviços locais em loopback (fonte: `docs/constitution.md`, Princípio I); (2) o app passa a ler e copiar arquivos das pastas e arquivos que a pessoa escolheu para os projetos, além da pasta aberta da tela "Arquivos". A tela "Arquivos" do `desktop-shell` continua existindo e funcionando como hoje. Ver FR-001 e FR-002.

## User Scenarios & Testing

### User Story 1 - Criar, renomear, arquivar e desarquivar projetos (Priority: P1)

A pessoa abre a nova área "Projetos" do app, vê a lista dos seus projetos, cria um projeto dando um nome, renomeia um projeto existente e arquiva os que não usa mais. Se arquivar sem querer, desarquiva.

**Why this priority**: sem projeto não existe onde indicar pastas e arquivos; é a base das demais histórias e já entrega valor sozinha (organizar o trabalho por projeto).

**Independent Test**: Com a stack no ar (API respondendo), abrir "Projetos", criar dois projetos, renomear um, arquivar um, ligar a exibição de arquivados, desarquivar, e conferir a lista após cada passo e após fechar e reabrir o app.

**Acceptance Scenarios**:

1. **Given** a API no ar e nenhum projeto, **When** a pessoa abre "Projetos", **Then** vê o estado vazio em português com a ação "Novo projeto" (cobre FR-003, FR-004)
2. **Given** a tela "Projetos", **When** a pessoa informa o nome "Estudos" e confirma, **Then** o projeto aparece na lista como ativo, com esse nome (cobre FR-004)
3. **Given** um projeto ativo chamado "Estudos", **When** a pessoa tenta criar outro com o mesmo nome, **Then** a criação é recusada com a mensagem em português "Já existe um projeto ativo com esse nome." (fonte: exemplo do corpo de erro em `http-api.md`) e a lista não muda (cobre FR-004, FR-006)
4. **Given** um nome vazio ou só com espaços, **When** a pessoa confirma, **Then** o app recusa com mensagem em português, sem criar nada (cobre FR-004)
5. **Given** um projeto na lista, **When** a pessoa o renomeia para um nome livre, **Then** a lista mostra o novo nome; se o nome estiver em uso por outro projeto ativo, a operação é recusada com mensagem em português e o nome antigo permanece (cobre FR-005)
6. **Given** um projeto ativo, **When** a pessoa o arquiva e confirma o aviso, **Then** ele sai da lista padrão; ao ligar "Mostrar arquivados", ele reaparece identificado como arquivado (cobre FR-007, FR-008)
7. **Given** um projeto arquivado, **When** a pessoa o desarquiva e o nome está livre, **Then** ele volta a ser ativo; se o nome estiver em uso por um projeto ativo, a operação é recusada com mensagem em português (cobre FR-009)
8. **Given** um projeto com jobs ainda não finalizados, **When** a pessoa o arquiva, **Then** o aviso de confirmação informa antes que os processamentos em andamento serão cancelados (cobre FR-007)

---

### User Story 2 - Indicar uma pasta ou um arquivo no lugar, pelo diálogo nativo (Priority: P2)

Dentro de um projeto, a pessoa escolhe "Adicionar pasta…" ou "Adicionar arquivo…", seleciona no diálogo nativo do macOS e indica **no lugar** (o PDF continua onde está). Para uma pasta, o próprio app percorre as subpastas, lista os PDFs e registra todos no projeto.

**Why this priority**: é a forma principal de pôr PDFs num projeto e entrega o valor central da feature; depende só de existir um projeto (US1).

**Independent Test**: Com um projeto criado e uma pasta de teste com subpastas, PDFs e outros arquivos, usar "Adicionar pasta…" no modo no lugar e conferir que cada PDF da pasta (e só PDF) foi registrado no projeto; repetir com "Adicionar arquivo…" para um PDF avulso.

**Acceptance Scenarios**:

1. **Given** um projeto ativo aberto, **When** a pessoa escolhe "Adicionar pasta…", **Then** o diálogo nativo de pasta abre e, após a escolha, o app pergunta "Indicar no lugar" ou "Copiar para o projeto" antes de fazer qualquer coisa (cobre FR-010, FR-012)
2. **Given** a pasta escolhida e o modo "Indicar no lugar", **When** a pessoa confirma, **Then** o app lista os PDFs da pasta e de todas as subpastas, ignorando itens ocultos (nome iniciado por ponto) e arquivos que não são PDF, e registra a pasta como uma fonte do projeto com esses PDFs (cobre FR-010, FR-011)
3. **Given** uma pasta sem nenhum PDF, **When** a pessoa a escolhe, **Then** o app informa em português que a pasta não tem PDFs e não registra a fonte (cobre FR-011)
4. **Given** o projeto aberto, **When** a pessoa escolhe "Adicionar arquivo…" e seleciona um PDF no modo "Indicar no lugar", **Then** o arquivo é registrado como fonte do tipo arquivo, com ele mesmo como único documento (cobre FR-011)
5. **Given** o diálogo de escolha aberto, **When** a pessoa cancela, **Then** nada é registrado e nenhuma mensagem de erro aparece (cobre FR-010)
6. **Given** a mesma pasta já registrada no modo "Indicar no lugar", **When** a pessoa aciona "Atualizar pasta" depois de acrescentar PDFs nela, **Then** só os PDFs novos entram e os que já existiam mantêm documento e histórico (cobre FR-011)
7. **Given** o registro de uma fonte que a API recusa em parte, **When** a resposta traz documentos rejeitados, **Then** o app mostra quantos foram registrados e lista os rejeitados com a mensagem em português recebida, sem desfazer os aceitos (cobre FR-011, FR-006)
8. **Given** um projeto arquivado, **When** a pessoa o abre, **Then** o app não oferece "Adicionar pasta…", "Adicionar arquivo…" nem "Atualizar pasta" (cobre FR-008)
9. **Given** uma pasta com mais de 10 000 PDFs, **When** a pessoa a registra, **Then** o app divide o envio em lotes dentro do limite aceito pela API e conclui o registro de todos (cobre FR-011)

---

### User Story 3 - Ver a árvore visual do projeto com o status de cada arquivo (Priority: P3)

A pessoa abre um projeto e vê as fontes dele como uma árvore (fontes, subpastas e PDFs), com um indicador de status ao lado de cada PDF: não processado, na fila, em processamento, concluído, com falha ou cancelado.

**Why this priority**: é a "representação visual dos arquivos e do status de cada um" do briefing (capacidade 8, fonte: `docs/briefing.md`); precisa de documentos registrados (US2) para ter o que mostrar, mas pode ser testada com documentos registrados por outro meio.

**Independent Test**: Com um projeto cujos documentos já estejam registrados em estados variados, abrir o projeto e conferir que cada PDF aparece na posição certa da árvore com o status correto, expandir e recolher pastas, e acionar "Atualizar" depois de mudar um status.

**Acceptance Scenarios**:

1. **Given** um projeto com uma fonte-pasta e PDFs em subpastas, **When** a pessoa abre o projeto, **Then** a árvore mostra a pasta, as subpastas (pastas antes de arquivos, ordem alfabética sem distinguir maiúsculas, como na tela "Arquivos") e cada PDF com o texto de status em português (cobre FR-022, FR-023)
2. **Given** documentos nos seis estados da API (`not_processed`, `pending`, `running`, `succeeded`, `failed`, `cancelled`), **When** a árvore é exibida, **Then** cada estado tem um rótulo em português e uma marca visual distinta que não depende só de cor (cobre FR-023)
3. **Given** uma árvore exibida, **When** a pessoa expande e recolhe pastas, **Then** os filhos aparecem e somem sem nova consulta à API (cobre FR-022)
4. **Given** um projeto aberto, **When** a pessoa aciona "Atualizar", **Then** o app consulta de novo os documentos do projeto e a árvore reflete os status atuais (cobre FR-024)
5. **Given** uma fonte do tipo arquivo, **When** a árvore é exibida, **Then** o PDF aparece como item de primeiro nível da fonte, sem pasta intermediária (cobre FR-022)
6. **Given** uma fonte indicada no lugar cujo PDF foi apagado ou movido no disco depois do registro, **When** a árvore é exibida, **Then** o PDF continua na árvore, marcado "Arquivo não encontrado no disco", sem esconder o status dele (cobre FR-025)
7. **Given** um projeto com milhares de documentos, **When** a pessoa o abre, **Then** a árvore aparece sem congelar a janela (cobre FR-026)
8. **Given** uma fonte indicada no lugar e outra copiada no mesmo projeto, **When** a árvore é exibida, **Then** cada fonte é identificada como "no lugar" ou "copiada" (cobre FR-022)

---

### User Story 4 - Abrir o resultado de um arquivo no visualizador de Markdown (Priority: P4)

Ao clicar num PDF com status "concluído", a pessoa lê o Markdown resultante no mesmo visualizador da tela "Arquivos", com tabelas e fórmulas renderizadas.

**Why this priority**: fecha o ciclo "indiquei um PDF, vejo o resultado"; depende de existirem resultados, que vêm do processamento (ver L-3).

**Independent Test**: Com um documento que já tenha resultado vigente, clicar nele na árvore e conferir que o Markdown aparece formatado, com a tabela e a fórmula do texto; clicar num documento sem resultado e conferir a mensagem.

**Acceptance Scenarios**:

1. **Given** um PDF com status "concluído", **When** a pessoa clica nele, **Then** o visualizador mostra o Markdown do resultado vigente, com títulos, listas, tabelas e fórmulas renderizados como no `desktop-shell` (cobre FR-027)
2. **Given** um PDF sem resultado (não processado, na fila, em processamento ou cancelado sem resultado anterior), **When** a pessoa clica nele, **Then** o visualizador mostra em português que ainda não há resultado e o status atual, sem chamar a leitura do Markdown; se o status for "não processado", o visualizador também oferece a ação "Processar" (US7) (cobre FR-028, FR-030)
3. **Given** um PDF cujo último job falhou mas que tem um resultado de job anterior, **When** a pessoa clica nele, **Then** o visualizador mostra o resultado vigente anterior (a API não apaga o resultado vigente por causa de um job mais novo que falhou, fonte: `http-api.md`) (cobre FR-027)
4. **Given** um resultado cujo arquivo sumiu da pasta de dados, **When** a pessoa o abre, **Then** o visualizador mostra "Arquivo não encontrado" em português, sem encerrar o app (cobre FR-028, FR-006)
5. **Given** um Markdown de resultado que referencia uma imagem por caminho relativo, **When** ele é aberto, **Then** o lugar da imagem mostra o aviso em português "Imagem não disponível para resultados de projetos" e o restante do documento continua legível (cobre FR-029)
6. **Given** um Markdown de resultado com link para endereço de internet ou para outro arquivo, **When** a pessoa clica, **Then** nada é aberto e nenhuma conexão é feita (cobre FR-029)
7. **Given** um resultado aberto, **When** a pessoa aciona "Recarregar", **Then** o visualizador busca de novo o Markdown vigente do documento (cobre FR-027)
8. **Given** a API respondendo 403 `path_not_allowed` ou 503 `data_dir_unavailable` ao ler o Markdown, **When** a pessoa abre o resultado, **Then** o visualizador mostra "Arquivo não encontrado" (403) ou a mensagem da API com a orientação de conferir "Configurações" (503), sem encerrar o app (cobre FR-028, FR-006)

---

### User Story 5 - Copiar arquivos e pastas para o projeto (Priority: P5)

Ao adicionar uma pasta ou um arquivo, a pessoa escolhe "Copiar para o projeto": o app copia os PDFs para a pasta de dados do app e registra a cópia, de modo que o projeto continue funcionando mesmo que o original seja movido ou apagado.

**Why this priority**: é a segunda forma de indicar fontes pedida pelo operador, mas depende de a pasta de dados ser conhecida pelo app (lacuna L-1), por isso fica depois do modo no lugar.

**Independent Test**: Escolher uma pasta com PDFs no modo "Copiar para o projeto", conferir que as cópias existem sob a pasta de dados do projeto, que o original está intacto, que o projeto mostra a fonte como "copiada" e que apagar o original não afeta o projeto.

**Acceptance Scenarios**:

1. **Given** a pasta de dados da infraestrutura (FR-021) existente e um projeto ativo, **When** a pessoa escolhe uma pasta no modo "Copiar para o projeto", **Then** os PDFs da pasta e das subpastas são copiados para dentro de `<pasta de dados>/sources/<id do projeto>/`, preservando a estrutura de subpastas, e só depois a fonte e os documentos são registrados com os caminhos das cópias (cobre FR-013, FR-014)
2. **Given** a cópia concluída, **When** a pessoa compara os arquivos, **Then** o original permanece intacto e a cópia tem o mesmo conteúdo (cobre FR-013, FR-015)
3. **Given** um PDF avulso escolhido no modo "Copiar para o projeto", **When** a pessoa confirma, **Then** ele é copiado e registrado como fonte do tipo arquivo apontando para a cópia (cobre FR-013)
4. **Given** dois PDFs de origens diferentes com o mesmo nome de arquivo no mesmo projeto, **When** ambos são copiados, **Then** nenhum sobrescreve o outro (cobre FR-015)
5. *(Cenário removido pela dec-052.)* O estado "pasta de dados não configurada" não existe mais, porque a `desktop-stack-control` sempre propõe `~/artigo2md-dados` (`DEFAULT_DIR_NAME`); o caso equivalente é o cenário 10 (pasta configurada que não existe) (cobre FR-021)
9. **Given** a pasta de dados escolhida em "Configurações" > "Infraestrutura" (seletor nativo da `desktop-stack-control`) e o app fechado e reaberto, **When** a pessoa escolhe "Copiar para o projeto", **Then** a cópia usa a mesma pasta, sem nenhuma configuração própria da área "Projetos" (a persistência é a da infraestrutura: `stack-settings.json` e `stack/.env`) (cobre FR-021, SC-011)
10. **Given** a pasta de dados da infraestrutura que não existe no disco, não é diretório ou tem o caminho vazio (regra aceita pelo operador, dec-057, 2026-11-28), **When** a pessoa escolhe "Copiar para o projeto", **Then** o app informa em português que a pasta configurada não está disponível (erro `dataDirUnavailable`, antes de copiar), pede para conferir a pasta em "Configurações" e não copia nada (cobre FR-021)
11. **Given** a escolha da pasta de dados em "Configurações" > "Infraestrutura", **When** a pessoa escolhe algo que não é diretório, que não permite gravação, a raiz do volume ou a pasta pessoal, **Then** quem recusa é a `desktop-stack-control` (`stack/data_dir.rs::check`, estados `forbidden`, `notDirectory`, `notWritable`, `notCanonical` e `missing`; erro `dataDirInvalid`), com mensagem em português e a configuração anterior mantida; esta feature não tem validação própria da escolha (cobre FR-021)
6. **Given** uma falha ao copiar um dos arquivos (sem permissão, disco cheio, arquivo removido no meio), **When** a cópia roda, **Then** o app informa qual arquivo falhou e por quê, registra apenas os copiados com sucesso, e não deixa arquivo parcial registrado (cobre FR-016)
7. **Given** uma cópia grande em andamento, **When** a pessoa observa a tela, **Then** vê o progresso ("n de total") e a janela continua respondendo (cobre FR-017)
8. **Given** a API recusando o registro da cópia (por exemplo, caminho fora da regra da pasta de dados, 422 ou 403), **When** isso acontece, **Then** o app mostra a mensagem em português recebida e informa que as cópias feitas ficaram na pasta de dados sem registro (cobre FR-016, FR-006)
12. **Given** uma cópia em andamento, **When** a pessoa aciona "Cancelar", **Then** o arquivo que estava sendo copiado é removido (nenhum `.artigo2md-partial` fica), nada do item em andamento é registrado na API, os originais permanecem intactos e o relatório diz "Operação cancelada" `[PROPOSTA]` (cobre FR-047, FR-016)
13. **Given** uma cópia em que alguns arquivos já foram copiados por completo, **When** a pessoa cancela, **Then** os arquivos completos ficam na pasta de dados sem registro e o relatório informa isso com o mesmo aviso de FR-016, enquanto os itens da seleção já registrados antes do pedido continuam registrados `[PROPOSTA]` (cobre FR-047, FR-016)
14. **Given** uma listagem grande em andamento (modo no lugar ou cópia), **When** a pessoa cancela, **Then** nada é registrado, a janela volta a aceitar nova adição e "Atualizar pasta" e "Adicionar…" ficam disponíveis de novo `[PROPOSTA]` (cobre FR-047, FR-039)

---

### User Story 6 - Adicionar arrastando e soltando (Priority: P6)

A pessoa arrasta pastas e arquivos do Finder e solta sobre a janela do projeto; o app pergunta "Indicar no lugar" ou "Copiar para o projeto" e segue o mesmo caminho do diálogo nativo.

**Why this priority**: é um atalho de entrada para as US2 e US5; não acrescenta capacidade nova, por isso a menor prioridade.

**Independent Test**: Arrastar do Finder para a janela, com um projeto ativo aberto, uma pasta e um PDF avulso, e conferir o mesmo resultado dos passos pelo diálogo.

**Acceptance Scenarios**:

1. **Given** um projeto ativo aberto, **When** a pessoa solta uma pasta sobre a área do projeto, **Then** o app mostra a escolha "Indicar no lugar" ou "Copiar para o projeto" e, confirmada, processa como em "Adicionar pasta…" (cobre FR-018)
2. **Given** um projeto ativo aberto, **When** a pessoa solta vários itens de uma vez (pastas, PDFs e outros arquivos), **Then** pastas viram fontes-pasta, PDFs viram fontes-arquivo, e os itens que não são PDF nem pasta são listados como ignorados (cobre FR-018, FR-019)
3. **Given** nenhuma tela de projeto ativo aberta (outra tela, lista de projetos ou projeto arquivado), **When** a pessoa solta itens sobre a janela, **Then** nada é registrado e o app informa em português por que a ação não está disponível (cobre FR-019)
4. **Given** itens sendo arrastados sobre a área do projeto, **When** estão sobre ela, **Then** há destaque visual indicando que podem ser soltos ali (cobre FR-018)

---

### User Story 7 - Processar os PDFs de um projeto, por projeto ou por documento (Priority: P7)

Num projeto ativo, a pessoa aciona "Processar" para pôr na fila de conversão todos os PDFs ainda não processados do projeto, ou "Processar" num PDF "não processado" específico. É a ação mínima que fecha o ciclo "indiquei um PDF, processei, vejo o resultado": não há monitor de fila, escolha de motor, cancelar, tentar de novo nem reprocessar (pertencem à `desktop-processing`).

**Why this priority**: sem ela o app não gera resultados sozinho e a US4 só seria exercitável com outro cliente da API (L-3); mas a gestão de projetos, fontes e árvore (US1 a US3) entrega valor sem ela.

**Independent Test**: Com um projeto ativo que tenha documentos "não processados" e a API simulada (ou a stack no ar), acionar "Processar" no projeto e depois "Processar" num documento isolado, e conferir os pedidos enviados, o resumo mostrado e a árvore atualizada.

**Acceptance Scenarios**:

1. **Given** um projeto ativo com documentos "não processados", **When** a pessoa aciona "Processar" no projeto, **Then** o app envia um único pedido de enfileiramento do projeto para os documentos não processados, mostra em português quantos foram para a fila (`enqueued`), quantos foram ignorados por já terem job ativo (`skipped`, com a mensagem recebida) e quantos falharam ao entrar na fila (`failed`), e atualiza a árvore (cobre FR-030, FR-034, FR-024)
2. **Given** um projeto sem nenhum documento "não processado", **When** a tela é exibida, **Then** a ação "Processar" do projeto aparece desabilitada com a explicação "Não há documentos para processar" e nenhum pedido é feito (cobre FR-030)
3. **Given** um PDF com status "não processado", **When** a pessoa aciona "Processar" nele, **Then** o app pede o enfileiramento só desse documento, o status dele passa a ser o devolvido pela API na consulta seguinte (na fila, em processamento…) e a árvore é atualizada (cobre FR-030, FR-024)
4. **Given** um PDF com qualquer status diferente de "não processado" (na fila, em processamento, concluído, com falha ou cancelado), **When** a árvore é exibida, **Then** o app não oferece "Processar" nele (cobre FR-030, FR-035)
5. **Given** uma resposta 409 `active_job_exists`, 404, 422 ou 503 `broker_unavailable` ao processar um documento, **When** isso ocorre, **Then** o app mostra a mensagem em português recebida (no 503, informa que o job ficou registrado como falho e pode ser enfileirado de novo) e a árvore é atualizada com o status real (cobre FR-006, FR-030)
6. **Given** um projeto arquivado, **When** a pessoa o abre, **Then** o app não oferece "Processar" (nem no projeto nem nos documentos) (cobre FR-008, FR-030)
7. **Given** a ação "Processar" disponível, **When** a tela é inspecionada, **Then** não existe seletor de motor, botão de cancelar, de tentar de novo, de reprocessar nem painel de acompanhamento de fila (cobre FR-035)

---

### Edge Cases

- **Processar com a fila fora do ar** (503 `broker_unavailable`, ou itens em `failed` na resposta do lote): o app informa em português quantos jobs ficaram falhos e que o documento pode ser enfileirado de novo; nada é repetido em silêncio (cobre FR-006, FR-030, FR-034).
- **Dois cliques seguidos em "Processar"**: a ação fica desabilitada enquanto o pedido está em andamento; um segundo pedido que chegue à API vira `skipped` ou 409 `active_job_exists`, mostrado em português (cobre FR-030, FR-034).
- **Pasta de dados configurada diferente da usada pela stack** (caso residual: a pasta da área "Projetos" e a da stack saem da mesma configuração da infraestrutura, FR-021, mas o app não verifica o que o container de fato montou): o app não consegue detectar a diferença; quando a API recusa o registro da cópia (422, 403 ou documento `rejected`), mostra a mensagem recebida e informa que as cópias ficaram sem registro, sugerindo conferir a pasta em "Configurações" (cobre FR-021, FR-016, FR-006).
- **Porta da infraestrutura errada ou API em outra porta**: a falha de conexão cai no caso "API indisponível" e a mensagem cita a porta devolvida por `check_api` (`ApiStatus.port`, a porta da configuração da infraestrutura) e orienta conferir a stack e a porta em "Configurações" (cobre FR-003, FR-021).
- **API indisponível** (stack desligada, porta errada, conexão recusada): a tela "Projetos" mostra em português que os serviços locais não estão acessíveis e oferece "Tentar de novo"; nenhuma ação de escrita é tentada em silêncio (cobre FR-003, FR-006).
- **Banco ou fila fora do ar** (503 `database_unavailable`, 503 `broker_unavailable`): mostrar a mensagem em português da API (a de banco indica `sh stack/up.sh`, fonte: `http-api.md`) (cobre FR-006).
- **Pasta de dados indisponível na API** (503 `data_dir_unavailable`) ao registrar fonte copiada: mostrar a mensagem recebida e informar que as cópias feitas não foram registradas (cobre FR-006, FR-016).
- **Pasta indicada no lugar sem permissão de leitura** (ou subpasta): o app informa a subpasta inacessível, registra os PDFs que conseguiu listar e não encerra (cobre FR-010, FR-006).
- **Atalhos simbólicos** (decisão do operador, block-003 / dec-030, opção 2): ao listar uma pasta, o app segue um atalho simbólico **somente** quando o caminho canônico do destino fica dentro da pasta escolhida (comparação por componentes com o caminho canônico da pasta, nunca por prefixo de texto); atalho cujo destino canônico fica fora da pasta nunca é seguido (mesma regra do `desktop-shell`, FR-030 dele) e nenhum ciclo se repete. Atalho quebrado, em ciclo, para destino que não é arquivo regular `.pdf` ou para item oculto é ignorado e contado. Um PDF alcançado por dois caminhos (direto e por atalho) é registrado uma única vez, pelo caminho canônico. Para um arquivo avulso escolhido em "Adicionar arquivo…" que é atalho, "dentro da pasta" não se aplica: o app resolve o atalho e registra o caminho canônico, desde que o destino seja arquivo regular `.pdf` (cobre FR-010, FR-046).
- **Nome de arquivo com acentos ou caracteres Unicode**: o caminho é registrado exatamente como está no disco (cobre FR-011).
- **Caminho acima de 1024 bytes ou PDF com extensão em maiúsculas (`.PDF`)**: o app respeita a regra da API; maiúsculas são aceitas, caminho grande é mostrado como rejeitado com a mensagem da API (cobre FR-011).
- **Projeto excluído por outro meio** enquanto aberto (404 `not_found`): o app informa que o projeto não existe mais e volta à lista (cobre FR-006).
- **Pedido de origem recusada** (403 `origin_not_allowed`): o app mostra mensagem em português orientando que a API não aceitou o aplicativo, sem expor detalhes internos (cobre FR-006).
- **O original muda depois da cópia**: a cópia não acompanha o original; isso é esperado e a fonte aparece como "copiada" (cobre FR-013).
- **Mesmo PDF adicionado duas vezes ao mesmo projeto** (por duas fontes): a API trata documentos como únicos por (projeto, caminho) e os repetidos vão para `existing` (fonte: `http-api.md`); o app informa "já estava no projeto" (cobre FR-011).
- **Troca rápida entre projetos durante uma consulta**: a resposta de um projeto não pode aparecer na árvore de outro (cobre FR-022).

## Requirements

### Functional Requirements

**Conexão com a API local (emenda ao desktop-shell)**

- **FR-001**: O app MUST poder se conectar à API local da `project-api` em `127.0.0.1` e MUST NOT se conectar a nenhum outro destino (nenhum serviço externo, nenhum endereço fora de loopback), para qualquer finalidade, inclusive imagens, fontes e scripts (Princípio I da constitution). Isso emenda o FR-015 do `desktop-shell`, que passa a valer como "nenhuma conexão de rede exceto a API local em loopback".
- **FR-002**: O app MUST continuar sem oferecer ação que apague, renomeie, mova ou edite arquivos e pastas **originais** do usuário; as únicas escritas em disco desta feature são as cópias do modo "Copiar para o projeto" (FR-013) e as configurações do app. A tela "Arquivos" do `desktop-shell` MUST continuar funcionando sem alteração de comportamento.
- **FR-003**: Ao abrir a área "Projetos", o app MUST verificar que a API está acessível e, se não estiver, MUST mostrar mensagem em português com a ação "Tentar de novo", sem bloquear o resto do app.
- **FR-006**: O app MUST tratar toda resposta de erro da API (corpo `{"error": {"code", "message"}}`, fonte: `http-api.md`) e toda falha de conexão com mensagem em português que diga o que aconteceu e o que a pessoa pode fazer, sem encerrar o app, sem expor texto técnico, pilha, senha ou caminho interno do container; códigos desconhecidos MUST cair numa mensagem genérica em português.

**Projetos**

- **FR-004**: O usuário MUST poder criar um projeto informando um nome; o app MUST recusar nome vazio ou só com espaços antes de chamar a API e MUST mostrar a mensagem da API quando ela recusar (nome já usado por projeto ativo, nome longo demais).
- **FR-005**: O usuário MUST poder renomear um projeto; a unicidade e a normalização do nome são da API (comparação sem diferenciar maiúsculas, `a` e `á` distintos; fonte: `http-api.md`, "Unicidade do nome"), e o app MUST NOT reimplementar essa regra, apenas apresentar o resultado.
- **FR-007**: O usuário MUST poder arquivar um projeto, com confirmação prévia que informe que os processamentos não finalizados dele serão cancelados; o app MUST mostrar, depois do arquivamento, quantos jobs foram cancelados quando a API informar algum.
- **FR-008**: Um projeto arquivado MUST ficar fora da lista padrão e visível quando o usuário ligar "Mostrar arquivados", identificado como arquivado; o app MUST NOT oferecer adicionar pastas ou arquivos, atualizar pastas nem "Processar" num projeto arquivado.
- **FR-009**: O usuário MUST poder desarquivar um projeto arquivado; se a API recusar por nome em uso, o app MUST mostrar a mensagem e manter o projeto arquivado.
- **FR-020**: O app MUST NOT oferecer a exclusão de projetos nesta feature (a API tem a rota, fonte: `http-api.md`, mas a descrição do operador não a pede e ela remove arquivos de dados); o arquivamento é o único meio de tirar um projeto de uso.

**Adicionar pastas e arquivos**

- **FR-010**: O usuário MUST poder escolher pastas e arquivos por diálogo nativo do macOS. Para toda pasta escolhida, **o próprio app** MUST listar recursivamente os PDFs (extensão `.pdf` sem diferenciar maiúsculas), omitindo itens ocultos, seguindo um atalho simbólico somente quando o destino canônico fica dentro da pasta escolhida, nunca um que aponte para fora dela, e sem repetição infinita por ciclos (regra completa em FR-046; decisão do operador no block-003 / dec-030), e tolerando subpastas sem permissão (informando quais). A API nunca recebe pedido de listagem de disco (L-5).
- **FR-011**: O app MUST registrar na API a fonte e os documentos pelos contratos da tabela "Contratos consumidos": pasta como fonte `folder` com os PDFs listados; arquivo avulso como fonte `file` com `documents` igual a `[path]`; caminhos absolutos exatamente como estão no disco; envio em lotes dentro do limite de caminhos por pedido da API; e MUST apresentar o resultado (`created`, `existing`, `rejected`) em português, sem desfazer os aceitos quando houver rejeitados. Pasta sem PDF MUST NOT ser registrada. A ação "Atualizar pasta" MUST listar de novo a pasta e registrar apenas os PDFs ainda não conhecidos, aproveitando a idempotência da API. "Atualizar pasta" só é oferecida para fonte `folder` indicada no lugar: para fonte copiada o app não guarda o caminho do original (`contracts/commands.md`, `refresh_source` devolve `notFound` nos demais casos), então a ação não aparece e a interface explica em português que uma pasta copiada não é atualizada a partir do original; para acrescentar PDFs a ela, a pessoa adiciona a pasta de novo.
- **FR-012**: Para cada pasta ou arquivo adicionado, por diálogo ou por arrastar e soltar, o app MUST pedir ao usuário que escolha entre "Indicar no lugar" e "Copiar para o projeto" antes de qualquer registro ou cópia, e MUST NOT escolher por padrão silenciosamente.
- **FR-013**: No modo "Copiar para o projeto", o app MUST copiar os PDFs para `<pasta de dados>/sources/<id do projeto>/` (regra da API: `http-api.md`, "Regras de caminho"), preservando a estrutura de subpastas da pasta escolhida, e só **depois** de concluída a cópia registrar na API a fonte e os documentos com os caminhos das cópias, nunca os originais. O arquivo original MUST NOT ser modificado nem movido.
- **FR-014**: O destino da cópia MUST ficar confinado a `<pasta de dados>/sources/<id do projeto>/`: nenhum componente `..` nem atalho simbólico pode levar a cópia para fora dele.
- **FR-015**: A cópia MUST ser fiel (mesmo conteúdo do original) e MUST NOT sobrescrever silenciosamente um arquivo diferente que já exista no destino; em colisão de nomes o app MUST preservar os dois arquivos.
- **FR-016**: Falha ao copiar ou ao registrar MUST ser informada em português com o arquivo e o motivo; arquivos parcialmente copiados MUST NOT ser registrados e MUST ser removidos do destino; quando as cópias foram feitas mas a API recusou o registro, o app MUST informar que ficaram na pasta de dados sem registro.
- **FR-017**: Cópias e listagens grandes MUST mostrar progresso e MUST manter a janela responsiva (limite objetivo em FR-038).
- **FR-018**: O usuário MUST poder soltar pastas e arquivos sobre a área de um projeto ativo, com destaque visual durante o arraste, seguindo o mesmo fluxo de FR-010 a FR-016.
- **FR-019**: Itens soltos que não sejam pasta nem PDF MUST ser ignorados e listados ao usuário; soltar itens quando não há projeto ativo aberto MUST NÃO registrar nada e MUST explicar o motivo.
- **FR-021**: Para o modo "Copiar para o projeto" e para falar com a API, o app MUST conhecer a pasta de dados (lado host) e a porta da API, que a API não expõe (L-1). Esses dois valores MUST vir **exclusivamente da configuração da infraestrutura** (`desktop-stack-control`); a área "Projetos" MUST NOT ter configuração própria de pasta nem de porta (dec-052, 2026-11-27, que substitui block-001 / dec-009): (a) a pasta de dados é a `dataDir` de `stack-settings.json` (espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`, corrigido a partir dele quando o `.env` existe; sempre preenchida, com padrão `~/artigo2md-dados`), escolhida pelo seletor nativo da `desktop-stack-control` (`pick_data_dir`, que devolve `StackSettings`) e editável só em "Configurações" > "Infraestrutura"; (b) a porta é `ARTIGO2MD_API_PORT` do `stack/.env` (campo `ports.api`) ou, quando ainda não há `.env`, o padrão `8778` (`DEFAULT_API_PORT`), e o endereço é sempre `127.0.0.1` (FR-001); (c) o app lê esses dois valores apenas pelo código da `desktop-stack-control` (`get_stack_settings`, via o módulo `project_config.rs`: `load` e `client_for`), que lê só `ARTIGO2MD_DATA_DIR` e `ARTIGO2MD_API_PORT`; um `.env` inválido MUST devolver o erro `invalidParams` da infraestrutura, que nomeia só a variável, e nenhum valor substituto é inventado. Não existe mais o estado "pasta não configurada" (a infraestrutura sempre propõe `~/artigo2md-dados`); com uma pasta que não existe no disco, que não é diretório ou cujo valor de caminho está vazio (texto em branco), o app MUST recusar copiar **antes de copiar**, com o erro `dataDirUnavailable`, explicar em português o que falta e orientar a conferir a pasta em "Configurações" (regra aceita pelo operador em 2026-11-28, dec-057, no lugar de recusar "sem pasta configurada"; "vazia" é o valor do caminho, não a pasta sem arquivos: uma pasta existente e vazia de conteúdo é válida; fonte: `copy.rs`, `prepare_copy_root`, e os testes `data_dir_empty_or_unavailable_fail_before_anything_is_written` e `add_commands::tests` com pasta de dados `None`). A validação da **escolha** da pasta (não ser diretório, não ser gravável, raiz do volume, pasta pessoal, não canônica) é a da `desktop-stack-control` (`stack/data_dir.rs::check`, estados `forbidden`, `notDirectory`, `notWritable`, `notCanonical` e `missing`; erro `dataDirInvalid`) e a validação da porta (1 a 65535) é a dela (`save_stack_settings`, erros `invalidStackSettings` e `invalidParams`); esta feature MUST NOT duplicá-las. O app MUST NOT validar que a pasta coincide com a montada no container da stack (não há como; a API recusa o registro quando não coincide, FR-016).

**Árvore e status**

- **FR-022**: O app MUST exibir, para o projeto aberto, uma árvore com uma raiz por fonte (identificada como "no lugar" ou "copiada", e como pasta ou arquivo), as subpastas e os PDFs dos documentos registrados, montada a partir dos `path` dos documentos retornados pela API em relação ao `path` da fonte; pastas antes de arquivos, ordem alfabética sem diferenciar maiúsculas; expandir e recolher sem nova consulta; e MUST descartar a resposta de consulta de um projeto se a pessoa já trocou de projeto.
- **FR-023**: Cada PDF MUST mostrar o status do documento com rótulo em português e marca visual que não dependa só de cor, para os seis valores de `status` da API: `not_processed`, `pending`, `running`, `succeeded`, `failed` e `cancelled`. Um valor desconhecido MUST aparecer como "Status desconhecido", sem quebrar a árvore.
- **FR-024**: O status MUST ser obtido pela consulta de documentos do projeto ao abrir o projeto, após cada ação do app que o altere (registro, "Atualizar pasta", arquivamento, "Processar") e quando a pessoa acionar "Atualizar"; o acompanhamento ao vivo por fluxo de eventos NÃO faz parte desta feature (L-4, pertence à `desktop-processing`).
- **FR-025**: Para fontes indicadas no lugar, o app MUST indicar na árvore, com "Arquivo não encontrado no disco", o PDF registrado que já não existe no caminho registrado, sem remover o PDF nem seu status; para fontes copiadas, a verificação equivalente vale para o arquivo da cópia.
- **FR-026**: A árvore MUST manter a janela responsiva (FR-038) com projetos de milhares de documentos.

**Resultado no visualizador**

- **FR-027**: Ao clicar num PDF cujo documento tenha `last_result` não nulo, o app MUST abrir o Markdown do resultado vigente do documento (conteúdo obtido pela API, não pelo disco do host) no visualizador do `desktop-shell`, com títulos, listas, tabelas e fórmulas renderizados como lá, e MUST oferecer "Recarregar".
- **FR-028**: Ao clicar num PDF sem resultado vigente, o app MUST mostrar em português que ainda não há resultado e o status atual, sem pedir o Markdown à API; se a API responder `no_result` ou `not_found` mesmo assim, mostrar a mensagem em português correspondente; 403 `path_not_allowed` MUST ser apresentado como "Arquivo não encontrado" em português (fonte: `contracts/project-api-usage.md`, "Códigos de erro e como a interface os apresenta"; rota em `http-api.md`, linha 154), e 503 `data_dir_unavailable` MUST ser apresentado com a mensagem em português da API mais a orientação de conferir a pasta de dados em "Configurações" (FR-006).
- **FR-029**: No Markdown de resultados de projeto, imagens por caminho relativo MUST mostrar o aviso em português "Imagem não disponível para resultados de projetos" (L-2); imagens remotas continuam bloqueadas; links relativos e externos MUST ficar inativos; HTML bruto continua exibido como texto; as demais regras do visualizador do `desktop-shell` (fórmula inválida, arquivo grande, conteúdo que não é texto) MUST ser mantidas.
- **FR-030**: O app MUST oferecer a ação mínima "Processar" em projeto ativo: (a) no projeto, que enfileira todos os documentos com status `not_processed` por `POST /v1/projects/{project_id}/jobs` com `{"engine": "auto", "not_processed": true}`; (b) em cada PDF com status `not_processed`, que enfileira só esse documento por `POST /v1/documents/{document_id}/jobs`. A ação do projeto MUST ficar desabilitada, com explicação, quando não há documento `not_processed` na última consulta. As rotas, o corpo e as respostas usados são exclusivamente os da tabela "Contratos consumidos".

**Processar (ação mínima)**

- **FR-034**: Depois de "Processar", o app MUST apresentar o resultado em português: no lote do projeto, as contagens de `enqueued`, `skipped` (com a mensagem recebida de cada um, ou ao menos a contagem e a primeira mensagem quando forem muitos) e `failed` (com o `error_summary` recebido); no documento, o status do job devolvido; MUST manter a ação desabilitada enquanto o pedido está em andamento; MUST consultar de novo os documentos do projeto (FR-024); e MUST tratar 400, 404, 409 `active_job_exists`, 413, 422 e 503 `broker_unavailable` pelo FR-006, sem repetir o pedido sozinho.
- **FR-035**: Esta feature MUST NOT oferecer monitor ou acompanhamento da fila (nem fluxo de eventos ao vivo, L-4), escolha de motor (o app nunca envia `engine` diferente de `"auto"`), cancelar job, tentar de novo, reprocessar documento com status diferente de `not_processed`, nem histórico de jobs: tudo isso pertence à `desktop-processing` (fonte: `docs/roadmap.md`, item 8). "Processar" MUST NOT ser oferecido em projeto arquivado (FR-008).

**Estados, feedback, teclado, tema e disco (adicionados a partir dos checklists; FASE 1 do backlog)**

- **FR-036**: Um projeto ativo aberto que ainda não tem fontes ou documentos MUST mostrar um estado vazio em português ("Este projeto ainda não tem arquivos. Adicione uma pasta ou um arquivo.") com as ações "Adicionar pasta…" e "Adicionar arquivo…"; um projeto arquivado nessa situação MUST mostrar o estado vazio sem nenhuma ação de adicionar (FR-008). Cenário de aceitação: **Given** um projeto ativo sem fontes, **When** a pessoa o abre, **Then** vê o estado vazio acima com as duas ações; e US2-8 para o projeto arquivado (cobre ux CHK002).
- **FR-037**: A lista de projetos, a árvore do projeto e a abertura do Markdown MUST mostrar, enquanto aguardam a resposta, um indicador de carregamento com texto em português ("Carregando projetos…", "Carregando arquivos…", "Abrindo resultado…") sem bloquear a janela e sem impedir que a pessoa troque de tela (FR-017, FR-022) (cobre ux CHK003).
- **FR-038**: "Janela responsiva" (FR-017, FR-026, SC-002) MUST significar que a interface reage a clique, rolagem e digitação em até 200 ms durante listagem, cópia, registro e montagem da árvore `[PROPOSTA — a validar na implementação]`; o valor é uma política de interface a ser medida em teste, e nenhuma medição é afirmada aqui sem execução (cobre ux CHK009).
- **FR-039**: O app MUST permitir uma única operação de adicionar por vez (diálogo, soltar e "Atualizar pasta" compartilham a mesma trava): uma segunda tentativa MUST ser recusada com o erro `operationInProgress` (código compartilhado com a infraestrutura; na área "Projetos" a interface mostra o texto de "operação de adicionar em andamento") e mensagem em português, e as ações de adicionar e "Atualizar pasta" MUST ficar desabilitadas enquanto a operação roda (fonte: `research.md`, Decision 8) (cobre ux CHK014).
- **FR-040**: As telas novas MUST herdar o tema (claro, escuro ou do sistema) e o tamanho de texto do `desktop-shell` (fonte: `docs/specs/desktop-shell/spec.md`, FR-021), sem configuração própria de tema (cobre ux CHK023).
- **FR-041**: A árvore, o `ModeDialog`, o `ConfirmDialog` e as ações "Processar" MUST ser operáveis só pelo teclado: ordem de foco previsível (diálogo abre com o foco no primeiro controle e o mantém dentro dele), ativação por Enter ou Espaço, fechar diálogo com Esc e devolver o foco ao controle que o abriu `[PROPOSTA — a validar na implementação]`. Leitor de tela e contraste NÃO fazem parte deste requisito: dependem de decisão humana em aberto (ux CHK022; tarefa 10.3) (cobre ux CHK021).
- **FR-042**: Quando `skipped` ou `failed` da resposta de "Processar" tiverem mais de 20 itens, o app MUST mostrar a contagem total e as 20 primeiras mensagens, seguidas de "e mais N" `[PROPOSTA — o limite de 20 é política de interface, não da API]` (cobre api CHK011).
- **FR-043**: Valores desconhecidos de `kind` (conhecidos: `folder`, `file`) e de `mode` (conhecidos: `in_place`, `copied`) numa fonte devolvida pela API (fonte: `http-api.md`, "Representações" e tabela de erros 422) MUST aparecer com o rótulo genérico "Tipo desconhecido" ou "Modo desconhecido", sem quebrar a árvore, análogo ao FR-023 (cobre api CHK012).
- **FR-044**: Um arquivo parcial deixado por encerramento do app no meio de uma cópia (`.<nome>.artigo2md-partial`, `research.md`, Decision 6) MUST NOT ser registrado nem listado, e os parciais antigos da mesma raiz de cópia MUST ser removidos ao iniciar uma nova cópia nela `[PROPOSTA — a validar na implementação]` (cobre security CHK012).
- **FR-045**: Nomes de arquivo ou de pasta que não sejam UTF-8 válido MUST ser ignorados na listagem e informados à pessoa com a contagem, porque a API só aceita texto JSON UTF-8 (fonte: `http-api.md`, "Regras gerais"; `research.md`, Decision 5) (cobre security CHK015).
- **FR-046**: Atalhos simbólicos (decisão do operador, block-003 / dec-030, opção 2): (a) na listagem de uma pasta, a decisão "dentro da pasta" MUST ser tomada sobre o caminho CANÔNICO do destino (`canonicalize`), comparado por componentes com o caminho canônico da pasta escolhida, nunca por prefixo de texto (`/a/pasta2` não está dentro de `/a/pasta`); (b) atalho com destino canônico fora da pasta MUST NOT ser seguido (`desktop-shell`, FR-030); (c) atalho quebrado, em ciclo, para destino que não seja arquivo regular `.pdf` ou para item oculto (nome iniciado por `.` em qualquer componente abaixo da pasta) MUST ser ignorado e contado em `symlinksIgnored`; (d) atalho de pasta cujo destino canônico fica dentro da pasta escolhida não é descido, porque o conteúdo já é alcançado pelo caminho real; (e) o mesmo PDF alcançado por dois caminhos (direto e por atalho) MUST ser registrado uma única vez, pelo caminho canônico; (f) para arquivo avulso ("Adicionar arquivo…" ou arraste), "dentro da pasta" não se aplica: o app MUST resolver o atalho e registrar o caminho canônico, e o destino MUST ser arquivo regular `.pdf`, senão o item é ignorado e listado (FR-019); um atalho para pasta escolhido ou solto explicitamente vale como a pasta canônica (`paths::canonical_root`); (g) o caminho enviado à API MUST ser sempre o canônico e a regra `has_unsafe_component` do plan MUST valer sobre ele, e, no modo copiar, os bytes MUST ser lidos pelo caminho canônico. Fonte da escolha do caminho enviado: `docs/specs/project-api/contracts/http-api.md` ("Regras de caminho": a API só exige caminho absoluto, sem `\0`, sem componente `.`/`..`/vazio, terminando em `.pdf`, e não lê o disco no cadastro `in_place`) e `src/artigo2md/api/paths.py`; o worker (`src/artigo2md/jobqueue/output.py`, `check_pdf_path`) resolve o caminho e exige arquivo regular, então o caminho canônico é aceito pelas duas camadas sem depender do que elas fariam com um atalho. Se a API rejeitar um caminho resultante, isso é mostrado como `rejected` com a mensagem dela, nunca contornado (cobre security CHK014).
- **FR-047**: Durante a listagem e a cópia de uma operação de adicionar ou de "Atualizar pasta", o app MUST oferecer o botão "Cancelar" (texto em português, visível só enquanto a operação roda e fora da fase "Registrando", operável por teclado como os demais botões, FR-041) e MUST honrá-lo de forma cooperativa: a operação confere um sinal entre as entradas da listagem, entre os blocos de leitura da cópia e entre os arquivos; nenhuma thread é morta. Semântica, fechada contra FR-016: (a) cancelar na listagem não registra nada; (b) cancelar na cópia remove o arquivo parcial em andamento (`.<nome>.artigo2md-partial`) e as pastas de destino criadas que ficaram vazias, e NADA do item em andamento é registrado na API; (c) os arquivos copiados por completo ANTES do pedido, no item em andamento, ficam na pasta de dados SEM registro e o relatório os informa com o aviso de FR-016 ("As cópias feitas ficaram na pasta de dados sem registro") — regra coerente com FR-016, que manda remover só o arquivo parcialmente copiado e trata a cópia completa não registrada como "fica na pasta de dados, informada", e com o app não ter nenhum comando que apague dado completo (FR-020); (d) itens da seleção já concluídos e registrados antes do pedido permanecem registrados (o app não desfaz registro na API) e os itens seguintes não são processados; (e) o PDF de origem nunca é tocado (FR-002, FR-013); (f) ao terminar, a trava de "operação em andamento" (FR-039) é liberada e o relatório mostra "Operação cancelada"; (g) cancelar sem operação em andamento não faz nada e não é erro; (h) o registro, uma vez iniciado para um item, termina, porque um pedido à API não é interrompido — por isso o botão não aparece na fase "Registrando" `[PROPOSTA — a validar na implementação]` (decisão do operador, dec-042; cobre ux CHK013).
- **FR-048**: O log local dos módulos novos desta feature (cliente da API, comandos de projetos, adição de fontes, listagem, cópia, árvore) MUST registrar apenas o código do erro, o status HTTP, o código de erro da API (só se tiver até 64 caracteres entre letras, dígitos e `_`; senão um marcador fixo) e contagens; MUST NOT conter caminho de PDF ou de pasta da pessoa nem a `message` da API. A retenção é a do log que o app já tem (`log.rs`, fato do código): quando o arquivo passa de `MAX_LOG_BYTES` (1 000 000 de bytes, `limits.rs`) ele vira `artigo2md.log.1`, substituindo o anterior, de modo que existem no máximo 2 arquivos; o arquivo tem permissão `0600`; o código NÃO define prazo por tempo nem apaga por idade, e esta feature não acrescenta nenhum. Um teste Rust prova que o log não contém caminho de PDF nem a `message` da API (decisão do operador, dec-048; cobre security CHK020).
- **FR-049**: O estado de interface (pastas expandidas da árvore e "Mostrar arquivados") MUST valer só durante a sessão: não é gravado em disco, `settings.json` permanece na versão 1 sem campo de interface, e trocar de projeto ou reabrir o app volta ao estado inicial (decisão do operador, dec-043; cobre ux CHK018).
- **FR-050**: O nível de acessibilidade desta feature é o já definido em FR-023 (marca que não dependa só de cor) e FR-041 (teclado e foco); leitor de tela e contraste mínimo NÃO entram no escopo desta feature e nenhuma meta de conformidade externa é afirmada (decisão do operador, dec-044; cobre ux CHK022).
- **FR-051**: O acabamento visual desta feature é o atual: árvore funcional dentro de SC-003 e FR-026, sem animações novas e sem ajuste de densidade; a decisão pode ser reaberta pelo operador depois de ver as telas na janela real, sem alterar os limites de SC-003 (decisão do operador, dec-045; cobre ux CHK027).
- **FR-052**: Quando a pasta de dados do app difere da usada pela stack, a orientação atual (informar que as cópias ficaram sem registro e sugerir conferir "Configurações", edge case "Pasta de dados configurada diferente da usada pela stack") MUST ser mantida como única recuperação; nenhuma rota nova é suposta nem recuperação automática é oferecida (decisão do operador, dec-046; cobre api CHK021).

**Qualidade**

- **FR-031**: Todo texto visível ao usuário desta feature (rótulos, botões, avisos, erros, estados vazios) MUST estar em português do Brasil, e toda a sintaxe (nomes de arquivos, comandos, variáveis, chaves de JSON) MUST estar em inglês (Princípio III e regra global do projeto).
- **FR-032**: Toda dependência obrigatória nova (npm ou cargo) MUST ter licença permissiva conforme o Princípio II (versão 1.2.0), verificada em fonte oficial e registrada no `plan`.
- **FR-033**: A feature MUST ter testes automatizados do lado nativo e do lado da interface cobrindo ao menos: listagem recursiva de PDFs com as regras de FR-010, cópia confinada e sem sobrescrita (FR-013 a FR-016), montagem da árvore por `path` (FR-022), mapeamento dos seis status (FR-023) e tratamento dos erros da API (FR-006), a leitura da pasta de dados e da porta pela configuração da infraestrutura em `project_config.rs` (sem `.env`: padrões `~/artigo2md-dados` e `8778`; com `.env`: seus valores; `.env` inválido: erro `invalidParams`) e a recusa `dataDirUnavailable` antes de copiar (FR-021), e a ação "Processar" com os corpos de pedido e as contagens de `enqueued`/`skipped`/`failed` (FR-030, FR-034), com uma API simulada; os testes de integração que exijam a stack no ar ficam atrás de variável de ambiente (Princípio IV). `uv run pytest`, `cargo test` e os testes npm MUST passar antes de qualquer commit.

### Key Entities

- **Projeto**: agrupamento de trabalho do usuário; tem identificador, nome, situação (ativo ou arquivado) e datas; o nome é único entre os ativos (fonte: `Project` em `http-api.md`).
- **Fonte**: pasta ou arquivo que a pessoa adicionou a um projeto, com o modo "no lugar" ou "copiada" e o caminho no disco (fonte: `Source`).
- **Documento**: PDF registrado numa fonte; único por projeto e caminho; tem situação de processamento e, quando houver, resultado vigente (fonte: `DocumentStatus`, `ResultSummary`).
- **Resultado**: Markdown vigente de um documento, entregue pela API como texto, sem arquivos de apoio.
- **Pasta de dados do app**: pasta do host, montada pela stack, onde o app copia as fontes "copiadas"; seu caminho não é exposto pela API (L-1) e vem da configuração da infraestrutura (`dataDir` de `stack-settings.json`, escolhida em "Configurações" > "Infraestrutura"), junto com a porta da API (`ARTIGO2MD_API_PORT` do `stack/.env`; padrão `8778` sem `.env`).
- **Job**: pedido de conversão de um documento criado pela API ao enfileirar; esta feature só o cria ("Processar") e mostra o resumo devolvido; campos em `http-api.md`, "Representações" (`Job`).
- **Árvore do projeto**: visão hierárquica derivada dos caminhos dos documentos, com o status de cada PDF; não vem pronta da API.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Uma pessoa que nunca usou a área "Projetos" cria um projeto e indica uma pasta no lugar em até 2 minutos, sem instrução externa.
- **SC-002**: Numa pasta de teste com 1 000 PDFs em subpastas, o app lista e registra todos no projeto e mostra a árvore em até 10 segundos, sem que a janela deixe de responder a cliques.
- **SC-003**: Num projeto com 5 000 documentos, a árvore aparece em até 3 segundos depois da resposta da API e continua rolando e expandindo sem travar.
- **SC-004**: 100% dos arquivos de uma pasta copiada têm conteúdo idêntico ao original e 0 originais são modificados, verificado por teste automatizado.
- **SC-005**: Em 100% dos casos de erro da API listados nos contratos consumidos (400, 403, 404, 409, 413, 422, 503, 500 e falha de conexão), a pessoa vê mensagem em português e o app continua utilizável, verificado por teste automatizado com API simulada.
- **SC-006**: Zero conexões a destinos diferentes de `127.0.0.1` durante o uso do app, inclusive ao abrir Markdown com imagens remotas, verificado por teste automatizado e por observação do tráfego numa sessão completa.
- **SC-007**: Os seis status da API aparecem com rótulo e marca visual distintos em 100% dos casos, verificado por teste automatizado.
- **SC-008**: 100% do texto visível da feature está em português, verificado por revisão de todas as telas e mensagens.
- **SC-009**: Em 100% das tentativas de adicionar a mesma pasta duas vezes, nenhum documento é duplicado e o histórico dos existentes é preservado, verificado por teste automatizado.
- **SC-010**: Num projeto com documentos "não processados", uma pessoa aciona "Processar" e vê o resumo em português (na fila, ignorados, falhos) e a árvore atualizada em até 5 segundos depois da resposta da API; em 100% dos casos o pedido do projeto envia exatamente `{"engine": "auto", "not_processed": true}` e o pedido do documento é enviado sem corpo (o padrão da API é `"auto"`, fonte: `http-api.md`, "Jobs", linha 134), coerente com FR-030(a) e (b) e com a tabela "Contratos consumidos"; a ação não é oferecida em documento que não esteja "não processado" nem em projeto arquivado, verificado por teste automatizado com API simulada.
- **SC-011**: A pasta de dados e a porta usadas pela área "Projetos" coincidem em 100% dos casos com a configuração da infraestrutura (persistência da pasta e da porta é a da `desktop-stack-control`: `stack-settings.json` e `stack/.env`), sem nenhuma configuração própria; sem `.env` valem os padrões `~/artigo2md-dados` e `8778`, e `.env` inválido devolve o erro `invalidParams` da infraestrutura, verificado por testes automatizados em `project_config.rs`.
- **SC-012**: Cancelar uma operação durante a cópia deixa 0 arquivos parciais (`.artigo2md-partial`), 0 registros do item cancelado na API e 0 originais modificados, e libera a trava de operação em andamento em 100% dos casos, verificado por teste automatizado `[PROPOSTA — a validar na implementação]`.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste repositório, então não há capability ativa a alterar; a emenda ao FR-015 do `desktop-shell` está documentada na seção "Mudança explícita ao `desktop-shell`" — feature-00c, 2026-11-26
