//! DTOs da project-api usados pela área de processamento (data-model.md, seção 1; contracts/project-api-usage.md).
//! Fonte de cada campo: `src/artigo2md/api/routes/{jobs,results,documents,status}.py` (`*_to_json`) e
//! `src/artigo2md/api/live.py`. JSON em `snake_case`; o cliente ignora campos desconhecidos (`http-api.md`,
//! "Versionamento"), por isso não há `deny_unknown_fields`. `Job` e `ApiErrorEnvelope` vêm de `api_types.rs` sem
//! alteração. Textos (`message`, `error`, `issues`, `warnings`) são texto puro em todas as camadas (FR-032).

use serde::Deserialize;

/// `quality_to_json` (`routes/jobs.py`). `score` fica entre 0 e 100 (`store/models.py`, `QualityRecord`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct Quality {
    pub score: f64,
    pub accepted: bool,
    pub tables_found: i64,
    pub tables_expected: i64,
    pub chars_per_page: f64,
    pub issues: Vec<String>,
}

/// `attempt_to_json` (`routes/jobs.py`): uma tentativa de um job, com `quality` nulo quando o motor falhou antes.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct JobAttempt {
    pub id: i64,
    pub job_id: i64,
    pub position: i64,
    pub engine: String,
    pub seconds: f64,
    pub quality: Option<Quality>,
    pub error: Option<String>,
    pub created_at: String,
}

/// `GET /v1/jobs/{job_id}/attempts` → `{"attempts": [Attempt]}` (`routes/jobs.py`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct AttemptList {
    pub attempts: Vec<JobAttempt>,
}

/// `result_to_json` (`routes/results.py`). `markdown_path` é lido e descartado no mapeamento: nunca vai ao webview
/// nem ao log (FR-030).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ResultBody {
    pub job_id: i64,
    pub markdown_path: String,
    pub engine: String,
    pub quality: Option<Quality>,
    pub warnings: Vec<String>,
    pub created_at: String,
}

/// `GET /v1/documents/{document_id}/result` → `{"result": Result, "attempts": [Attempt]}` (`routes/results.py`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DocumentResult {
    pub result: ResultBody,
    pub attempts: Vec<JobAttempt>,
}

/// `history_event_to_json` (`routes/results.py`). `document_id` e `job_id` podem ser `null`; `event_type` fica como
/// texto para tolerar valores novos (`store/models.py`, `EVENT_TYPES`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct HistoryEvent {
    pub id: i64,
    pub project_id: i64,
    pub document_id: Option<i64>,
    pub job_id: Option<i64>,
    pub event_type: String,
    pub occurred_at: String,
    pub message: String,
}

/// `GET /v1/documents/{document_id}/history?limit=&offset=` → `{"events": [HistoryEvent]}`.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct HistoryPage {
    pub events: Vec<HistoryEvent>,
}

/// `consumer` de `GET /v1/status` (`routes/status.py`); só `connected` é usado.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ConsumerPart {
    pub connected: bool,
    pub last_event_at: Option<String>,
}

/// `publisher` de `GET /v1/status`.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct PublisherPart {
    pub connected: bool,
}

/// `GET /v1/status` → `{"consumer": {...}, "publisher": {...}}` (`routes/status.py`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct ConsumerStatus {
    pub consumer: ConsumerPart,
    pub publisher: PublisherPart,
}

/// `last_result` de `DocumentStatus` (`result_summary_to_json`, `routes/documents.py`): só `job_id` e `engine`
/// são lidos; `markdown_path`, `score`, `accepted` e `created_at` são ignorados aqui.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct LastResult {
    pub job_id: i64,
    pub engine: String,
}

/// `document_status_to_json` (`routes/documents.py`), lido com os campos que o monitor precisa. `path` serve só
/// para derivar o nome do arquivo (último componente) e nunca é repassado nem registrado.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DocumentStatusDetailed {
    pub document_id: i64,
    pub project_id: i64,
    pub source_id: i64,
    pub path: String,
    pub status: String,
    pub latest_job_id: Option<i64>,
    pub latest_job_requested_at: Option<String>,
    pub last_result: Option<LastResult>,
}

/// `GET /v1/projects/{project_id}/documents` → `{"documents": [DocumentStatus]}`, com os campos acima.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DocumentStatusDetailedList {
    pub documents: Vec<DocumentStatusDetailed>,
}

// ── eventos ao vivo (`live.py`; `contracts/live-events.md`) ────────────────────────────────────────────────────
// Só `job_id` e `document_id` são obrigatórios: sem eles o quadro é descartado (FR-031). O resto tolera ausência
// para não derrubar o fluxo por um campo secundário.

/// `data` de `progress` (`live.py::progress_data`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct LiveProgress {
    pub job_id: i64,
    pub document_id: i64,
    #[serde(default)]
    pub attempt: Option<i64>,
    #[serde(default)]
    pub message: String,
    #[serde(default)]
    pub emitted_at: Option<String>,
}

/// `data` de `job_state` (`live.py::job_state_data`); `attempt` é `null` quando o estado vem de ação da API.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct LiveJobState {
    pub job_id: i64,
    pub document_id: i64,
    #[serde(default)]
    pub attempt: Option<i64>,
    #[serde(default)]
    pub status: String,
    #[serde(default)]
    pub message: String,
}

/// `data` de `warning` (mesmos campos de `progress`; `contracts/live-events.md`).
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct LiveWarning {
    pub job_id: i64,
    pub document_id: i64,
    #[serde(default)]
    pub attempt: Option<i64>,
    #[serde(default)]
    pub message: String,
    #[serde(default)]
    pub emitted_at: Option<String>,
}

/// Quadro SSE já interpretado.
#[derive(Debug, Clone, PartialEq)]
pub enum LiveEvent {
    Progress(LiveProgress),
    JobState(LiveJobState),
    Warning(LiveWarning),
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    // Amostras montadas campo a campo a partir das funções `*_to_json` da API (citadas no cabeçalho): não são
    // respostas reais capturadas; ids, textos e datas são só de teste.
    fn quality() -> serde_json::Value {
        json!({"score": 87.5, "accepted": true, "tables_found": 2, "tables_expected": 3,
               "chars_per_page": 1450.25, "issues": ["Tabela 3 não encontrada."]})
    }

    fn attempt(
        position: i64,
        quality: serde_json::Value,
        error: serde_json::Value,
    ) -> serde_json::Value {
        json!({"id": 10 + position, "job_id": 5, "position": position, "engine": "docling", "seconds": 12.34,
               "quality": quality, "error": error, "created_at": "2026-01-01T00:00:00+00:00"})
    }

    #[test]
    fn attempts_deserialize_with_and_without_quality() {
        let list: AttemptList = serde_json::from_value(json!({"attempts": [
            attempt(1, quality(), json!(null)),
            attempt(2, json!(null), json!("Falha no motor.")),
        ]}))
        .unwrap();
        assert_eq!(list.attempts.len(), 2);
        let first = &list.attempts[0];
        assert_eq!((first.position, first.engine.as_str()), (1, "docling"));
        let q = first.quality.as_ref().unwrap();
        assert_eq!(
            (q.score, q.accepted, q.tables_found, q.tables_expected),
            (87.5, true, 2, 3)
        );
        assert_eq!(q.issues, vec!["Tabela 3 não encontrada.".to_string()]);
        let second = &list.attempts[1];
        assert!(second.quality.is_none(), "quality nulo");
        assert_eq!(second.error.as_deref(), Some("Falha no motor."));
    }

    #[test]
    fn document_result_deserializes_and_ignores_unknown_fields() {
        let body: DocumentResult = serde_json::from_value(json!({
            "result": {"job_id": 5, "markdown_path": "/dados/x.md", "engine": "docling", "quality": quality(),
                       "warnings": ["Aviso A"], "created_at": "2026-01-01T00:00:00+00:00",
                       "campo_futuro": {"qualquer": true}},
            "attempts": [attempt(1, quality(), json!(null))],
            "outro_campo_futuro": 1
        }))
        .unwrap();
        assert_eq!(body.result.job_id, 5);
        assert_eq!(body.result.warnings, vec!["Aviso A".to_string()]);
        assert_eq!(body.attempts.len(), 1);
        let nulled: ResultBody = serde_json::from_value(json!({
            "job_id": 6, "markdown_path": "/dados/y.md", "engine": "markitdown", "quality": null,
            "warnings": [], "created_at": "2026-01-01T00:00:00+00:00"
        }))
        .unwrap();
        assert!(nulled.quality.is_none());
    }

    #[test]
    fn history_page_accepts_null_job_and_document_ids() {
        let page: HistoryPage = serde_json::from_value(json!({"events": [
            {"id": 1, "project_id": 7, "document_id": 3, "job_id": null, "event_type": "document_added",
             "occurred_at": "2026-01-01T00:00:00+00:00", "message": "Documento adicionado."},
            {"id": 2, "project_id": 7, "document_id": 3, "job_id": 5, "event_type": "tipo_novo",
             "occurred_at": "2026-01-01T00:00:01+00:00", "message": "Job criado."}
        ]}))
        .unwrap();
        assert_eq!(page.events[0].job_id, None);
        assert_eq!(page.events[1].job_id, Some(5));
        assert_eq!(
            page.events[1].event_type, "tipo_novo",
            "tipo desconhecido passa como texto"
        );
    }

    #[test]
    fn consumer_status_and_detailed_documents_deserialize() {
        let status: ConsumerStatus = serde_json::from_value(json!({
            "consumer": {"connected": false, "last_event_at": null}, "publisher": {"connected": true}
        }))
        .unwrap();
        assert!(!status.consumer.connected && status.publisher.connected);
        let docs: DocumentStatusDetailedList = serde_json::from_value(json!({"documents": [
            {"document_id": 3, "project_id": 7, "source_id": 1, "path": "/x/a/b.pdf", "status": "succeeded",
             "latest_job_id": 5, "latest_job_requested_at": "2026-01-01T00:00:00+00:00",
             "last_result": {"job_id": 5, "markdown_path": "/dados/x.md", "engine": "docling", "score": 87.5,
                             "accepted": true, "created_at": "2026-01-01T00:00:00+00:00"}},
            {"document_id": 4, "project_id": 7, "source_id": 1, "path": "/x/a/c.pdf", "status": "not_processed",
             "latest_job_id": null, "latest_job_requested_at": null, "last_result": null}
        ]}))
        .unwrap();
        let last = docs.documents[0].last_result.as_ref().unwrap();
        assert_eq!((last.job_id, last.engine.as_str()), (5, "docling"));
        assert!(docs.documents[1].last_result.is_none());
    }

    #[test]
    fn live_events_deserialize_with_the_documented_fields() {
        let progress: LiveProgress = serde_json::from_value(json!({
            "job_id": 5, "document_id": 3, "attempt": 1, "message": "Convertendo",
            "emitted_at": "2026-01-01T00:00:00Z"
        }))
        .unwrap();
        assert_eq!((progress.job_id, progress.attempt), (5, Some(1)));
        let state: LiveJobState = serde_json::from_value(json!({
            "job_id": 5, "document_id": 3, "attempt": null, "status": "pending", "message": "Job criado."
        }))
        .unwrap();
        assert_eq!((state.attempt, state.status.as_str()), (None, "pending"));
        let warning: LiveWarning = serde_json::from_value(json!({
            "job_id": 5, "document_id": 3, "attempt": 2, "message": "Falha passageira",
            "emitted_at": "2026-01-01T00:00:00Z"
        }))
        .unwrap();
        assert_eq!(warning.attempt, Some(2));
        assert!(
            serde_json::from_value::<LiveProgress>(json!({"document_id": 3, "message": "x"}))
                .is_err(),
            "sem job_id o quadro é inválido"
        );
        assert!(
            serde_json::from_value::<LiveJobState>(json!({"job_id": "5", "document_id": 3}))
                .is_err(),
            "id que não é inteiro é inválido"
        );
    }
}
