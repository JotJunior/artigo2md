# Feature Specification: Área de processamento no app desktop (desktop-processing)

**Feature**: `desktop-processing`
**Created**: 2026-11-28
**Status**: Draft

> **Origem**: item 8 do roadmap da versão desktop macOS (fonte: `docs/roadmap.md`), com base no briefing 2.0 e na constitution 1.2.0 (fonte: `docs/briefing.md`) (fonte: `docs/constitution.md`). Depende de `desktop-shell` e de `project-api` (fonte: `docs/roadmap.md`, coluna "depende-de") e parte da branch `desktop-projects` (commit local `c291b39`, ainda sem PR), que já traz a área "Projetos", o cliente HTTP da API no núcleo Rust (`desktop/src-tauri/src/api_client.rs`) e a configuração única de pasta de dados e porta da `desktop-stack-control` (fonte: `docs/specs/desktop-projects/spec.md`, FR-021, FR-035; `docs/specs/desktop-stack-control/spec.md`).
>
> **Regra de veracidade (Constitution V)**: nesta spec, rotas, campos, estados, eventos ao vivo, códigos de erro e limites da API só aparecem quando vêm dos contratos publicados da `project-api` (fonte: `docs/specs/project-api/contracts/http-api.md` e `docs/specs/project-api/contracts/live-events.md`) ou do código dela neste repositório (`src/artigo2md/api/`, `src/artigo2md/store/models.py`), e a seção "Contratos da project-api que esta feature consome" cita a fonte de cada um. Tudo o que a feature precisaria e a API **não** expõe está em "Lacunas conhecidas", como lacuna explícita ou como pergunta `[NEEDS CLARIFICATION]` para a etapa clarify, nunca como contrato suposto. Nenhuma rota, campo ou evento fora desta spec pode ser usado pelo app.
>
> **Decisões de infraestrutura**: N/A (o app é local e monousuário; sem agendamento, sem rotação de chaves, sem refresh de token, sem multi-réplica, sem backup próprio; a idempotência de criar jobs e a exportação de uma por vez são da API, ver FR-021 e FR-026).

## Clarifications

### Session 2026-11-28

- Q: O monitor da fila é só do projeto aberto ou há visão agregada de todos os projetos? → A: Somente o projeto aberto (um fluxo ao vivo por vez; sem visão agregada)
- Q: A lista de "Reprocessar com outro motor…" mostra os cinco motores da API ou só os obrigatórios? → A: Os cinco (`auto`, `docling`, `pymupdf`, `mineru`, `markitdown`), sem aviso fixo e sem deduzir instalação
- Q: Onde a pessoa acessa o monitor e o histórico no app? → A: Aba/seção nova no detalhe do projeto aberto (ponto de entrada aditivo em `ProjectDetail`); sem item novo na barra lateral
- Q: Qual pasta inicial do diálogo de salvar o zip e o que o app oferece depois de gravar? → A: Pasta padrão do diálogo nativo do macOS (sem pasta própria, sem persistir a última pasta); ao concluir, só a mensagem "Exportação concluída" com o tamanho

## Contratos da project-api que esta feature consome

Fonte única: `docs/specs/project-api/contracts/http-api.md` ("Regras gerais", "Representações", "Jobs", "Resultado, Markdown, histórico e exportação", "Estado do consumidor"), `docs/specs/project-api/contracts/live-events.md` e o código `src/artigo2md/api/routes/` (`jobs.py`, `results.py`, `events.py`, `status.py`) e `src/artigo2md/api/live.py`. Nada fora desta tabela pode ser usado por esta feature. As rotas de projetos, fontes, documentos e "Processar" já usadas pela `desktop-projects` continuam sendo dela (fonte: `docs/specs/desktop-projects/contracts/project-api-usage.md`).

| Necessidade da feature | Operação da API | Observações citadas da fonte |
|------------------------|-----------------|------------------------------|
| Estado inicial e reconciliação dos status de um projeto | `GET /v1/projects/{project_id}/documents` → `{"documents": [DocumentStatus]}` (já usada pela `desktop-projects`) | `DocumentStatus`: `document_id`, `project_id`, `source_id`, `path`, `status` (`not_processed`, `pending`, `running`, `succeeded`, `failed`, `cancelled`), `latest_job_id`, `latest_job_requested_at`, `last_result` (`ResultSummary`: `job_id`, `markdown_path`, `engine`, `score`, `accepted`, `created_at`, ou `null`) |
| Acompanhar o projeto ao vivo | `GET /v1/projects/{project_id}/events` (SSE) | `Content-Type: text/event-stream`; cada evento tem `event:` e uma linha `data:` com JSON; comentário `: keep-alive` a cada 15 s; **sem** `id:`/`Last-Event-ID`; projeto inexistente → 404 JSON antes de abrir; acima de 32 conexões simultâneas → 503 `too_many_streams`; cliente que não consome tem a conexão encerrada; projeto **arquivado** abre o fluxo; projeto **excluído** tem os fluxos encerrados e, ao reconectar, 404 `not_found` (fonte: `live-events.md`; `routes/events.py`; `live.py`) |
| Evento `progress` | `data`: `{"job_id": int, "document_id": int, "attempt": int, "message": str, "emitted_at": str}` | evento `progress` da fila aceito para um job não final do projeto; `message` em português; só texto, **sem** percentual (fonte: `live-events.md`) |
| Evento `job_state` | `data`: `{"job_id": int, "document_id": int, "attempt": int ou null, "status": str, "message": str}` | emitido em `pending` (job criado), `running`, `succeeded`, `failed`, `cancelled`; `attempt` é `null` quando vem de ação da API (criação, cancelamento) (fonte: `live-events.md`) |
| Evento `warning` | `data`: `{"job_id": int, "document_id": int, "attempt": int, "message": str, "emitted_at": str}` | falha passageira com o job seguindo `running` (fonte: `live-events.md`) |
| Detalhe de um job (motor pedido, datas, resumo de erro) | `GET /v1/jobs/{job_id}` → `Job` | `Job`: `id`, `project_id`, `document_id`, `requested_engine`, `status`, `requested_at`, `started_at`, `finished_at`, `error_summary`; 404 `not_found` (fonte: `http-api.md`, "Representações" e "Jobs"; `routes/jobs.py`, `job_to_json`) |
| Cancelar | `POST /v1/jobs/{job_id}/cancel` (sem corpo) → 200 `Job` | vale para `pending` e `running`; job final → 409 `invalid_transition`; 404 `not_found`; eventos tardios do job cancelado são descartados pela API (fonte: `http-api.md`, "Jobs"; `routes/jobs.py`, `cancel_job`) |
| Tentativas de um job | `GET /v1/jobs/{job_id}/attempts` → `{"attempts": [Attempt]}` por `position` crescente | `Attempt`: `id`, `job_id`, `position`, `engine`, `seconds`, `quality` (`Quality` ou `null`), `error` (texto ou `null`), `created_at`; `Quality`: `score`, `accepted`, `tables_found`, `tables_expected`, `chars_per_page`, `issues` (lista de textos) (fonte: `http-api.md`, "Representações"; `routes/jobs.py`, `attempt_to_json`, `quality_to_json`) |
| Resultado vigente de um documento, com avisos e tentativas do job vigente | `GET /v1/documents/{document_id}/result` → `{"result": Result, "attempts": [Attempt]}` | `Result`: `job_id`, `markdown_path`, `engine`, `quality`, `warnings` (lista de textos, igual a `quality.issues`), `created_at`; 404 `no_result` se não há resultado; "resultado vigente" é o do job `succeeded` mais recente e um job mais novo que falhou não o apaga (fonte: `http-api.md`; `routes/results.py`) |
| Resultado de um job específico | `GET /v1/jobs/{job_id}/result` → `Result` | 404 `no_result` (job sem resultado) ou `not_found` (fonte: `http-api.md`, "Jobs") |
| Histórico de um documento | `GET /v1/documents/{document_id}/history?limit=100&offset=0` → `{"events": [HistoryEvent]}` por `(occurred_at, id)` | `limit` de 1 a 500 (padrão 100), `offset` ≥ 0; fora da faixa → 400 `invalid_request`; 404 `not_found`; `HistoryEvent`: `id`, `project_id`, `document_id` ou `null`, `job_id` ou `null`, `event_type`, `occurred_at`, `message`; `event_type` ∈ `project_created`, `project_archived`, `project_unarchived`, `source_added`, `document_added`, `job_created`, `job_started`, `attempt_started`, `attempt_recorded`, `job_succeeded`, `job_failed`, `job_cancelled`, `project_renamed` (fonte: `http-api.md`; `routes/results.py`; `store/models.py`, `EVENT_TYPES`) |
| Tentar de novo e reprocessar com outro motor | `POST /v1/documents/{document_id}/jobs` com `{"engine": str}` → 202 `Job` | **é a mesma rota** de converter (a API não tem rota própria de "tentar de novo" nem de "reprocessar"); `engine` ∈ `auto`, `docling`, `pymupdf`, `mineru`, `markitdown` (padrão `auto`; o corpo inteiro é opcional); sempre cria um job novo e os jobs e resultados anteriores ficam; 404 `not_found`; 409 `active_job_exists`; 422 `validation_failed` (motor fora da lista); 503 `broker_unavailable` com o `Job` já falho no campo `job` do corpo de erro (fonte: `http-api.md`, "Jobs", segundo item da lista; `routes/jobs.py`, `enqueue_document`, `JobBody`, `check_engine`; `store/models.py`, `REQUESTED_ENGINES`) |
| Exportar os Markdown de um projeto | `GET /v1/projects/{project_id}/export` → 200 `application/zip` | `Content-Disposition: attachment; filename="projeto-<project_id>.zip"` e `Content-Length`; um `.md` por documento com resultado vigente, em ordem de `document_id`, nome `<stem>.md` (nas colisões `<stem>-<document_id>.md`), sem diretórios; documento cujo arquivo sumiu ou está fora da regra confinada **não** entra e é listado em `LEIA-ME.txt` (português) dentro do zip; uma exportação por vez (409 `export_in_progress`); projeto sem nenhum documento convertido → 404 `no_result` (nenhum zip vazio); acima de 512 MiB → 413 `payload_too_large`; 503 `data_dir_unavailable` e 503 `data_dir_permission_denied` (fonte: `http-api.md`, "Resultado, Markdown, histórico e exportação"; `routes/results.py`, `export_project`) |
| Saber se o processamento está parado | `GET /v1/status` → `{"consumer": {"connected": bool, "last_event_at": str ou null}, "publisher": {"connected": bool}}` | lê só estado em memória da API; é o sinal de "consumidor parado" previsto na `project-api` (fonte: `http-api.md`, "Estado do consumidor"; `routes/status.py`) |

Regras gerais citadas da mesma fonte e que a feature precisa respeitar: corpo de erro `{"error": {"code": str, "message": str}}` com `message` em português; a API só aceita `Host` `127.0.0.1` ou `localhost` e `Origin` `tauri://localhost` (cliente nativo sem `Origin` é aceito); ids são inteiros positivos até `2**63 - 1`; o cliente MUST ignorar campos desconhecidos em respostas; datas em ISO 8601 (fonte: `http-api.md`, "Regras gerais"). A nota `quality.score` está entre 0 e 100 (fonte: `src/artigo2md/store/models.py`, `QualityRecord.__post_init__`: "A nota de qualidade (score) precisa estar entre 0 e 100.").

## Lacunas conhecidas (o que a project-api NÃO expõe)

- **L-1 — Não existe rota que liste jobs** de um projeto, de todos os projetos ou de um documento (fonte: `http-api.md`, tabela "Jobs": só há `GET /v1/jobs/{job_id}`). Consequência: o conjunto de jobs ativos vem de `GET /v1/projects/{project_id}/documents` (`status` `pending`/`running` e `latest_job_id`) mais o fluxo ao vivo; os jobs de um documento vêm dos `job_id` presentes no histórico do documento, detalhados um a um por `GET /v1/jobs/{job_id}`. Não há como listar "todos os jobs do sistema".
- **L-2 — Sem percentual nem tempo estimado de progresso**: o único dado de andamento é o texto `message` dos eventos `progress` e o número da tentativa (`attempt`) (fonte: `live-events.md`). O app MUST NOT inventar barra proporcional, percentual nem ETA.
- **L-3 — Nenhuma rota informa quais motores estão instalados** (a `pymupdf` e o `mineru` são opcionais, fonte: `CLAUDE.md`, seção "Quando o usuário pedir para instalar"). A lista de motores aceitos é só a de `REQUESTED_ENGINES`; pedir um motor não instalado resulta em job que falha, visível na tentativa (`error`).
- **L-4 — Sem retomada do fluxo ao vivo**: não há `id:`/`Last-Event-ID`; eventos emitidos enquanto o app estava desconectado se perdem e só o estado consultado pelas rotas vale (fonte: `live-events.md`, "Sem `id:`/`Last-Event-ID`"). Os eventos `progress` e `warning` **não** são gravados no histórico (o histórico só tem os `event_type` listados acima), então um aviso passageiro perdido não pode ser recuperado.
- **L-5 — O zip é só o corpo da resposta**: a API não grava o zip em disco do host nem informa onde o guardar; quem decide o destino e grava é o app (fonte: `routes/results.py`, `export_project`: `StreamingResponse`).
- **L-6 — Exportação por documento ou seleção não existe**: só há exportação do projeto inteiro (fonte: `http-api.md`; única rota `GET /v1/projects/{project_id}/export`).
- **L-7 — Sem cancelamento em lote**: `POST /v1/jobs/{job_id}/cancel` cancela um job por vez; o cancelamento em massa só ocorre ao arquivar o projeto, que pertence à `desktop-projects` (fonte: `http-api.md`, "Projetos").
- **L-8 — Pasta de dados e porta**: a API não as expõe; continuam vindo exclusivamente da configuração única da `desktop-stack-control`, como na `desktop-projects` (fonte: `docs/specs/desktop-projects/spec.md`, L-1 e FR-021).

## Reuso e restrição de mudança nos módulos herdados

Esta branch parte da `desktop-projects` (`c291b39`, sem PR), que ainda pode receber correções; mudanças grandes nos arquivos dela geram conflito. Por isso (restrição do operador): **reutilizar** o cliente HTTP do núcleo Rust (`api_client.rs`, `api_types.rs`, `error.rs`), a área "Projetos" (`ProjectsView`, `ProjectDetail`, `ProjectTree`, `projects.svelte.ts`, `project-status.ts` com os rótulos de status), o visualizador de Markdown (`Viewer.svelte`, comando de leitura do Markdown do resultado) e a configuração única de porta e pasta de dados (`project_config.rs`, `stack-settings.json`), **sem criar cliente HTTP, tela de projetos nem configuração paralelos**; **preferir arquivos novos** para a área de processamento; e, nos arquivos herdados, só fazer mudanças **aditivas e pequenas** (registrar comandos, adicionar métodos, ligar um ponto de entrada), sem renomear, mover, reformatar nem reescrever o que já existe (FR-003). O webview não tem permissão de conexão com a API: só o núcleo Rust fala com ela (fonte: `docs/specs/desktop-projects/contracts/project-api-usage.md`, "Conexão").

## User Scenarios & Testing

### User Story 1 - Acompanhar ao vivo os jobs em paralelo de um projeto (Priority: P1)

Com um projeto aberto, a pessoa vê o monitor da fila: os documentos com job na fila ou em processamento, cada um com o status, o motor pedido, a tentativa corrente e a última mensagem de progresso recebida ao vivo. Os status mudam sozinhos, sem apertar "Atualizar", e um aviso fica visível se o processamento parece parado.

**Why this priority**: é o coração do pedido ("monitor da fila com os jobs em paralelo e o progresso ao vivo por SSE") e a base das demais histórias: cancelar, tentar de novo e reprocessar partem do que o monitor mostra.

**Independent Test**: Com a API simulada (e, opcionalmente, a stack no ar), abrir um projeto com três documentos `running`/`pending`, emitir eventos `progress`, `job_state` e `warning` pelo fluxo simulado e conferir que o monitor reflete cada um; derrubar o fluxo e conferir a reconexão e a releitura dos documentos.

**Acceptance Scenarios**:

1. **Given** um projeto com documentos nos status `pending` e `running`, **When** a pessoa abre o monitor, **Then** o app consulta os documentos do projeto, mostra cada documento com job ativo com status em português, motor pedido (`requested_engine` do job) e hora do pedido, e abre o fluxo ao vivo do projeto (cobre FR-005, FR-006)
2. **Given** o monitor aberto, **When** chega um evento `progress` de um job, **Then** a linha do documento mostra a mensagem recebida e o número da tentativa, sem percentual, sem barra proporcional e sem tempo estimado (cobre FR-006, FR-007)
3. **Given** o monitor aberto, **When** chega um evento `job_state` com `status` `running`, `succeeded`, `failed` ou `cancelled`, **Then** o status do documento muda na hora; ao terminar (`succeeded`, `failed`, `cancelled`) o documento sai da lista de ativos e aparece no resumo "finalizados nesta sessão" com o status final (cobre FR-006, FR-010)
4. **Given** o monitor aberto, **When** chega um evento `warning`, **Then** o aviso aparece junto da linha do job, em português, e o job continua marcado como em processamento (cobre FR-006, FR-017)
5. **Given** três ou mais documentos `running` ao mesmo tempo, **When** chegam eventos intercalados, **Then** cada evento atualiza só a linha do próprio documento (`document_id`) e o monitor não congela (cobre FR-006, FR-033)
6. **Given** o fluxo interrompido (rede local, API reiniciada, conexão encerrada por cliente lento), **When** o app percebe, **Then** mostra "Acompanhamento ao vivo interrompido", tenta reconectar em intervalos crescentes e, ao reconectar, reconsulta os documentos do projeto para reconciliar o estado (cobre FR-008, FR-010)
7. **Given** a reconexão respondida com 404 `not_found`, **When** isso ocorre, **Then** o app informa que o projeto não existe mais e volta à lista, sem tentar de novo (cobre FR-008)
8. **Given** a API recusando o fluxo com 503 `too_many_streams`, **When** o monitor abre, **Then** o app mostra a mensagem em português e a ação "Tentar de novo", e os status continuam atualizáveis por "Atualizar" (cobre FR-008, FR-010)
9. **Given** a pessoa trocando do projeto A para o projeto B (ou saindo do monitor), **When** a troca acontece, **Then** o fluxo do projeto A é encerrado, só um fluxo fica aberto e nenhum evento de A aparece em B (cobre FR-009)
10. **Given** o monitor aberto, **When** o estado do consumidor da API indica `consumer.connected` falso ou `publisher.connected` falso, **Then** o app mostra o aviso em português "O processamento está parado" com a orientação de conferir a stack em "Infraestrutura", e o remove quando os dois voltam a verdadeiro (cobre FR-011)
11. **Given** um projeto sem nenhum job ativo, **When** o monitor abre, **Then** mostra o estado vazio em português "Nenhum documento em processamento" e, se houver finalizados, o acesso ao histórico (cobre FR-005)
12. **Given** um projeto arquivado, **When** a pessoa abre o monitor, **Then** o fluxo abre normalmente (a API o permite) e mostra o que houver, sem oferecer nenhuma ação que crie job (cobre FR-005, FR-024)

---

### User Story 2 - Cancelar um job (Priority: P2)

No monitor, a pessoa cancela um job que está na fila ou em processamento, por exemplo um documento enorme enviado por engano, e vê o documento voltar ao status "cancelado".

**Why this priority**: é a ação de controle mais urgente sobre a fila ao vivo; depende só do monitor (US1).

**Independent Test**: Com um job `pending` e outro `running` na API simulada, cancelar cada um e conferir o pedido enviado, o status final e o tratamento de 409 quando o job já terminou.

**Acceptance Scenarios**:

1. **Given** um job `pending` ou `running` no monitor, **When** a pessoa aciona "Cancelar" e confirma, **Then** o app pede o cancelamento do job e a linha passa a "cancelado" com a mensagem recebida (cobre FR-012)
2. **Given** um job que terminou entre a exibição e o clique, **When** a API responde 409 `invalid_transition`, **Then** o app mostra a mensagem em português, reconsulta o documento e exibe o status real (cobre FR-012, FR-004)
3. **Given** um documento com status `succeeded`, `failed` ou `cancelled`, ou `not_processed`, **When** a tela é exibida, **Then** "Cancelar" não é oferecido (cobre FR-012)
4. **Given** o pedido de cancelamento em andamento, **When** a pessoa clica de novo, **Then** a ação fica desabilitada até a resposta e nenhum segundo pedido é feito (cobre FR-012)
5. **Given** vários jobs ativos, **When** a pessoa procura "Cancelar tudo", **Then** a ação não existe: o app cancela um job por vez (cobre FR-012, FR-035)
6. **Given** um job cancelado pela pessoa, **When** chega depois um evento ao vivo tardio do mesmo job, **Then** o status final "cancelado" continua exibido e só o job indicado foi cancelado (cobre FR-013)

---

### User Story 3 - Ver o histórico de um documento: tentativas, motor, nota e avisos (Priority: P3)

Ao selecionar um documento (no monitor ou na árvore do projeto), a pessoa abre o histórico dele: a linha do tempo dos eventos, os jobs já criados com o motor pedido e o resultado de cada um, e, para cada job, as tentativas feitas com o motor usado, a duração, a nota de qualidade, as tabelas encontradas e esperadas e os avisos.

**Why this priority**: responde "por que este PDF ficou assim?" e dá a base de decisão para tentar de novo ou trocar o motor (US4); só consulta, sem efeito colateral.

**Independent Test**: Com um documento com três jobs (um `succeeded` com duas tentativas, um `failed` e um `cancelled`), abrir o histórico e conferir cada campo exibido contra a API simulada, incluindo documento sem nenhum job e histórico com mais de 100 eventos.

**Acceptance Scenarios**:

1. **Given** um documento com eventos, **When** a pessoa abre o histórico, **Then** vê a linha do tempo em ordem cronológica com o tipo do evento traduzido para português (`job_created`, `job_started`, `attempt_started`, `attempt_recorded`, `job_succeeded`, `job_failed`, `job_cancelled`, `document_added`), a data e a `message` recebida (cobre FR-014)
2. **Given** um documento com mais de 100 eventos, **When** a pessoa chega ao fim da lista, **Then** o app oferece "Carregar mais" e busca a página seguinte com o `offset` correto, sem repetir nem pular eventos (cobre FR-014)
3. **Given** eventos com `job_id`, **When** o histórico é exibido, **Then** os jobs do documento são listados com status, motor pedido, datas de pedido, início e fim e o resumo de erro quando houver (cobre FR-015)
4. **Given** um job com tentativas, **When** a pessoa o expande, **Then** cada tentativa mostra, na ordem de `position`, o motor usado, a duração em segundos, a nota de qualidade, se foi aceita, as tabelas encontradas e esperadas, os caracteres por página, os avisos (`issues`) e o erro quando houver (cobre FR-015, FR-016, FR-017)
5. **Given** uma tentativa com nota 87,5 e `accepted` verdadeiro, **When** é exibida, **Then** o app mostra a nota exatamente como recebida (de 0 a 100), com o rótulo "aceita" ou "não aceita" vindo de `accepted`, sem converter em porcentagem, estrelas ou outra escala e sem recalcular a aceitação (cobre FR-016)
6. **Given** uma tentativa sem qualidade (`quality` nulo) e com `error`, **When** é exibida, **Then** mostra o erro em português recebido e "Sem nota de qualidade", sem inventar valores (cobre FR-016, FR-015)
7. **Given** um documento com resultado vigente, **When** o histórico é exibido, **Then** o job vigente aparece destacado como "Resultado vigente", com motor usado, avisos do resultado (`warnings`) e a ação "Abrir Markdown" que usa o visualizador existente; um job mais novo que falhou não tira o destaque do vigente (cobre FR-018, FR-017)
8. **Given** um documento sem nenhum job, **When** a pessoa abre o histórico, **Then** vê "Este documento ainda não foi processado" e a linha do tempo apenas com os eventos que existirem (cobre FR-019)
9. **Given** um job cujas tentativas ainda não existem (job `pending`), **When** é expandido, **Then** mostra "Sem tentativas ainda" (cobre FR-019)
10. **Given** a falha de uma das consultas de detalhe (404, 503), **When** o histórico é montado, **Then** o app mostra a mensagem em português naquela parte e continua exibindo o restante (cobre FR-004, FR-019)

---

### User Story 4 - Tentar de novo e reprocessar com outro motor (Priority: P4)

Num documento cujo job terminou, a pessoa aciona "Tentar de novo" (mesmo motor do último job) ou "Reprocessar com outro motor…" e escolhe o motor; o app cria um job novo, o histórico antigo permanece e o monitor passa a acompanhá-lo.

**Why this priority**: fecha o ciclo de correção (ver a falha ou a nota baixa no histórico e agir), mas depende do monitor (US1) e do histórico (US3) para ser útil.

**Independent Test**: Com documentos `failed`, `cancelled`, `succeeded` e `running` na API simulada, conferir quais ações aparecem em cada um, o corpo enviado em cada ação (motor repetido ou escolhido), os erros 409, 422 e 503 e que o resultado vigente anterior continua acessível.

**Acceptance Scenarios**:

1. **Given** um documento `failed` ou `cancelled`, **When** a pessoa aciona "Tentar de novo", **Then** o app descobre o motor pedido do último job (`requested_engine` de `latest_job_id`), pede um job novo com esse mesmo motor e o documento passa a `pending` no monitor (cobre FR-020)
2. **Given** um documento `succeeded`, `failed` ou `cancelled`, **When** a pessoa aciona "Reprocessar com outro motor…", **Then** o app mostra a lista de motores aceitos pela API, a pessoa escolhe um, confirma, e o app pede um job novo com o motor escolhido (cobre FR-021, FR-025)
3. **Given** um documento `succeeded` reprocessado cujo novo job falha, **When** a pessoa abre o histórico, **Then** o resultado vigente anterior continua listado e acessível, e os dois jobs aparecem (cobre FR-018, FR-021)
4. **Given** um documento com job `pending` ou `running`, **When** a tela é exibida, **Then** nem "Tentar de novo" nem "Reprocessar…" são oferecidos; se a API responder 409 `active_job_exists` (job criado por outro cliente no intervalo), o app mostra a mensagem em português e reconsulta o status (cobre FR-022)
5. **Given** um documento `not_processed`, **When** a tela é exibida, **Then** a ação continua sendo o "Processar" da `desktop-projects` (motor `auto`), sem duplicação em "Tentar de novo" nem "Reprocessar…" (cobre FR-024)
6. **Given** uma resposta 503 `broker_unavailable` com o `Job` falho em `job`, **When** a ação é feita, **Then** o app informa que a fila está fora do ar e que o job ficou registrado como falho, e o documento aparece `failed` (cobre FR-023, FR-004)
7. **Given** um motor escolhido que não está instalado no worker, **When** o job falha, **Then** o histórico mostra a tentativa com o `error` recebido e o app não afirma nem deduz que o motor "não está instalado" (cobre FR-025)
8. **Given** a seleção de motor, **When** a lista é exibida, **Then** contém exatamente os valores aceitos pela API (`auto`, `docling`, `pymupdf`, `mineru`, `markitdown`) e nenhum outro; uma resposta 422 `validation_failed` mostra a mensagem recebida (cobre FR-021, FR-002)
9. **Given** um projeto arquivado, **When** a pessoa o abre, **Then** "Tentar de novo" e "Reprocessar…" não são oferecidos (cobre FR-024)
10. **Given** dois cliques seguidos na mesma ação, **When** o primeiro pedido ainda está em andamento, **Then** a ação fica desabilitada e só um pedido é feito (cobre FR-020, FR-022)

---

### User Story 5 - Exportar os Markdown de um projeto em zip (Priority: P5)

Num projeto, a pessoa aciona "Exportar Markdown (.zip)", escolhe onde guardar no diálogo nativo do macOS e recebe um zip com um arquivo `.md` por documento convertido.

**Why this priority**: entrega os resultados fora do app; independente de monitor e histórico, mas só faz sentido depois que existem resultados.

**Independent Test**: Com um projeto com resultados vigentes na API simulada, exportar e conferir o arquivo gravado byte a byte contra o corpo servido; repetir com projeto sem resultados, com exportação já em andamento e com cancelamento do diálogo.

**Acceptance Scenarios**:

1. **Given** um projeto com ao menos um documento com resultado vigente, **When** a pessoa aciona "Exportar Markdown (.zip)", **Then** o diálogo nativo de salvar abre com o nome sugerido `projeto-<id>.zip` (o da API), e, após confirmar, o app grava o zip recebido no destino escolhido e informa "Exportação concluída" com o tamanho (cobre FR-026)
2. **Given** a exportação em andamento, **When** a pessoa observa a janela, **Then** vê "Exportando…", a ação "Exportar" fica desabilitada até o fim e a janela continua respondendo (cobre FR-026, FR-028, FR-033)
3. **Given** o diálogo de salvar aberto, **When** a pessoa cancela, **Then** nenhum pedido de exportação é feito (ou, se já feito, nada é gravado) e nenhuma mensagem de erro aparece (cobre FR-026)
4. **Given** um projeto sem nenhum documento convertido, **When** a tela é exibida, **Then** a ação aparece desabilitada com "Nenhum documento convertido para exportar"; se a API responder 404 `no_result`, o app mostra a mensagem recebida (cobre FR-027)
5. **Given** outra exportação em andamento (outro cliente), **When** a API responde 409 `export_in_progress`, **Then** o app mostra a mensagem em português e permite tentar de novo depois (cobre FR-027)
6. **Given** respostas 413 `payload_too_large`, 503 `data_dir_unavailable` ou 503 `data_dir_permission_denied`, **When** ocorrem, **Then** o app mostra a mensagem em português recebida e não deixa arquivo gravado (cobre FR-027, FR-004)
7. **Given** a conexão interrompida no meio do download, **When** isso ocorre, **Then** nenhum arquivo parcial permanece no destino escolhido e o app informa a falha em português (cobre FR-027)
8. **Given** um zip em que a API listou documentos omitidos em `LEIA-ME.txt`, **When** a exportação termina, **Then** o app informa que o zip pode conter o arquivo `LEIA-ME.txt` explicando os documentos que não entraram, sem abrir nem interpretar o conteúdo do zip (cobre FR-026)
9. **Given** um projeto arquivado com resultados, **When** a pessoa o abre, **Then** a exportação continua disponível (é só leitura) (cobre FR-024, FR-026)

---

### Edge Cases

- **API indisponível** (stack desligada, porta errada, conexão recusada): a área mostra a mensagem de API indisponível da `desktop-projects`, com a porta da configuração única e "Tentar de novo"; nenhuma ação de escrita é tentada em silêncio (cobre FR-004, FR-001).
- **Rajada de eventos** (muitos jobs terminando ao mesmo tempo): a tela aplica as mudanças em lote sem congelar e sem perder o estado final de nenhum documento (cobre FR-033, FR-010).
- **Eventos perdidos durante uma desconexão**: o estado exibido é reconciliado pela consulta de documentos; avisos passageiros perdidos não são recuperáveis (L-4) e o app não finge que o foram (cobre FR-008, FR-010).
- **Evento de job desconhecido ou com campos extras**: campos desconhecidos são ignorados; `status` fora dos conhecidos vira "Status desconhecido"; evento malformado é descartado sem encerrar o fluxo (cobre FR-002, FR-031).
- **Mensagens de progresso longas ou com marcação** (`<`, `&`, trechos que parecem HTML ou Markdown): são exibidas como texto puro, nunca interpretadas (cobre FR-032).
- **Projeto excluído por outro cliente** com o monitor aberto: o fluxo é encerrado pela API; ao reconectar o 404 leva ao aviso "o projeto não existe mais" (cobre FR-008).
- **Projeto arquivado com o monitor aberto**: o arquivamento cancela os jobs não finais e a API emite `job_state` `cancelled` por job (fonte: `live-events.md`); o monitor mostra todos cancelados e o fluxo continua aberto (cobre FR-006, FR-024).
- **Histórico enorme** (milhares de eventos): só a página corrente é carregada; "Carregar mais" busca a seguinte (cobre FR-014, FR-033).
- **Documento com muitos jobs**: os detalhes (`GET /v1/jobs/{id}` e tentativas) são buscados sob demanda, ao expandir, e não todos de uma vez (cobre FR-015, FR-033).
- **Troca rápida entre documentos ou projetos durante uma consulta**: a resposta de um não pode aparecer no outro (cobre FR-009).
- **Zip grande** (próximo de 512 MiB): a gravação não consome memória proporcional ao tamanho nem congela a janela (cobre FR-026, FR-033).
- **Destino do zip já existente**: quem confirma a substituição é o diálogo nativo de salvar; o app nunca sobrescreve sem ele (cobre FR-026).
- **Pasta de dados da API diferente da do app** (caso residual da configuração única): o app não detecta a diferença; a API responde `data_dir_unavailable` na exportação e a mensagem orienta conferir "Configurações" (cobre FR-027, FR-001).
- **Dependência nova com licença não permissiva**: qualquer dependência nova com licença AGPL/GPL ou sem licença permissiva (MIT, Apache ou BSD) é recusada; sem testes automatizados verdes com API e fluxo ao vivo simulados, a feature não é considerada pronta para commit (cobre FR-034).
- **Cancelar um job órfão** (sem worker vivo): a API cancela do mesmo jeito e o status vira `cancelled` (fonte: `http-api.md`, "Jobs") (cobre FR-012).

## Requirements

### Functional Requirements

- **FR-001**: O app MUST falar com a API **somente** pelo núcleo Rust, reutilizando o cliente HTTP existente (`api_client.rs`) e a configuração única de porta e pasta de dados da `desktop-stack-control`; MUST NOT criar outro cliente HTTP, outra configuração de porta/pasta nem abrir conexão a partir do webview; toda conexão é para `127.0.0.1` (Constitution I).
- **FR-002**: O app MUST usar **apenas** as operações da tabela "Contratos da project-api que esta feature consome"; nenhuma rota, campo, evento ou código de erro fora dela MAY ser enviado ou presumido, campos desconhecidos recebidos MUST ser ignorados, e o `engine` enviado MUST ser um dos cinco valores aceitos pela API. A conformidade MUST ser verificável por teste automatizado que confira as rotas e os corpos que o app envia contra as rotas e a lista de motores do contrato.
- **FR-003**: As mudanças nos arquivos herdados da `desktop-projects` e da `desktop-stack-control` MUST ser aditivas e pequenas (registro de comandos, métodos no cliente, ponto de entrada na interface); a área de processamento MUST viver em arquivos novos; MUST NOT haver renomeação, movimentação, reformatação ou reescrita de código existente.
- **FR-004**: O app MUST tratar toda resposta de erro da API (corpo `{"error": {"code", "message"}}`) e toda falha de conexão com mensagem em português que diga o que aconteceu e o que a pessoa pode fazer, sem encerrar o app, sem texto técnico, pilha nem caminho interno; códigos desconhecidos MUST cair numa mensagem genérica em português; MUST reutilizar o mapeamento de erros da `desktop-projects`.
- **FR-005**: O app MUST oferecer o monitor da fila do projeto aberto, listando os documentos com job `pending` ou `running` (derivados de `DocumentStatus`) com status em português, motor pedido, hora do pedido e a última mensagem de progresso. O monitor é **somente do projeto aberto** (o fluxo ao vivo e a consulta de documentos são por projeto e não existe rota de jobs global, L-1); MUST NOT haver visão agregada de todos os projetos. O ponto de entrada do monitor e do histórico é uma aba/seção nova no detalhe do projeto aberto (mudança aditiva em `ProjectDetail`, FR-003), sem item novo na barra lateral; o histórico de um documento abre ao selecioná-lo na árvore do projeto ou no monitor.
- **FR-006**: O app MUST abrir o fluxo ao vivo do projeto (`GET /v1/projects/{project_id}/events`) ao entrar no monitor e atualizar a linha do documento correspondente (`document_id`) a cada evento `progress`, `job_state` e `warning`, em português, sem ação da pessoa.
- **FR-007**: O app MUST NOT exibir percentual, barra de progresso proporcional nem tempo estimado, porque a API não os expõe (L-2); o andamento é o texto da `message` e o número da tentativa.
- **FR-008**: Ao perder o fluxo, o app MUST avisar "Acompanhamento ao vivo interrompido", reconectar automaticamente em intervalos crescentes e, ao reconectar, reconsultar os documentos do projeto; 404 `not_found` na reconexão MUST levar ao aviso de projeto inexistente sem novas tentativas; 503 `too_many_streams` MUST mostrar a mensagem e "Tentar de novo".
- **FR-009**: O app MUST manter no máximo **um** fluxo ao vivo aberto por vez (o do projeto exibido), encerrar o anterior ao trocar de projeto ou sair do monitor, e MUST NOT misturar eventos ou respostas de um projeto ou documento na tela de outro.
- **FR-010**: O app MUST tratar os eventos ao vivo como sinais de interface e a consulta de documentos como fonte de verdade (fonte: `live-events.md`): o monitor MUST reconciliar o estado ao abrir, ao reconectar e quando a pessoa acionar "Atualizar".
- **FR-011**: Com o monitor aberto, o app MUST consultar periodicamente o estado do consumidor (`GET /v1/status`) e MUST avisar em português quando `consumer.connected` ou `publisher.connected` for falso, com a orientação de conferir a stack em "Infraestrutura", removendo o aviso quando ambos voltarem a verdadeiro.
- **FR-012**: O app MUST oferecer "Cancelar" somente para documento cujo job está `pending` ou `running`, com confirmação, um job por vez; MUST tratar 409 `invalid_transition` reconsultando o documento; a ação MUST ficar desabilitada enquanto o pedido está em andamento.
- **FR-013**: Depois de cancelar um job, o app MUST cancelar somente o job indicado, MUST refletir o status final recebido e MUST NOT deixar um evento ao vivo tardio do mesmo job reverter o estado final já exibido.
- **FR-014**: O app MUST oferecer o histórico de um documento, com a linha do tempo dos eventos (tipo traduzido para português, data e `message`), paginada de 100 em 100 com "Carregar mais" (limite da API: 1 a 500 por página).
- **FR-015**: O histórico MUST listar os jobs do documento (a partir dos `job_id` dos eventos) com status, motor pedido, datas e resumo de erro, e MUST mostrar, para cada job expandido, as tentativas na ordem de `position` com motor usado, duração em segundos, qualidade (nota, aceita ou não, tabelas encontradas e esperadas, caracteres por página, avisos) e o erro da tentativa; os detalhes MUST ser buscados sob demanda.
- **FR-016**: A nota de qualidade MUST ser exibida exatamente como recebida (valor de 0 a 100) e o "aceita"/"não aceita" MUST vir de `accepted`; o app MUST NOT recalcular a aceitação, converter a nota em outra escala nem preencher valores quando `quality` for nulo.
- **FR-017**: Os avisos MUST ser exibidos como recebidos: `issues` de cada tentativa e `warnings` do resultado vigente no histórico, e os eventos `warning` ao vivo no monitor durante a sessão.
- **FR-018**: O histórico MUST identificar o job do resultado vigente (`last_result.job_id` / `result.job_id`) e o motor usado nele, oferecer "Abrir Markdown" pelo visualizador existente e MUST manter o resultado vigente visível mesmo quando um job mais novo falhou.
- **FR-019**: O app MUST mostrar estados vazios e falhas parciais em português (documento sem jobs, job sem tentativas, consulta de detalhe que falhou) sem esconder o que foi carregado.
- **FR-020**: O app MUST oferecer "Tentar de novo" para documento `failed` ou `cancelled`, pedindo um job novo com o **mesmo motor pedido** do último job (`requested_engine` de `latest_job_id`); jobs e resultados anteriores MUST permanecer.
- **FR-021**: O app MUST oferecer "Reprocessar com outro motor…" para documento `succeeded`, `failed` ou `cancelled`, com a escolha do motor entre os valores aceitos pela API, pedindo um job novo com o motor escolhido; o resultado vigente anterior MUST permanecer até outro job ser bem-sucedido.
- **FR-022**: O app MUST NOT oferecer "Tentar de novo" nem "Reprocessar…" para documento com job `pending` ou `running`; 409 `active_job_exists` MUST mostrar a mensagem em português e reconsultar o status; os botões MUST ficar desabilitados enquanto o pedido está em andamento.
- **FR-023**: Em 503 `broker_unavailable` com o `Job` falho no corpo, o app MUST informar que a fila está fora do ar e que o job ficou registrado como falho, e MUST refletir `failed` no documento.
- **FR-024**: O app MUST NOT oferecer, em projeto arquivado, nenhuma ação que crie job ("Tentar de novo", "Reprocessar…"); histórico, monitor, abertura do Markdown e exportação continuam disponíveis; a ação "Processar" de documento `not_processed` continua sendo a da `desktop-projects` e MUST NOT ser duplicada.
- **FR-025**: A lista de motores de "Reprocessar…" MUST conter os cinco motores aceitos pela API (`auto`, `docling`, `pymupdf`, `mineru`, `markitdown`), sem aviso fixo: como a API não informa quais motores estão instalados (L-3), a falha de um motor ausente aparece no `error` da tentativa; o app MUST NOT afirmar nem deduzir se um motor está instalado.
- **FR-026**: O app MUST oferecer "Exportar Markdown (.zip)" por projeto, habilitada quando algum documento tem resultado vigente, usando o diálogo nativo de salvar na pasta padrão do macOS (o app MUST NOT definir pasta própria nem persistir a última pasta) com o nome sugerido pela API (`projeto-<id>.zip`), informando ao concluir apenas "Exportação concluída" com o tamanho, gravando o zip recebido byte a byte, sem arquivo parcial em caso de falha ou cancelamento, sem abrir nem interpretar o conteúdo do zip, e informando que o `LEIA-ME.txt` do zip explica documentos que não entraram.
- **FR-027**: O app MUST tratar com mensagem em português da API os erros da exportação: 404 `no_result`, 409 `export_in_progress`, 413 `payload_too_large`, 503 `data_dir_unavailable` e 503 `data_dir_permission_denied`, e a interrupção da conexão.
- **FR-028**: O app MUST fazer no máximo uma exportação por vez: a ação fica desabilitada enquanto uma exportação iniciada por ele está em andamento, em linha com a regra da API de uma exportação por vez.
- **FR-029**: O app MUST NOT enviar documentos nem dados a serviços externos e MUST NOT abrir conexão que não seja para a API local (Constitution I).
- **FR-030**: O log local MUST ser mínimo: só códigos, status e contagens; MUST NOT registrar caminhos de PDFs, nomes de documentos, `message` da API nem mensagens de progresso.
- **FR-031**: Todo status MUST ter rótulo em português e marca visual que não depende só de cor, reutilizando os rótulos existentes (`project-status.ts`); valores desconhecidos MUST virar "Status desconhecido"; as ações MUST ser operáveis pelo teclado com foco visível.
- **FR-032**: Textos vindos da API ou do fluxo (mensagens, avisos, erros, nomes) MUST ser exibidos como texto puro, nunca interpretados como HTML ou Markdown.
- **FR-033**: A interface MUST permanecer responsiva com projetos de milhares de documentos, rajadas de eventos, históricos longos e zips grandes.
- **FR-034**: Toda dependência nova MUST ter licença permissiva (MIT, Apache ou BSD) e nenhuma dependência AGPL/GPL (Constitution II); a feature MUST ter testes automatizados com API e fluxo ao vivo simulados antes de qualquer commit (Constitution IV).
- **FR-035**: Estão **fora** desta feature: criar, renomear, arquivar ou excluir projetos; gerenciar fontes e documentos; o "Processar" inicial; cancelar em lote (L-7); exportar um subconjunto de documentos (L-6); histórico entre projetos; notificações do sistema operacional; visão global de jobs (L-1); percentual ou ETA (L-2).

### Key Entities

- **Job**: um pedido de conversão de um documento. Atributos: id, documento, motor pedido, status (`pending`, `running`, `succeeded`, `failed`, `cancelled`), datas de pedido, início e fim, resumo de erro. Um documento pode ter vários, no máximo um ativo.
- **Attempt**: uma tentativa de um job com um motor. Atributos: posição, motor usado, duração em segundos, qualidade (ou ausência) e erro (ou ausência).
- **Quality**: avaliação de uma tentativa ou do resultado. Atributos: nota (0 a 100), aceita ou não, tabelas encontradas e esperadas, caracteres por página, lista de avisos.
- **HistoryEvent**: fato gravado no histórico do documento ou do projeto. Atributos: tipo, data, mensagem, documento e job associados (quando houver).
- **LiveEvent**: sinal efêmero do fluxo ao vivo (`progress`, `job_state`, `warning`) que nunca substitui o estado consultado.
- **DocumentStatus**: situação de um documento no projeto (status, último job, resultado vigente), já usada pela `desktop-projects`.
- **ExportDestination**: arquivo de destino escolhido pela pessoa para o zip do projeto.

## Success Criteria

### Measurable Outcomes

- **SC-001**: Em 100% dos eventos ao vivo recebidos de um job ativo, a linha do documento correspondente reflete o evento em até 2 segundos, com pelo menos 5 jobs simultâneos, sem congelar a janela.
- **SC-002**: Após uma interrupção do fluxo, o monitor volta a refletir o estado real do projeto em até 10 segundos depois de a API voltar a responder, sem ação da pessoa.
- **SC-003**: A pessoa cancela um job ativo em no máximo 2 cliques e vê o status "cancelado" em até 2 segundos depois da resposta da API.
- **SC-004**: Para qualquer documento processado, a pessoa chega ao motor usado, à nota de qualidade, às tabelas e aos avisos de cada tentativa em no máximo 3 cliques a partir da árvore do projeto.
- **SC-005**: A pessoa reprocessa um documento com outro motor em no máximo 4 cliques, sem sair da área de processamento, e o histórico anterior continua intacto em 100% dos casos.
- **SC-006**: A pessoa exporta o zip de um projeto em no máximo 3 cliques e o arquivo gravado é idêntico, byte a byte, ao servido pela API em 100% dos testes; nenhum arquivo parcial permanece em 100% dos cenários de falha ou cancelamento.
- **SC-007**: Em 100% dos casos de erro dos fluxos desta feature, a pessoa vê uma mensagem em português com o que fazer, sem texto técnico, e o app continua utilizável.
- **SC-008**: Uma verificação automatizada confirma que 100% das rotas e dos motores enviados pelo app constam do contrato da seção "Contratos da project-api que esta feature consome" e que nenhuma conexão sai de `127.0.0.1`.
- **SC-009**: Em 100% das telas desta feature, todo status é identificável sem depender só de cor e toda ação é operável apenas pelo teclado.

## Delta Requirements

**Skip**: o corpus canônico `docs/specs/current/` não existe neste repositório, então não há capability ativa a alterar; as ações novas só acrescentam comportamento sobre a `desktop-projects` — feature-00c, 2026-11-28
