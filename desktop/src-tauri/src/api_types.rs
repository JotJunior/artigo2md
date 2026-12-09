//! DTOs da project-api consumidos pelo app (data-model.md, seção 1; fonte: `docs/specs/project-api/contracts/http-api.md`,
//! "Representações" e "Fontes e documentos", e `src/artigo2md/api/`). JSON da API em `snake_case`; o cliente ignora
//! campos desconhecidos (`http-api.md`, "Versionamento"), por isso não há `deny_unknown_fields`.
//! Valores de `status`, `kind` e `mode` ficam como texto para tolerar valores novos (FR-043).

use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Project {
    pub id: i64,
    pub name: String,
    pub status: String,
    pub created_at: String,
    pub updated_at: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Source {
    pub id: i64,
    pub project_id: i64,
    pub kind: String,
    pub mode: String,
    pub path: String,
    pub created_at: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Document {
    pub id: i64,
    pub project_id: i64,
    pub source_id: i64,
    pub path: String,
    pub created_at: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct RejectedPath {
    pub path: String,
    pub message: String,
}

/// `DocumentOutcomes` (resposta dos cadastros de fonte e de documentos).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct DocumentOutcomes {
    pub created: Vec<Document>,
    pub existing: Vec<Document>,
    pub rejected: Vec<RejectedPath>,
}

/// `ResultSummary`: só a presença (`last_result` não nulo) decide se há resultado; `markdown_path` e os demais campos
/// não são usados nem repassados (data-model.md, seção 1; FR-027), então nenhum é lido aqui.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ResultSummary {}

#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DocumentStatus {
    pub document_id: i64,
    pub project_id: i64,
    pub source_id: i64,
    pub path: String,
    pub status: String,
    pub latest_job_id: Option<i64>,
    pub latest_job_requested_at: Option<String>,
    pub last_result: Option<ResultSummary>,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct Job {
    pub id: i64,
    pub project_id: i64,
    pub document_id: i64,
    pub requested_engine: String,
    pub status: String,
    pub requested_at: String,
    pub started_at: Option<String>,
    pub finished_at: Option<String>,
    pub error_summary: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct SkippedDocument {
    pub document_id: i64,
    pub message: String,
}

/// Resposta de `POST /v1/projects/{id}/jobs`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct EnqueueBatch {
    pub enqueued: Vec<Job>,
    pub skipped: Vec<SkippedDocument>,
    pub failed: Vec<Job>,
}

/// Resposta de `GET /health` (`docs/specs/container-stack/contracts/api-health.md`); só `status` é usado.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct Health {
    pub status: String,
}

/// `GET /v1/projects`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ProjectList {
    pub projects: Vec<Project>,
}

/// `POST /v1/projects/{id}/archive`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ArchiveResult {
    pub project: Project,
    pub cancelled_job_ids: Vec<i64>,
}

/// `GET /v1/projects/{id}/sources`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct SourceList {
    pub sources: Vec<Source>,
}

/// `POST /v1/projects/{id}/sources`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct AddSourceResult {
    pub source: Source,
    pub documents: DocumentOutcomes,
}

/// `GET /v1/projects/{id}/documents`.
#[derive(Debug, Clone, PartialEq, Deserialize)]
pub struct DocumentList {
    pub documents: Vec<DocumentStatus>,
}

/// Corpo de erro: `{"error": {"code": str, "message": str}}` (`http-api.md`, "Corpo de erro").
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ApiErrorEnvelope {
    pub error: ApiErrorBody,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ApiErrorBody {
    pub code: String,
    pub message: String,
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    // Amostras montadas campo a campo a partir das tabelas de `http-api.md` ("Representações"): não são respostas
    // reais capturadas da API; os valores (ids, nomes, datas) são só de teste.
    #[test]
    fn project_and_source_deserialize_and_ignore_unknown_fields() {
        let project: Project = serde_json::from_value(json!({
            "id": 1, "name": "Teste", "status": "active",
            "created_at": "2026-01-01T00:00:00+00:00", "updated_at": "2026-01-01T00:00:00+00:00",
            "campo_futuro": {"qualquer": true}
        }))
        .unwrap();
        assert_eq!(
            (project.id, project.name.as_str(), project.status.as_str()),
            (1, "Teste", "active")
        );
        let source: Source = serde_json::from_value(json!({
            "id": 2, "project_id": 1, "kind": "tipo_novo", "mode": "in_place",
            "path": "/x/a", "created_at": "2026-01-01T00:00:00+00:00"
        }))
        .unwrap();
        assert_eq!(
            source.kind, "tipo_novo",
            "kind desconhecido passa como texto (FR-043)"
        );
    }

    #[test]
    fn outcomes_status_and_batch_deserialize() {
        let doc = json!({"id": 3, "project_id": 1, "source_id": 2, "path": "/x/a.pdf", "created_at": "t"});
        let out: DocumentOutcomes = serde_json::from_value(json!({
            "created": [doc.clone()], "existing": [], "rejected": [{"path": "/x/b.txt", "message": "msg"}]
        }))
        .unwrap();
        assert_eq!(
            (
                out.created.len(),
                out.existing.len(),
                out.rejected[0].message.as_str()
            ),
            (1, 0, "msg")
        );

        let status: DocumentStatus = serde_json::from_value(json!({
            "document_id": 3, "project_id": 1, "source_id": 2, "path": "/x/a.pdf", "status": "succeeded",
            "latest_job_id": 7, "latest_job_requested_at": "t",
            "last_result": {"job_id": 7, "markdown_path": "/data/x.md", "engine": "docling", "score": 0.9,
                            "accepted": true, "created_at": "t"}
        }))
        .unwrap();
        assert!(status.last_result.is_some());
        let none: DocumentStatus = serde_json::from_value(json!({
            "document_id": 3, "project_id": 1, "source_id": 2, "path": "/x/a.pdf", "status": "not_processed",
            "latest_job_id": null, "latest_job_requested_at": null, "last_result": null
        }))
        .unwrap();
        assert!(none.last_result.is_none() && none.latest_job_id.is_none());

        // page-provenance (tarefa 6.2.4): o resultado ganhou `page_map`; serde ignora o campo desconhecido
        // (não há `deny_unknown_fields`), e continua tolerando a resposta de uma API anterior sem ele.
        let with_map: DocumentStatus = serde_json::from_value(json!({
            "document_id": 3, "project_id": 1, "source_id": 2, "path": "/x/a.pdf", "status": "succeeded",
            "latest_job_id": 7, "latest_job_requested_at": "t",
            "last_result": {"job_id": 7, "markdown_path": "/data/x.md", "engine": "docling", "score": 0.9,
                            "accepted": true, "created_at": "t",
                            "page_map": {"status": "present", "warnings": [],
                                         "map": {"format_version": 1, "page_count": 2, "entries": []}}}
        }))
        .unwrap();
        assert!(with_map.last_result.is_some());
        let unavailable: ResultSummary = serde_json::from_value(json!({
            "job_id": 7, "page_map": {"status": "unavailable", "warnings": ["aviso"], "map": null}
        }))
        .unwrap();
        assert_eq!(unavailable, ResultSummary {});

        let job = json!({"id": 9, "project_id": 1, "document_id": 3, "requested_engine": "auto", "status": "failed",
                         "requested_at": "t", "started_at": null, "finished_at": null, "error_summary": "falhou"});
        let batch: EnqueueBatch = serde_json::from_value(json!({
            "enqueued": [], "skipped": [{"document_id": 4, "message": "já na fila"}], "failed": [job]
        }))
        .unwrap();
        assert_eq!(batch.skipped[0].document_id, 4);
        assert_eq!(batch.failed[0].error_summary.as_deref(), Some("falhou"));
    }

    #[test]
    fn error_envelope_deserializes() {
        let env: ApiErrorEnvelope = serde_json::from_value(
            json!({"error": {"code": "not_found", "message": "Não encontrado."}}),
        )
        .unwrap();
        assert_eq!(
            (env.error.code.as_str(), env.error.message.as_str()),
            ("not_found", "Não encontrado.")
        );
    }
}

// ---- Rotas `/v1/assistant` (llm-providers; contracts/assistant-http.md) ----
//
// Campos que a API sempre envia, inclusive os que aceitam `null`, são obrigatórios aqui: campo ausente é
// corpo inesperado (erro), nunca um valor assumido (Constitution VI). A chave nunca aparece em resposta.

fn required<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(deserializer)
}

/// `PUT`/`DELETE`/`GET /v1/assistant/credential`: presença e 4 últimos caracteres, nunca a chave.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct CredentialStatus {
    pub present: bool,
    #[serde(deserialize_with = "required")]
    pub suffix: Option<String>,
    #[serde(deserialize_with = "required")]
    pub delivered_at: Option<String>,
}

/// `GET /v1/assistant/notice` e resposta de `PUT /v1/assistant/notice-acceptance`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct NoticeInfo {
    pub version: i64,
    pub leaves_machine: Vec<String>,
    pub stays_local: Vec<String>,
    pub accepted: bool,
    #[serde(deserialize_with = "required")]
    pub accepted_at: Option<String>,
}

/// `GET`/`PUT /v1/assistant/settings`.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct AssistantSettings {
    pub provider: String,
    pub remote_model: String,
    #[serde(deserialize_with = "required")]
    pub local_model: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct RemoteAvailability {
    pub credential_present: bool,
    pub notice_accepted: bool,
}

/// `local.*` é `null` quando a sonda não rodou (provedor remoto escolhido).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct LocalAvailability {
    #[serde(deserialize_with = "required")]
    pub reachable: Option<bool>,
    #[serde(deserialize_with = "required")]
    pub model_present: Option<bool>,
}

/// `GET /v1/assistant/availability`; `state` é `ready` ou `unavailable` e `missing` traz os códigos de
/// `data-model.md` (por exemplo `credential_not_delivered`).
#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize)]
pub struct Availability {
    pub provider: String,
    pub state: String,
    pub missing: Vec<String>,
    pub message: String,
    pub remote: RemoteAvailability,
    pub local: LocalAvailability,
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct ContainerModel {
    pub name: String,
    pub tools: String,
    pub streaming: String,
}

/// `GET /v1/assistant/local-provider`: sonda feita de dentro do container.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
pub struct LocalProviderProbe {
    pub reachable: bool,
    #[serde(deserialize_with = "required")]
    pub version: Option<String>,
    pub models: Vec<ContainerModel>,
    pub checked_at: String,
}
