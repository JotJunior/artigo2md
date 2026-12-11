//! DTOs da API do índice usados pela aba "Índice" (desktop-index; data-model.md, "IndexStatus", "IndexDocument",
//! "SampleProposal e SampleResult"; contracts/index-api-usage.md). Fonte de cada campo:
//! `docs/specs/document-index/contracts/http-index.md` e `src/artigo2md/api/routes/index.py`
//! (`status_to_json`, `document_state_to_json`, `get_sample_proposal`, `post_sample`, `get_sample_result`,
//! `post_full_load`, `post_retry`).
//!
//! Entrada em `snake_case` (o JSON da API, sem `deny_unknown_fields`: o cliente ignora campo novo, `http-index.md`,
//! "Política de evolução do contrato"); saída para o IPC em `camelCase`. `kind`, `state` e `reason` ficam como texto
//! para tolerar valor novo (o app nunca os valida nem os reinterpreta). Os campos que a fonte marca como anuláveis
//! são `Option`; o app mostra os números como vieram e não recalcula invariantes (FR-016).
//!
//! O `message` e o `path` de um documento são texto da API, mostrado na tela; nunca vão ao registro do app (FR-036).

use serde::{Deserialize, Serialize};

/// `embedding_model` de `GET /index` (`embedding_model_to_json`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct EmbeddingModel {
    pub name: String,
    pub revision: String,
    pub dimension: u64,
}

/// `counts` de `GET /index` (`counts_to_json`): as nove contagens como a API as calcula.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct IndexCounts {
    pub total: u64,
    pub eligible: u64,
    pub indexed: u64,
    pub failed: u64,
    pub pending: u64,
    pub in_progress: u64,
    pub outdated: u64,
    pub not_eligible: u64,
    pub absent: u64,
}

/// `current_request` de `GET /index` (`current_request_to_json`): `kind` ∈ `sample, full_load, document, retry, auto,
/// rebuild` na fonte, mas guardado como texto (valor novo aparece como "pedido em andamento" na interface).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct CurrentRequest {
    pub id: u64,
    pub kind: String,
    pub done: u64,
    pub total: u64,
}

/// `GET /v1/projects/{project_id}/index` e resposta de `PATCH .../index/settings` (`status_to_json`).
/// `current_request` e `full_load_confirmed_at` são `null` na fonte quando não há pedido em curso e quando a carga
/// completa ainda não foi confirmada.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct IndexStatus {
    pub project_id: u64,
    pub embedding_model: EmbeddingModel,
    pub counts: IndexCounts,
    pub searchable_chunks: u64,
    pub auto_index: bool,
    pub full_load_confirmed_at: Option<String>,
    pub current_request: Option<CurrentRequest>,
}

/// Item de `GET .../index/documents` (`document_state_to_json`). `state` ∈ `indexed, failed, pending, in_progress,
/// outdated, not_eligible, absent`; `reason` só vem em `not_eligible`; `message` é texto fixo em português da API
/// (motivo da falha ou da inaptidão); `failed_at` só vem em `failed`; `indexed_job_id` é `null` sem indexação.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct IndexDocument {
    pub document_id: u64,
    pub path: String,
    pub state: String,
    pub reason: Option<String>,
    pub message: Option<String>,
    pub attempts: u64,
    pub failed_at: Option<String>,
    pub indexed_job_id: Option<u64>,
    pub chunk_count: u64,
}

/// `GET .../index/documents` → `{documents, total, limit, offset}` (`list_index_documents`); `total` é a contagem
/// depois de aplicar `state`, `limit` e `offset` são os efetivos.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct IndexDocumentPage {
    pub documents: Vec<IndexDocument>,
    pub total: u64,
    pub limit: u64,
    pub offset: u64,
}

/// `GET .../index/sample-proposal` → `{document_ids, size, eligible, is_full_load}` (`get_sample_proposal`).
/// A interface não exibe nem reenvia `document_ids` (index-api-usage.md).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct SampleProposal {
    pub document_ids: Vec<u64>,
    pub size: u64,
    pub eligible: u64,
    pub is_full_load: bool,
}

/// `POST .../index/sample` (202) → `{request_id, kind, document_count, is_full_load}` (`post_sample`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct SampleRequested {
    pub request_id: u64,
    pub kind: String,
    pub document_count: u64,
    pub is_full_load: bool,
}

/// `measured` de `GET .../index/sample` (`get_sample_result`).
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct SampleMeasured {
    pub seconds: f64,
    pub bytes: u64,
    pub chunks: u64,
}

/// `full_load_estimate` de `GET .../index/sample`; `label` é o texto da API (a interface o mostra com "estimativa,
/// não garantia").
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct FullLoadEstimate {
    pub label: String,
    pub documents: u64,
    pub seconds: f64,
    pub bytes: u64,
}

/// `GET .../index/sample` → resultado da amostra corrente (`get_sample_result`). Com `finished = false` os números
/// são parciais (a interface mostra "amostra em andamento"). 404 `not_found` = sem amostra pedida (ou projeto
/// inexistente) e chega como `apiError`, não como este tipo.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct SampleResult {
    pub request_id: u64,
    pub finished: bool,
    pub documents: u64,
    pub indexed: u64,
    pub failed: u64,
    pub failure_rate: f64,
    pub measured: SampleMeasured,
    pub full_load_estimate: FullLoadEstimate,
}

/// `POST .../index/full-load` (202) → `{request_id, kind, document_count}` (`post_full_load`). Repetida depois de
/// confirmada devolve o pedido existente, que pode vir com `kind = "sample"` (a amostra já foi a carga completa).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct FullLoadRequested {
    pub request_id: u64,
    pub kind: String,
    pub document_count: u64,
}

/// `POST .../index/retry` (202) → `{request_id, document_count}` (`post_retry`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all(deserialize = "snake_case", serialize = "camelCase"))]
pub struct RetryRequested {
    pub request_id: u64,
    pub document_count: u64,
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::{json, Value};

    // Exemplos literais de `http-index.md` (corpos de resposta de cada rota); nenhum campo foi acrescentado.

    #[test]
    fn status_example_from_the_contract_deserializes_and_serializes_in_camel_case() {
        // "GET /v1/projects/{project_id}/index → Response (200)", com `current_request = null`.
        let raw = json!({
            "project_id": 1,
            "embedding_model": {"name": "string", "revision": "string", "dimension": 768},
            "counts": {"total": 0, "eligible": 0, "indexed": 0, "failed": 0, "pending": 0, "in_progress": 0,
                       "outdated": 0, "not_eligible": 0, "absent": 0},
            "searchable_chunks": 0,
            "auto_index": true,
            "full_load_confirmed_at": null,
            "current_request": null
        });
        let status: IndexStatus = serde_json::from_value(raw).unwrap();
        assert_eq!(status.project_id, 1);
        assert_eq!(status.embedding_model.dimension, 768);
        assert_eq!(status.counts.not_eligible, 0);
        assert!(status.auto_index);
        assert_eq!(status.full_load_confirmed_at, None);
        assert_eq!(status.current_request, None);
        let ipc: Value = serde_json::to_value(&status).unwrap();
        assert_eq!(ipc["projectId"], 1);
        assert_eq!(ipc["embeddingModel"]["name"], "string");
        assert_eq!(ipc["counts"]["inProgress"], 0);
        assert_eq!(ipc["counts"]["notEligible"], 0);
        assert_eq!(ipc["searchableChunks"], 0);
        assert_eq!(ipc["autoIndex"], true);
        assert_eq!(ipc["fullLoadConfirmedAt"], Value::Null);
        assert_eq!(ipc["currentRequest"], Value::Null);
        assert!(ipc.get("project_id").is_none(), "o IPC não leva snake_case");
    }

    #[test]
    fn status_with_a_current_request_keeps_an_unknown_kind_as_text() {
        let raw = json!({
            "project_id": 7,
            "embedding_model": {"name": "m", "revision": "r", "dimension": 768},
            "counts": {"total": 9, "eligible": 7, "indexed": 3, "failed": 1, "pending": 1, "in_progress": 2,
                       "outdated": 0, "not_eligible": 1, "absent": 1},
            "searchable_chunks": 120,
            "auto_index": false,
            "full_load_confirmed_at": "2026-12-05T10:00:00+00:00",
            "current_request": {"id": 4, "kind": "tipo-novo", "done": 1, "total": 3}
        });
        let status: IndexStatus = serde_json::from_value(raw).unwrap();
        let request = status.current_request.clone().unwrap();
        assert_eq!(
            (
                request.id,
                request.kind.as_str(),
                request.done,
                request.total
            ),
            (4, "tipo-novo", 1, 3)
        );
        assert_eq!(
            status.full_load_confirmed_at.as_deref(),
            Some("2026-12-05T10:00:00+00:00")
        );
        let ipc: Value = serde_json::to_value(&status).unwrap();
        assert_eq!(ipc["currentRequest"]["kind"], "tipo-novo");
    }

    #[test]
    fn unknown_extra_fields_from_a_newer_api_are_ignored() {
        let raw = json!({
            "project_id": 1,
            "embedding_model": {"name": "n", "revision": "r", "dimension": 8, "novo": 1},
            "counts": {"total": 0, "eligible": 0, "indexed": 0, "failed": 0, "pending": 0, "in_progress": 0,
                       "outdated": 0, "not_eligible": 0, "absent": 0, "outro": 2},
            "searchable_chunks": 0, "auto_index": true, "full_load_confirmed_at": null,
            "current_request": null, "campo_futuro": true
        });
        assert!(serde_json::from_value::<IndexStatus>(raw).is_ok());
    }

    #[test]
    fn a_missing_required_field_is_not_filled_in() {
        // `counts` sem `absent`: o DTO não inventa valor.
        let raw = json!({
            "project_id": 1,
            "embedding_model": {"name": "n", "revision": "r", "dimension": 8},
            "counts": {"total": 0, "eligible": 0, "indexed": 0, "failed": 0, "pending": 0, "in_progress": 0,
                       "outdated": 0, "not_eligible": 0},
            "searchable_chunks": 0, "auto_index": true, "full_load_confirmed_at": null, "current_request": null
        });
        assert!(serde_json::from_value::<IndexStatus>(raw).is_err());
    }

    #[test]
    fn documents_page_handles_nullable_fields_for_failed_and_not_eligible_items() {
        // Forma de `{"documents": [Item], "total", "limit", "offset"}` e do item (`http-index.md`, "GET .../index/documents").
        let raw = json!({
            "documents": [
                {"document_id": 1, "path": "/a.pdf", "state": "indexed", "reason": null, "message": null,
                 "attempts": 1, "failed_at": null, "indexed_job_id": 10, "chunk_count": 12},
                {"document_id": 2, "path": "/b.pdf", "state": "failed", "reason": null,
                 "message": "A fila de indexação não estava disponível. Tente indexar de novo.",
                 "attempts": 2, "failed_at": "2026-12-05T10:00:00+00:00", "indexed_job_id": null, "chunk_count": 0},
                {"document_id": 3, "path": "/c.pdf", "state": "not_eligible", "reason": "no_result",
                 "message": "O documento ainda não tem uma conversão concluída; converta-o para poder indexá-lo.",
                 "attempts": 0, "failed_at": null, "indexed_job_id": null, "chunk_count": 0},
                {"document_id": 4, "path": "/d.pdf", "state": "absent", "reason": null, "message": null,
                 "attempts": 0, "failed_at": null, "indexed_job_id": null, "chunk_count": 0}
            ],
            "total": 4, "limit": 100, "offset": 0
        });
        let page: IndexDocumentPage = serde_json::from_value(raw).unwrap();
        assert_eq!((page.total, page.limit, page.offset), (4, 100, 0));
        assert_eq!(page.documents[0].indexed_job_id, Some(10));
        assert_eq!(
            page.documents[1].failed_at.as_deref(),
            Some("2026-12-05T10:00:00+00:00")
        );
        assert_eq!(page.documents[2].reason.as_deref(), Some("no_result"));
        assert_eq!(page.documents[3].message, None);
        let ipc: Value = serde_json::to_value(&page).unwrap();
        assert_eq!(ipc["documents"][1]["failedAt"], "2026-12-05T10:00:00+00:00");
        assert_eq!(ipc["documents"][0]["indexedJobId"], 10);
        assert_eq!(ipc["documents"][0]["chunkCount"], 12);
        assert_eq!(ipc["documents"][3]["documentId"], 4);
    }

    #[test]
    fn a_state_the_app_does_not_know_stays_as_text() {
        let raw = json!({"document_id": 1, "path": "/a.pdf", "state": "estado-novo", "reason": "motivo-novo",
                         "message": null, "attempts": 0, "failed_at": null, "indexed_job_id": null,
                         "chunk_count": 0});
        let item: IndexDocument = serde_json::from_value(raw).unwrap();
        assert_eq!(
            (item.state.as_str(), item.reason.as_deref()),
            ("estado-novo", Some("motivo-novo"))
        );
    }

    #[test]
    fn proposal_and_requests_deserialize_the_contract_examples() {
        // `{"document_ids": [int], "size": 5, "eligible": int, "is_full_load": bool}`.
        let proposal: SampleProposal = serde_json::from_value(
            json!({"document_ids": [1, 2, 3], "size": 5, "eligible": 3, "is_full_load": true}),
        )
        .unwrap();
        assert_eq!(
            (proposal.size, proposal.eligible, proposal.is_full_load),
            (5, 3, true)
        );
        assert_eq!(proposal.document_ids, [1, 2, 3]);
        // `{"request_id": int, "kind": "sample", "document_count": int, "is_full_load": bool}`.
        let sample: SampleRequested = serde_json::from_value(
            json!({"request_id": 4, "kind": "sample", "document_count": 5, "is_full_load": false}),
        )
        .unwrap();
        assert_eq!(
            (
                sample.request_id,
                sample.kind.as_str(),
                sample.document_count
            ),
            (4, "sample", 5)
        );
        // `{"request_id": int, "kind": "full_load", "document_count": int}` (e `kind = "sample"` na repetição).
        let full: FullLoadRequested =
            serde_json::from_value(json!({"request_id": 5, "kind": "sample", "document_count": 0}))
                .unwrap();
        assert_eq!(full.kind, "sample");
        // `{"request_id": int, "document_count": int}`.
        let retry: RetryRequested =
            serde_json::from_value(json!({"request_id": 6, "document_count": 2})).unwrap();
        assert_eq!((retry.request_id, retry.document_count), (6, 2));
        let ipc: Value = serde_json::to_value(&sample).unwrap();
        assert_eq!(ipc["requestId"], 4);
        assert_eq!(ipc["isFullLoad"], false);
    }

    #[test]
    fn sample_result_example_from_the_contract_deserializes_and_unfinished_has_no_final_flag() {
        // "GET .../index/sample", com `finished = false` (amostra em curso: números parciais).
        let raw = json!({
            "request_id": 0, "finished": false,
            "documents": 0, "indexed": 0, "failed": 0, "failure_rate": 0.0,
            "measured": {"seconds": 0.0, "bytes": 0, "chunks": 0},
            "full_load_estimate": {"label": "estimativa derivada do medido", "documents": 0, "seconds": 0.0, "bytes": 0}
        });
        let result: SampleResult = serde_json::from_value(raw).unwrap();
        assert!(!result.finished);
        assert_eq!(
            result.full_load_estimate.label,
            "estimativa derivada do medido"
        );
        let ipc: Value = serde_json::to_value(&result).unwrap();
        assert_eq!(ipc["failureRate"], 0.0);
        assert_eq!(
            ipc["fullLoadEstimate"]["label"],
            "estimativa derivada do medido"
        );
        assert_eq!(ipc["measured"]["chunks"], 0);
    }

    #[test]
    fn sample_result_with_numbers_keeps_fractional_seconds_and_rate() {
        let raw = json!({
            "request_id": 4, "finished": true, "documents": 5, "indexed": 4, "failed": 1, "failure_rate": 0.2,
            "measured": {"seconds": 12.5, "bytes": 4096, "chunks": 40},
            "full_load_estimate": {"label": "estimativa derivada do medido", "documents": 20, "seconds": 50.0,
                                   "bytes": 16384}
        });
        let result: SampleResult = serde_json::from_value(raw).unwrap();
        assert_eq!((result.failed, result.measured.seconds), (1, 12.5));
        assert!((result.failure_rate - 0.2).abs() < f64::EPSILON);
        assert_eq!(result.full_load_estimate.bytes, 16384);
    }
}
