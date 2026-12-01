# Data Model: desktop-processing

**Feature**: `desktop-processing` | **Date**: 2026-11-28 | **Spec**: [spec.md](./spec.md)

Sem persistência própria: tudo vive em memória na sessão (núcleo Rust e webview). Três camadas:

1. **DTOs da API (EXISTENTE)** — formato `snake_case` da project-api, desserializados no Rust; campos
   desconhecidos ignorados (sem `deny_unknown_fields`, como em `api_types.rs`). Fonte de cada campo citada.
2. **Modelos IPC (PROPOSTA)** — o que o Rust devolve ao webview, `camelCase` (`#[serde(rename_all = "camelCase")]`,
   padrão de `project_model.rs`). Nenhum caminho de arquivo (`path`, `markdown_path`, destino do zip) entra aqui.
3. **Estado do store (PROPOSTA)** — `processing.svelte.ts`, só no webview.

Textos (`message`, `error`, `error_summary`, `issues`, `warnings`) são **texto puro** em todas as camadas (FR-032).
Status ficam como texto para tolerar valores novos (padrão de `api_types.rs`; FR-031: desconhecido →
"Status desconhecido" por `statusDisplay`).

## 1. DTOs da API — EXISTENTE (Rust, `processing_types.rs`)

### Entity: Job — reutilizado de `api_types.rs::Job`

| Campo | Tipo | Fonte |
|-------|------|-------|
| `id`, `project_id`, `document_id` | int | `routes/jobs.py:73`, `job_to_json` |
| `requested_engine` | str | idem |
| `status` | str (`pending`, `running`, `succeeded`, `failed`, `cancelled`) | idem; `store/models.py:18` |
| `requested_at` | str ISO 8601 | idem |
| `started_at`, `finished_at` | str ou `null` | idem |
| `error_summary` | str ou `null` | idem |

**State transitions** (fonte: `store/models.py:18-19`, `FINAL_JOB_STATUSES`; `store/repository.py:66-72`,
`_TRANSITIONS`; `routes/jobs.py`, `cancel_job`):
`pending → running → succeeded | failed`; `pending → failed` (publicação na fila não confirmada);
`pending | running → cancelled`; final não muda (cancelar final = 409
`invalid_transition`).

### Entity: Quality

| Campo | Tipo | Fonte |
|-------|------|-------|
| `score` | número 0..100 | `routes/jobs.py:87`, `quality_to_json`; faixa: `store/models.py`, `QualityRecord.__post_init__` |
| `accepted` | bool | idem |
| `tables_found`, `tables_expected` | int | idem |
| `chars_per_page` | número | idem |
| `issues` | lista de str | idem |

### Entity: JobAttempt (`Attempt` da API)

| Campo | Tipo | Fonte |
|-------|------|-------|
| `id`, `job_id`, `position` | int | `routes/jobs.py:100`, `attempt_to_json` |
| `engine` | str | idem |
| `seconds` | número | idem |
| `quality` | `Quality` ou `null` | idem |
| `error` | str ou `null` | idem |
| `created_at` | str ISO 8601 | idem |

`GET /v1/jobs/{job_id}/attempts` → `{"attempts": [Attempt]}` (fonte: `routes/jobs.py:261-264`).

### Entity: ResultBody (`Result` da API)

| Campo | Tipo | Fonte |
|-------|------|-------|
| `job_id` | int | `routes/results.py:49`, `result_to_json` |
| `markdown_path` | str | idem — **lido e descartado** no Rust; nunca vai ao webview nem ao log (FR-030) |
| `engine` | str | idem |
| `quality` | `Quality` ou `null` | idem |
| `warnings` | lista de str | idem |
| `created_at` | str | idem |

`GET /v1/documents/{document_id}/result` → `{"result": Result, "attempts": [Attempt]}` (fonte:
`routes/results.py:81-93`); `GET /v1/jobs/{job_id}/result` → `Result` (fonte: `routes/results.py:96`).

### Entity: HistoryEvent

| Campo | Tipo | Fonte |
|-------|------|-------|
| `id`, `project_id` | int | `routes/results.py:60`, `history_event_to_json` |
| `document_id`, `job_id` | int ou `null` | idem |
| `event_type` | str (13 valores de `EVENT_TYPES`) | idem; `store/models.py:22` |
| `occurred_at` | str ISO 8601 | idem |
| `message` | str | idem |

`GET /v1/documents/{document_id}/history?limit=&offset=` → `{"events": [HistoryEvent]}`; `limit` 1..500,
`offset` ≥ 0 (fonte: `routes/results.py:32,39-40,117-126`).

### Entity: DocumentStatusDetailed

Mesma resposta de `GET /v1/projects/{project_id}/documents` já usada pela `desktop-projects`, lida com mais campos
(Decision 7 da research):

| Campo | Tipo | Fonte |
|-------|------|-------|
| `document_id`, `project_id`, `source_id` | int | `http-api.md`, "Representações" (`DocumentStatus`) |
| `path` | str | idem — usado só para derivar o nome do arquivo (último componente); nunca ao log |
| `status` | str (`not_processed` + status de job) | idem; `store/models.py:38` |
| `latest_job_id` | int ou `null` | idem |
| `latest_job_requested_at` | str ou `null` | idem |
| `last_result` | `{job_id, markdown_path, engine, score, accepted, created_at}` ou `null` | idem — lidos `job_id` e `engine` |

### Entity: ConsumerStatus

`GET /v1/status` → `{"consumer": {"connected": bool, "last_event_at": str|null}, "publisher": {"connected": bool}}`
(fonte: `routes/status.py:17-26`). Usados só os dois `connected`.

### Entity: LiveEvent (quadro SSE)

Formato do quadro: `event: <nome>\ndata: <json numa linha>\n\n`; comentário `: keep-alive\n\n` a cada 15 s
(fonte: `live.py:33-34,81`).

| `event` | `data` | Fonte |
|---------|--------|-------|
| `progress` | `job_id` int, `document_id` int, `attempt` int, `message` str, `emitted_at` str | `live.py:85-87` |
| `job_state` | `job_id` int, `document_id` int, `attempt` int ou `null`, `status` str, `message` str | `live.py:93` |
| `warning` | `job_id` int, `document_id` int, `attempt` int, `message` str, `emitted_at` str | `live-events.md`, tabela |

Quadro com outro `event`, `data` ausente, não-JSON ou sem `job_id`/`document_id` inteiros → descartado (FR-031).

## 2. Modelos IPC — PROPOSTA (Rust `processing_model.rs` ↔ TS `processing-types.ts`)

| Modelo | Campos (camelCase) | Origem |
|--------|--------------------|--------|
| `ProcessingSnapshot` | `projectId`, `active: ActiveDocument[]`, `activeCount`, `hasAnyResult` | `DocumentStatusDetailed` filtrado |
| `ActiveDocument` | `documentId`, `name` (último componente do `path`), `status`, `latestJobId`, `latestJobRequestedAt` | idem, só `pending`/`running` |
| `JobSummary` | `id`, `documentId`, `requestedEngine`, `status`, `requestedAt`, `startedAt`, `finishedAt`, `errorSummary` | `Job` |
| `AttemptView` | `position`, `engine`, `seconds`, `quality: QualityView \| null`, `error` | `JobAttempt` (sem `id`, `job_id`, `created_at` não usados) |
| `QualityView` | `score`, `accepted`, `tablesFound`, `tablesExpected`, `charsPerPage`, `issues` | `Quality` |
| `JobDetails` | `job: JobSummary`, `attempts: AttemptView[]` | dois GETs |
| `CurrentResult` | `jobId`, `engine`, `quality`, `warnings`, `createdAt`, `attempts: AttemptView[]` | `GET .../result` (sem `markdownPath`) |
| `DocumentResultOutcome` | `result: CurrentResult \| null` | `404 no_result` → `null` |
| `HistoryPage` | `events: HistoryItem[]`, `offset`, `nextOffset: number \| null` | `nextOffset` = `offset + 100` se vieram 100 eventos, senão `null` |
| `HistoryItem` | `id`, `jobId`, `eventType`, `occurredAt`, `message` | `HistoryEvent` |
| `ConsumerHealth` | `consumerConnected`, `publisherConnected` | `ConsumerStatus` |
| `LiveBatch` | `projectId`, `generation`, `events: LiveItem[]` | lote de quadros (Decision 3) |
| `LiveItem` | `kind` (`progress`\|`jobState`\|`warning`), `jobId`, `documentId`, `attempt: number \| null`, `status?`, `message` | `LiveEvent` |
| `StreamEnd` | `reason` (`closed`\|`superseded`\|`readTimeout`\|`frameTooLarge`), `generation` | fim do fluxo |
| `RequeueOutcome` | `job: JobSummary`, `failedToQueue: boolean` | 202 ou 503 `broker_unavailable` com `job` |
| `ExportOutcome` | `saved: boolean`, `sizeBytes: number \| null` | sem caminho |

Ids são inteiros > 0 (`u64` nos argumentos; `0` → `notFound` sem chamar a API, padrão de `check_id`).

## 3. Estado do store — PROPOSTA (`processing.svelte.ts`)

### Entity: MonitorState (por projeto aberto)

| Campo | Tipo | Regra |
|-------|------|-------|
| `projectId` | number | troca, ou saída da aba "Processamento" → limpa tudo, inclusive a lista de finalizados, e fecha o fluxo (FR-009; research, Decision 10, nota de 2026-11-30) |
| `generation` | number | lote/resposta de geração antiga é descartado |
| `rows` | Map<documentId, MonitorRow> | só ativos |
| `finished` | MonitorRow[] | finalizados nesta sessão (US1-3); no máximo 200, o mais antigo sai primeiro **[PROPOSTA]** (research Decision 17) |
| `finishedCounts` | `{succeeded, failed, cancelled}` | contadores do resumo; seguem contando as linhas que saíram de `finished` |
| `finalJobs` | Map<jobId, status final> | guarda do FR-013 |
| `stream` | `idle \| connecting \| live \| interrupted \| gone \| refused` | FR-008 |
| `retryDelayMs` | number | 1000, 2000, 4000, 5000… **[PROPOSTA]** |
| `consumerWarning` | boolean | FR-011 |
| `visibleLimit` | number | 50, +50 por "Mostrar mais" **[PROPOSTA]** |

### Entity: MonitorRow

`documentId`, `name` (`null` quando só chegou evento ao vivo e a consulta ainda não o trouxe), `status`, `jobId`, `requestedEngine` (de `get_jobs`, pode faltar enquanto carrega),
`requestedAt`, `attempt`, `lastMessage` (texto do último `progress`/`job_state`), `warnings: string[]` (eventos
`warning` da sessão, FR-017), `cancelPending: boolean`.

**State transitions da linha**: entra por snapshot (`pending`/`running`) ou por `job_state pending` de job novo;
`progress`/`warning` atualizam `attempt`/`lastMessage`/`warnings` sem mudar status final; `job_state` final ou
resposta do cancelamento → sai de `rows`, vai a `finished`, `finalJobs[jobId]` gravado; reconsulta prevalece
sobre o que veio ao vivo (FR-010), exceto que um job já final não volta a ativo (FR-013).

### Entity: HistoryState (por documento selecionado)

`documentId`, `events: HistoryItem[]`, `nextOffset`, `jobs: Map<jobId, JobDetails | "loading" | erro>`
(sob demanda), `current: CurrentResult | null`, `partErrors` (falhas parciais, FR-019).

### Entity: ExportState

`running: boolean` (FR-028), `lastOutcome`, `error`.
