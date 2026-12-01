# Data Model: desktop-projects

Três camadas, com fontes diferentes:

1. **Registros da project-api** — **[EXISTENTE]**, só leitura para esta feature: nomes, tipos e valores vêm de
   `docs/specs/project-api/contracts/http-api.md`, "Representações", e da serialização explícita em
   `src/artigo2md/api/routes/projects.py` (`project_to_json`), `routes/documents.py` (`source_to_json`,
   `document_to_json`, `document_status_to_json`, `result_summary_to_json`) e `routes/jobs.py` (`job_to_json`).
   Campos em `snake_case` (`http-api.md`, "Formato"). O app ignora campos desconhecidos (`http-api.md`,
   "Versionamento": "o cliente MUST ignorar campos desconhecidos").
2. **Modelos IPC Rust ↔ interface** — **[PROPOSTA — a validar na implementação]**, desenhados nesta feature;
   `camelCase` como no `desktop-shell` (`desktop/src-tauri/src/model.rs`, `serde(rename_all = "camelCase")`).
3. **Configuração da pasta de dados e da porta** — **[EXISTENTE]**, da `desktop-stack-control` (`stack-settings.json` e
   `stack/.env`), lida por `project_config.rs`; esta feature **não** altera o `settings.json` do `desktop-shell`, que
   continua em `schemaVersion` 1 (dec-052, 2026-11-27).

Nada é gravado em banco pelo app; a persistência de projetos, fontes, documentos e jobs é da API.

## 1. Registros da project-api consumidos [EXISTENTE]

| Registro | Campos usados pelo app | Fonte |
|----------|------------------------|-------|
| `Project` | `id` int, `name` str, `status` (`active`\|`archived`), `created_at`, `updated_at` | `http-api.md`, "Representações"; `projects.py`, `project_to_json` |
| `Source` | `id`, `project_id`, `kind` (`folder`\|`file`), `mode` (`in_place`\|`copied`), `path` str, `created_at` | `http-api.md`; `documents.py`, `source_to_json` |
| `Document` | `id`, `project_id`, `source_id`, `path`, `created_at` (itens de `DocumentOutcomes.created`/`existing`) | `http-api.md`, "Fontes e documentos" |
| `DocumentOutcomes` | `created` [Document], `existing` [Document], `rejected` [{`path` str, `message` str}] | `http-api.md`; `documents.py`, `_register_documents` |
| `DocumentStatus` | `document_id`, `project_id`, `source_id`, `path`, `status`, `latest_job_id` int\|null, `latest_job_requested_at`\|null, `last_result` `ResultSummary`\|null | `http-api.md`; `documents.py`, `document_status_to_json` |
| `ResultSummary` | só a presença (`last_result` não nulo) decide se há resultado; os campos (`job_id`, `markdown_path`, `engine`, `score`, `accepted`, `created_at`) não são mostrados nesta feature | `http-api.md` |
| `Job` | `id`, `project_id`, `document_id`, `requested_engine`, `status`, `requested_at`, `started_at`\|null, `finished_at`\|null, `error_summary` str\|null | `http-api.md`; `jobs.py`, `job_to_json` |
| Resposta do lote | `enqueued` [Job], `skipped` [{`document_id` int, `message` str}], `failed` [Job] | `http-api.md`, "Jobs"; `jobs.py`, `enqueue_project` |
| Corpo de erro | `{"error": {"code": str, "message": str}}` | `http-api.md`, "Corpo de erro" |

`markdown_path` do `ResultSummary` é caminho do host dentro da pasta de dados; o app **não** o usa para ler o disco
(FR-027: conteúdo pela API) e não o repassa à interface.

### Estados de documento (`DocumentStatus.status`)

Valores da API (`http-api.md`, "Representações"): `not_processed`, `pending`, `running`, `succeeded`, `failed`,
`cancelled`. Mapeamento de apresentação **[PROPOSTA]** (FR-023; rótulos em português e marca textual/ícone que não
depende só de cor):

| `status` | Rótulo | Marca (forma) | "Processar" oferecido |
|----------|--------|---------------|-----------------------|
| `not_processed` | Não processado | `○` (círculo vazio) | sim (projeto ativo) |
| `pending` | Na fila | `…` (reticências) | não |
| `running` | Processando | `▶` (triângulo apontado para a direita) | não |
| `succeeded` | Concluído | `✓` (visto) | não |
| `failed` | Falhou | `✗` (xis) | não |
| `cancelled` | Cancelado | `⊘` (círculo cortado) | não |
| outro valor | Status desconhecido | `?` (interrogação) | não |

Os rótulos são os de `desktop/src/lib/messages.ts` (`statusNotProcessed` a `statusCancelled` e `statusUnknown`) e as
marcas são os glifos de texto de `desktop/src/lib/project-status.ts`, mostrados antes do rótulo; por decisão do dono do
produto em 2026-11-30, esta tabela descreve o que a tela mostra. [reconciled:updated 2026-11-30 evidence=desktop/src/lib/project-status.ts:17]

As transições são da API e do worker; o app só lê o estado (consulta sob demanda, FR-024). "Abrir resultado"
depende de `last_result` e não do `status` (US4-3: `failed` com resultado anterior abre o resultado vigente).

## 2. Modelos IPC [PROPOSTA — a validar na implementação]

Serializados em `camelCase`; nenhum campo carrega caminho absoluto vindo da interface. Valores de `status` e `kind`
da API passam como texto, sem conversão de caixa (Convenções de Borda no plan.md).

### Entity: ProjectSummary

| Field | Type | Origem |
|-------|------|--------|
| id | number | `Project.id` |
| name | string | `Project.name` |
| status | string | `Project.status` (`active`/`archived`; outro valor tratado como arquivado para não oferecer escrita) |
| createdAt | string | `Project.created_at` |
| updatedAt | string | `Project.updated_at` |

### Entity: ProjectTree

| Field | Type | Description |
|-------|------|-------------|
| projectId | number | eco do pedido; a interface descarta a resposta se não for o projeto aberto (FR-022) |
| sources | SourceNode[] | uma raiz por fonte, na ordem de `GET .../sources` |
| notProcessedCount | number | documentos com `status = not_processed` (habilita "Processar" do projeto, FR-030) |

### Entity: SourceNode

| Field | Type | Description |
|-------|------|-------------|
| sourceId | number | `Source.id` |
| kind | string | `folder` ou `file` |
| mode | string | `in_place` ou `copied` |
| displayName | string | último componente de `Source.path` |
| canRefresh | boolean | `true` só para `kind = folder` e `mode = in_place` (research Decision 6) |
| children | TreeNode[] | pastas e PDFs relativos ao `path` da fonte, ordenados |

### Entity: TreeNode

| Field | Type | Description |
|-------|------|-------------|
| type | `"folder"` \| `"document"` | |
| name | string | nome exato do componente |
| relativePath | string | relativo ao `path` da fonte, separador `/` (chave estável para expandir/recolher) |
| children | TreeNode[] | só em `folder` |
| documentId | number | só em `document` |
| status | string | só em `document`; valor cru da API |
| hasResult | boolean | só em `document`; `last_result != null` |
| missingOnDisk | boolean | só em `document`; `true` se o arquivo não existe no caminho registrado (FR-025) |

### Entity: SelectionInfo

| Field | Type | Description |
|-------|------|-------------|
| selectionId | string | token opaco gerado pelo Rust (research Decision 3) |
| items | SelectionItem[] | `{ displayName: string, kind: "folder" \| "pdf" }` |
| ignored | string[] | nomes de exibição de itens soltos que não são pasta nem PDF (FR-019) |

### Entity: AddOutcome

| Field | Type | Description |
|-------|------|-------------|
| sources | AddedSource[] | uma por item da seleção |
| ignored | string[] | nomes ignorados (FR-019) |
| cancelled | boolean | `[PROPOSTA]` a pessoa cancelou a operação: itens já registrados ficam, o em andamento e os seguintes não (FR-047) |

`AddedSource`:

| Field | Type | Description |
|-------|------|-------------|
| displayName | string | nome do item |
| registered | boolean | a fonte foi criada na API |
| noPdf | boolean | pasta sem PDF: nada registrado (FR-011) |
| created | number | contagem de `created` somada nos lotes |
| existing | number | contagem de `existing` ("já estava no projeto") |
| rejected | {relativePath: string, message: string}[] | `message` da API sem alteração; `relativePath` relativo ao item escolhido |
| nonUtf8Skipped | number | `[PROPOSTA]` nomes que não são UTF-8, ignorados na listagem e informados com a contagem (FR-045) |
| symlinksIgnored | number | atalhos não seguidos e contados: destino fora da pasta, quebrado, em ciclo, que não é arquivo regular `.pdf` ou oculto (FR-046) |
| inaccessible | string[] | subpastas sem permissão (relativas) |
| copyFailures | {relativePath: string, reason: string}[] | só no modo copiar (FR-016); `reason` é código estável (`permissionDenied`, `noSpace`, `notFound`, `outsideFolder`, `io`) mapeado para português na interface; `outsideFolder` marca o arquivo cuja origem não está sob a pasta escolhida ou cujo destino não fica sob a raiz da cópia (a interface mostra "fora da pasta escolhida"), e um código que a interface não conhece é mostrado com o texto de `io` [reconciled:updated 2026-11-30 evidence=desktop/src-tauri/src/copy.rs:401] |
| copiedUnregistered | boolean | cópias feitas e a API recusou o registro, ou a operação foi cancelada depois de cópias completas (FR-016, FR-047) |
| cancelled | boolean | `[PROPOSTA]` cancelado enquanto este item era listado ou copiado: nada dele foi registrado (FR-047) |
| error | AppError \| null | erro da API no registro (ex.: 422, 503) |

### Entity: OperationProgress

| Field | Type | Description |
|-------|------|-------------|
| phase | `"listing"` \| `"copying"` \| `"registering"` | |
| done | number | itens concluídos na fase |
| total | number \| null | `null` enquanto a listagem não termina |

### Entity: EnqueueProjectOutcome

| Field | Type | Origem |
|-------|------|--------|
| enqueued | number | tamanho de `enqueued` |
| skipped | {documentId: number, message: string}[] | `skipped` da API |
| failed | {documentId: number, errorSummary: string \| null}[] | `failed[].document_id` e `error_summary` |

### Entity: EnqueueDocumentOutcome

| Field | Type | Origem |
|-------|------|--------|
| jobStatus | string | `Job.status` do 202, ou do `job` no corpo do 503 `broker_unavailable` |
| failedToQueue | boolean | `true` no 503 `broker_unavailable` com `job` |

### Entity: ProjectMarkdown

| Field | Type | Description |
|-------|------|-------------|
| documentId | number | |
| content | string | corpo da resposta decodificado como UTF-8 (inválido → `notText`) |
| sizeBytes | number | |
| isLarge | boolean | mesmo limiar do `desktop-shell` (`LARGE_FILE_THRESHOLD_BYTES`) |

### Entity: ApiStatus

| Field | Type | Description |
|-------|------|-------------|
| reachable | boolean | `GET /health` respondeu 200 com `status = "ok"` (`api-health.md`) |
| port | number | porta usada (a da configuração da infraestrutura, `ProjectConfig.api_port`), citada na mensagem de FR-003/edge case de porta |

### Entity: DragDropSignal (mensagem do canal)

| Field | Type | Description |
|-------|------|-------------|
| type | `"enter"` \| `"leave"` \| `"drop"` | |
| selection | SelectionInfo \| null | só em `drop` |

### Entity: AppError (estendido)

| Field | Type | Description |
|-------|------|-------------|
| code | ErrorCode | códigos do `desktop-shell` + `apiUnavailable`, `apiError`, `dataDirUnavailable` (FR-021: pasta de dados inexistente, que não é diretório ou com caminho vazio, recusada antes de copiar; dec-057), `operationInProgress` (compartilhado com a infraestrutura; na área "Projetos" a interface mostra o texto de "operação de adicionar em andamento"), `selectionExpired`, `invalidName`, `projectArchived`. **Removidos pela dec-052**: `dataDirMissing`, `invalidPort` e `invalidDataDir` (a escolha e a validação da pasta e da porta são da `desktop-stack-control`: `dataDirInvalid`, `invalidStackSettings`, `invalidParams`) |
| detail | null | sempre `null` (regra do `desktop-shell`, `error.rs`) |
| api | {status: number, code: string, message: string} | só em `apiError`; corpo de erro da API; nos demais códigos o campo fica ausente (não `null`), para manter `{code, detail}` idêntico ao do `desktop-shell` |

### Estado em memória do Rust (não serializado)

| Item | Conteúdo |
|------|----------|
| `selections` | mapa `selectionId → Vec<PathBuf>` (caminhos absolutos canonizados), no máximo `MAX_PENDING_SELECTIONS`, uso único |
| `operation` | flag de operação de adicionar em andamento |
| `drop_channel` | `Channel<DragDropSignal>` registrado por `watch_drag_drop` (o último registro vale) |

## 3. Configuração da pasta de dados e da porta (sem `settings.json` próprio) [EXISTENTE — da `desktop-stack-control`]

Desde a dec-052 (2026-11-27) esta feature **não tem configuração própria**: `settings.json` continua em
`schemaVersion: 1` e **não ganha** `apiPort` nem `dataDir` (sem migração v1→v2); `UserSettings`/`AppSettings` ficam como
no `desktop-shell`. Também não existem `DataDirInfo`, `PickDataDirResult`, `ResetSettingsResult` nem `StartupState.dataDir`.
O Rust lê os dois valores com `project_config::load(&StackContext) -> ProjectConfig` (fonte:
`desktop/src-tauri/src/project_config.rs`), que reutiliza `stack::config::get_stack_settings`:

| Campo de `ProjectConfig` | Tipo | Origem | Padrão |
|--------------------------|------|--------|--------|
| `data_dir` | string (caminho absoluto do host) | `StackSettings.dataDir` de `stack-settings.json` (espelho de `ARTIGO2MD_DATA_DIR` do `stack/.env`, atualizado a partir dele quando o `.env` existe e o valor é absoluto); sempre preenchida | `~/artigo2md-dados` (`DEFAULT_DIR_NAME`, `stack/data_dir.rs`) |
| `api_port` | u16 | `ports.api` (`ARTIGO2MD_API_PORT` do `stack/.env`) | `DEFAULT_API_PORT` = 8778 (`stack/env_file.rs`) quando não há `.env` |

Um `.env` inválido devolve o erro `invalidParams` da infraestrutura (nomeia só a variável). Escolha da pasta
(`pick_data_dir` da stack-control, devolve `StackSettings`; validação `stack/data_dir.rs::check` com os estados
`forbidden`, `notDirectory`, `notWritable`, `notCanonical`, `missing`; erro `dataDirInvalid`) e edição da porta
(`save_stack_settings`, 1 a 65535) são exclusivas da stack-control, em "Configurações" > "Infraestrutura".
