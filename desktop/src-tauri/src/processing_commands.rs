//! Comandos da área de processamento (contracts/commands.md, "Comandos Tauri novos"). Os comandos são finos: leem a
//! porta das configurações, montam o `ApiClient` (sempre 127.0.0.1) e delegam às funções `*_with`, que os testes
//! exercitam contra o servidor simulado (`test_http.rs`/`test_sse.rs`). Nenhum comando repete pedido sozinho (FR-034)
//! e o log só leva o código do erro, nunca `message`, nome de documento nem caminho (FR-030).
//!
//! Traz `ProcessingState`, o fluxo ao vivo (`open_project_events`/`close_project_events`) e os comandos de leitura do
//! monitor (`get_processing_snapshot`, `get_jobs`, `get_consumer_status`).

use std::future::Future;
use std::path::PathBuf;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll, Waker};
use std::time::Duration;

use tauri::async_runtime::JoinHandle;
use tauri::ipc::Channel;
use tauri::{AppHandle, State};
use tauri_plugin_dialog::DialogExt;

use crate::api_client::processing::SSE_READ_TIMEOUT;
use crate::api_client::processing::{check_engine, Enqueued};
use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::live_stream::{into_batch, FrameParser, FrameTooLarge};
use crate::processing_model::{
    ActiveDocument, AttemptView, ConsumerHealth, CurrentResult, DocumentResultOutcome,
    ExportOutcome, HistoryPageView, JobDetails, JobSummary, LiveBatch, ProcessingSnapshot,
    RequeueOutcome, StreamEnd, StreamEndReason,
};
use crate::processing_types::DocumentStatusDetailed;
use crate::project_config::client_for;
use crate::stack::config::StackContext;
use crate::state::AppState;
use crate::zip_export::{save_export, ExportGuard};

// ---- Estado ----

/// Estado da área de processamento gerido pelo Tauri: o fluxo ao vivo corrente (no máximo um), o contador de
/// geração que marca os lotes e a trava da exportação em andamento (usada por `zip_export.rs`).
#[derive(Default)]
pub struct ProcessingState {
    /// Fluxo corrente: geração e a tarefa que lê o corpo SSE.
    stream: Mutex<Option<(u64, JoinHandle<()>)>>,
    /// Última geração entregue; uma abertura nova a incrementa e, com isso, torna antigas as anteriores.
    generation: AtomicU64,
    /// Há uma exportação do app em andamento (uma por vez, `operationInProgress`).
    pub exporting: AtomicBool,
}

impl ProcessingState {
    /// Começa uma geração nova: aborta o fluxo anterior (a conexão cai quando a tarefa é descartada) e devolve o número
    /// da nova geração.
    fn begin_generation(&self) -> u64 {
        let mut slot = self.stream.lock().unwrap_or_else(|e| e.into_inner());
        let generation = self.generation.fetch_add(1, Ordering::SeqCst) + 1;
        if let Some((_, previous)) = slot.take() {
            previous.abort();
        }
        generation
    }

    fn is_current(&self, generation: u64) -> bool {
        self.generation.load(Ordering::SeqCst) == generation
    }

    /// Registra a tarefa de leitura da geração; se outra abertura já passou à frente, a tarefa é abortada.
    fn register(&self, generation: u64, handle: JoinHandle<()>) {
        let mut slot = self.stream.lock().unwrap_or_else(|e| e.into_inner());
        if self.is_current(generation) {
            *slot = Some((generation, handle));
        } else {
            handle.abort();
        }
    }

    /// Libera o registro da geração quando o fluxo termina sozinho (não mexe no de uma geração mais nova).
    fn release(&self, generation: u64) {
        let mut slot = self.stream.lock().unwrap_or_else(|e| e.into_inner());
        if slot.as_ref().is_some_and(|(g, _)| *g == generation) {
            *slot = None;
        }
    }

    /// `close_project_events`: aborta o fluxo corrente, se houver, e invalida aberturas ainda em curso. Idempotente.
    pub fn close_stream(&self) -> bool {
        let mut slot = self.stream.lock().unwrap_or_else(|e| e.into_inner());
        self.generation.fetch_add(1, Ordering::SeqCst);
        match slot.take() {
            Some((_, handle)) => {
                handle.abort();
                true
            }
            None => false,
        }
    }
}

// ---- Entrega do resultado da tarefa de leitura ao comando (sem `tokio` direto) ----

struct Slot<T> {
    value: Option<T>,
    closed: bool,
    waker: Option<Waker>,
}

/// Lado que entrega o motivo do fim; se for descartado sem enviar (tarefa abortada), o receptor vê `None`.
pub(crate) struct Reporter<T>(Arc<Mutex<Slot<T>>>);

/// Lado que espera o motivo do fim.
pub(crate) struct Waiter<T>(Arc<Mutex<Slot<T>>>);

pub(crate) fn channel<T>() -> (Reporter<T>, Waiter<T>) {
    let slot = Arc::new(Mutex::new(Slot {
        value: None,
        closed: false,
        waker: None,
    }));
    (Reporter(Arc::clone(&slot)), Waiter(slot))
}

impl<T> Reporter<T> {
    pub(crate) fn send(self, value: T) {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        slot.value = Some(value);
    }
}

impl<T> Drop for Reporter<T> {
    fn drop(&mut self) {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        slot.closed = true;
        if let Some(waker) = slot.waker.take() {
            waker.wake();
        }
    }
}

impl<T> Future for Waiter<T> {
    type Output = Option<T>;

    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Option<T>> {
        let mut slot = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(value) = slot.value.take() {
            return Poll::Ready(Some(value));
        }
        if slot.closed {
            return Poll::Ready(None);
        }
        slot.waker = Some(cx.waker().clone());
        Poll::Pending
    }
}

// ---- Funções testáveis ----

/// Lê o corpo SSE até acabar: cada pedaço vira no máximo um lote entregue por `send` (que devolve `false` quando o
/// webview não recebe mais). Leitura parada → `ReadTimeout`; quadro acima do teto → `FrameTooLarge`; fim normal ou
/// conexão cortada → `Closed` (quem reconecta é o store do webview, Decision 4).
async fn read_stream(
    mut response: reqwest::Response,
    project_id: u64,
    generation: u64,
    send: impl Fn(LiveBatch) -> bool,
) -> StreamEndReason {
    let mut parser = FrameParser::new();
    loop {
        match response.chunk().await {
            Ok(Some(bytes)) => match parser.feed(&bytes) {
                Ok(events) => {
                    if let Some(batch) = into_batch(project_id, generation, events) {
                        if !send(batch) {
                            return StreamEndReason::Closed;
                        }
                    }
                }
                Err(FrameTooLarge) => return StreamEndReason::FrameTooLarge,
            },
            Ok(None) => return StreamEndReason::Closed,
            Err(e) if e.is_timeout() => return StreamEndReason::ReadTimeout,
            Err(_) => return StreamEndReason::Closed,
        }
    }
}

/// `open_project_events`: aborta o fluxo anterior, abre A2 e devolve o motivo do fim quando o fluxo termina. Recusa
/// antes de abrir (404/503 → `apiError`, porta fora → `apiUnavailable`, id 0 → `notFound`) volta como erro.
pub async fn open_project_events_with(
    processing: &ProcessingState,
    client: &ApiClient,
    project_id: u64,
    read_timeout: Duration,
    send: impl Fn(LiveBatch) -> bool + Send + 'static,
) -> AppResult<StreamEnd> {
    let generation = processing.begin_generation();
    let response = client
        .open_events_with_read_timeout(project_id, read_timeout)
        .await?;
    if !processing.is_current(generation) {
        return Ok(StreamEnd {
            reason: StreamEndReason::Superseded,
            generation,
        });
    }
    let (reporter, waiter) = channel();
    let handle = tauri::async_runtime::spawn(async move {
        let reason = read_stream(response, project_id, generation, send).await;
        reporter.send(reason);
    });
    processing.register(generation, handle);
    // `None`: a tarefa foi abortada (nova abertura ou `close_project_events`).
    let reason = waiter.await.unwrap_or(StreamEndReason::Superseded);
    processing.release(generation);
    Ok(StreamEnd { reason, generation })
}

/// Teto de ids por chamada de `get_jobs` [PROPOSTA] (research Decision 9).
pub const MAX_JOB_IDS: usize = 50;
/// Pedidos simultâneos de `get_jobs` [PROPOSTA] (research Decision 9).
pub const JOB_FETCH_CONCURRENCY: usize = 4;

/// Id `0` nunca existe: recusa antes de chamar a API (mesmo padrão de `check_id` do cliente).
fn require_id(id: u64) -> AppResult<u64> {
    if id == 0 {
        Err(AppError::new(ErrorCode::NotFound, "id 0 nunca existe"))
    } else {
        Ok(id)
    }
}

/// 404 da API (`apiError` com `status == 404`).
fn is_api_404(e: &AppError) -> bool {
    e.code == ErrorCode::ApiError && e.api().is_some_and(|a| a.status == 404)
}

/// Roda `f` para cada id em ondas de até `limit` tarefas simultâneas e devolve os resultados na ordem pedida.
async fn map_limited<T, F, Fut>(ids: &[u64], limit: usize, f: F) -> Vec<AppResult<T>>
where
    T: Send + 'static,
    F: Fn(u64) -> Fut,
    Fut: Future<Output = AppResult<T>> + Send + 'static,
{
    let mut out = Vec::with_capacity(ids.len());
    for wave in ids.chunks(limit.max(1)) {
        let handles: Vec<_> = wave
            .iter()
            .map(|&id| tauri::async_runtime::spawn(f(id)))
            .collect();
        for handle in handles {
            out.push(handle.await.unwrap_or_else(|_| {
                Err(AppError::new(
                    ErrorCode::ApiUnavailable,
                    "tarefa de leitura interrompida",
                ))
            }));
        }
    }
    out
}

/// `get_processing_snapshot`: A1 filtrado para `pending`/`running`, com a contagem e se algum documento já tem
/// resultado (habilita a exportação).
pub async fn get_processing_snapshot_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<ProcessingSnapshot> {
    let documents = client
        .list_documents_detailed(require_id(project_id)?)
        .await?;
    let has_any_result = documents.iter().any(|d| d.last_result.is_some());
    let active: Vec<ActiveDocument> = documents
        .into_iter()
        .filter(|d| d.status == "pending" || d.status == "running")
        .map(ActiveDocument::from)
        .collect();
    Ok(ProcessingSnapshot {
        project_id: i64::try_from(project_id).unwrap_or(i64::MAX),
        active_count: u32::try_from(active.len()).unwrap_or(u32::MAX),
        active,
        has_any_result,
    })
}

/// `get_jobs`: 1..=50 ids, até 4 pedidos simultâneos, na ordem pedida; job com 404 é omitido. Vazio ou acima do teto
/// → `invalidParams`; id `0` → `notFound`; ambos sem chamar a API.
pub async fn get_jobs_with(client: &ApiClient, job_ids: &[u64]) -> AppResult<Vec<JobSummary>> {
    if job_ids.is_empty() || job_ids.len() > MAX_JOB_IDS {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "quantidade de jobs fora de 1..50",
        ));
    }
    for &id in job_ids {
        require_id(id)?;
    }
    let results = map_limited(job_ids, JOB_FETCH_CONCURRENCY, |id| {
        let client = client.clone();
        async move { client.get_job(id).await }
    })
    .await;
    let mut jobs = Vec::with_capacity(results.len());
    for result in results {
        match result {
            Ok(job) => jobs.push(JobSummary::from(job)),
            Err(e) if is_api_404(&e) => {}
            Err(e) => return Err(e),
        }
    }
    Ok(jobs)
}

/// `get_consumer_status`: A11 → `ConsumerHealth`.
pub async fn get_consumer_status_with(client: &ApiClient) -> AppResult<ConsumerHealth> {
    client.consumer_status().await.map(ConsumerHealth::from)
}

/// `cancel_job`: A4 sem corpo. 409 `invalid_transition` (job já final) e 404 voltam como `apiError`.
pub async fn cancel_job_with(client: &ApiClient, job_id: u64) -> AppResult<JobSummary> {
    client
        .cancel_job(require_id(job_id)?)
        .await
        .map(JobSummary::from)
}

/// `get_job_details`: A3 + A5 → `JobDetails` (job e tentativas na ordem da API).
pub async fn get_job_details_with(client: &ApiClient, job_id: u64) -> AppResult<JobDetails> {
    let id = require_id(job_id)?;
    let job = client.get_job(id).await?;
    let attempts = client.job_attempts(id).await?;
    Ok(JobDetails {
        job: JobSummary::from(job),
        attempts: attempts.into_iter().map(AttemptView::from).collect(),
    })
}

/// `get_document_result`: A6. 404 `no_result` (documento sem resultado) vira `result: null`; 404 `not_found` e
/// qualquer outro erro seguem como erro.
pub async fn get_document_result_with(
    client: &ApiClient,
    document_id: u64,
) -> AppResult<DocumentResultOutcome> {
    match client.document_result(require_id(document_id)?).await {
        Ok(result) => Ok(DocumentResultOutcome {
            result: Some(CurrentResult::from(result)),
        }),
        Err(e)
            if e.api()
                .is_some_and(|a| a.status == 404 && a.code == "no_result") =>
        {
            Ok(DocumentResultOutcome { result: None })
        }
        Err(e) => Err(e),
    }
}

/// `get_document_history`: A8 com `limit=100` e o `offset` pedido; `nextOffset` só quando a página veio cheia.
pub async fn get_document_history_with(
    client: &ApiClient,
    document_id: u64,
    offset: u64,
) -> AppResult<HistoryPageView> {
    let page = client
        .document_history(require_id(document_id)?, offset)
        .await?;
    Ok(HistoryPageView::new(page, offset))
}

/// Relê A1 e confere que o documento existe no projeto e está num dos `allowed` (FR-020, FR-022): o webview nunca
/// decide pelo estado que viu. Devolve o documento relido; falha de conferência → `invalidParams` sem chamar A9.
async fn reread_document(
    client: &ApiClient,
    project_id: u64,
    document_id: u64,
    allowed: &[&str],
) -> AppResult<DocumentStatusDetailed> {
    let document_id = require_id(document_id)?;
    let documents = client
        .list_documents_detailed(require_id(project_id)?)
        .await?;
    let found = documents
        .into_iter()
        .find(|d| u64::try_from(d.document_id).is_ok_and(|id| id == document_id));
    match found {
        Some(d) if allowed.contains(&d.status.as_str()) => Ok(d),
        Some(_) => Err(AppError::new(
            ErrorCode::InvalidParams,
            "status do documento mudou",
        )),
        None => Err(AppError::new(
            ErrorCode::InvalidParams,
            "documento fora do projeto",
        )),
    }
}

fn requeue_outcome(enqueued: Enqueued) -> RequeueOutcome {
    RequeueOutcome {
        job: JobSummary::from(enqueued.job),
        failed_to_queue: enqueued.failed_to_queue,
    }
}

/// `retry_document`: relê A1 (documento do projeto com status `failed`/`cancelled`), lê o motor pedido do último
/// job (A3) e chama A9 com ele. 503 `broker_unavailable` com `job` → `failedToQueue`; 409 e 422 → `apiError`.
pub async fn retry_document_with(
    client: &ApiClient,
    project_id: u64,
    document_id: u64,
) -> AppResult<RequeueOutcome> {
    let document =
        reread_document(client, project_id, document_id, &["failed", "cancelled"]).await?;
    let job_id = document
        .latest_job_id
        .and_then(|id| u64::try_from(id).ok())
        .ok_or_else(|| AppError::new(ErrorCode::InvalidParams, "documento sem job anterior"))?;
    let job = client.get_job(job_id).await?;
    client
        .enqueue_document_engine(document_id, &job.requested_engine)
        .await
        .map(requeue_outcome)
}

/// `reprocess_document`: confere `engine` entre os cinco antes de qualquer chamada, relê A1 (status
/// `succeeded`/`failed`/`cancelled`) e chama A9 com o motor escolhido no corpo.
pub async fn reprocess_document_with(
    client: &ApiClient,
    project_id: u64,
    document_id: u64,
    engine: &str,
) -> AppResult<RequeueOutcome> {
    check_engine(engine)?;
    reread_document(
        client,
        project_id,
        document_id,
        &["succeeded", "failed", "cancelled"],
    )
    .await?;
    client
        .enqueue_document_engine(document_id, engine)
        .await
        .map(requeue_outcome)
}

/// Nome sugerido ao diálogo de salvar: o mesmo formato do `Content-Disposition` da API (Decision 13).
fn export_file_name(project_id: u64) -> String {
    format!("projeto-{project_id}.zip")
}

/// `export_project_markdown`: uma exportação por vez (`operationInProgress`), diálogo nativo ANTES de qualquer pedido
/// (cancelado → `saved: false` sem chamar A10) e gravação por `zip_export::save_export`. `pick` abre o diálogo com o
/// nome sugerido e devolve o caminho escolhido; ele nunca vem do webview e nunca volta a ele (FR-030).
pub async fn export_project_with<P, Fut>(
    processing: &ProcessingState,
    client: &ApiClient,
    project_id: u64,
    pick: P,
) -> AppResult<ExportOutcome>
where
    P: FnOnce(String) -> Fut,
    Fut: Future<Output = AppResult<Option<PathBuf>>>,
{
    let project_id = require_id(project_id)?;
    let _guard = ExportGuard::acquire(&processing.exporting)?;
    let Some(dest) = pick(export_file_name(project_id)).await? else {
        return Ok(ExportOutcome {
            saved: false,
            size_bytes: None,
        });
    };
    let size = save_export(client, project_id, &dest).await?;
    Ok(ExportOutcome {
        saved: true,
        size_bytes: Some(size),
    })
}

// ---- Comandos ----

#[tauri::command]
pub async fn open_project_events(
    state: State<'_, AppState>,
    processing: State<'_, ProcessingState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    on_event: Channel<LiveBatch>,
) -> Result<StreamEnd, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => {
            open_project_events_with(
                &processing,
                &c,
                project_id,
                SSE_READ_TIMEOUT,
                move |batch| on_event.send(batch).is_ok(),
            )
            .await
        }
        Err(e) => Err(e),
    };
    state.logged(result)
}

/// Idempotente: sem fluxo aberto devolve `false`.
#[tauri::command]
pub async fn close_project_events(
    processing: State<'_, ProcessingState>,
) -> Result<bool, AppError> {
    Ok(processing.close_stream())
}

#[tauri::command]
pub async fn get_processing_snapshot(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<ProcessingSnapshot, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_processing_snapshot_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn get_jobs(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    job_ids: Vec<u64>,
) -> Result<Vec<JobSummary>, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_jobs_with(&c, &job_ids).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn get_consumer_status(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<ConsumerHealth, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_consumer_status_with(&c).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn cancel_job(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    job_id: u64,
) -> Result<JobSummary, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => cancel_job_with(&c, job_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn get_job_details(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    job_id: u64,
) -> Result<JobDetails, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_job_details_with(&c, job_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn get_document_result(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
) -> Result<DocumentResultOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_document_result_with(&c, document_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn get_document_history(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
    offset: u64,
) -> Result<HistoryPageView, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_document_history_with(&c, document_id, offset).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn retry_document(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    document_id: u64,
) -> Result<RequeueOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => retry_document_with(&c, project_id, document_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn reprocess_document(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    document_id: u64,
    engine: String,
) -> Result<RequeueOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => reprocess_document_with(&c, project_id, document_id, &engine).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

/// Abre o diálogo nativo de salvar (pelo Rust, em segundo plano) e devolve o caminho escolhido; `None` se cancelado.
async fn pick_export_destination(app: AppHandle, file_name: String) -> AppResult<Option<PathBuf>> {
    let picked = tauri::async_runtime::spawn_blocking(move || {
        app.dialog()
            .file()
            .set_file_name(file_name)
            .add_filter("ZIP", &["zip"])
            .blocking_save_file()
    })
    .await
    .map_err(|_| AppError::new(ErrorCode::Io, "diálogo de salvar interrompido"))?;
    picked
        .map(|p| {
            p.into_path()
                .map_err(|_| AppError::new(ErrorCode::Io, "destino escolhido não é um caminho"))
        })
        .transpose()
}

#[tauri::command]
pub async fn export_project_markdown(
    app: AppHandle,
    state: State<'_, AppState>,
    processing: State<'_, ProcessingState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<ExportOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => {
            export_project_with(&processing, &c, project_id, |name| {
                pick_export_destination(app, name)
            })
            .await
        }
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::error::ErrorCode;
    use crate::live_stream::MAX_FRAME_BYTES;
    use crate::processing_model::LiveKind;
    use crate::test_http::run;
    use crate::test_sse::{self, SseServer, Step};

    const LONG: Duration = Duration::from_secs(30);

    type Seen = Arc<Mutex<Vec<LiveBatch>>>;

    fn collector() -> (Seen, impl Fn(LiveBatch) -> bool + Send + 'static) {
        let seen: Seen = Arc::new(Mutex::new(Vec::new()));
        let sink = Arc::clone(&seen);
        (seen, move |b| {
            sink.lock().unwrap().push(b);
            true
        })
    }

    #[test]
    fn batches_arrive_in_order_with_project_and_generation_and_the_end_is_closed() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::job_state(8, 3, None, "pending", "Job criado.")),
            Step::Pause(Duration::from_millis(30)),
            Step::Raw(test_sse::keep_alive()),
            Step::Raw(test_sse::progress(8, 3, 1, "Convertendo.")),
            Step::Pause(Duration::from_millis(30)),
            Step::Raw(test_sse::warning(8, 3, 1, "Aviso.")),
            Step::Close,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let (seen, send) = collector();
        let end = run(open_project_events_with(&state, &client, 7, LONG, send)).unwrap();
        assert_eq!(end.reason, StreamEndReason::Closed);
        assert_eq!(end.generation, 1);
        let seen = seen.lock().unwrap();
        let kinds: Vec<LiveKind> = seen
            .iter()
            .flat_map(|b| b.events.iter().map(|e| e.kind))
            .collect();
        assert_eq!(
            kinds,
            [LiveKind::JobState, LiveKind::Progress, LiveKind::Warning]
        );
        assert!(seen.iter().all(|b| (b.project_id, b.generation) == (7, 1)));
        let reqs = server.requests();
        assert_eq!(reqs[0].target, "/v1/projects/7/events");
    }

    #[test]
    fn a_new_open_supersedes_the_previous_stream() {
        let server = SseServer::start(|i, _| {
            if i == 0 {
                test_sse::Reply::Stream(vec![
                    Step::Raw(test_sse::progress(1, 1, 1, "primeiro")),
                    Step::Hold,
                ])
            } else {
                test_sse::Reply::Stream(vec![
                    Step::Raw(test_sse::progress(2, 2, 1, "segundo")),
                    Step::Close,
                ])
            }
        });
        let client = ApiClient::new(server.port).unwrap();
        let state = Arc::new(ProcessingState::default());
        let (first_seen, first_send) = collector();
        let (second_seen, second_send) = collector();
        let (first, second) = run(async {
            let first = {
                let (state, client) = (Arc::clone(&state), client.clone());
                tauri::async_runtime::spawn(async move {
                    open_project_events_with(&state, &client, 7, LONG, first_send).await
                })
            };
            // Espera o primeiro lote para só então abrir o segundo fluxo.
            while first_seen.lock().unwrap().is_empty() {
                std::thread::sleep(Duration::from_millis(10));
            }
            let second = open_project_events_with(&state, &client, 7, LONG, second_send).await;
            (first.await.unwrap(), second)
        });
        let (first, second) = (first.unwrap(), second.unwrap());
        assert_eq!(
            (first.reason, first.generation),
            (StreamEndReason::Superseded, 1)
        );
        assert_eq!(
            (second.reason, second.generation),
            (StreamEndReason::Closed, 2)
        );
        assert_eq!(second_seen.lock().unwrap()[0].generation, 2);
        server.stop.store(true, Ordering::SeqCst);
    }

    #[test]
    fn close_aborts_the_open_stream_and_is_idempotent() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(1, 1, 1, "a")),
            Step::Hold,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = Arc::new(ProcessingState::default());
        assert!(!state.close_stream(), "sem fluxo: false");
        let (seen, send) = collector();
        let end = run(async {
            let open = {
                let (state, client) = (Arc::clone(&state), client.clone());
                tauri::async_runtime::spawn(async move {
                    open_project_events_with(&state, &client, 7, LONG, send).await
                })
            };
            while seen.lock().unwrap().is_empty() {
                std::thread::sleep(Duration::from_millis(10));
            }
            assert!(state.close_stream(), "havia fluxo");
            assert!(!state.close_stream(), "segunda chamada: false");
            open.await.unwrap()
        })
        .unwrap();
        assert_eq!(end.reason, StreamEndReason::Superseded);
        server.stop.store(true, Ordering::SeqCst);
    }

    #[test]
    fn a_stalled_read_ends_with_read_timeout_after_delivering_what_came() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(1, 1, 1, "antes de parar")),
            Step::Hold,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let (seen, send) = collector();
        let end = run(open_project_events_with(
            &state,
            &client,
            7,
            Duration::from_millis(250),
            send,
        ))
        .unwrap();
        assert_eq!(end.reason, StreamEndReason::ReadTimeout);
        assert_eq!(seen.lock().unwrap().len(), 1);
        server.stop.store(true, Ordering::SeqCst);
    }

    #[test]
    fn a_frame_over_one_mib_ends_with_frame_too_large() {
        let mut big = test_sse::oversized(MAX_FRAME_BYTES);
        let tail = big.split_off(big.len() / 2);
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(1, 1, 1, "antes")),
            Step::Raw(big),
            Step::Raw(tail),
            Step::Close,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let (seen, send) = collector();
        let end = run(open_project_events_with(&state, &client, 7, LONG, send)).unwrap();
        assert_eq!(end.reason, StreamEndReason::FrameTooLarge);
        assert_eq!(
            seen.lock().unwrap().len(),
            1,
            "o lote anterior foi entregue"
        );
    }

    #[test]
    fn a_cut_connection_ends_as_closed() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(1, 1, 1, "a")),
            Step::Abort,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let (seen, send) = collector();
        let end = run(open_project_events_with(&state, &client, 7, LONG, send)).unwrap();
        assert_eq!(end.reason, StreamEndReason::Closed);
        assert_eq!(seen.lock().unwrap().len(), 1);
    }

    #[test]
    fn a_webview_that_stops_receiving_ends_the_stream() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(1, 1, 1, "a")),
            Step::Pause(Duration::from_millis(30)),
            Step::Raw(test_sse::progress(1, 1, 1, "b")),
            Step::Close,
        ]);
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let end = run(open_project_events_with(&state, &client, 7, LONG, |_| {
            false
        }))
        .unwrap();
        assert_eq!(end.reason, StreamEndReason::Closed);
    }

    #[test]
    fn refusals_before_opening_are_rejected_and_do_not_leave_a_stream_registered() {
        let server = SseServer::start(|i, _| match i {
            0 => test_sse::not_found(),
            1 => test_sse::too_many_streams(),
            _ => test_sse::Reply::Stream(vec![Step::Close]),
        });
        let client = ApiClient::new(server.port).unwrap();
        let state = ProcessingState::default();
        let not_found =
            run(open_project_events_with(&state, &client, 7, LONG, |_| true)).unwrap_err();
        assert_eq!(not_found.code, ErrorCode::ApiError);
        assert_eq!(not_found.api().unwrap().status, 404);
        assert_eq!(not_found.api().unwrap().code, "not_found");
        let refused =
            run(open_project_events_with(&state, &client, 7, LONG, |_| true)).unwrap_err();
        assert_eq!(refused.api().unwrap().status, 503);
        assert_eq!(refused.api().unwrap().code, "too_many_streams");
        assert!(!state.close_stream(), "nada ficou registrado");
        // Porta sem servidor → apiUnavailable; id 0 → notFound sem chamar a API.
        let dead = ApiClient::new(1).unwrap();
        let unavailable =
            run(open_project_events_with(&state, &dead, 7, LONG, |_| true)).unwrap_err();
        assert_eq!(unavailable.code, ErrorCode::ApiUnavailable);
        let before = server.requests().len();
        let zero = run(open_project_events_with(&state, &client, 0, LONG, |_| true)).unwrap_err();
        assert_eq!(zero.code, ErrorCode::NotFound);
        assert_eq!(server.requests().len(), before);
    }

    // ---- leitura do monitor ----

    use crate::test_http::{error_json, job_json, ok_json, Canned, TestServer};
    use serde_json::{json, Value};

    // Amostra montada campo a campo a partir de `document_status_to_json`/`result_summary_to_json`
    // (`routes/documents.py`); ids, caminhos e datas são só de teste.
    fn document_json(id: i64, status: &str, with_result: bool) -> Value {
        json!({"document_id": id, "project_id": 7, "source_id": 1, "path": format!("/segredo/pasta/doc{id}.pdf"),
               "status": status, "latest_job_id": 10 + id, "latest_job_requested_at": "2026-01-01T00:00:00+00:00",
               "last_result": if with_result {
                   json!({"job_id": 9, "markdown_path": "/segredo/md/x.md", "engine": "docling", "score": 80.0,
                          "accepted": true, "created_at": "2026-01-01T00:00:00+00:00"})
               } else { Value::Null }})
    }

    #[test]
    fn snapshot_keeps_only_active_documents_and_never_exposes_paths() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"documents": [
                    document_json(1, "pending", false),
                    document_json(2, "running", false),
                    document_json(3, "succeeded", true),
                    document_json(4, "failed", false),
                    document_json(5, "cancelled", false),
                    document_json(6, "not_processed", false),
                ]}),
            )
        });
        let snapshot = run(get_processing_snapshot_with(&server.client(), 7)).unwrap();
        assert_eq!(snapshot.active_count, 2);
        let ids: Vec<i64> = snapshot.active.iter().map(|d| d.document_id).collect();
        assert_eq!(ids, [1, 2]);
        assert_eq!(snapshot.active[0].name, "doc1.pdf");
        assert_eq!(snapshot.active[0].status, "pending");
        assert_eq!(snapshot.active[0].latest_job_id, Some(11));
        assert!(snapshot.has_any_result, "o documento 3 tem resultado");
        assert_eq!(snapshot.project_id, 7);
        let wire = serde_json::to_string(&snapshot).unwrap();
        assert!(
            !wire.contains("segredo"),
            "nenhum caminho sai do Rust: {wire}"
        );
        assert_eq!(server.requests()[0].target, "/v1/projects/7/documents");
    }

    #[test]
    fn snapshot_without_any_result_or_active_document_is_empty() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"documents": [document_json(4, "failed", false)]}),
            )
        });
        let snapshot = run(get_processing_snapshot_with(&server.client(), 7)).unwrap();
        assert_eq!((snapshot.active_count, snapshot.has_any_result), (0, false));
        assert!(snapshot.active.is_empty());
    }

    #[test]
    fn snapshot_of_a_missing_project_is_an_api_error() {
        let server = TestServer::start(|_| error_json(404, "not_found", "Projeto não encontrado."));
        let e = run(get_processing_snapshot_with(&server.client(), 7)).unwrap_err();
        assert_eq!(
            (e.code, e.api().unwrap().status),
            (ErrorCode::ApiError, 404)
        );
    }

    #[test]
    fn get_jobs_keeps_the_requested_order_and_omits_404() {
        let server = TestServer::start(|req| match req.target.as_str() {
            "/v1/jobs/30" => ok_json(200, job_json(30, 3, "running")),
            "/v1/jobs/10" => ok_json(200, job_json(10, 1, "pending")),
            "/v1/jobs/20" => error_json(404, "not_found", "Job não encontrado."),
            other => error_json(500, "inesperado", other),
        });
        let jobs = run(get_jobs_with(&server.client(), &[30, 20, 10])).unwrap();
        let ids: Vec<i64> = jobs.iter().map(|j| j.id).collect();
        assert_eq!(ids, [30, 10]);
        assert_eq!(jobs[0].status, "running");
        assert_eq!(server.requests().len(), 3);
    }

    #[test]
    fn get_jobs_propagates_any_error_other_than_404() {
        let server = TestServer::start(|req| {
            if req.target == "/v1/jobs/2" {
                error_json(500, "internal", "Falha interna.")
            } else {
                ok_json(200, job_json(1, 1, "pending"))
            }
        });
        let e = run(get_jobs_with(&server.client(), &[1, 2])).unwrap_err();
        assert_eq!(
            (e.code, e.api().unwrap().status),
            (ErrorCode::ApiError, 500)
        );
    }

    #[test]
    fn get_jobs_refuses_empty_oversized_and_zero_ids_without_calling() {
        let server = TestServer::start(|_| ok_json(200, job_json(1, 1, "pending")));
        let c = server.client();
        assert_eq!(
            run(get_jobs_with(&c, &[])).unwrap_err().code,
            ErrorCode::InvalidParams
        );
        let too_many: Vec<u64> = (1..=51).collect();
        assert_eq!(
            run(get_jobs_with(&c, &too_many)).unwrap_err().code,
            ErrorCode::InvalidParams
        );
        assert_eq!(
            run(get_jobs_with(&c, &[4, 0, 5])).unwrap_err().code,
            ErrorCode::NotFound
        );
        assert!(server.requests().is_empty());
        // O teto é inclusivo: 50 ids passam.
        let fifty: Vec<u64> = (1..=50).collect();
        assert_eq!(run(get_jobs_with(&c, &fifty)).unwrap().len(), 50);
    }

    #[test]
    fn map_limited_never_exceeds_the_concurrency_limit_and_keeps_order() {
        use std::sync::atomic::AtomicUsize;
        let (in_flight, peak) = (Arc::new(AtomicUsize::new(0)), Arc::new(AtomicUsize::new(0)));
        let ids: Vec<u64> = (1..=10).collect();
        let results = run(map_limited(&ids, 4, |id| {
            let (in_flight, peak) = (Arc::clone(&in_flight), Arc::clone(&peak));
            async move {
                let now = in_flight.fetch_add(1, Ordering::SeqCst) + 1;
                peak.fetch_max(now, Ordering::SeqCst);
                std::thread::sleep(Duration::from_millis(30));
                in_flight.fetch_sub(1, Ordering::SeqCst);
                Ok(id * 2)
            }
        }));
        let values: Vec<u64> = results.into_iter().map(|r| r.unwrap()).collect();
        assert_eq!(values, [2, 4, 6, 8, 10, 12, 14, 16, 18, 20]);
        assert!(peak.load(Ordering::SeqCst) <= 4, "pico {peak:?}");
    }

    #[test]
    fn consumer_status_maps_to_health_and_zero_ids_are_not_found() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"consumer": {"connected": false, "last_event_at": null},
                       "publisher": {"connected": true}}),
            )
        });
        let health = run(get_consumer_status_with(&server.client())).unwrap();
        assert_eq!(
            (health.consumer_connected, health.publisher_connected),
            (false, true)
        );
        assert_eq!(server.requests()[0].target, "/v1/status");
        let before = server.requests().len();
        let e = run(get_processing_snapshot_with(&server.client(), 0)).unwrap_err();
        assert_eq!(e.code, ErrorCode::NotFound);
        assert_eq!(server.requests().len(), before, "id 0 não chama a API");
    }

    // ---- cancelamento, detalhes, resultado e histórico ----

    // Amostras montadas campo a campo a partir de `quality_to_json`/`attempt_to_json` (`routes/jobs.py`),
    // `result_to_json`/`history_event_to_json` (`routes/results.py`); valores são só de teste.
    fn quality_value() -> Value {
        json!({"score": 82.5, "accepted": true, "tables_found": 2, "tables_expected": 2,
               "chars_per_page": 1500.0, "issues": ["tabela dividida"]})
    }

    fn attempt_value(position: i64, engine: &str, quality: Value, error: Value) -> Value {
        json!({"id": 100 + position, "job_id": 11, "position": position, "engine": engine, "seconds": 3.5,
               "quality": quality, "error": error, "created_at": "2026-01-01T00:00:00+00:00"})
    }

    fn history_value(id: i64) -> Value {
        json!({"id": id, "project_id": 7, "document_id": 5, "job_id": 11, "event_type": "job_succeeded",
               "occurred_at": "2026-01-01T00:00:00+00:00", "message": "Conversão concluída."})
    }

    #[test]
    fn cancel_job_posts_without_body_and_maps_the_job() {
        let server = TestServer::start(|_| ok_json(200, job_json(11, 5, "cancelled")));
        let job = run(cancel_job_with(&server.client(), 11)).unwrap();
        assert_eq!((job.id, job.status.as_str()), (11, "cancelled"));
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("POST", "/v1/jobs/11/cancel")
        );
        assert!(req.body.is_empty());
    }

    #[test]
    fn cancel_job_final_job_is_an_api_error_and_zero_id_is_not_found() {
        let server = TestServer::start(|_| {
            error_json(
                409,
                "invalid_transition",
                "A operação não é permitida no estado atual.",
            )
        });
        let e = run(cancel_job_with(&server.client(), 11)).unwrap_err();
        assert_eq!(e.code, ErrorCode::ApiError);
        let api = e.api().unwrap();
        assert_eq!((api.status, api.code.as_str()), (409, "invalid_transition"));
        let before = server.requests().len();
        let zero = run(cancel_job_with(&server.client(), 0)).unwrap_err();
        assert_eq!(zero.code, ErrorCode::NotFound);
        assert_eq!(server.requests().len(), before);
    }

    #[test]
    fn job_details_joins_job_and_attempts_with_null_quality() {
        let server = TestServer::start(|req| {
            if req.target.ends_with("/attempts") {
                ok_json(
                    200,
                    json!({"attempts": [
                        attempt_value(1, "docling", Value::Null, json!("falha do motor")),
                        attempt_value(2, "pymupdf", quality_value(), Value::Null),
                    ]}),
                )
            } else {
                ok_json(200, job_json(11, 5, "succeeded"))
            }
        });
        let details = run(get_job_details_with(&server.client(), 11)).unwrap();
        let targets: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
        assert_eq!(targets, ["/v1/jobs/11", "/v1/jobs/11/attempts"]);
        assert_eq!(details.job.document_id, 5);
        assert_eq!(details.attempts.len(), 2);
        assert!(details.attempts[0].quality.is_none());
        assert_eq!(details.attempts[0].error.as_deref(), Some("falha do motor"));
        let q = details.attempts[1].quality.as_ref().unwrap();
        assert_eq!((q.score, q.tables_found), (82.5, 2));
        assert_eq!(q.issues, ["tabela dividida"]);
    }

    #[test]
    fn job_details_404_is_an_api_error() {
        let server = TestServer::start(|_| error_json(404, "not_found", "Job não encontrado."));
        let e = run(get_job_details_with(&server.client(), 11)).unwrap_err();
        assert_eq!(e.api().unwrap().status, 404);
        assert_eq!(server.requests().len(), 1, "sem A5 se A3 falhou");
    }

    #[test]
    fn document_result_maps_without_markdown_path_and_tolerates_null_quality() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"result": {"job_id": 11, "markdown_path": "/segredo/md/x.md", "engine": "docling",
                                   "quality": Value::Null, "warnings": ["aviso 1"],
                                   "created_at": "2026-01-01T00:00:00+00:00"},
                       "attempts": [attempt_value(1, "docling", quality_value(), Value::Null)]}),
            )
        });
        let outcome = run(get_document_result_with(&server.client(), 5)).unwrap();
        let result = outcome.result.unwrap();
        assert_eq!((result.job_id, result.engine.as_str()), (11, "docling"));
        assert!(result.quality.is_none());
        assert_eq!(result.warnings, ["aviso 1"]);
        assert_eq!(result.attempts.len(), 1);
        assert_eq!(server.requests()[0].target, "/v1/documents/5/result");
        let serialized = serde_json::to_string(&result).unwrap();
        assert!(!serialized.contains("segredo") && !serialized.contains("markdown"));
    }

    #[test]
    fn document_result_no_result_is_null_but_not_found_is_an_error() {
        let no_result = TestServer::start(|_| {
            error_json(
                404,
                "no_result",
                "O documento ainda não tem resultado de conversão.",
            )
        });
        let outcome = run(get_document_result_with(&no_result.client(), 5)).unwrap();
        assert!(outcome.result.is_none());
        let missing =
            TestServer::start(|_| error_json(404, "not_found", "Documento não encontrado."));
        let e = run(get_document_result_with(&missing.client(), 5)).unwrap_err();
        assert_eq!(e.code, ErrorCode::ApiError);
        assert_eq!(e.api().unwrap().code, "not_found");
        let zero = run(get_document_result_with(&missing.client(), 0)).unwrap_err();
        assert_eq!(zero.code, ErrorCode::NotFound);
    }

    #[test]
    fn history_full_page_has_next_offset_and_short_page_is_the_last() {
        let full: Vec<Value> = (1..=100).map(history_value).collect();
        let server = TestServer::start(move |req| {
            if req.target.contains("offset=100") {
                ok_json(200, json!({"events": [history_value(101)]}))
            } else {
                ok_json(200, json!({"events": full}))
            }
        });
        let first = run(get_document_history_with(&server.client(), 5, 0)).unwrap();
        assert_eq!((first.events.len(), first.next_offset), (100, Some(100)));
        assert_eq!(
            server.requests()[0].target,
            "/v1/documents/5/history?limit=100&offset=0"
        );
        let last = run(get_document_history_with(&server.client(), 5, 100)).unwrap();
        assert_eq!((last.events.len(), last.next_offset), (1, None));
        assert_eq!(last.offset, 100);
        assert_eq!(last.events[0].event_type, "job_succeeded");
        assert_eq!(last.events[0].job_id, Some(11));
    }

    #[test]
    fn history_of_a_missing_document_is_an_api_error_and_zero_id_does_not_call() {
        let server =
            TestServer::start(|_| error_json(404, "not_found", "Documento não encontrado."));
        let e = run(get_document_history_with(&server.client(), 5, 0)).unwrap_err();
        assert_eq!(e.api().unwrap().status, 404);
        let before = server.requests().len();
        let zero = run(get_document_history_with(&server.client(), 0, 0)).unwrap_err();
        assert_eq!(zero.code, ErrorCode::NotFound);
        assert_eq!(server.requests().len(), before);
    }

    // ---- tentar de novo e reprocessar ----

    /// Servidor simulado do fluxo A1 -> (A3) -> A9; `post` responde ao POST de A9.
    fn requeue_server(
        status: &'static str,
        latest_job_engine: &'static str,
        post: impl Fn(&Value) -> Canned + Send + Sync + 'static,
    ) -> TestServer {
        TestServer::start(
            move |req| match (req.method.as_str(), req.target.as_str()) {
                ("GET", "/v1/projects/7/documents") => ok_json(
                    200,
                    json!({"documents": [document_json(5, status, false), document_json(6, "pending", false)]}),
                ),
                ("GET", "/v1/jobs/15") => {
                    let mut job = job_json(15, 5, status);
                    job["requested_engine"] = json!(latest_job_engine);
                    ok_json(200, job)
                }
                ("POST", "/v1/documents/5/jobs") => post(&req.json()),
                _ => error_json(404, "not_found", "Rota inesperada."),
            },
        )
    }

    fn accepted(_: &Value) -> Canned {
        ok_json(202, job_json(20, 5, "pending"))
    }

    fn posts(server: &TestServer) -> Vec<Value> {
        server
            .requests()
            .iter()
            .filter(|r| r.method == "POST")
            .map(|r| r.json())
            .collect()
    }

    #[test]
    fn retry_reuses_the_engine_of_the_latest_job() {
        let server = requeue_server("failed", "docling", accepted);
        let outcome = run(retry_document_with(&server.client(), 7, 5)).unwrap();
        assert_eq!((outcome.job.id, outcome.failed_to_queue), (20, false));
        let targets: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
        assert_eq!(
            targets,
            [
                "/v1/projects/7/documents",
                "/v1/jobs/15",
                "/v1/documents/5/jobs"
            ]
        );
        assert_eq!(posts(&server), [json!({"engine": "docling"})]);
    }

    #[test]
    fn retry_accepts_cancelled_and_refuses_other_status_without_posting() {
        let cancelled = requeue_server("cancelled", "auto", accepted);
        run(retry_document_with(&cancelled.client(), 7, 5)).unwrap();
        assert_eq!(posts(&cancelled), [json!({"engine": "auto"})]);
        for status in ["succeeded", "pending", "running"] {
            let server = requeue_server(status, "auto", accepted);
            let e = run(retry_document_with(&server.client(), 7, 5)).unwrap_err();
            assert_eq!(e.code, ErrorCode::InvalidParams, "status {status}");
            assert!(posts(&server).is_empty(), "status {status} não chama A9");
        }
    }

    #[test]
    fn retry_refuses_a_document_outside_the_project_zero_ids_and_missing_job() {
        let server = requeue_server("failed", "auto", accepted);
        let e = run(retry_document_with(&server.client(), 7, 99)).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidParams);
        assert!(posts(&server).is_empty());
        let before = server.requests().len();
        for (p, d) in [(0, 5), (7, 0)] {
            let e = run(retry_document_with(&server.client(), p, d)).unwrap_err();
            assert_eq!(e.code, ErrorCode::NotFound);
        }
        assert_eq!(server.requests().len() - before, 0, "id 0 não chama a API");
        let no_job = TestServer::start(|_| {
            let mut doc = document_json(5, "failed", false);
            doc["latest_job_id"] = Value::Null;
            ok_json(200, json!({"documents": [doc]}))
        });
        let e = run(retry_document_with(&no_job.client(), 7, 5)).unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidParams);
    }

    #[test]
    fn reprocess_sends_the_chosen_engine_for_each_final_status() {
        for status in ["succeeded", "failed", "cancelled"] {
            let server = requeue_server(status, "auto", accepted);
            run(reprocess_document_with(&server.client(), 7, 5, "mineru")).unwrap();
            assert_eq!(
                posts(&server),
                [json!({"engine": "mineru"})],
                "status {status}"
            );
            let targets: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
            assert!(
                !targets.contains(&"/v1/jobs/15".to_string()),
                "reprocess não lê A3"
            );
        }
    }

    #[test]
    fn reprocess_refuses_unknown_engine_before_any_call_and_changed_status_without_posting() {
        let server = requeue_server("succeeded", "auto", accepted);
        for engine in ["", "Docling", "docling ", "gpt", "auto\n"] {
            let e = run(reprocess_document_with(&server.client(), 7, 5, engine)).unwrap_err();
            assert_eq!(e.code, ErrorCode::InvalidParams, "motor {engine:?}");
        }
        assert!(
            server.requests().is_empty(),
            "motor inválido não chama nada"
        );
        for status in ["pending", "running"] {
            let server = requeue_server(status, "auto", accepted);
            let e = run(reprocess_document_with(&server.client(), 7, 5, "docling")).unwrap_err();
            assert_eq!(e.code, ErrorCode::InvalidParams, "status {status}");
            assert!(posts(&server).is_empty());
        }
    }

    #[test]
    fn requeue_maps_503_with_job_to_failed_to_queue_and_409_422_to_api_error() {
        let broker = requeue_server("failed", "auto", |_| {
            ok_json(
                503,
                json!({"error": {"code": "broker_unavailable", "message": "Fila indisponível."},
                       "job": job_json(21, 5, "failed")}),
            )
        });
        let outcome = run(reprocess_document_with(&broker.client(), 7, 5, "auto")).unwrap();
        assert_eq!((outcome.job.id, outcome.failed_to_queue), (21, true));
        let outcome = run(retry_document_with(&broker.client(), 7, 5)).unwrap();
        assert!(outcome.failed_to_queue);
        for (status, code) in [(409, "active_job_exists"), (422, "validation_failed")] {
            let server = requeue_server("failed", "auto", move |_| {
                error_json(status, code, "Recusado.")
            });
            let e = run(reprocess_document_with(&server.client(), 7, 5, "docling")).unwrap_err();
            assert_eq!(e.code, ErrorCode::ApiError);
            let api = e.api().unwrap();
            assert_eq!((api.status, api.code.as_str()), (status, code));
        }
    }

    // ---- exportação ----

    fn zip_server(body: Vec<u8>) -> TestServer {
        TestServer::start(move |_| Canned {
            status: 200,
            headers: vec![("Content-Type", "application/zip".into())],
            body: body.clone(),
        })
    }

    #[test]
    fn export_asks_the_dialog_first_and_saves_the_exact_bytes_returning_only_the_size() {
        let body: Vec<u8> = (0..70_000).map(|i| (i % 251) as u8).collect();
        let server = zip_server(body.clone());
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("saida.zip");
        let (suggested, chosen) = (Arc::new(Mutex::new(None)), dest.clone());
        let seen = Arc::clone(&suggested);
        let outcome = run(export_project_with(
            &ProcessingState::default(),
            &server.client(),
            7,
            move |name| async move {
                *seen.lock().unwrap() = Some(name);
                Ok(Some(chosen))
            },
        ))
        .unwrap();
        assert_eq!(suggested.lock().unwrap().as_deref(), Some("projeto-7.zip"));
        assert_eq!(
            outcome,
            ExportOutcome {
                saved: true,
                size_bytes: Some(body.len() as u64)
            }
        );
        assert_eq!(std::fs::read(&dest).unwrap(), body);
        let json = serde_json::to_string(&outcome).unwrap();
        assert_eq!(json, r#"{"saved":true,"sizeBytes":70000}"#);
        assert!(!json.contains(dir.path().to_str().unwrap()));
    }

    #[test]
    fn export_cancelled_in_the_dialog_does_not_call_the_api() {
        let server = zip_server(vec![1, 2, 3]);
        let processing = ProcessingState::default();
        let outcome = run(export_project_with(
            &processing,
            &server.client(),
            7,
            |_| async { Ok(None) },
        ))
        .unwrap();
        assert_eq!(
            outcome,
            ExportOutcome {
                saved: false,
                size_bytes: None
            }
        );
        assert!(server.requests().is_empty());
        assert!(
            !processing.exporting.load(Ordering::SeqCst),
            "trava liberada"
        );
    }

    #[test]
    fn a_second_simultaneous_export_is_refused_without_opening_the_dialog() {
        let server = zip_server(vec![1, 2, 3]);
        let processing = ProcessingState::default();
        let opened = Arc::new(AtomicBool::new(false));
        let flag = Arc::clone(&opened);
        let inner_server = &server;
        let outcome = run(export_project_with(
            &processing,
            &server.client(),
            7,
            |_| async {
                // Com a primeira exportação no diálogo, uma segunda é recusada sem abrir outro.
                let second =
                    export_project_with(&processing, &inner_server.client(), 7, |_| async move {
                        flag.store(true, Ordering::SeqCst);
                        Ok(None)
                    })
                    .await;
                assert_eq!(second.unwrap_err().code, ErrorCode::OperationInProgress);
                Ok(None)
            },
        ))
        .unwrap();
        assert!(!outcome.saved);
        assert!(!opened.load(Ordering::SeqCst));
        assert!(server.requests().is_empty());
    }

    #[test]
    fn export_api_error_leaves_no_file_and_releases_the_lock() {
        let server = TestServer::start(|_| error_json(404, "no_result", "Sem resultado."));
        let dir = tempfile::tempdir().unwrap();
        let dest = dir.path().join("saida.zip");
        let processing = ProcessingState::default();
        let e = run(export_project_with(
            &processing,
            &server.client(),
            7,
            |_| async { Ok(Some(dest.clone())) },
        ))
        .unwrap_err();
        assert_eq!(e.api().unwrap().code, "no_result");
        assert_eq!(std::fs::read_dir(dir.path()).unwrap().count(), 0);
        assert!(!processing.exporting.load(Ordering::SeqCst));
    }

    #[test]
    fn export_zero_project_id_is_not_found_without_dialog_or_call() {
        let server = zip_server(vec![1]);
        let e = run(export_project_with(
            &ProcessingState::default(),
            &server.client(),
            0,
            |_| async { panic!("diálogo não deve abrir") },
        ))
        .unwrap_err();
        assert_eq!(e.code, ErrorCode::NotFound);
        assert!(server.requests().is_empty());
    }

    #[test]
    fn registered_processing_commands_are_exactly_the_closed_list() {
        // Lista fechada (contracts/commands.md): o teste herdado de `project_commands` isenta as linhas
        // `processing_commands::` da proibição de nomes; esta é a guarda desse módulo. Um comando novo
        // (ou um de exclusão) no registro do Tauri precisa mudar esta lista de propósito.
        let lib =
            std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap();
        let start = lib.find("generate_handler![").unwrap();
        let end = start + lib[start..].find("])").unwrap();
        let mut registered: Vec<&str> = lib[start..end]
            .lines()
            .filter_map(|line| {
                line.trim()
                    .strip_prefix("processing_commands::")
                    .map(|name| name.trim_end_matches(','))
            })
            .collect();
        registered.sort_unstable();
        let mut expected = vec![
            "open_project_events",
            "close_project_events",
            "get_processing_snapshot",
            "get_jobs",
            "get_consumer_status",
            "cancel_job",
            "get_job_details",
            "get_document_result",
            "get_document_history",
            "retry_document",
            "reprocess_document",
            "export_project_markdown",
        ];
        expected.sort_unstable();
        assert_eq!(registered, expected);
        for name in &registered {
            assert!(
                !name.contains("delete") && !name.contains("remove"),
                "comando de exclusão registrado: {name}"
            );
        }
    }
}
