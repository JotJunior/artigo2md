# Contracts: desktop-processing — comandos Tauri (IPC) novos

> **[PROPOSTA — a validar na implementação]** Interfaces novas do próprio app (webview ↔ núcleo Rust); não
> descrevem API existente. A mecânica (`#[tauri::command]`, `generate_handler!`, `invoke` só por
> `desktop/src/lib/api.ts`, erro `AppError`, `tauri::ipc::Channel` com capability vazia) é a da `desktop-projects`
> (fonte: `docs/specs/desktop-projects/contracts/commands.md`, "Regras gerais"; `desktop/src-tauri/src/lib.rs`).
> Modelos: `../data-model.md`, seção 2. Chamadas HTTP: `project-api-usage.md` (A1..A11).

Regras gerais (herdadas): comandos `async`, nomes `snake_case`, argumentos e retornos `camelCase`; nenhum comando
recebe caminho, URL, host ou porta; porta vem de `project_config::client_for`; ids `u64` > 0 (`0` → `notFound` sem
chamar a API); erro = rejeição com `AppError` (`apiUnavailable`, `apiError` com `{status, code, message}`, `io`,
`operationInProgress`, `invalidParams` do `.env`); log via `AppState::logged` (só código, FR-030); nenhum comando
repete pedido sozinho. Nenhum código de erro novo é criado (`ErrorCode` herdado sem mudança).

| Comando | Argumentos | Retorno | Chamadas | Notas |
|---------|------------|---------|----------|-------|
| `get_processing_snapshot` | `projectId` | `ProcessingSnapshot` | A1 | só ativos + contagem + `hasAnyResult` |
| `get_jobs` | `jobIds: number[]` (1..50) | `JobSummary[]` (na ordem pedida; id com 404 omitido) | A3 × n, até 4 simultâneos | >50 ou vazio → `invalidParams` sem chamar |
| `cancel_job` | `jobId` | `JobSummary` | A4 | 409 `invalid_transition` → `apiError` |
| `get_job_details` | `jobId` | `JobDetails` | A3 + A5 | |
| `get_document_result` | `documentId` | `DocumentResultOutcome` | A6 | 404 `no_result` → `{result: null}` |
| `get_document_history` | `documentId`, `offset` | `HistoryPage` | A8 (`limit=100`) | |
| `retry_document` | `projectId`, `documentId` | `RequeueOutcome` | A1 → A3 (`latest_job_id`) → A9 | status relido ≠ `failed`/`cancelled` (ou documento fora do projeto) → rejeita `invalidParams` sem A9; a interface mostra "O status do documento mudou" e reconsulta |
| `reprocess_document` | `projectId`, `documentId`, `engine` | `RequeueOutcome` | A1 → A9 | `engine` fora dos 5 → `invalidParams` sem chamar; status relido ≠ `succeeded`/`failed`/`cancelled` → `invalidParams` sem A9 |
| `get_consumer_status` | — | `ConsumerHealth` | A11 | |
| `open_project_events` | `projectId`, `onEvent: Channel<LiveBatch>` | `StreamEnd` (ao terminar) | A2 | aborta o fluxo anterior; erro antes de abrir → rejeição (`apiError` 404/503, `apiUnavailable`) |
| `close_project_events` | — | `boolean` (havia fluxo) | — | idempotente |
| `export_project_markdown` | `projectId` | `ExportOutcome` | diálogo nativo → A10 | uma por vez (`operationInProgress`); cancelado → `{saved: false}` sem A10 |

## Wrappers em `api.ts` (TS)

`getProcessingSnapshot`, `getJobs`, `cancelJob`, `getJobDetails`, `getDocumentResult`, `getDocumentHistory`,
`retryDocument`, `reprocessDocument`, `getConsumerStatus`, `openProjectEvents(projectId, onBatch)` (cria o
`Channel`), `closeProjectEvents`, `exportProjectMarkdown`. Acrescentados no fim de `api.ts`, sem alterar os
existentes.
