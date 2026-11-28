//! Modelos IPC da área de processamento (data-model.md, seção 2; `camelCase` na serialização). Nenhum campo carrega
//! caminho de arquivo: `path` e `markdown_path` da API são descartados aqui, e `ActiveDocument.name` guarda só o
//! último componente do `path` (FR-030). Valores de `status` e `event_type` passam como texto.

use std::path::Path;

use serde::Serialize;

use crate::api_types::Job;
use crate::processing_types::{
    ConsumerStatus, DocumentResult, DocumentStatusDetailed, HistoryEvent, HistoryPage, JobAttempt,
    LiveEvent, Quality,
};

/// Tamanho fixo da página do histórico (`limit` de `GET /v1/documents/{id}/history`; faixa da API 1..500).
pub const HISTORY_PAGE_SIZE: u64 = 100;

/// Foto dos documentos com job ativo do projeto (A1 filtrado para `pending`/`running`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProcessingSnapshot {
    pub project_id: i64,
    pub active: Vec<ActiveDocument>,
    pub active_count: u32,
    pub has_any_result: bool,
}

/// Documento com job ativo. `name` é o último componente do caminho; o caminho nunca sai do Rust.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ActiveDocument {
    pub document_id: i64,
    pub name: String,
    pub status: String,
    pub latest_job_id: Option<i64>,
    pub latest_job_requested_at: Option<String>,
}

/// Último componente de `path`; sem componente utilizável, "Documento <id>" (nunca o caminho inteiro).
pub fn document_name(path: &str, document_id: i64) -> String {
    Path::new(path)
        .file_name()
        .and_then(|name| name.to_str())
        .filter(|name| !name.is_empty())
        .map(str::to_string)
        .unwrap_or_else(|| format!("Documento {document_id}"))
}

impl From<DocumentStatusDetailed> for ActiveDocument {
    fn from(d: DocumentStatusDetailed) -> Self {
        Self {
            document_id: d.document_id,
            name: document_name(&d.path, d.document_id),
            status: d.status,
            latest_job_id: d.latest_job_id,
            latest_job_requested_at: d.latest_job_requested_at,
        }
    }
}

/// Resumo de um job (`Job` da API).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobSummary {
    pub id: i64,
    pub document_id: i64,
    pub requested_engine: String,
    pub status: String,
    pub requested_at: String,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
    pub error_summary: Option<String>,
}

impl From<Job> for JobSummary {
    fn from(j: Job) -> Self {
        Self {
            id: j.id,
            document_id: j.document_id,
            requested_engine: j.requested_engine,
            status: j.status,
            requested_at: j.requested_at,
            started_at: j.started_at,
            finished_at: j.finished_at,
            error_summary: j.error_summary,
        }
    }
}

/// Nota de qualidade exatamente como a API a enviou (sem converter escala nem arredondar).
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct QualityView {
    pub score: f64,
    pub accepted: bool,
    pub tables_found: i64,
    pub tables_expected: i64,
    pub chars_per_page: f64,
    pub issues: Vec<String>,
}

impl From<Quality> for QualityView {
    fn from(q: Quality) -> Self {
        Self {
            score: q.score,
            accepted: q.accepted,
            tables_found: q.tables_found,
            tables_expected: q.tables_expected,
            chars_per_page: q.chars_per_page,
            issues: q.issues,
        }
    }
}

/// Uma tentativa de um job; `id`, `job_id` e `created_at` não são usados.
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AttemptView {
    pub position: i64,
    pub engine: String,
    pub seconds: f64,
    pub quality: Option<QualityView>,
    pub error: Option<String>,
}

impl From<JobAttempt> for AttemptView {
    fn from(a: JobAttempt) -> Self {
        Self {
            position: a.position,
            engine: a.engine,
            seconds: a.seconds,
            quality: a.quality.map(QualityView::from),
            error: a.error,
        }
    }
}

/// Retorno de `get_job_details`: job e tentativas (dois GETs).
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct JobDetails {
    pub job: JobSummary,
    pub attempts: Vec<AttemptView>,
}

/// Resultado vigente de um documento (sem `markdown_path`).
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CurrentResult {
    pub job_id: i64,
    pub engine: String,
    pub quality: Option<QualityView>,
    pub warnings: Vec<String>,
    pub created_at: String,
    pub attempts: Vec<AttemptView>,
}

impl From<DocumentResult> for CurrentResult {
    fn from(r: DocumentResult) -> Self {
        Self {
            job_id: r.result.job_id,
            engine: r.result.engine,
            quality: r.result.quality.map(QualityView::from),
            warnings: r.result.warnings,
            created_at: r.result.created_at,
            attempts: r.attempts.into_iter().map(AttemptView::from).collect(),
        }
    }
}

/// Retorno de `get_document_result`: `404 no_result` vira `result: null` (não é erro de tela).
#[derive(Debug, Clone, PartialEq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DocumentResultOutcome {
    pub result: Option<CurrentResult>,
}

/// Um evento do histórico; `project_id` e `document_id` não são usados.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HistoryItem {
    pub id: i64,
    pub job_id: Option<i64>,
    pub event_type: String,
    pub occurred_at: String,
    pub message: String,
}

impl From<HistoryEvent> for HistoryItem {
    fn from(e: HistoryEvent) -> Self {
        Self {
            id: e.id,
            job_id: e.job_id,
            event_type: e.event_type,
            occurred_at: e.occurred_at,
            message: e.message,
        }
    }
}

/// Página do histórico. `next_offset` é `offset + 100` se vieram 100 eventos; menos que isso é a última página.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct HistoryPageView {
    pub events: Vec<HistoryItem>,
    pub offset: u64,
    pub next_offset: Option<u64>,
}

impl HistoryPageView {
    pub fn new(page: HistoryPage, offset: u64) -> Self {
        let full = page.events.len() as u64 >= HISTORY_PAGE_SIZE;
        Self {
            events: page.events.into_iter().map(HistoryItem::from).collect(),
            offset,
            next_offset: full.then_some(offset + HISTORY_PAGE_SIZE),
        }
    }
}

/// Estado do consumidor e da publicadora da fila (`GET /v1/status`); `last_event_at` não é usado.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ConsumerHealth {
    pub consumer_connected: bool,
    pub publisher_connected: bool,
}

impl From<ConsumerStatus> for ConsumerHealth {
    fn from(s: ConsumerStatus) -> Self {
        Self {
            consumer_connected: s.consumer.connected,
            publisher_connected: s.publisher.connected,
        }
    }
}

/// Tipo do evento ao vivo entregue ao webview.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum LiveKind {
    Progress,
    JobState,
    Warning,
}

/// Evento ao vivo; `emitted_at` não é usado.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LiveItem {
    pub kind: LiveKind,
    pub job_id: i64,
    pub document_id: i64,
    pub attempt: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<String>,
    pub message: String,
}

impl From<LiveEvent> for LiveItem {
    fn from(e: LiveEvent) -> Self {
        match e {
            LiveEvent::Progress(p) => Self {
                kind: LiveKind::Progress,
                job_id: p.job_id,
                document_id: p.document_id,
                attempt: p.attempt,
                status: None,
                message: p.message,
            },
            LiveEvent::JobState(s) => Self {
                kind: LiveKind::JobState,
                job_id: s.job_id,
                document_id: s.document_id,
                attempt: s.attempt,
                status: Some(s.status),
                message: s.message,
            },
            LiveEvent::Warning(w) => Self {
                kind: LiveKind::Warning,
                job_id: w.job_id,
                document_id: w.document_id,
                attempt: w.attempt,
                status: None,
                message: w.message,
            },
        }
    }
}

/// Lote de eventos entregue por `Channel` (Decision 3), marcado com projeto e geração do fluxo.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct LiveBatch {
    pub project_id: u64,
    pub generation: u64,
    pub events: Vec<LiveItem>,
}

/// Motivo do fim do fluxo.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum StreamEndReason {
    Closed,
    Superseded,
    ReadTimeout,
    FrameTooLarge,
}

/// Retorno de `open_project_events` quando o fluxo termina.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StreamEnd {
    pub reason: StreamEndReason,
    pub generation: u64,
}

/// Retorno de `retry_document` e `reprocess_document`: 202 ou 503 `broker_unavailable` com `job` no corpo.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RequeueOutcome {
    pub job: JobSummary,
    pub failed_to_queue: bool,
}

/// Retorno de `export_project_markdown`: nunca o caminho do destino (FR-030).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ExportOutcome {
    pub saved: bool,
    pub size_bytes: Option<u64>,
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::processing_types::{
        ConsumerPart, LastResult, LiveJobState, LiveProgress, LiveWarning, PublisherPart,
        ResultBody,
    };
    use serde_json::{json, Value};

    fn to_json<T: Serialize>(value: &T) -> Value {
        serde_json::to_value(value).unwrap()
    }

    fn quality() -> Quality {
        Quality {
            score: 87.5,
            accepted: true,
            tables_found: 2,
            tables_expected: 3,
            chars_per_page: 1450.25,
            issues: vec!["Tabela 3 não encontrada.".into()],
        }
    }

    fn attempt(position: i64, quality: Option<Quality>) -> JobAttempt {
        JobAttempt {
            id: 90,
            job_id: 91,
            position,
            engine: "docling".into(),
            seconds: 12.34,
            quality,
            error: None,
            created_at: "2026-01-01T00:00:00+00:00".into(),
        }
    }

    #[test]
    fn active_document_keeps_only_the_file_name() {
        let doc = DocumentStatusDetailed {
            document_id: 3,
            project_id: 7,
            source_id: 1,
            path: "/segredo/pasta/artigo.pdf".into(),
            status: "running".into(),
            latest_job_id: Some(5),
            latest_job_requested_at: Some("2026-01-01T00:00:00+00:00".into()),
            last_result: Some(LastResult {
                job_id: 5,
                engine: "docling".into(),
            }),
        };
        let out = to_json(&ActiveDocument::from(doc));
        assert_eq!(
            out,
            json!({"documentId": 3, "name": "artigo.pdf", "status": "running", "latestJobId": 5,
                   "latestJobRequestedAt": "2026-01-01T00:00:00+00:00"})
        );
        assert!(
            !out.to_string().contains("segredo"),
            "o caminho não sai do Rust"
        );
        assert_eq!(document_name("/", 9), "Documento 9");
        assert_eq!(document_name("", 9), "Documento 9");
        assert_eq!(document_name("a/b/c.pdf/", 9), "c.pdf");
    }

    #[test]
    fn job_summary_and_quality_are_camel_case_and_exact() {
        let job = Job {
            id: 5,
            project_id: 7,
            document_id: 3,
            requested_engine: "auto".into(),
            status: "failed".into(),
            requested_at: "2026-01-01T00:00:00+00:00".into(),
            started_at: None,
            finished_at: None,
            error_summary: Some("Falhou".into()),
        };
        let out = to_json(&JobSummary::from(job));
        assert_eq!(out["requestedEngine"], "auto");
        assert_eq!(out["errorSummary"], "Falhou");
        assert!(out.get("projectId").is_none(), "project_id não é repassado");
        let q = to_json(&QualityView::from(quality()));
        assert_eq!(q["score"], 87.5, "nota sem mudar de escala");
        assert_eq!(q["tablesFound"], 2);
        assert_eq!(q["charsPerPage"], 1450.25);
    }

    #[test]
    fn attempts_and_current_result_drop_internal_fields() {
        let view = to_json(&AttemptView::from(attempt(1, Some(quality()))));
        assert_eq!(view["position"], 1);
        assert_eq!(view["quality"]["accepted"], true);
        for dropped in ["id", "jobId", "createdAt", "job_id"] {
            assert!(view.get(dropped).is_none(), "{dropped} não deve aparecer");
        }
        assert!(to_json(&AttemptView::from(attempt(2, None)))["quality"].is_null());
        let current = CurrentResult::from(DocumentResult {
            result: ResultBody {
                job_id: 5,
                markdown_path: "/dados/segredo.md".into(),
                engine: "docling".into(),
                quality: None,
                warnings: vec!["Aviso".into()],
                created_at: "2026-01-01T00:00:00+00:00".into(),
            },
            attempts: vec![attempt(1, None)],
        });
        let out = to_json(&DocumentResultOutcome {
            result: Some(current),
        });
        assert_eq!(out["result"]["jobId"], 5);
        assert!(out["result"]["quality"].is_null());
        assert!(
            !out.to_string().contains("segredo"),
            "markdown_path é descartado"
        );
        assert!(to_json(&DocumentResultOutcome { result: None })["result"].is_null());
    }

    #[test]
    fn history_page_computes_next_offset() {
        let event = |id: i64| HistoryEvent {
            id,
            project_id: 7,
            document_id: Some(3),
            job_id: if id % 2 == 0 { Some(5) } else { None },
            event_type: "job_created".into(),
            occurred_at: "2026-01-01T00:00:00+00:00".into(),
            message: "Job criado.".into(),
        };
        let full = HistoryPageView::new(
            HistoryPage {
                events: (1..=100).map(event).collect(),
            },
            200,
        );
        assert_eq!((full.offset, full.next_offset), (200, Some(300)));
        let short = HistoryPageView::new(
            HistoryPage {
                events: (1..=99).map(event).collect(),
            },
            300,
        );
        assert_eq!(short.next_offset, None);
        let out = to_json(&short);
        assert_eq!(out["events"][0]["eventType"], "job_created");
        assert!(out["events"][0].get("documentId").is_none());
        assert!(out["nextOffset"].is_null());
    }

    #[test]
    fn consumer_health_maps_the_two_flags() {
        let health = ConsumerHealth::from(ConsumerStatus {
            consumer: ConsumerPart {
                connected: false,
                last_event_at: Some("2026-01-01T00:00:00+00:00".into()),
            },
            publisher: PublisherPart { connected: true },
        });
        assert_eq!(
            to_json(&health),
            json!({"consumerConnected": false, "publisherConnected": true})
        );
    }

    #[test]
    fn live_items_and_stream_models_use_camel_case() {
        let progress = to_json(&LiveItem::from(LiveEvent::Progress(LiveProgress {
            job_id: 5,
            document_id: 3,
            attempt: Some(1),
            message: "Convertendo".into(),
            emitted_at: Some("2026-01-01T00:00:00Z".into()),
        })));
        assert_eq!(progress["kind"], "progress");
        assert!(progress.get("status").is_none());
        assert!(progress.get("emittedAt").is_none());
        let state = to_json(&LiveItem::from(LiveEvent::JobState(LiveJobState {
            job_id: 5,
            document_id: 3,
            attempt: None,
            status: "pending".into(),
            message: "Job criado.".into(),
        })));
        assert_eq!(state["kind"], "jobState");
        assert_eq!(state["status"], "pending");
        assert!(state["attempt"].is_null());
        let warning = to_json(&LiveItem::from(LiveEvent::Warning(LiveWarning {
            job_id: 5,
            document_id: 3,
            attempt: Some(2),
            message: "Falha passageira".into(),
            emitted_at: None,
        })));
        assert_eq!(warning["kind"], "warning");
        let batch = to_json(&LiveBatch {
            project_id: 7,
            generation: 2,
            events: vec![],
        });
        assert_eq!(
            batch,
            json!({"projectId": 7, "generation": 2, "events": []})
        );
        let end = to_json(&StreamEnd {
            reason: StreamEndReason::ReadTimeout,
            generation: 2,
        });
        assert_eq!(end, json!({"reason": "readTimeout", "generation": 2}));
        assert_eq!(to_json(&StreamEndReason::FrameTooLarge), "frameTooLarge");
        assert_eq!(to_json(&StreamEndReason::Superseded), "superseded");
        assert_eq!(to_json(&StreamEndReason::Closed), "closed");
    }

    #[test]
    fn outcomes_serialize_without_paths() {
        assert_eq!(
            to_json(&ExportOutcome {
                saved: true,
                size_bytes: Some(1234)
            }),
            json!({"saved": true, "sizeBytes": 1234})
        );
        assert_eq!(
            to_json(&ExportOutcome {
                saved: false,
                size_bytes: None
            }),
            json!({"saved": false, "sizeBytes": null})
        );
        let requeue = to_json(&RequeueOutcome {
            job: JobSummary {
                id: 6,
                document_id: 3,
                requested_engine: "mineru".into(),
                status: "failed".into(),
                requested_at: "2026-01-01T00:00:00+00:00".into(),
                started_at: None,
                finished_at: None,
                error_summary: None,
            },
            failed_to_queue: true,
        });
        assert_eq!(requeue["failedToQueue"], true);
        assert_eq!(requeue["job"]["requestedEngine"], "mineru");
    }
}
