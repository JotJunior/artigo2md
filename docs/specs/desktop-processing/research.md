# Research: desktop-processing

**Feature**: `desktop-processing` | **Date**: 2026-11-28 | **Spec**: [spec.md](./spec.md)

> Regra de veracidade (Constitution V): fatos sobre a project-api citam o código (`src/artigo2md/api/`,
> `src/artigo2md/store/models.py`) ou os contratos publicados (`docs/specs/project-api/contracts/`). Fatos sobre
> crates citam o código-fonte do registro cargo local (`~/.cargo/registry/src/index.crates.io-*/`), na versão
> travada em `desktop/src-tauri/Cargo.toml`. Valores de projeto escolhidos aqui (tempos, tetos, intervalos) são
> marcados **[PROPOSTA]** e não descrevem nada da API.

Não há `NEEDS CLARIFICATION` no Technical Context. Nenhum eixo estrutural é decidido por este plano: linguagem,
stack, arquitetura (webview → núcleo Rust → API em loopback), ausência de persistência própria e plataforma-alvo
(macOS) são herdados de `desktop-shell`/`desktop-projects` (fonte: `docs/specs/desktop-projects/plan.md`;
`desktop/src-tauri/Cargo.toml`; `desktop/package.json`).

## Decision 1 — Consumir o SSE no núcleo Rust com `reqwest` + parser próprio, sem crate nova

- **Decision**: o fluxo `GET /v1/projects/{project_id}/events` é lido pelo `ApiClient` com
  `reqwest::Response::chunk()` (o mesmo método que o cliente já usa em `execute`, `api_client.rs:157`) e um
  parser de quadros SSE pequeno, num módulo novo (`live_stream.rs`). O parser trata: linhas `event:` e `data:`,
  quadro terminado por linha em branco, comentário iniciado por `:` (o `: keep-alive`) ignorado, quadro sem
  `event` conhecido ou com `data` que não é JSON do formato esperado descartado sem encerrar o fluxo.
- **Rationale**: o formato é fixo e simples (fonte: `src/artigo2md/api/live.py:81`,
  `f"event: {name}\ndata: {json}\n\n"`; `KEEPALIVE_FRAME = ": keep-alive\n\n"`, `live.py:34`); `chunk()` existe no
  reqwest travado sem feature extra (fonte: `reqwest-0.13.5/src/async_impl/response.rs:310`). Evita dependência
  nova (Constitution II) e mantém o webview sem conexão (FR-001).
- **Alternatives considered**: `EventSource` no webview (rejeitado: o webview não tem permissão de conexão, CSP
  `connect-src ipc: http://ipc.localhost`, `tauri.conf.json`); crates `eventsource-client`/`reqwest-eventsource`
  (rejeitadas: dependência nova sem necessidade e exigiria a feature `stream` do reqwest).

## Decision 2 — Configuração de streaming dentro do próprio `ApiClient`

- **Decision**: o `ApiClient` atual tem timeout total de pedido de 60 s (`limits.rs`, `API_REQUEST_TIMEOUT_MS`,
  aplicado em `ClientBuilder::timeout`, `api_client.rs:102`), que mataria o fluxo SSE e um download longo. As
  rotas de streaming (SSE e exportação) usam um `reqwest::Client` montado no **mesmo módulo** do `ApiClient`
  (submódulo `api_client::processing`, Decision 6), com a mesma base `http://127.0.0.1:<porta>`, `no_proxy()`,
  `redirect(Policy::none())` e `connect_timeout` do cliente atual, **sem** timeout total e com
  `read_timeout` por leitura: 45 s no SSE **[PROPOSTA]** (três intervalos de keep-alive de 15 s, fonte:
  `live.py:33`) e 120 s na exportação **[PROPOSTA]** (a API monta o zip inteiro antes de responder, fonte:
  `routes/results.py`, `export_project`, `asyncio.to_thread(export_module.build_zip, ...)`).
- **Rationale**: `read_timeout` "applies to each read operation, and resets after a successful read" (fonte:
  `reqwest-0.13.5/src/async_impl/client.rs:1455-1462`), o que detecta conexão parada sem limitar a duração do
  fluxo. Não é "outro cliente HTTP" no sentido do FR-001: é o mesmo tipo `ApiClient`, mesma base e mesmas
  políticas, testadas pelos mesmos testes de loopback, proxy e redirecionamento.
- **Alternatives considered**: `RequestBuilder::timeout` com valor enorme (rejeitado: só substitui o total, não
  o remove, fonte: `request.rs:290-294`); alterar o construtor do `ApiClient` herdado (rejeitado: FR-003).

## Decision 3 — Entrega dos eventos ao webview por `tauri::ipc::Channel`, em lotes

- **Decision**: o comando `open_project_events` recebe um `Channel<LiveBatch>`; cada `chunk()` lido gera **um**
  envio com todos os quadros completos daquele pedaço (lote). O webview aplica os lotes no estado do monitor
  agrupando por quadro de animação (`requestAnimationFrame`).
- **Rationale**: `Channel` já é usado pelo app com a capability vazia (fonte: `add_commands.rs:11,460-474`;
  `selection.rs:14,237`; `docs/specs/desktop-projects/contracts/commands.md`, cabeçalho). Lotes reduzem IPC em
  rajadas (FR-033, SC-001).
- **Alternatives considered**: `app.emit` + `listen` (rejeitado: exigiria permissão `core:event` na capability,
  hoje vazia, `capabilities/default.json`); consulta periódica (rejeitado: não é "ao vivo", FR-006).

## Decision 4 — Reconexão e espera crescente no webview; sem `tokio` direto

- **Decision**: o comando do fluxo termina quando a conexão termina e devolve o motivo (`StreamEnd`); quem decide
  reconectar é o store do webview (`processing.svelte.ts`), com esperas de 1 s, 2 s, 4 s e depois 5 s fixos
  **[PROPOSTA]** (teto de 5 s para caber nos 10 s do SC-002 com a reconsulta). Ao reconectar, reconsulta os
  documentos (FR-008, FR-010). `404 not_found` encerra sem nova tentativa; `503 too_many_streams` encerra e
  oferece "Tentar de novo" (FR-008; códigos: `src/artigo2md/api/errors.py:50`, `routes/events.py:33-35`).
- **Rationale**: `tokio` não é dependência direta (só transitiva, `Cargo.lock`); temporizador no webview evita
  dependência nova e deixa o Rust sem estado de política. `tauri::async_runtime::JoinHandle::abort` existe para
  encerrar a tarefa (fonte: `tauri-2.12.7/src/async_runtime.rs:157`).
- **Alternatives considered**: laço de reconexão no Rust com `tokio::time::sleep` (rejeitado: dependência direta
  nova, sem ganho).

## Decision 5 — No máximo um fluxo aberto, com geração

- **Decision**: `ProcessingState` (estado gerenciado novo) guarda o `JoinHandle` do fluxo corrente e um contador
  de geração. Abrir um fluxo aborta o anterior; `close_project_events` aborta o corrente. Cada lote enviado leva o
  `projectId` e a `generation`; o store descarta lote de geração antiga ou de outro projeto (FR-009), no mesmo
  espírito do `Ticket` de `projects.svelte.ts`.
- **Rationale**: FR-009 e o teto de 32 assinantes da API (fonte: `live.py:31`, `MAX_SUBSCRIBERS = 32`).

## Decision 6 — Rotas novas num submódulo do `api_client`, com 1 linha no arquivo herdado

- **Decision**: os métodos novos (`get_job`, `cancel_job`, `job_attempts`, `document_result`,
  `document_history`, `enqueue_document_engine_raw`, `consumer_status`, `list_documents_detailed`, `open_events`,
  `open_export`) ficam em `desktop/src-tauri/src/api_client/processing.rs`, um bloco `impl ApiClient` num
  submódulo declarado por **uma** linha `mod processing;` em `api_client.rs`. O submódulo enxerga os campos e o
  `execute` privados do pai (regra de visibilidade do Rust para módulos descendentes) e tem o seu próprio
  `mod route` com os caminhos novos.
- **Rationale**: FR-001 (reusar o cliente) e FR-003 (mudança mínima no arquivo herdado).
- **Alternatives considered**: acrescentar os métodos no fim de `api_client.rs` (~250 linhas com testes;
  rejeitado: risco de conflito com correções da `desktop-projects`); um segundo cliente (rejeitado: FR-001).

## Decision 7 — DTOs novos em arquivo novo, sem tocar `api_types.rs`

- **Decision**: `processing_types.rs` (novo) declara os DTOs de leitura da API que esta feature precisa e que
  `api_types.rs` não tem: `JobAttempt`, `Quality`, `ResultBody`, `DocumentResult`, `HistoryEvent`, `HistoryPage`,
  `ConsumerStatus`, `DocumentStatusDetailed` (com `last_result.job_id` e `last_result.engine`, que o
  `ResultSummary {}` herdado não lê, `api_types.rs:50-53`) e os eventos ao vivo. `Job` e `ApiErrorEnvelope` são
  reutilizados de `api_types.rs`.
- **Rationale**: FR-003; o `ResultSummary` vazio é uma escolha da `desktop-projects` e não muda.

## Decision 8 — "Tentar de novo" e "Reprocessar" decididos com o estado do servidor

- **Decision**: os comandos `retry_document(projectId, documentId)` e `reprocess_document(projectId, documentId,
  engine)` releem `GET /v1/projects/{project_id}/documents`, conferem que o documento existe no projeto e que o
  `status` é final (`succeeded`, `failed`, `cancelled`; `retry` só `failed`/`cancelled`), e então:
  `retry` lê `GET /v1/jobs/{latest_job_id}` e usa o `requested_engine` dele; `reprocess` confere `engine` contra a
  lista fixa `auto, docling, pymupdf, mineru, markitdown` (fonte: `store/models.py:21`, `REQUESTED_ENGINES`)
  **antes** de chamar. O pedido é `POST /v1/documents/{document_id}/jobs` com `{"engine": <valor>}` (fonte:
  `routes/jobs.py:54-57`, `JobBody`), tratado como o `enqueue_document_with` herdado: 503 `broker_unavailable`
  com `job` no corpo não rejeita e devolve `failedToQueue: true` (fonte: `project_commands.rs:125-154`).
- **Rationale**: evita agir sobre estado velho da tela (FR-020, FR-022) e garante o FR-002 (motor só da lista).
- **Alternatives considered**: o webview enviar o motor do último job (rejeitado: confia em estado da tela).

## Decision 9 — Detalhe de jobs no monitor sob demanda, com teto

- **Decision**: `DocumentStatus` não traz o motor pedido (fonte: `http-api.md`, "Representações"). O monitor pede
  `get_jobs(jobIds)` só para as linhas exibidas: no máximo 50 ids por chamada e 4 pedidos simultâneos no Rust
  **[PROPOSTA]**; a lista de ativos é paginada localmente de 50 em 50 com "Mostrar mais" **[PROPOSTA]**.
- **Rationale**: L-1 (não há rota que liste jobs) e FR-033 (milhares de documentos).

## Decision 10 — Estado final é definitivo por job; resumo "finalizados nesta sessão"

- **Decision**: o store guarda, por `job_id`, o status final recebido (evento `job_state` final, resposta do
  cancelamento ou reconsulta). Evento posterior não final do mesmo `job_id` é ignorado (FR-013). Um `job_id` novo
  para o mesmo documento (job criado depois) substitui a linha. Os finalizados ficam numa lista em memória da
  sessão, por projeto, até trocar de projeto.
  Nota de 2026-11-30 (o texto acima não foi reescrito): no código a lista dura enquanto a aba "Processamento" do
  projeto está aberta. Sair da aba, inclusive por "Abrir Markdown", ou trocar de projeto fecha o fluxo e limpa a
  lista (`desktop/src/lib/processing.svelte.ts:211`, chamado em `desktop/src/components/ProcessingPanel.svelte:40`);
  ao voltar, o monitor relê os documentos e recomeça a lista vazia. O resumo cobre, portanto, o que terminou com o
  monitor aberto: com o fluxo fechado o app não recebe os eventos, e manter a lista antiga deixaria de fora os jobs
  que terminaram nesse intervalo. Registrado pelo converge de 2026-11-30 (tarefa 7.1); a alternativa de manter a
  lista entre as aberturas da aba fica como decisão do dono do produto.
- **Rationale**: FR-010, FR-013; a API já descarta eventos tardios do job cancelado (fonte: `routes/jobs.py`,
  docstring de `cancel_job`), o guarda do app cobre a ordem de chegada no IPC.

## Decision 11 — Estado do consumidor por consulta periódica

- **Decision**: com o monitor aberto, `get_consumer_status` a cada 5 s **[PROPOSTA]**; aviso quando
  `consumer.connected` ou `publisher.connected` é falso (fonte: `routes/status.py:17-26`).
- **Rationale**: FR-011; a rota só lê memória da API (docstring de `status.py`), custo baixo.

## Decision 12 — Histórico paginado e jobs derivados do histórico

- **Decision**: `get_document_history(documentId, offset)` com `limit` fixo 100 (faixa da API 1..500, fonte:
  `routes/results.py:32,39-40`). Os jobs do documento são os `job_id` distintos dos eventos carregados (L-1);
  ao expandir um job, `get_job_details(jobId)` faz `GET /v1/jobs/{id}` e `GET /v1/jobs/{id}/attempts`. O
  resultado vigente vem de `get_document_result(documentId)` (`404 no_result` = sem resultado, não é erro de tela).
- **Rationale**: FR-014, FR-015, FR-018, FR-019, FR-033.

## Decision 13 — Exportação: diálogo antes do pedido, arquivo temporário e troca atômica

- **Decision**: `export_project_markdown(projectId)` (1) recusa com `operationInProgress` se já houver exportação
  do app (FR-028); (2) abre o diálogo nativo de salvar pelo Rust (`DialogExt::file().set_file_name(...)
  .add_filter(...).blocking_save_file()`, fonte: `tauri-plugin-dialog-2.8.4/src/lib.rs:454,471,783`; o app já
  usa o mesmo plugin pelo Rust, `commands.rs:7,117`) com o nome `projeto-<project_id>.zip`, que é o formato do
  `Content-Disposition` da API (fonte: `routes/results.py`, `export_project`, `headers`); cancelado → devolve
  `saved: false` sem pedido; (3) só então faz `GET /v1/projects/{project_id}/export` e grava em streaming num
  arquivo temporário oculto na **mesma pasta** do destino, criado com `create_new` (nunca sobrescreve um
  existente), `sync_all` ao fim e `rename` para o destino; qualquer falha ou interrupção apaga o temporário. A
  substituição de um destino existente só ocorre porque o diálogo nativo já pediu a confirmação.
  Defesa no cliente **[PROPOSTA]** (gate owasp-security, API4/CWE-400): o app não confia só no teto do servidor
  (`MAX_EXPORT_BYTES` = 512 MiB de Markdown somado antes da compressão DEFLATE, fonte: `api/export.py:13,30,104`);
  recusa antes de gravar se o `Content-Length` faltar ou passar de 528 MiB (512 MiB + 16 MiB de folga para
  cabeçalhos do zip, `LEIA-ME.txt` e o pior caso do DEFLATE),
  interrompe se os bytes recebidos passarem do `Content-Length` e só faz o `rename` se o total gravado for igual
  ao `Content-Length` (senão apaga o temporário e devolve `io`).
  O caminho escolhido nunca vai para o webview nem para o log; a resposta leva só `sizeBytes`.
  **Órfãos [PROPOSTA]** (security CHK013): o temporário usa o prefixo próprio `.artigo2md-export-` e o sufixo `.part`,
  na pasta do destino. Se o app for encerrado à força, o temporário fica; ao iniciar a próxima exportação **para a
  mesma pasta**, o app apaga antes de gravar só os arquivos regulares dessa pasta cujo nome começa com o prefixo e
  termina com `.part` (sem seguir links simbólicos, sem recursão, falha ao apagar é ignorada e nunca bloqueia a
  exportação). Nada é varrido fora da pasta escolhida pelo usuário.
- **Rationale**: FR-026 a FR-028, SC-006 (byte a byte, sem parcial), L-5.
- **Alternatives considered**: pedir antes e abrir o diálogo depois (rejeitado: o cenário 3 da US5 pede que o
  cancelamento não faça pedido); gravar direto no destino (rejeitado: deixaria parcial).

## Decision 14 — Mensagens de erro: envoltório sobre o mapeamento herdado

- **Decision**: `processing-errors.ts` (novo) trata antes os códigos que `KNOWN_API_CODES` não lista
  (`too_many_streams`, `export_in_progress`, fonte: `api/errors.py:46,50`) e o `operationInProgress` da exportação
  e delega o resto a `describeError` de `api-errors.ts` (sem alterá-lo). A `message` da API continua exibida como
  texto puro.
- **Rationale**: FR-004 (reusar o mapeamento) e FR-003.

## Decision 15 — Ponto de entrada: aba "Processamento" em `ProjectDetail`

- **Decision**: `ProjectDetail.svelte` ganha duas abas ("Arquivos", a tela atual intacta, e "Processamento") e
  monta `ProcessingPanel.svelte` (novo) na segunda. No painel, a árvore herdada continua à esquerda e o lado
  direito mostra o monitor e, com um documento selecionado, o histórico; "Abrir Markdown" volta à aba "Arquivos"
  com o documento selecionado, reusando o `Viewer` sem mudança.
- **Rationale**: Clarifications (aba nova, sem item na barra lateral), FR-005, FR-018, FR-003.

## Decision 16 — Dependências e licenças

- **Decision**: nenhuma dependência nova (cargo ou npm). Usadas: `reqwest =0.13.5` (`license = "MIT OR
  Apache-2.0"`, fonte: `reqwest-0.13.5/Cargo.toml:43`), `tauri-plugin-dialog =2.8.4` (`license = "Apache-2.0 OR
  MIT"`, fonte: `tauri-plugin-dialog-2.8.4/Cargo.toml:35`), `tauri`, `serde`, `serde_json`, `thiserror`,
  `tempfile` (dev), `@tauri-apps/api`, `svelte` — todas já no projeto.
- **Rationale**: FR-034, Constitution II.

## Decision 17 — Formatos de exibição, teto dos finalizados e gestão de foco [PROPOSTA]

Fecha os gaps ux CHK007, CHK008, CHK015 e CHK018 do checklist. Nenhum dado factual da API é inventado: só a
forma de exibir o que ela já devolve.

- **Datas e horas (ux CHK007)**: a API devolve datas em ISO 8601 (spec, "Regras gerais"). O webview as mostra no
  fuso local do usuário, no formato pt-BR `dd/MM/yyyy HH:mm:ss` (por `Intl.DateTimeFormat("pt-BR")` com
  `dateStyle: "short"` e `timeStyle: "medium"`). Data ausente (`null`) ou ilegível aparece como "—"; o texto ISO
  original nunca é descartado do `title` da célula (dica de ferramenta), para conferência.
- **Duração (ux CHK007)**: `seconds` da tentativa é um número decimal da API; é exibido com 1 casa decimal e o
  sufixo " s" (`12,3 s`), com vírgula decimal pt-BR. Só a exibição arredonda; o valor recebido fica no estado.
- **Nota (ux CHK008)**: `quality.score` (faixa 0..100 da API) é exibido sem mudar de escala, sem arredondar e sem
  acrescentar casas: o texto é o número recebido, com o **separador decimal** trocado pela vírgula pt-BR
  (`87.5` recebido → `87,5` exibido; `90` → `90`). A troca é só de apresentação; o valor numérico do estado e o
  tooltip (`title`) mantêm o número como a API o enviou. O rótulo "aceita"/"não aceita" vem de `accepted`, nunca
  de um limiar do app.
- **Teto dos finalizados nesta sessão (ux CHK015)**: a lista guarda no máximo as **200** linhas finalizadas mais
  recentes por projeto; ao passar, a mais antiga sai da lista. O resumo mantém contadores por status final
  (`succeeded`, `failed`, `cancelled`) que continuam contando as que saíram, e o texto avisa "mostrando os 200
  mais recentes" quando houve descarte. A lista é paginada localmente de 50 em 50 com "Mostrar mais", como a de
  ativos. O histórico completo continua acessível por documento (Decision 12).
- **Foco (ux CHK018)**: ao fechar a confirmação de cancelar ou de reprocessar, ou o diálogo de motor, por
  confirmação ou por Esc, o foco volta ao controle que o abriu; se esse controle sumiu porque a linha saiu do
  monitor (job finalizado ou cancelado), o foco vai para o título da seção do monitor (`tabindex="-1"`). Ao
  remover uma linha com o foco dentro dela, o foco vai para a próxima linha, ou para a anterior se era a última, ou
  para o título da seção se não restar linha. Ao trocar de aba, o foco vai para a aba escolhida.
- **Rationale**: FR-014, FR-015, FR-016, FR-031, FR-033; o gap de foco é pedido por ux CHK018.
