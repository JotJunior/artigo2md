# Contracts: comandos Tauri de desktop-index

**[PROPOSTA — a validar na implementação]**: todos os comandos abaixo são novos. Seguem a convenção já em uso
(`docs/specs/desktop-stack-control/contracts/tauri-commands.md`, cabeçalho): nome em snake_case, payload em camelCase via
serde, `async` com trabalho bloqueante em `spawn_blocking`, erro serializado como `{code, detail: null}` com o detalhe
só no registro do app (`desktop/src-tauri/src/error.rs`, `impl Serialize for AppError`). A interface chama tudo por
`desktop/src/lib/api.ts`, o único ponto de `invoke()` (`api.ts:1-3,84-90`). Tipos em [../data-model.md](../data-model.md).

Nenhum comando recebe, devolve ou registra credencial. Nenhum comando abre conexão para fora de `127.0.0.1`; o único
acesso à rede é o do processo `--download-models` lançado por `prepare_index_models` ([external-processes.md](./external-processes.md)).

Códigos de erro reaproveitados de `ErrorCode` (`error.rs:15`): `confirmationRequired`, `invalidParams`,
`operationInProgress`, `anotherInstance`, `apiUnavailable`, `apiError`, `notFound`. Código novo: `indexModelsMissing`
(etapa de modelos de indexação fora de `done`).

## Worker de embeddings e modelos de indexação

### get_infra_snapshot (existente, ampliado)

**Response**: `InfraSnapshot` com dois acréscimos: `embedWorker: EmbedWorker` e, em `firstRun`, o item
`step = "indexModels"`. Nenhuma mudança nos campos existentes; `summary` continua calculado sem o worker de embeddings
(FR-001).

### start_embed_worker / stop_embed_worker

**Request**: sem argumentos (usa `StackSettings`). **Response (ok)**: `{ "alreadyInState": boolean }` (`true` = já
estava em execução / parado, FR-002 e US2-6).

`start_embed_worker` é aceito em `stopped` e `crashed` ("Reiniciar", FR-004) e recusa, sem processo, nesta ordem:
pasta do repositório inválida (código do `repo::check` existente) → stack sem RabbitMQ no ar (o mesmo código de
`start_workers`) → `indexModelsMissing` (registro de modelos ausente ou diferente do registro de integridade atual,
research Decision 5) → `operationInProgress` (operação de stack/download em curso). Só a instância com o
`lifecycle.lock` o executa (`anotherInstance` na outra).

`stop_embed_worker`: `SIGTERM` ao `uv`, até 30 s `[PROPOSTA]`, depois `SIGKILL` ao grupo conferido, até 5 s; fim
confirmado por `killpg(pgid, 0)` = `ESRCH` (FR-003). Aceito em `starting`, `running` e `adopted`.

### resolve_previous_embed_worker

**Request**: `{ "action": "stop" | "keep" }` (texto conferido à mão; desconhecido → `invalidParams`). **Response (ok)**:
`EmbedWorker`. Válido só com `embedWorker.state == "orphanFound"` (senão `operationInProgress`, como
`resolve_previous_pool`). O registro é reconferido imediatamente antes de qualquer sinal (FR-007).

### prepare_index_models

**Request**: `{ "confirmed": boolean }`, desserializado como `serde_json::Value` e conferido à mão (ausente, não booleano
ou `false` → `confirmationRequired`). Em seguida, o diálogo nativo do Rust (`NativeConfirmer`, `commands.rs:587-604`)
com o texto: internet só nesta etapa, tamanho aproximado (do registro), local `~/.cache/huggingface/hub` e que o estado
"preparados" é o do último download concluído pelo app (FR-010, FR-013, FR-014). Ordem: lê o registro de integridade
(falha → `FirstRunStep.failure = registryUnavailable`) → mede espaço livre (faltando → `failure = diskFull` no passo e
`shortfallBytes` = o que falta (`required - free`) no `OperationResult` da operação, como em `prepare_images` e
`prepare_models`, sem processo, FR-015) → diálogo nativo → apaga `embedding-models.json` → lança o download.
**Response (ok)**: `FirstRunStep` final. Progresso em `InfraSnapshot.firstRun` (a interface já consulta a cada 1 s com
operação em andamento, `infra.svelte.ts:21`). O download não é recusado com o worker de embeddings ativo: o worker já
em execução usa os modelos que carregou e não relê o cache.

## Índice do projeto (todos via `ApiClient`, sem token, `http://127.0.0.1:{porta}`)

Cada comando valida `projectId` inteiro > 0 localmente (id 0 → `notFound` sem rede, como `api_client.rs:75-81`) e
devolve o corpo da API desserializado (`snake_case` → camelCase no IPC). Erro HTTP → `apiError {status, code, message}`
pelo `classify_error` existente; transporte → `apiUnavailable`. Mapeamento de rotas em
[index-api-usage.md](./index-api-usage.md).

| Comando | Request (IPC) | Rota consumida |
|---------|---------------|----------------|
| `get_index_status` | `{ projectId }` | `GET /v1/projects/{project_id}/index` |
| `list_index_documents` | `{ projectId, state?: string, limit?: int, offset?: int }` | `GET /v1/projects/{project_id}/index/documents` |
| `get_index_sample_proposal` | `{ projectId }` | `GET /v1/projects/{project_id}/index/sample-proposal` |
| `request_index_sample` | `{ projectId }` (sem corpo para a API: a proposta, FR-023) | `POST /v1/projects/{project_id}/index/sample` |
| `get_index_sample` | `{ projectId }` → `SampleResult` ou o erro 404 `not_found` repassado (a interface decide, ver index-api-usage) | `GET /v1/projects/{project_id}/index/sample` |
| `confirm_index_full_load` | `{ projectId, sampleRequestId: int, confirmed: boolean }` (`confirmed` conferido à mão como em `prepare_index_models`; o Rust envia `{"confirm": true, "sample_request_id": …}`) | `POST /v1/projects/{project_id}/index/full-load` |
| `retry_index_documents` | `{ projectId, documentIds?: int[] }` (≤ 100 conferido localmente → `invalidParams`, FR-029) | `POST /v1/projects/{project_id}/index/retry` |
| `set_index_auto` | `{ projectId, autoIndex: boolean }` | `PATCH /v1/projects/{project_id}/index/settings` |

`list_index_documents` confere localmente `limit` 1–500 e `offset` ≥ 0 e `state` na lista do contrato
(`indexed, failed, pending, in_progress, outdated, not_eligible, absent`) antes de chamar (fora disso → `invalidParams`).
O registro do app grava só o nome do comando, o status HTTP e o `code` (FR-036).
