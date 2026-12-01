# Contracts: desktop-projects — comandos Tauri (IPC) novos e alterados

> **[PROPOSTA — a validar na implementação]** Interfaces novas desta feature, do próprio app; não descrevem API
> existente. A mecânica (`#[tauri::command]`, `generate_handler!`, `invoke`, erro serializável) é a do
> `desktop-shell` (fonte: `docs/specs/desktop-shell/contracts/commands.md`; código `desktop/src-tauri/src/commands.rs`,
> `lib.rs`). O tipo `tauri::ipc::Channel` existe no Tauri usado (fonte: `tauri-2.12.7/src/ipc/channel.rs:188`) e funciona com a
> capability vazia (validado na tarefa 2.2: código-fonte e teste com a capability real; research Decision 4; o plano B
> de consulta periódica fica só como contingência).
> Modelos: `../data-model.md`, seção 2. Chamadas HTTP: `project-api-usage.md`.

Regras gerais (as do `desktop-shell` continuam valendo):

- Comandos `async`; nomes em `snake_case`; argumentos e retornos em `camelCase`; a interface só chama por
  `desktop/src/lib/api.ts`.
- **Nenhum comando recebe caminho absoluto, URL, host ou porta de rede como argumento de operação.** Entradas são ids
  inteiros da API (`projectId`, `sourceId`, `documentId`), `selectionId` (token do Rust), `mode` e `name`. A porta e a pasta
  de dados **não** são argumento de nenhum comando: o Rust as lê da configuração da infraestrutura
  (`project_config::load`/`client_for`, dec-052) e o endereço é sempre `127.0.0.1`.
- `projectId`, `sourceId`, `documentId`: inteiro > 0 (tipo `u64` no Rust); `0` → erro `notFound` sem chamar a API.
- Erro: rejeição do `invoke` com `AppError` (`{ code, detail: null, api }`, data-model.md). Texto técnico só no log
  local (`log.rs`), como no `desktop-shell`.
- Comandos que falam com a API falham com `apiUnavailable` quando a API não responde e com `apiError` quando ela
  responde erro; nenhum comando repete pedido sozinho (FR-034). Como a porta vem do `stack/.env` (via
  `get_stack_settings`), qualquer comando que fala com a API também pode rejeitar com o erro `invalidParams` da
  infraestrutura quando o `.env` é inválido (a mensagem nomeia só a variável); esse código não é desta feature.

## Configurações (sem comandos desta feature)

Desde a dec-052 (2026-11-27) esta feature **não altera** `get_startup_state`, `save_settings` nem `reset_settings` e **não tem**
`pick_data_dir` próprio: `UserSettings`/`StartupState` ficam como no `desktop-shell` (sem `apiPort`, `dataDir`,
`DataDirInfo`, `PickDataDirResult` nem `ResetSettingsResult`) e `settings.json` continua em `schemaVersion` 1. O comando
`pick_data_dir` que existe é o da `desktop-stack-control` (`desktop/src-tauri/src/commands.rs`; devolve `StackSettings`; erros
`dataDirInvalid` etc.), usado só em "Configurações" > "Infraestrutura". A pasta de dados e a porta são lidas no Rust por
`project_config.rs` (`load(&StackContext) -> ProjectConfig { data_dir, api_port }` e `client_for`), que reutiliza
`stack::config::get_stack_settings`; ver `../data-model.md`, seção 3.

## API local

| Comando | Args | Retorno | Chamada HTTP |
|---------|------|---------|--------------|
| `check_api` | — | `ApiStatus` (`port` = porta da configuração da infraestrutura; nunca rejeita por API fora: devolve `reachable: false`; só rejeita com `invalidParams` se o `.env` for inválido) | `GET /health` |

## Projetos

| Comando | Args | Retorno | Chamada HTTP | Erros |
|---------|------|---------|--------------|-------|
| `list_projects` | `includeArchived: boolean` | `{ projects: ProjectSummary[] }` | `GET /v1/projects?include_archived=` | `apiUnavailable`, `apiError` |
| `create_project` | `name: string` | `ProjectSummary` | `POST /v1/projects` | `invalidName` (vazio/só espaços, sem chamar a API), `apiError` (409, 422) |
| `rename_project` | `projectId: number`, `name: string` | `ProjectSummary` | `PATCH /v1/projects/{id}` | idem |
| `archive_project` | `projectId: number` | `{ project: ProjectSummary, cancelledJobs: number }` | `POST .../archive` | `apiError` (404, 409) |
| `unarchive_project` | `projectId: number` | `ProjectSummary` | `POST .../unarchive` | `apiError` (404, 409) |

`invalidName` entra na lista de `ErrorCode` junto com os códigos de data-model.md (mesma regra: `detail: null`).
O nome é enviado como digitado; a API remove os espaços das pontas (`http-api.md`, "Unicidade do nome").

## Árvore e resultado

| Comando | Args | Retorno | Chamada HTTP | Erros |
|---------|------|---------|--------------|-------|
| `get_project_tree` | `projectId: number` | `ProjectTree` | `GET .../sources` + `GET .../documents` | `apiUnavailable`, `apiError` |
| `read_project_markdown` | `documentId: number` | `ProjectMarkdown` | `GET /v1/documents/{id}/markdown` | `apiError` (404 `no_result`/`not_found`, 403, 503), `tooLarge`, `notText`, `apiUnavailable` |

## Adicionar fontes

| Comando | Args | Retorno | Erros |
|---------|------|---------|-------|
| `pick_source` | `kind: "folder" \| "file"` | `SelectionInfo \| null` (`null` = diálogo cancelado, sem erro — US2-5) | `io` |
| `watch_drag_drop` | `onEvent: Channel<DragDropSignal>` | `null` | — |
| `discard_selection` | `selectionId: string` | `null` (id desconhecido também é `null`) | — |
| `add_selection` | `projectId: number`, `selectionId: string`, `mode: "in_place" \| "copied"`, `onProgress: Channel<OperationProgress>` | `AddOutcome` | `selectionExpired`, `operationInProgress` (compartilhado com a infraestrutura; a interface mostra o texto de "operação de adicionar em andamento"), `projectArchived`, `dataDirUnavailable`, `apiUnavailable`, `apiError` |
| `refresh_source` | `projectId: number`, `sourceId: number`, `onProgress: Channel<OperationProgress>` | `AddedSource` | `operationInProgress`, `projectArchived`, `notFound` (fonte não é `folder`+`in_place` deste projeto), `folderUnavailable`, `apiUnavailable`, `apiError` |

`pick_source("file")` usa `add_filter("PDF", &["pdf"])` e `blocking_pick_file`; `pick_source("folder")` usa
`blocking_pick_folder` (métodos de `tauri-plugin-dialog-2.8.4/src/lib.rs:454, 693, 738`).

`add_selection`, por item da seleção (pasta ou PDF), nesta ordem:
1. `GET /v1/projects/{id}`: projeto inexistente → `apiError` 404; `status != "active"` → `projectArchived` (FR-008).
2. `mode = "copied"`: lê `data_dir` de `project_config::load` e confere que o valor não é vazio, que existe e que é diretório antes de qualquer cópia (FR-021) → `dataDirUnavailable` para pasta inexistente, que não é diretório ou com caminho vazio (regra aceita pelo operador, dec-057, 2026-11-28; não existe mais o estado "pasta não configurada").
3. Lista PDFs (pasta: research Decision 5; arquivo: o próprio, se `.pdf`). Pasta sem PDF → `noPdf: true`, nada
   registrado (FR-011).
4. `copied`: copia para `<data_dir>/sources/<projectId>/...` (research Decision 6), progresso `copying`.
5. Registra: 1º lote em `POST .../sources` (`kind` `folder`/`file`, `mode`, `path` = pasta/arquivo escolhido ou o destino
   da cópia, `documents` = PDFs), demais lotes em `POST .../sources/{source_id}/documents` (research Decision 9),
   progresso `registering`. Fonte `file`: `documents = [path]`.
6. Soma `created`/`existing`/`rejected`; erro da API num lote interrompe só aquele item (os lotes já aceitos ficam).
A seleção é consumida no início (uso único); itens que não são pasta nem PDF vão para `ignored` (FR-019). Nomes que não são UTF-8 são ignorados na listagem e contados em `nonUtf8Skipped` de cada `AddedSource` (FR-045 `[PROPOSTA]`). Atalhos simbólicos (FR-046, decisão do operador no block-003): na pasta, só seguidos se o destino canônico estiver dentro dela (componentes do caminho canônico), os demais contados em `symlinksIgnored`, e o PDF registrado é sempre o canônico, uma única vez; arquivo avulso que é atalho é resolvido e registrado pelo caminho canônico se o destino for arquivo regular `.pdf`. O caminho enviado à API é o canônico (a API só valida absoluto, sem `.`/`..`/vazio, `.pdf`; fonte: `http-api.md` e `paths.py`).

### `cancel_operation` — `[PROPOSTA — a validar na implementação]` (FR-047, decisão do operador dec-042)

| Comando | Args | Retorno | Chamada HTTP | Erros |
|---------|------|---------|--------------|-------|
| `cancel_operation` | — (nenhum argumento: sem caminho, URL, host nem porta) | `boolean` (`true` = havia operação em andamento e o pedido foi registrado) | nenhuma | — (nunca rejeita) |

Pede o cancelamento COOPERATIVO da operação de `add_selection` ou `refresh_source` em andamento. O Rust guarda um
sinal atômico (`cancel.rs`, `CancelToken`) no `AppState`; `begin_operation` rearma o sinal ao iniciar cada operação
e `cancel_operation` só o aciona se `operationInProgress` está ativo — **sem operação em andamento é no-op**
(devolve `false`, não é erro e não deixa pedido pendente para a próxima). Nenhuma thread é morta: `pdf_scan.rs`
confere o sinal a cada entrada visitada, `copy.rs` a cada bloco lido (64 KiB) e entre os arquivos, e
`add_selection_with` entre os itens da seleção. O pedido NÃO interrompe o registro (`register`): uma vez iniciado
para um item, ele termina (por isso a interface não mostra o botão na fase `registering`).

Semântica (regra coerente com FR-016, escrita em FR-047):

| Momento do pedido | O que acontece |
|-------------------|----------------|
| Listagem | nada é registrado; `AddedSource.cancelled = true`, `registered = false` |
| Cópia, no meio de um arquivo | o parcial `.<nome>.artigo2md-partial` é removido; nada do item é registrado |
| Cópia, depois de arquivos completos | os completos **ficam** na pasta de dados, sem registro: `copiedUnregistered = true` (mesmo aviso de FR-016); pastas de destino que ficaram vazias são removidas; nenhum arquivo completo é apagado |
| Entre itens da seleção | os itens já registrados continuam registrados; o em andamento e os seguintes não entram em `sources` |
| Sem operação em andamento | no-op: `false` |

O PDF de origem nunca é tocado. Ao terminar, a trava `operationInProgress` é liberada (`OperationGuard`, no `Drop`) e
`AddOutcome.cancelled = true` (em `refresh_source`, `AddedSource.cancelled = true`). O comando NÃO fala com a API e
NÃO cancela jobs de processamento (FR-035 continua valendo para jobs).

`refresh_source`: lê as fontes e os documentos do projeto, lista de novo a pasta (só `folder` + `in_place`) e envia,
em lotes, apenas os caminhos que ainda não estão entre os `path` dos documentos daquela fonte (FR-011).

## Processar (FR-030, FR-034, FR-035)

| Comando | Args | Retorno | Chamada HTTP | Erros |
|---------|------|---------|--------------|-------|
| `enqueue_project` | `projectId: number` | `EnqueueProjectOutcome` | `POST /v1/projects/{id}/jobs` com `{"engine": "auto", "not_processed": true}` | `apiError` (400, 404, 413, 422), `apiUnavailable` |
| `enqueue_document` | `documentId: number` | `EnqueueDocumentOutcome` | `POST /v1/documents/{id}/jobs` sem corpo | `apiError` (404, 409 `active_job_exists`, 422), `apiUnavailable`; o 503 `broker_unavailable` com `job` **não** rejeita: devolve `failedToQueue: true` e o `jobStatus` do job falho |

Esta feature não tem comandos de cancelar job, tentar de novo, reprocessar, escolher motor, histórico nem fluxo ao vivo (FR-035); o `cancel_operation` acima cancela só a listagem e a cópia locais, nunca um job. Os comandos de processamento que o app registra (`processing_commands::*`) pertencem à `desktop-processing` e estão descritos em `docs/specs/desktop-processing/`.
A interface só oferece `enqueue_document` para documento `not_processed` em projeto ativo e mantém o botão
desabilitado enquanto o pedido está em andamento.

## Removidos / inalterados

`open_folder`, `list_dir`, `read_markdown`, `read_image`, `resolve_link` ficam como no `desktop-shell` (tela
"Arquivos" sem mudança de comportamento, FR-002).
