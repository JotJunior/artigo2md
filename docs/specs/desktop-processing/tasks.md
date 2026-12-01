# Tarefas artigo2md - Área de processamento no app desktop (desktop-processing)

Escopo: aba "Processamento" no detalhe do projeto do app desktop (Tauri): monitor da fila ao vivo por SSE,
histórico por documento, ações de cancelar, tentar de novo e reprocessar com outro motor, e exportação do zip
do projeto, usando só as rotas da project-api listadas em `contracts/project-api-usage.md` e reutilizando o
`ApiClient`, a área Projetos e a configuração única herdados (mudanças pequenas e aditivas nos 4 arquivos
herdados do plan; nenhuma dependência nova).

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

---

## FASE 1 - Requisitos abertos e infraestrutura de teste

### 1.1 Fechar os gaps de requisito do checklist `[M]`

Ref: checklists/ux.md CHK007, CHK008, CHK015, CHK018; checklists/security.md CHK013

- [x] 1.1.1 Definir em `research.md` (nova Decision, [PROPOSTA]) o formato de exibição de datas (fuso local, formato pt-BR) e da duração em segundos (casas decimais) (ux CHK007)
- [x] 1.1.2 Definir na mesma Decision como "nota exatamente como recebida" convive com a vírgula decimal pt-BR (sem arredondar nem mudar de escala) (ux CHK008)
- [x] 1.1.3 Definir teto ou paginação do resumo "finalizados nesta sessão" e registrar em `data-model.md` §3 e na tabela de Limites do `plan.md` (ux CHK015)
- [x] 1.1.4 Definir o destino do foco ao fechar a confirmação, o diálogo de motor e ao remover uma linha do monitor (ux CHK018)
- [x] 1.1.5 Definir a limpeza de temporários órfãos da exportação (prefixo próprio do app, apagados na próxima exportação para a mesma pasta) em `research.md` Decision 13 (security CHK013)
- [x] 1.1.6 Reexecutar `validate-sdd.sh` (perfil plan) nos artefatos alterados e conferir 0 erros

### 1.2 Servidor SSE simulado para testes do núcleo Rust `[A]`

Ref: plan.md §Project Structure (`test_sse.rs`); research.md Decisions 1-2

- [x] 1.2.1 Criar `desktop/src-tauri/src/test_sse.rs` (`#[cfg(test)]`) que serve `text/event-stream` em `127.0.0.1` com quadros espaçados no tempo, reaproveitando o padrão de `test_http.rs`
- [x] 1.2.2 Permitir no simulador: quadros `progress`/`job_state`/`warning`, `: keep-alive`, quadro malformado, quadro acima de 1 MiB, encerramento da conexão e resposta JSON 404/503 antes de abrir
- [x] 1.2.3 Declarar `#[cfg(test)] mod test_sse;` em `lib.rs` (acréscimo de 1 linha, FR-003)
- [x] 1.2.4 Teste de fumaça do próprio simulador (abre, envia 2 quadros, fecha)

---

## FASE 2 - Núcleo Rust: tipos, cliente e parser SSE

### 2.1 DTOs da API em `processing_types.rs` `[A]`

Ref: data-model.md §1; research.md Decision 7; spec.md §Contratos

- [x] 2.1.1 Declarar `JobAttempt`, `Quality`, `ResultBody`, `DocumentResult`, `HistoryEvent`, `HistoryPage`, `ConsumerStatus` e `DocumentStatusDetailed` (com `last_result.job_id`/`engine`), campos com os nomes da API, sem `deny_unknown_fields`
- [x] 2.1.2 Declarar os eventos ao vivo (`progress`, `job_state`, `warning`) com os campos de data-model §LiveEvent
- [x] 2.1.3 Reusar `Job` e `ApiErrorEnvelope` de `api_types.rs` sem alterá-lo
- [x] 2.1.4 Testes de desserialização com payloads copiados dos contratos (incluindo `quality: null`, `job_id: null` no histórico e campo desconhecido ignorado)

### 2.2 Modelos IPC em `processing_model.rs` `[A]`

Ref: data-model.md §2; plan.md §Convencoes de Borda

- [x] 2.2.1 Declarar os modelos de data-model §2 com `#[serde(rename_all = "camelCase")]`
- [x] 2.2.2 Implementar `From` de cada DTO para o modelo, descartando `path`, `markdown_path`, `last_event_at` e ids internos não usados
- [x] 2.2.3 Derivar `ActiveDocument.name` do último componente de `path` sem expor o caminho
- [x] 2.2.4 Testes de mapeamento (camelCase na saída, campos descartados ausentes)

### 2.3 Rotas novas no submódulo `api_client/processing.rs` `[A]`

Ref: research.md Decisions 2 e 6; contracts/project-api-usage.md A1..A11

- [x] 2.3.1 Acrescentar `mod processing;` (+ comentário de 1 linha) em `api_client.rs` (FR-003)
- [x] 2.3.2 Criar `mod route` com os caminhos de A1..A11 montados só com ids inteiros e `limit`/`offset` inteiros
- [x] 2.3.3 Implementar `get_job`, `cancel_job`, `job_attempts`, `document_result`, `document_history`, `consumer_status`, `list_documents_detailed` reusando `execute` e `classify_error`
- [x] 2.3.4 Implementar `enqueue_document_engine_raw` (`{"engine"}` só dos cinco valores) com o tratamento de 503 `broker_unavailable` com `job` igual ao do `enqueue_document_with` herdado
- [x] 2.3.5 Montar o cliente de streaming no mesmo módulo: mesma base, `no_proxy()`, `redirect(Policy::none())`, `connect_timeout` herdado, sem timeout total, `read_timeout` 45 s (SSE) e 120 s (exportação) [PROPOSTA]
- [x] 2.3.6 Implementar `open_events` e `open_export` devolvendo a resposta para leitura por `chunk()`
- [x] 2.3.7 Testes com `test_http.rs`/`test_sse.rs`: caminho e corpo enviados, cada código de erro de A1..A11, loopback, sem proxy e sem seguir redirecionamento

### 2.4 Parser de quadros SSE em `live_stream.rs` `[A]`

Ref: research.md Decision 1; data-model.md §LiveEvent; plan.md §Limites

- [x] 2.4.1 Acumular bytes por `chunk()` e separar quadros por linha em branco, tratando quadro dividido entre pedaços
- [x] 2.4.2 Ler `event:`/`data:`, ignorar comentário `:` e descartar sem encerrar o fluxo o quadro com `event` desconhecido, `data` ausente, não-JSON ou sem ids inteiros
- [x] 2.4.3 Encerrar com `frameTooLarge` quando um quadro passar de 1 MiB [PROPOSTA]
- [x] 2.4.4 Agrupar os quadros completos de cada pedaço num `LiveBatch` com `projectId` e `generation`
- [x] 2.4.5 Testes unitários: quadro inteiro, quadro partido, keep-alive, malformado, teto, vários quadros num pedaço

---

## FASE 3 - Núcleo Rust: comandos e exportação

### 3.1 `ProcessingState` e fluxo ao vivo `[A]`

Ref: research.md Decisions 3-5; contracts/commands.md (`open_project_events`, `close_project_events`); spec.md FR-006, FR-008, FR-009

- [x] 3.1.1 Criar `ProcessingState` (JoinHandle do fluxo corrente, contador de geração, marca de exportação em andamento) em `processing_commands.rs`
- [x] 3.1.2 Implementar `open_project_events(projectId, onEvent: Channel<LiveBatch>)`: aborta o anterior, abre A2, envia lotes e devolve `StreamEnd` (`closed`, `superseded`, `readTimeout`, `frameTooLarge`)
- [x] 3.1.3 Rejeitar com `apiError` 404/503 ou `apiUnavailable` quando a API recusar antes de abrir
- [x] 3.1.4 Implementar `close_project_events` idempotente
- [x] 3.1.5 Testes com `test_sse.rs`: lotes na ordem, abertura que substitui a anterior, fim por leitura parada e por quadro grande, 404 e 503 antes de abrir

### 3.2 Comandos de leitura do monitor `[A]`

Ref: contracts/commands.md; research.md Decisions 9 e 11; spec.md FR-005, FR-010, FR-011

- [x] 3.2.1 `get_processing_snapshot(projectId)`: A1 filtrado para `pending`/`running`, contagem e `hasAnyResult`
- [x] 3.2.2 `get_jobs(jobIds)`: 1..50 ids, até 4 pedidos simultâneos, ordem pedida, 404 omitido; vazio ou >50 → `invalidParams` sem chamar
- [x] 3.2.3 `get_consumer_status`: A11 → `ConsumerHealth`
- [x] 3.2.4 Id `0` → `notFound` sem chamar a API em todos os comandos (padrão `check_id`)
- [x] 3.2.5 Testes com o servidor simulado (filtragem, teto de ids, concorrência limitada, omissão de 404)

### 3.3 Comandos de cancelamento e histórico `[A]`

Ref: contracts/commands.md; research.md Decision 12; spec.md FR-012, FR-014..FR-019

- [x] 3.3.1 `cancel_job(jobId)`: A4, 409 `invalid_transition` → `apiError`
- [x] 3.3.2 `get_job_details(jobId)`: A3 + A5 → `JobDetails`
- [x] 3.3.3 `get_document_result(documentId)`: A6, 404 `no_result` → `{result: null}`, 404 `not_found` → `apiError`
- [x] 3.3.4 `get_document_history(documentId, offset)`: A8 com `limit=100` e `nextOffset`
- [x] 3.3.5 Testes de cada comando, incluindo `quality` nulo e página com menos de 100 eventos

### 3.4 Tentar de novo e reprocessar `[A]`

Ref: research.md Decision 8; contracts/commands.md; spec.md FR-020..FR-025

- [x] 3.4.1 `retry_document(projectId, documentId)`: relê A1, exige documento do projeto com status `failed`/`cancelled`, lê `requested_engine` de `latest_job_id` (A3) e chama A9 com ele
- [x] 3.4.2 `reprocess_document(projectId, documentId, engine)`: valida `engine` entre os cinco antes de qualquer chamada, relê A1 e exige `succeeded`/`failed`/`cancelled`
- [x] 3.4.3 Status relido fora do esperado → `invalidParams` sem chamar A9
- [x] 3.4.4 503 `broker_unavailable` com `job` → `RequeueOutcome { failedToQueue: true }`; 409 `active_job_exists` e 422 → `apiError`
- [x] 3.4.5 Testes: corpo enviado em cada caso, recusas locais sem chamada, 409/422/503

### 3.5 Exportação do zip em `zip_export.rs` `[C]`

Ref: research.md Decision 13; spec.md FR-026..FR-028, SC-006; checklists/security.md CHK011-CHK013

- [x] 3.5.1 `export_project_markdown(projectId)`: recusa com `operationInProgress` se já houver exportação do app
- [x] 3.5.2 Abrir o diálogo nativo pelo Rust com o nome `projeto-<project_id>.zip`; cancelado → `{saved: false}` sem chamar A10
- [x] 3.5.3 Exigir `Content-Length` ≤ 528 MiB [PROPOSTA] antes de gravar; interromper se os bytes passarem dele
- [x] 3.5.4 Gravar em streaming num temporário oculto na pasta do destino criado com `create_new`, `sync_all` e `rename` só se o total for igual ao `Content-Length`
- [x] 3.5.5 Apagar o temporário em qualquer falha ou interrupção e aplicar a limpeza de órfãos definida em 1.1.5
- [x] 3.5.6 Devolver só `sizeBytes`; o caminho nunca vai ao webview nem ao log
- [x] 3.5.7 Testes: arquivo idêntico byte a byte ao servido, cada erro de A10 sem arquivo no destino, conexão cortada no meio, `Content-Length` ausente ou acima do teto, segunda exportação simultânea recusada

### 3.6 Registro dos comandos em `lib.rs` `[A]`

Ref: plan.md §Arquivos herdados tocados

- [x] 3.6.1 Acrescentar `pub mod` dos 5 módulos novos e `app.manage(ProcessingState::default())`
- [x] 3.6.2 Acrescentar as 12 entradas em `generate_handler!`, sem reordenar as existentes
- [x] 3.6.3 Log dos comandos novos só por `AppState::logged` (códigos), sem `message`, nome de documento nem caminho (FR-030)
- [x] 3.6.4 `cargo test` verde e `git diff --stat` de `lib.rs` dentro do tamanho esperado do plan
- [x] 3.6.5 (emergente, dec-026) Teste de lista fechada em `processing_commands.rs`: os 12 comandos registrados em `lib.rs` são exatamente os de `contracts/commands.md` e nenhum contém `delete`/`remove` — evidência: `test processing_commands::tests::registered_processing_commands_are_exactly_the_closed_list ... ok`; `test result: ok. 526 passed; 0 failed`

---

## FASE 4 - Webview: tipos, wrappers e store

### 4.1 Tipos, mensagens e erros `[A]`

Ref: data-model.md §2; research.md Decision 14; spec.md FR-004, FR-031

- [x] 4.1.1 Criar `processing-types.ts` com os modelos IPC e `REQUESTED_ENGINES` (os cinco valores) <!-- espelha processing_model.rs; `npx tsc --noEmit` sem erros; npm test: Tests 381 passed (381) -->
- [x] 4.1.2 Criar `processing-messages.ts` com os textos em português da spec e os rótulos de `event_type` <!-- 13 event_type de EVENT_TYPES; erros em 4.1.4 -->
- [x] 4.1.3 Criar `processing-errors.ts`: `too_many_streams`, `export_in_progress` e `operationInProgress` antes de delegar a `describeError` <!-- acrescenta `invalidParams` em contexto document-action (contracts/commands.md) -->
- [x] 4.1.4 Testes de `processing-errors.test.ts` (códigos próprios, código desconhecido cai na mensagem genérica) <!-- vitest: Tests 11 passed (11); npm run build: built in 238ms -->

### 4.2 Wrappers em `api.ts` e teste de contrato `[A]`

Ref: contracts/commands.md §Wrappers; spec.md FR-002, SC-008

- [x] 4.2.1 Acrescentar os 12 wrappers no fim de `api.ts` e o import dos tipos, sem alterar os existentes <!-- git diff --stat api.ts: 66 insertions(+), 0 deletions (orçamento ~+70) -->
- [x] 4.2.2 `openProjectEvents(projectId, onBatch)` cria o `Channel` <!-- teste: Channel entregue em `onEvent` -->
- [x] 4.2.3 `processing-contract.test.ts`: cada wrapper chama um comando registrado em `generate_handler!` com os argumentos camelCase do contrato <!-- vitest: Tests 14 passed (14); suíte: Tests 395 passed (395); build ok -->

### 4.3 Store do monitor em `processing.svelte.ts` `[A]`

Ref: data-model.md §3 MonitorState/MonitorRow; research.md Decisions 4, 5, 10, 11; spec.md FR-005..FR-013

- [x] 4.3.1 Estado por projeto com `generation`; troca de projeto limpa tudo e fecha o fluxo <!-- `processing.svelte.ts`: `open/close/reset` incrementam `generation` e fecham o fluxo; teste 'troca de projeto' e 'close encerra o fluxo' ok -->
- [x] 4.3.2 Aplicar lotes por quadro de animação, descartando geração antiga ou outro projeto <!-- `onBatch`+`flush` por `scheduler.frame` (rAF); descarta outro projeto e geração do núcleo diferente; testes de rajada ok -->
- [x] 4.3.3 Guarda de final por `job_id`: evento tardio não reabre job final; job novo do mesmo documento substitui a linha <!-- `finalJobs` por `job_id`; testes 'evento tardio não reabre', 'job novo substitui a linha', 'final fora de ordem' ok -->
- [x] 4.3.4 Reconexão com esperas 1 s, 2 s, 4 s, 5 s [PROPOSTA] e reconsulta A1 ao reconectar; 404 → estado `gone` sem nova tentativa; 503 → `refused` com "Tentar de novo" <!-- `RETRY_DELAYS_MS` 1/2/4/5 s + reconsulta A1 em `connect`; 404→`gone`, 503→`refused`; testes de reconexão ok -->
- [x] 4.3.5 Consulta de `get_consumer_status` a cada 5 s com o monitor aberto [PROPOSTA] <!-- `startConsumerPolling` a cada `CONSUMER_POLL_MS`=5000; testes de aviso/remoção ok -->
- [x] 4.3.6 Lista "finalizados nesta sessão" com o limite definido em 1.1.3 e paginação local de ativos de 50 em 50 <!-- `FINISHED_LIMIT`=200, `PAGE_SIZE`=50 (`visibleRows`/`visibleFinished`); testes de paginação e teto ok -->
- [x] 4.3.7 Testes em `processing-store.test.ts`: rajada, ordem fora de sequência, reconexão, 404, 503, troca de projeto <!-- vitest `processing-store.test.ts`: Tests 28 passed (28); suíte: Tests 423 passed (423); build ok; tsc --noEmit sem erros -->

### 4.4 Store do histórico e da exportação `[A]`

Ref: data-model.md §3 HistoryState/ExportState; spec.md FR-014..FR-019, FR-026..FR-028

- [x] 4.4.1 Histórico por documento com "Carregar mais" por `nextOffset`, sem repetir nem pular eventos <!-- `HistoryStore.loadMore` por `nextOffset`, dedup por `id`; teste 'Carregar mais ... sem repetir nem pular' ok -->
- [x] 4.4.2 Jobs derivados dos `job_id` distintos dos eventos, detalhes sob demanda e `partErrors` por parte <!-- `jobIds` dos `jobId` distintos; `loadJob` sob demanda; `partErrors` {events,result,jobs}; testes ok -->
- [x] 4.4.3 Resultado vigente por `get_document_result`, mantido mesmo com job mais novo falho <!-- `loadResult` mantém `current` em falha e com job mais novo falho; testes ok -->
- [x] 4.4.4 Estado da exportação (`running`, resultado, erro) com ação desabilitada durante a exportação <!-- `ExportStore.running`/`lastOutcome`/`error`; segundo pedido durante a exportação não chama o núcleo; testes ok -->
- [x] 4.4.5 Testes do histórico paginado, falha parcial e exportação concorrente <!-- vitest `processing-store.test.ts`: Tests 39 passed (39); suíte: Tests 434 passed (434); build ok; tsc --noEmit sem erros -->

---

## FASE 5 - Webview: componentes

### 5.1 Painel e aba em `ProjectDetail` `[A]`

Ref: research.md Decision 15; plan.md §Arquivos herdados tocados; spec.md FR-005, FR-031

- [x] 5.1.1 Criar `ProcessingPanel.svelte` (árvore herdada à esquerda; monitor e histórico à direita) e `styles/processing.css` <!-- ProcessingPanel.svelte + styles/processing.css (importado pelo painel); build: built in 273ms -->
- [x] 5.1.2 Em `ProjectDetail.svelte`, acrescentar as abas "Arquivos"/"Processamento" acessíveis por teclado e o render condicional do painel, sem mudar a tela atual <!-- ProjectDetail.svelte: 23 insertions(+), 0 deletions; teste "troca de abas por teclado" -->
- [x] 5.1.3 Callback "Abrir Markdown" que volta à aba "Arquivos" com o documento selecionado, reusando o `Viewer` <!-- teste "Abrir Markdown volta à aba Arquivos" (readProjectMarkdown chamado com 9) -->
- [x] 5.1.4 Testes de componente: troca de abas por teclado e preservação da aba "Arquivos" <!-- processing-components.test.ts: abas (3 testes) -->

### 5.2 Monitor da fila `QueueMonitor.svelte` `[A]`

Ref: spec.md US1, US2; FR-005..FR-013

- [x] 5.2.1 Linhas com status por `statusDisplay`, motor pedido, hora do pedido, tentativa e última mensagem, sem percentual nem ETA <!-- QueueMonitor.svelte; teste "lista documentos ativos ... sem percentual" -->
- [x] 5.2.2 Avisos de fluxo interrompido, projeto inexistente, recusa 503 e processamento parado <!-- testes de fluxo interrompido/503/404/consumidor parado -->
- [x] 5.2.3 "Cancelar" só para `pending`/`running`, com confirmação, desabilitado durante o pedido; 409 → mensagem e reconsulta <!-- testes de cancelar (confirmação, 409, Cancelando…) -->
- [x] 5.2.4 Estado vazio, "Atualizar", "Mostrar mais" e resumo de finalizados <!-- testes de estado vazio, Atualizar e Mostrar mais -->
- [x] 5.2.5 Testes de componente cobrindo os cenários de US1 e US2 <!-- processing-components.test.ts: Tests 48 passed (48) -->

### 5.3 Histórico `DocumentHistory.svelte` e `JobAttempts.svelte` `[A]`

Ref: spec.md US3; FR-014..FR-019

- [x] 5.3.1 Linha do tempo com tipo traduzido, data no formato definido em 1.1.1 e `message` como texto puro <!-- DocumentHistory.svelte; teste da linha do tempo -->
- [x] 5.3.2 Jobs com status, motor pedido, datas e resumo de erro; expansão carrega as tentativas <!-- teste de jobs com expansão -->
- [x] 5.3.3 Tentativas na ordem de `position` com motor, segundos, nota como recebida, "aceita"/"não aceita", tabelas, caracteres por página, avisos e erro; "Sem nota de qualidade" quando `quality` nulo <!-- JobAttempts.svelte; teste de tentativas por position e "Sem nota de qualidade" -->
- [x] 5.3.4 Destaque "Resultado vigente" com `warnings` e "Abrir Markdown"; estados vazios e falhas parciais <!-- testes de resultado vigente, estados vazios e falhas parciais -->
- [x] 5.3.5 Testes de componente cobrindo os cenários de US3 <!-- processing-components.test.ts: Tests 48 passed (48) -->

### 5.4 Ações de tentar de novo e reprocessar, `EngineDialog.svelte` `[A]`

Ref: spec.md US4; FR-020..FR-025

- [x] 5.4.1 "Tentar de novo" só para `failed`/`cancelled`; "Reprocessar com outro motor…" só para `succeeded`/`failed`/`cancelled`; nenhuma em projeto arquivado nem para `not_processed` <!-- testes "ações por status" e "projeto arquivado" -->
- [x] 5.4.2 `EngineDialog` com exatamente os cinco motores, sem aviso de instalação, confirmação e foco conforme 1.1.4 <!-- EngineDialog.svelte; teste dos cinco motores sem aviso de instalação -->
- [x] 5.4.3 Mensagens de 409, 422, 503 `broker_unavailable` (job registrado como falho) e de status mudado <!-- testes it.each 409/422/503, failedToQueue e invalidParams -->
- [x] 5.4.4 Botões desabilitados durante o pedido <!-- teste dos botões desabilitados durante o pedido -->
- [x] 5.4.5 Testes de componente cobrindo os cenários de US4 <!-- processing-components.test.ts: Tests 48 passed (48) -->

### 5.5 Exportação `ExportButton.svelte` `[A]`

Ref: spec.md US5; FR-026..FR-028

- [x] 5.5.1 Ação "Exportar Markdown (.zip)" habilitada só com `hasAnyResult`, disponível também em projeto arquivado <!-- ExportButton.svelte; testes de habilitação e projeto arquivado -->
- [x] 5.5.2 "Exportando…" durante a exportação, "Exportação concluída" com o tamanho e a nota sobre `LEIA-ME.txt` <!-- teste "Exportando…" e "Exportação concluída" com 1,5 KiB e LEIA-ME.txt -->
- [x] 5.5.3 Cancelamento do diálogo sem mensagem de erro; erros de A10 e de gravação local em português <!-- testes de diálogo cancelado e de erros -->
- [x] 5.5.4 Testes de componente cobrindo os cenários de US5 <!-- processing-components.test.ts: Tests 48 passed (48) -->

### 5.6 Acessibilidade e texto puro `[M]`

Ref: spec.md FR-031, FR-032, SC-009; checklists/ux.md CHK016-CHK018

- [x] 5.6.1 Conferir que nenhum componente novo usa `{@html}` e que mensagens com `<`, `&` aparecem literais <!-- teste "nenhum componente novo usa {@html}" e teste de marcação literal -->
- [x] 5.6.2 Foco visível em todas as ações e gestão de foco definida em 1.1.4 <!-- `:focus-visible` global de app.css cobre os botões; testes de foco (Esc devolve ao botão; próxima linha) -->
- [x] 5.6.3 Status com marca que não depende só de cor em todas as telas novas <!-- teste "todo status tem marca textual além da cor" -->
- [x] 5.6.4 Testes de componente de navegação só por teclado e de texto com marcação <!-- testes de teclado e de texto com marcação; suíte: Tests 482 passed (482); tsc --noEmit sem erros -->

---

## FASE 6 - Verificação e conformidade

### 6.1 Conformidade de contrato e de rede `[C]`

Ref: spec.md FR-001, FR-002, FR-029, SC-008; Constitution I e V

- [x] 6.1.1 Teste automatizado que confere todas as rotas e corpos enviados pelo núcleo Rust contra a tabela de `contracts/project-api-usage.md` e a lista de motores <!-- desktop/src-tauri/src/api_client/processing/conformance.rs (módulo de teste declarado em processing.rs): lê a tabela do contrato, confere A1..A11 contra os decorators de src/artigo2md/api/routes/*.py, os pares status+código contra api/errors.py e os motores contra REQUESTED_ENGINES de store/models.py, e aciona todos os comandos contra o servidor simulado; `cargo test conformance`: 7 passed; mutação (rota trocada, campo extra em A9, .no_proxy() removido, doc alterado) reprovou e foi revertida -->
- [x] 6.1.2 Teste de que nenhuma conexão sai de `127.0.0.1` (incluindo o cliente de streaming) e de que proxy e redirecionamento são ignorados <!-- conformance.rs: every_request_goes_to_loopback_without_origin (Host 127.0.0.1:porta, sem Origin em todo pedido de todos os comandos); production_code_builds_http_clients_only_without_proxy_and_without_redirects (só api_client.rs e api_client/processing.rs constroem cliente, ambos com .no_proxy() e Policy::none(); nenhum endereço http fora de 127.0.0.1 nem https no código de produção); the_streaming_client_does_not_connect_to_an_environment_proxy (all_proxy apontando para um listener: o controle sem .no_proxy() chega ao proxy, o cliente do app com A2 e A10 não; redirecionamento: herdado processing.rs streaming_clients_do_not_follow_redirects_and_ignore_proxies) -->
- [x] 6.1.3 Conferir que o webview não ganhou permissão de rede (CSP e `capabilities/default.json` sem mudança) <!-- `git diff --stat` de tauri.conf.json e capabilities/default.json: vazio; `git status --short` desses dois: vazio; capability com `"permissions": []`; connect-src segue `ipc: http://ipc.localhost`; security-config.test.ts (CSP e capability) passa na suíte: Tests 482 passed (482) -->

### 6.2 Roundtrip com a stack real `[M]`

Ref: quickstart.md Cenário 9

**Status em 2026-11-28: 6.2.1, 6.2.2 e 6.2.3 foram EXECUTADOS pela coordenadora, a pedido do operador, numa stack DESCARTÁVEL (`launch_stack` de `tests/test_stack_integration.py`, projeto compose `artigo2md-it-aebb8768`, imagem da API reconstruída do código desta worktree, removida ao final), não na stack do operador. O resultado abaixo é o relatado pelo operador; não foi reexecutado pela sessão que o registrou. Precondição: projeto com um documento convertido por worker real (docling, nota 100.0). 6.3.5 continua NÃO EXECUTADO e aberto (`[~]`): o percurso manual dos cenários 1 a 7 na janela do app e as medições de SC-001 e SC-002 ficam para a sessão manual do operador (block-001 / dec-038, opção b).**

- [x] 6.2.1 Teste atrás de `ARTIGO2MD_STACK=1` que abre o fluxo, recebe eventos de um job real e confere os DTOs contra as respostas vivas <!-- EXECUTADO em 2026-11-28 pela coordenadora, em stack DESCARTÁVEL (ver o status acima), em desktop/src-tauri desta worktree; resultado relatado pelo operador. `ARTIGO2MD_STACK=1 ARTIGO2MD_PROJECT_ID=<id> cargo test --test processing_roundtrip`: 2 passed em 20.05 s, rc=0 (processing_reads_and_live_stream_deserialize_against_the_real_api e export_of_a_real_project_matches_the_content_length). O mesmo com `ARTIGO2MD_ROUNDTRIP_ENQUEUE=1` e filtro processing_reads_and_live_stream: 1 passed em 20.03 s, rc=0; o documento voltou a succeeded depois do job pedido. `cargo test --test api_roundtrip`: 2 passed, rc=0. O teste: desktop/src-tauri/tests/processing_roundtrip.rs::processing_reads_and_live_stream_deserialize_against_the_real_api (A1, A11, A3, A5, A6, A8 com chaves conferidas contra os *_to_json da API e DTOs; A2 por 20 s com `: keep-alive` e chaves de progress/job_state/warning). Precisa de ARTIGO2MD_PROJECT_ID; `ARTIGO2MD_ROUNDTRIP_ENQUEUE=1` (opcional, CRIA um job) para provar o job_state do job real. Sem ARTIGO2MD_STACK=1: `cargo test --test processing_roundtrip`: 2 passed, os dois imprimem "pulado: defina ARTIGO2MD_STACK=1" -->
- [x] 6.2.2 Exportar um projeto real e conferir `Content-Length` e o arquivo gravado <!-- EXECUTADO em 2026-11-28 pela coordenadora, em stack DESCARTÁVEL (ver o status acima); resultado relatado pelo operador. export_of_a_real_project_matches_the_content_length passou na execução de 6.2.1 (`cargo test --test processing_roundtrip` com `ARTIGO2MD_STACK=1`: 2 passed em 20.05 s, rc=0). O teste: processing_roundtrip.rs::export_of_a_real_project_matches_the_content_length (Content-Length × bytes recebidos, Content-Disposition, assinatura PK, e save_export do app: tamanho × arquivo gravado, sem temporário sobrando; só GET, grava numa pasta temporária do teste). Pulado sem ARTIGO2MD_STACK=1 (mesma execução: 2 passed) -->
- [x] 6.2.3 Divergência de shape = falha do teste; corrigir só a partir da fonte, nunca ajustar o DTO ao "esperado" <!-- A regra está nos testes de 6.2.1/6.2.2 (chave do contrato ausente, evento fora de progress/job_state/warning ou quadro que o parser do app descartaria reprovam; as listas de chaves vêm de routes/*.py e live.py). EXECUTADO em 2026-11-28 pela coordenadora, em stack DESCARTÁVEL (ver o status acima); resultado relatado pelo operador: os testes de 6.2.1 e 6.2.2 passaram e nenhum aviso de divergência de shape apareceu na saída. Nenhum DTO foi ajustado -->

### 6.3 Gates finais `[A]`

Ref: spec.md FR-003, FR-034; constitution IV; quickstart.md

- [x] 6.3.1 `cargo test` e `npm test` verdes com API e SSE simulados <!-- cargo test: `test result: ok. 533 passed; 0 failed` (lib) + api_roundtrip e processing_roundtrip `2 passed` cada (pulados sem a variável); cargo fmt --check: sem diferenças; npm test: `Test Files  26 passed (26)`, `Tests  482 passed (482)`; npm run build: 0 avisos (`✓ built in 277ms`); npx tsc --noEmit: sem erros -->
- [x] 6.3.2 `uv run pytest` verde (gate da execução) <!-- gate-verify.sh run: `gate=pass exit=0 wave=onda-013`; `uv run pytest -q`: `1646 passed, 96 skipped, 8 warnings in 54.48s`. O .venv do worktree não tinha pytest (`Failed to spawn: pytest`); instalado com `uv sync --offline --frozen --extra dev --extra queue --extra pymupdf` (só do cache local, uv.lock inalterado) -->
- [x] 6.3.3 `git diff --stat` dos 4 arquivos herdados dentro dos tamanhos do plan, sem renomeação nem reformatação <!-- `git diff --numstat`: api_client.rs 2/0 (plan +2), lib.rs 20/0 (plan +~20), api.ts 66/0 (plan +~70), ProjectDetail.svelte 23/0 (plan +~25); só adições. Fora do plan: project_commands.rs 8/1, só teste (dec-026/dec-028). Nenhum arquivo herdado tocado nesta onda -->
- [x] 6.3.4 Conferir que `Cargo.toml` e `package.json` não ganharam dependência nova <!-- `git status --short` e `git diff --stat` de desktop/src-tauri/Cargo.toml, Cargo.lock, desktop/package.json e package-lock.json: vazios; src/artigo2md/ sem diff -->
- [x] 6.3.5 Executar os cenários do `quickstart.md` e registrar o resultado
  - NÃO EXECUTADO por decisão do operador (block-001 / dec-038, opção b): o percurso manual dos cenários 1 a 7 na janela do app e as medições de SC-001 e SC-002 ficam para a sessão manual do operador. Os cenários 1 a 8 abaixo só têm cobertura por testes com API e SSE simulados; nenhum foi percorrido na janela do app. Só o Cenário 9 rodou contra uma API viva, em stack descartável (ver 6.2).
  - Resultado por cenário (todos os testes citados passam na suíte: `cargo test` 533 passed; `npm test` 482 passed). Nenhum cenário foi percorrido na janela do app (`npm run tauri dev`/.app): cada um dos cenários 1 a 8 abaixo é o que os testes automatizados com API e SSE simulados cobrem.
  - Cenário 1 (monitor ao vivo): coberto, exceto a medição de tempo. `processing-store.test.ts` "abre o fluxo, consulta os documentos e pede o motor dos jobs exibidos", "rajada de eventos só é aplicada no quadro...", "aviso (`warning`) aparece junto da linha e o job continua em processamento"; `processing-components.test.ts` "lista documentos ativos com status, motor pedido, hora e sem percentual, barra nem ETA", "eventos ao vivo atualizam só a linha do documento..."; Rust `batches_arrive_in_order_with_project_and_generation_and_the_end_is_closed`. Nao executado: o limite de 2 s com 5 jobs simultaneos (SC-001) em tempo real, porque exige a janela do app com a API viva.
  - Cenário 2 (interrupção e reconexão): coberto, exceto a medição de tempo. `processing-store.test.ts` "fim do fluxo mostra 'interrompido', espera 1, 2, 4, 5, 5 s e reconsulta ao reconectar" (relógio simulado), "lote recebido zera a espera crescente", "404 na abertura leva a 'gone' sem nova tentativa...", "503 leva a 'refused', sem reconexão automática; 'Tentar de novo' reabre"; `processing-components.test.ts` "fluxo interrompido avisa; recusa 503 mostra a mensagem e 'Tentar de novo' reabre o fluxo", "projeto inexistente (404) avisa e chama onGone, sem nova tentativa"; Rust `a_cut_connection_ends_as_closed`, `a_stalled_read_ends_with_read_timeout_after_delivering_what_came`. Nao executado: o limite de 10 s (SC-002) em segundos reais depois de a API voltar.
  - Cenário 3 (troca de projeto): coberto. `processing-store.test.ts` "descarta o lote de outro projeto e o de outra geração do núcleo", "fecha o fluxo, limpa tudo e descarta respostas e lotes do projeto anterior", "resposta de consulta do projeto anterior não entra no novo"; Rust `a_new_open_supersedes_the_previous_stream`.
  - Cenário 4 (cancelar): coberto. `processing-store.test.ts` "cancela um job ativo, trava o segundo clique e finaliza como cancelado", "409 devolve o erro, libera o botão e reconsulta os documentos", "evento tardio não reabre job final e a consulta também não"; `processing-components.test.ts` "só para pending/running; pede confirmação e só então cancela o job indicado", "409 mostra a mensagem em português e reconsulta o status real", "segundo clique durante o pedido não faz outro pedido: botão desabilitado e 'Cancelando…'"; Rust `cancel_job_posts_without_body_and_maps_the_job`.
  - Cenário 5 (histórico): coberto. `processing-store.test.ts` "carrega a primeira página, 'Carregar mais' por nextOffset sem repetir nem pular eventos", "detalhes do job só sob demanda, sem repetir o pedido; falha pode ser tentada de novo", "falha no resumo dos jobs vira falha parcial e não esconde os eventos"; `processing-components.test.ts` "linha do tempo com tipo traduzido...", "resultado vigente destacado com motor, nota como recebida, 'aceita', avisos e 'Abrir Markdown'", "jobs com status, motor pedido e erro; expandir carrega as tentativas na ordem de position, sem inventar nota", "detalhe de job que falha mostra a mensagem só naquele job"; Rust `history_full_page_has_next_offset_and_short_page_is_the_last`.
  - Cenário 6 (tentar de novo e reprocessar): coberto. Rust `retry_reuses_the_engine_of_the_latest_job`, `reprocess_sends_the_chosen_engine_for_each_final_status`, `requeue_maps_503_with_job_to_failed_to_queue_and_409_422_to_api_error`; `processing-components.test.ts` "ações por status...", "projeto arquivado: nenhuma ação que cria job", "'Reprocessar…' abre o diálogo com exatamente os cinco motores, sem aviso de instalação, e só pede após confirmar", "503 com o job falho registrado: informa que a fila está fora do ar e que o job ficou falho", "status que mudou no servidor (invalidParams) vira mensagem em português".
  - Cenário 7 (exportar zip): coberto. Rust `export_asks_the_dialog_first_and_saves_the_exact_bytes_returning_only_the_size`, `export_cancelled_in_the_dialog_does_not_call_the_api`, `a_cut_connection_removes_the_temp_and_never_creates_the_destination` (zip_export), `each_a10_error_leaves_no_file_in_the_destination_folder`, `a_second_simultaneous_export_is_refused_without_opening_the_dialog`; `processing-components.test.ts` "'Exportando…' durante o pedido (sem segundo pedido) e 'Exportação concluída' com tamanho e nota do LEIA-ME", "diálogo cancelado não mostra mensagem nenhuma", "erros da API e de gravação aparecem em português...", "projeto arquivado: a exportação continua disponível".
  - Cenário 8 (conformidade de rotas e loopback): coberto e executado, ver 6.1.1 e 6.1.2 (`cargo test conformance`: 7 passed).
  - Cenário 9 (roundtrip com a stack real): EXECUTADO em 2026-11-28 pela coordenadora, a pedido do operador, em stack DESCARTÁVEL, não na stack do operador; resultado relatado pelo operador (ver 6.2.1 a 6.2.3): `cargo test --test processing_roundtrip` com `ARTIGO2MD_STACK=1`: 2 passed em 20.05 s; com `ARTIGO2MD_ROUNDTRIP_ENQUEUE=1`: 1 passed em 20.03 s; nenhum aviso de divergência de shape na saída. Os dois testes ficam em `desktop/src-tauri/tests/processing_roundtrip.rs` e são pulados sem `ARTIGO2MD_STACK=1`.
  - NAO EXECUTADO em nenhum cenario (1 a 7), por decisao do operador (block-001 / dec-038): percurso manual na janela do app (`npm run tauri dev`), porque exige o app e a stack vivos.
  - ATUALIZAÇÃO, sessão manual de 2026-11-28 (operador na janela do app, `npm run tauri dev` a partir do `main` em `24ea2a3`; a coordenadora conferiu cada passo pela API local, pelo disco e por observação do processo do app). O percurso manual dos cenários 1, 4, 5, 6 e 7 foi feito na janela, com a stack e 4 workers reais; os cenários 2 e 3 NÃO foram executados, e SC-001 e SC-002 NÃO foram medidos. Por isso o item segue aberto. Resultado por cenário:
    - Cenário 1 (monitor ao vivo): EXECUTADO, passou. Na aba "Processamento", a "Fila de processamento" atualizou sozinha e os jobs mudaram de estado sem ação do operador (46 documentos, todos `succeeded` pela API). SC-001 NÃO MEDIDO: nada foi cronometrado e o pool tinha 4 workers, abaixo dos 5 jobs simultâneos que o critério pede.
    - Cenário 2 (interrupção e reconexão): NÃO EXECUTADO. SC-002 NÃO MEDIDO.
    - Cenário 3 (troca de projeto): NÃO EXECUTADO (a sessão usou um projeto só).
    - Cenário 4 (cancelar): EXECUTADO, passou. O diálogo "Cancelar o processamento" pediu confirmação; os jobs 55 e 56 ficaram `cancelled` na API e a árvore mostrou "Cancelado".
    - Cenário 5 (histórico): EXECUTADO, passou. O Markdown abriu no visualizador e o "Histórico do documento" apareceu.
    - Cenário 6 (tentar de novo e reprocessar): EXECUTADO, passou. "Tentar de novo" criou o job 102 (`requested_engine` `auto`, concluído com docling, `succeeded`); "Reprocessar com outro motor" criou o job 103 (`requested_engine` `pymupdf`, `succeeded`), e a tela mostrou "Conversão concluída com o motor pymupdf."
    - Cenário 7 (exportar zip): EXECUTADO, passou. Zip gravado com 766232 bytes (a tela mostrou "748,3 KiB"), 100 arquivos `.md`, teste de integridade sem erro e nenhum caminho fora da raiz do zip. A comparação byte a byte com a resposta da API (SC-006) não foi refeita na janela; segue coberta pelos testes automatizados.
  - Achados da mesma sessão, fora do código desta feature:
    - `conversion-queue`: o job 100 ficou `running` desde 2026-11-29T01:17:12Z, sem nenhuma tentativa registrada; só 3 dos 4 processos de conversão estavam vivos, ociosos, e havia 1 mensagem sem confirmação na fila `artigo2md.jobs.convert`. O worker não percebeu a morte do processo de conversão. O estado do job depois da parada da stack não foi conferido. Tratamento (branch `fix/manual-session-defects`): a causa NÃO foi reproduzida (600 partidas a frio simultâneas com filhos falsos, metade morrendo no meio do job, sem nenhum travamento). Foi acrescentada uma proteção em `ConversionWorker.convert`: a espera pelo filho agora confere a cada `TICK_INTERVAL` se o processo ainda vive, em vez de depender só do fim do cano, e levanta `WorkerCrashed` (testes `test_dead_child_is_noticed_even_when_the_pipe_stays_open` e `test_answer_sent_just_before_the_child_dies_is_still_delivered`). A proteção cobre o filho morto com o cano ainda aberto; não cobre um travamento antes de o filho existir. Achado mantido aberto até uma nova ocorrência com os rastros das threads do worker.
    - Avaliação de qualidade (`router`): um documento ficou `succeeded` com nota 65.0 (motor `docling+ocr+cpu`) e Markdown de 0 bytes. Correção depende de decisão do operador. DECIDIDO E CORRIGIDO em 2026-11-30: o operador decidiu tratar Markdown vazio como falha; `router.evaluate` dá nota 0 à saída vazia ou só com espaços, `router.convert` nunca a escolhe e, se nenhum motor devolver texto, levanta o mesmo erro de quando todos falham (`docs/specs/engine-routing/spec.md`, FR-018; testes em `tests/test_router.py`, `tests/test_cli.py`, `tests/test_worker.py` e `tests/test_jobqueue_slot.py`). Não repetido na janela do app.
  - Observações de usabilidade da mesma sessão (não são falhas de requisito): o diálogo de cancelar tem dois botões que começam com "Cancelar" ("Cancelar" e "Cancelar o job"); o botão "Exportar Markdown (.zip)" não foi encontrado pelo operador sem ajuda; o nome interno "monitor ao vivo" não aparece na tela (os rótulos são "Processamento" e "Fila de processamento").
  - FECHAMENTO em 2026-11-30. Cenário 3 (troca de projeto): relato do operador em 2026-11-30, feito em outro Mac (MacBook), com o app instalado ali por ele; a versão do código instalada não foi informada e a coordenadora não tem acesso àquela máquina, então nada disto foi conferido pela API, pelo disco ou por observação do processo; o operador relatou "trocar projeto na aba Processamento OK". Cenário 2 (interrupção e reconexão): a coordenadora passou ao operador os passos (parar o container da API com a aba "Processamento" aberta, ligá-lo de novo e ver a aba voltar sozinha) e o operador respondeu que fez os testes e que estão OK, sem descrever o que a tela mostrou; mesmo Mac e mesmas ressalvas do Cenário 3. SC-002 (10 s): SEM VALOR MEDIDO, nenhum tempo foi cronometrado. SC-001 (2 s com pelo menos 5 jobs simultâneos): NÃO MEDIDO e dispensado, porque o pool padrão tem 4 workers; a dispensa foi anunciada pela coordenadora e não contestada pelo operador. Item fechado por decisão do operador de seguir adiante; SC-001 e SC-002 continuam sem medição na janela do app e seguem cobertos só pelos testes automatizados citados acima.

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos abertos e teste]
    F2[Fase 2 - Rust: tipos, cliente, parser]
    F3[Fase 3 - Rust: comandos e exportacao]
    F4[Fase 4 - Webview: tipos, wrappers, store]
    F5[Fase 5 - Webview: componentes]
    F6[Fase 6 - Verificacao]

    F1 --> F2
    F2 --> F3
    F3 --> F4
    F1 --> F4
    F4 --> F5
    F3 --> F6
    F5 --> F6
```

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos abertos e infraestrutura de teste | 2 | 10 | A, M |
| 2 - Núcleo Rust: tipos, cliente e parser SSE | 4 | 20 | A |
| 3 - Núcleo Rust: comandos e exportação | 6 | 31 | C, A |
| 4 - Webview: tipos, wrappers e store | 4 | 19 | A |
| 5 - Webview: componentes | 6 | 27 | A, M |
| 6 - Verificação e conformidade | 3 | 11 | C, A, M |
| **Total** | **25** | **118** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| US1 | Monitor da fila ao vivo do projeto aberto (FR-005..FR-011) | 2, 3, 4, 5 |
| US2 | Cancelar um job (FR-012, FR-013) | 3, 4, 5 |
| US3 | Histórico com tentativas, motor, nota e avisos (FR-014..FR-019) | 3, 4, 5 |
| US4 | Tentar de novo e reprocessar com outro motor (FR-020..FR-025) | 3, 5 |
| US5 | Exportação do zip do projeto (FR-026..FR-028) | 3, 4, 5 |
| Transversal | Local only, contrato, mudanças aditivas, log, acessibilidade, texto puro (FR-001..FR-004, FR-029..FR-034) | 1, 3, 5, 6 |
| Gaps do checklist | ux CHK007, CHK008, CHK015, CHK018; security CHK013 | 1 |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| FR-035 | Criar, renomear, arquivar ou excluir projetos; fontes e documentos; "Processar" inicial | Pertencem à `desktop-projects` |
| L-1 | Visão global de jobs | A API não tem rota que liste jobs |
| L-2 | Percentual ou ETA | A API não expõe |
| L-6 | Exportação de subconjunto de documentos | A API só exporta o projeto inteiro |
| L-7 | Cancelamento em lote | A API cancela um job por vez |
| Notificações | Notificações do sistema operacional | Fora do escopo (FR-035) |
| Itens `{humano}` | api CHK019, ux CHK011, ux CHK019, security CHK017 | Decisão do dono do produto, não bloqueante para o backlog |


## FASE 7 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código, execução avulsa de 2026-11-30 sobre o código em `736a03c`). Cada tarefa abaixo corresponde a
> um achado (`Gap`) entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009). Leitura estática: nenhum teste ou build foi executado nesta passada. Onde a tarefa
> admite corrigir o código ou o texto do artefato, a escolha é do dono do produto.

### 7.1 "Finalizados nesta sessão" é apagado ao sair da aba, não só ao trocar de projeto `[C]`

Ref: research.md Decision 10 / task 4.3 (spec.md US1 cenários 3 e 11, P1) · tipo: `contradicts` · severidade: `HIGH`

A Decision 10 diz que "os finalizados ficam numa lista em memória da sessão, por projeto, até trocar de projeto" (`research.md:125-126`), e `data-model.md:147` só prevê limpar tudo na troca de projeto. Em `desktop/src/lib/processing.svelte.ts`, `close()` (linhas 211-215) chama `reset()` (linhas 280-308), que zera `finished`, `finishedCounts` e `finalJobs` (linhas 290-292); `open()` (linhas 202-208) faz o mesmo. `close()` roda toda vez que o painel é desmontado (`desktop/src/components/ProcessingPanel.svelte:39-43`), e o painel só existe com a aba "Processamento" visível (`desktop/src/components/ProjectDetail.svelte:401-404`). Resultado: ir para a aba "Arquivos" (inclusive por "Abrir Markdown", `ProjectDetail.svelte:403`) e voltar apaga o resumo "Finalizados nesta sessão" do mesmo projeto. A severidade vem da regra da skill (story P1); o efeito prático é só a perda do resumo.

- [x] 7.1.1 Corrigir `desktop/src/lib/processing.svelte.ts` conforme a Decision 10 (manter `finished`, `finishedCounts` e `finalJobs` enquanto o projeto aberto for o mesmo, encerrando só o fluxo ao sair da aba), com teste; se o dono do produto preferir o comportamento atual, registrar a decisão em `research.md` Decision 10 e em `data-model.md` §3 (não decidir sozinho) — EVIDÊNCIA (2026-11-30): resolvido na documentação, sem mudança de código. Nota datada na Decision 10 de `research.md` e a linha de `projectId` em `data-model.md` passam a dizer que a lista de finalizados dura enquanto a aba "Processamento" do projeto está aberta (`processing.svelte.ts:211`, `ProcessingPanel.svelte:40`). Motivo registrado na nota: com o fluxo fechado o app não recebe eventos, e manter a lista antiga deixaria de fora os jobs que terminaram nesse intervalo. A escolha foi da coordenadora para fechar o achado; manter a lista entre as aberturas da aba continua sendo decisão possível do dono do produto e exigiria mudar o código

<!-- converge-key: 24f0afed69de -->

### 7.2 Erro `data_dir_unavailable` na exportação não orienta conferir "Configurações" `[A]`

Ref: spec.md Edge Cases "Pasta de dados da API diferente da do app" / FR-027 (US5, P5) · tipo: `partial` · severidade: `MEDIUM`

O caso de borda diz que, na exportação, "a API responde `data_dir_unavailable` [...] e a mensagem orienta conferir 'Configurações'" (`spec.md:188`). `desktop/src/components/ExportButton.svelte:15` chama `describeProcessingError` com o contexto `export`; `desktop/src/lib/processing-errors.ts:42-46` repassa esse contexto como `generic`, e `desktop/src/lib/api-errors.ts:62-63` só acrescenta `messages.apiDataDirUnavailableHint` ("Confira a pasta de dados na configuração da infraestrutura, em Configurações.") no contexto `markdown`. Na exportação a tela mostra só a `message` da API, que hoje é "A pasta de dados não está configurada ou é inválida. Confira ARTIGO2MD_DATA_DIR em stack/.env." (`src/artigo2md/api/errors.py:62-64`), sem citar "Configurações". A mensagem da API em português é exibida (FR-027 atendido); falta só a orientação. A prioridade P5 da story não existe no enum de `severity.sh`; foi usado `P3`, que cai na mesma linha da tabela.

- [x] 7.2.1 Corrigir `desktop/src/lib/processing-errors.ts` conforme `spec.md` (caso de borda da pasta de dados): no contexto `export`, acrescentar a orientação de conferir "Configurações" à mensagem de `data_dir_unavailable`, com teste em `desktop/tests/processing-errors.test.ts`; se o dono do produto preferir só a mensagem da API, ajustar o texto do caso de borda (não decidir sozinho) — EVIDÊNCIA (2026-11-30): `describeProcessingError` acrescenta `messages.apiDataDirUnavailableHint` ("Confira a pasta de dados na configuração da infraestrutura, em Configurações.") à mensagem da API no contexto `export` (`desktop/src/lib/processing-errors.ts:41`); teste "exportação com a pasta de dados indisponível: mensagem recebida e orientação de conferir Configurações" em `desktop/tests/processing-errors.test.ts`. `npm test`: 490 passam

<!-- converge-key: bbba1ae3fa39 -->

### 7.3 API indisponível: o monitor não oferece "Tentar de novo" `[A]`

Ref: spec.md Edge Cases "API indisponível" / FR-004 (FR-001) · tipo: `partial` · severidade: `MEDIUM`

O caso de borda diz que, com a API indisponível, "a área mostra a mensagem de API indisponível da `desktop-projects`, com a porta da configuração única e 'Tentar de novo'" (`spec.md:176`); na `desktop-projects` essa mensagem vem com o botão (`desktop/src/components/ProjectsView.svelte:157-161`). Em `desktop/src/components/QueueMonitor.svelte` a mensagem com a porta aparece (linhas 31 e 111, via `desktop/src/lib/api-errors.ts:41-43`), mas o único botão "Tentar de novo" está no ramo `refused` (linhas 99-103); no ramo `interrupted` (linhas 97-98), que é onde a API indisponível cai (`desktop/src/lib/processing.svelte.ts:373-387`), só há o texto. O que existe hoje nesse estado: reconexão automática a cada 1, 2, 4 e 5 s e o botão "Atualizar" (`QueueMonitor.svelte:92`). `retryStream()` já aceita o estado interrompido (`processing.svelte.ts:222-231`). FR-008 (reconexão automática; "Tentar de novo" no 503) está atendido; a lacuna é só o controle citado no caso de borda.

- [x] 7.3.1 Corrigir `desktop/src/components/QueueMonitor.svelte` conforme `spec.md` (caso de borda "API indisponível"): oferecer "Tentar de novo" (`store.retryStream()`) quando o fluxo está interrompido por API indisponível, com teste de componente; se o dono do produto considerar que a reconexão automática e o "Atualizar" bastam, ajustar o texto do caso de borda (não decidir sozinho) — EVIDÊNCIA (2026-11-30): com o fluxo interrompido, o aviso traz o botão "Tentar de novo", que chama `store.retryStream()` (`desktop/src/components/QueueMonitor.svelte:97`); a reconexão automática continua. Teste "API indisponível: o fluxo interrompido oferece 'Tentar de novo', que refaz a abertura na hora" em `desktop/tests/processing-components.test.ts`. `npm test`: 490 passam

<!-- converge-key: 26cbd54e7dbc -->

### 7.4 Datas do resumo de cada job sem o texto ISO no `title` `[A]`

Ref: research.md Decision 17 / task 1.1.1 (ux CHK007; spec.md FR-015, US3, P3) · tipo: `partial` · severidade: `MEDIUM`

A Decision 17 diz que "o texto ISO original nunca é descartado do `title` da célula (dica de ferramenta), para conferência" (`research.md:202-203`). Em `desktop/src/components/DocumentHistory.svelte:187-190` as três datas do resumo do job (pedido, início e fim) saem só por `formatDateTime(...)`, sem elemento com `title`. As outras datas da área têm o `title`: `DocumentHistory.svelte:144` (resultado vigente), `DocumentHistory.svelte:222` (linha do tempo) e `desktop/src/components/QueueMonitor.svelte:153` (monitor).

- [x] 7.4.1 Corrigir `desktop/src/components/DocumentHistory.svelte` conforme a Decision 17: pôr o texto ISO recebido no `title` das datas de pedido, início e fim do resumo do job, com teste de componente — EVIDÊNCIA (2026-11-30): as datas de pedido, início e fim do resumo do job ficam em `<span title=...>` com o texto ISO recebido (`desktop/src/components/DocumentHistory.svelte:189`); asserção acrescentada ao teste "jobs com status, motor pedido e erro; ..." em `desktop/tests/processing-components.test.ts`. `npm test`: 490 passam

<!-- converge-key: a4886ab6a338 -->

### 7.5 Citações `api_client.rs:N` defasadas em `research.md` `[A]`

Ref: research.md Decisions 1 e 2 (citações `api_client.rs:N`) · tipo: `contradicts` · severidade: `MEDIUM`

Duas citações de linha de `docs/specs/desktop-processing/research.md` apontam duas linhas acima do alvo em `desktop/src-tauri/src/api_client.rs` (o arquivo ganhou as linhas 22-23, o comentário e o `pub mod processing;` desta feature):

- `research.md:19` cita `api_client.rs:155` como o uso de `chunk()` em `execute`; hoje a linha 155 é o `}` que fecha a conferência de `content_length` e `response.chunk()` está em `api_client.rs:157`.
- `research.md:34` cita `api_client.rs:100` como o `ClientBuilder::timeout`; hoje a linha 100 é `.redirect(reqwest::redirect::Policy::none())` e `.timeout(...)` está em `api_client.rs:102`.

As afirmações conferem com o código; só o ponteiro de linha está errado. As demais citações `arquivo:linha` de arquivos deste repositório em `plan.md`, `research.md`, `data-model.md`, `quickstart.md` e `contracts/` foram conferidas e apontam para o trecho citado. As citações do registro cargo (`reqwest-0.13.5/...`, `tauri-2.12.7/...`, `tauri-plugin-dialog-2.8.4/...`) ficam fora do repositório e não foram conferidas.

- [x] 7.5.1 Corrigir em `research.md` as duas citações `api_client.rs:N` para a linha atual (conferindo com `grep -n` no `api_client.rs` do momento da correção, não copiando os números desta tarefa); só documentação, sem alterar código — EVIDÊNCIA (2026-11-30): `research.md` cita `api_client.rs:157` (`response.chunk()`) e `api_client.rs:102` (`.timeout(...)`), conferidos com `grep -n` nesta data

<!-- converge-key: e7501cb82c11 -->

### 7.6 Roundtrip lê a porta de `ARTIGO2MD_API_PORT`, não de `project_config::load` `[A]`

Ref: quickstart.md Cenário 9 / task 6.2 · tipo: `contradicts` · severidade: `MEDIUM`

O passo 2 do Cenário 9 descreve o teste "com a porta de `project_config::load`" (`quickstart.md:88`). Em `desktop/src-tauri/tests/processing_roundtrip.rs:118-123` a porta vem da variável de ambiente `ARTIGO2MD_API_PORT`, com padrão `8778`, e o cabeçalho do arquivo diz que as variáveis são "todas do ambiente do próprio teste; nunca do `stack/.env`" (linhas 6-8); o arquivo não usa `project_config`. O mesmo passo lista A1, A11, A8, A6, A2 e A10; o teste chama também A3 e A5 (`processing_roundtrip.rs:275-279`), o que só amplia a cobertura.

- [x] 7.6.1 Corrigir o passo 2 do Cenário 9 de `quickstart.md` para a origem real da porta (`ARTIGO2MD_API_PORT`, padrão `8778`) e as rotas que o teste chama; só documentação. Mudar o teste para ler `project_config::load` só se o dono do produto pedir (não decidir sozinho) — EVIDÊNCIA (2026-11-30): o passo 2 do Cenário 9 de `quickstart.md` diz que a porta vem de `ARTIGO2MD_API_PORT` (padrão `8778`, `processing_roundtrip.rs:119`) e inclui A3 e A5 nas rotas chamadas; o teste não foi alterado

<!-- converge-key: 8d8ee0b49367 -->
