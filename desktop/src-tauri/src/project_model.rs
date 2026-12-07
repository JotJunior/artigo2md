//! Modelos IPC da feature desktop-projects (data-model.md, seção 2; `camelCase` na serialização). Nenhum campo carrega
//! caminho absoluto vindo da interface. Valores de `status`, `kind` e `mode` da API passam como texto.

use serde::Serialize;

use crate::api_types::{EnqueueBatch, Job, Project};
use crate::error::AppError;

/// Valor de `Project.status` que permite escrita; qualquer outro é tratado como arquivado (data-model.md).
pub const PROJECT_STATUS_ACTIVE: &str = "active";

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectSummary {
    pub id: i64,
    pub name: String,
    pub status: String,
    pub created_at: String,
    pub updated_at: String,
}

impl ProjectSummary {
    /// Só `active` oferece escrita; valor desconhecido conta como arquivado.
    pub fn is_writable(&self) -> bool {
        self.status == PROJECT_STATUS_ACTIVE
    }
}

impl From<Project> for ProjectSummary {
    fn from(p: Project) -> Self {
        Self {
            id: p.id,
            name: p.name,
            status: p.status,
            created_at: p.created_at,
            updated_at: p.updated_at,
        }
    }
}

/// Retorno de `list_projects`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectListResponse {
    pub projects: Vec<ProjectSummary>,
}

/// Retorno de `archive_project`: `cancelledJobs` vem de `cancelled_job_ids` da API.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ArchiveOutcome {
    pub project: ProjectSummary,
    pub cancelled_jobs: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectTree {
    pub project_id: i64,
    pub sources: Vec<SourceNode>,
    pub not_processed_count: u32,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SourceNode {
    pub source_id: i64,
    pub kind: String,
    pub mode: String,
    pub display_name: String,
    pub can_refresh: bool,
    pub children: Vec<TreeNode>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum TreeNodeType {
    Folder,
    Document,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TreeNode {
    #[serde(rename = "type")]
    pub node_type: TreeNodeType,
    pub name: String,
    pub relative_path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub children: Option<Vec<TreeNode>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub document_id: Option<i64>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub status: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub has_result: Option<bool>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub missing_on_disk: Option<bool>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum SelectionItemKind {
    Folder,
    Pdf,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SelectionItem {
    pub display_name: String,
    pub kind: SelectionItemKind,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SelectionInfo {
    pub selection_id: String,
    pub items: Vec<SelectionItem>,
    pub ignored: Vec<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct RejectedItem {
    pub relative_path: String,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CopyFailure {
    pub relative_path: String,
    /// Código estável (`permissionDenied`, `noSpace`, `notFound`, `io`), traduzido na interface.
    pub reason: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AddedSource {
    pub display_name: String,
    pub registered: bool,
    pub no_pdf: bool,
    pub created: u32,
    pub existing: u32,
    pub rejected: Vec<RejectedItem>,
    pub non_utf8_skipped: u32,
    /// Atalhos não seguidos e contados (FR-046).
    pub symlinks_ignored: u32,
    pub inaccessible: Vec<String>,
    pub copy_failures: Vec<CopyFailure>,
    pub copied_unregistered: bool,
    /// A pessoa cancelou enquanto este item era listado ou copiado: nada dele foi registrado (FR-047).
    pub cancelled: bool,
    pub error: Option<AppError>,
}

impl AddedSource {
    pub fn new(display_name: impl Into<String>) -> Self {
        Self {
            display_name: display_name.into(),
            registered: false,
            no_pdf: false,
            created: 0,
            existing: 0,
            rejected: Vec::new(),
            non_utf8_skipped: 0,
            symlinks_ignored: 0,
            inaccessible: Vec::new(),
            copy_failures: Vec::new(),
            copied_unregistered: false,
            cancelled: false,
            error: None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct AddOutcome {
    pub sources: Vec<AddedSource>,
    pub ignored: Vec<String>,
    /// A operação foi cancelada: os itens já registrados ficam, o item em andamento e os seguintes não (FR-047).
    pub cancelled: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum OperationPhase {
    Listing,
    Copying,
    Registering,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OperationProgress {
    pub phase: OperationPhase,
    pub done: u32,
    /// `null` enquanto a listagem não termina.
    pub total: Option<u32>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct SkippedItem {
    pub document_id: i64,
    pub message: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct FailedItem {
    pub document_id: i64,
    pub error_summary: Option<String>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EnqueueProjectOutcome {
    pub enqueued: u32,
    pub skipped: Vec<SkippedItem>,
    pub failed: Vec<FailedItem>,
}

impl From<EnqueueBatch> for EnqueueProjectOutcome {
    fn from(b: EnqueueBatch) -> Self {
        Self {
            enqueued: u32::try_from(b.enqueued.len()).unwrap_or(u32::MAX),
            skipped: b
                .skipped
                .into_iter()
                .map(|s| SkippedItem {
                    document_id: s.document_id,
                    message: s.message,
                })
                .collect(),
            failed: b
                .failed
                .into_iter()
                .map(|j: Job| FailedItem {
                    document_id: j.document_id,
                    error_summary: j.error_summary,
                })
                .collect(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct EnqueueDocumentOutcome {
    pub job_status: String,
    pub failed_to_queue: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ProjectMarkdown {
    pub document_id: i64,
    pub content: String,
    pub size_bytes: u64,
    pub is_large: bool,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ApiStatus {
    pub reachable: bool,
    pub port: u16,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "lowercase")]
pub enum DragDropSignalType {
    Enter,
    Leave,
    Drop,
}

/// Mensagem do canal de arrastar e soltar.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DragDropSignal {
    #[serde(rename = "type")]
    pub signal_type: DragDropSignalType,
    pub selection: Option<SelectionInfo>,
}

/// Amostras serializadas para `target/contract-samples.json` (tarefa 2.3.7; alimentam `tests/contract.test.ts`).
/// Valores de teste, não dados de uma API real.
#[cfg(test)]
pub(crate) fn contract_samples() -> serde_json::Value {
    use serde_json::json;
    let doc_node = TreeNode {
        node_type: TreeNodeType::Document,
        name: "a.pdf".into(),
        relative_path: "sub/a.pdf".into(),
        children: None,
        document_id: Some(3),
        status: Some("not_processed".into()),
        has_result: Some(false),
        missing_on_disk: Some(false),
    };
    let folder_node = TreeNode {
        node_type: TreeNodeType::Folder,
        name: "sub".into(),
        relative_path: "sub".into(),
        children: Some(vec![doc_node.clone()]),
        document_id: None,
        status: None,
        has_result: None,
        missing_on_disk: None,
    };
    let tree = ProjectTree {
        project_id: 1,
        sources: vec![SourceNode {
            source_id: 2,
            kind: "folder".into(),
            mode: "in_place".into(),
            display_name: "pasta".into(),
            can_refresh: true,
            children: vec![folder_node],
        }],
        not_processed_count: 1,
    };
    let selection = SelectionInfo {
        selection_id: "sel-1".into(),
        items: vec![
            SelectionItem {
                display_name: "pasta".into(),
                kind: SelectionItemKind::Folder,
            },
            SelectionItem {
                display_name: "a.pdf".into(),
                kind: SelectionItemKind::Pdf,
            },
        ],
        ignored: vec!["notas.txt".into()],
    };
    let mut added = AddedSource::new("pasta");
    added.registered = true;
    added.created = 2;
    added.symlinks_ignored = 1;
    added.rejected.push(RejectedItem {
        relative_path: "x.pdf".into(),
        message: "msg da API".into(),
    });
    let outcome = AddOutcome {
        sources: vec![added],
        ignored: vec![],
        cancelled: false,
    };
    let enqueue = EnqueueProjectOutcome {
        enqueued: 1,
        skipped: vec![SkippedItem {
            document_id: 4,
            message: "já na fila".into(),
        }],
        failed: vec![FailedItem {
            document_id: 5,
            error_summary: None,
        }],
    };
    json!({
        "projectSummary": ProjectSummary {
            id: 1, name: "Projeto".into(), status: "active".into(),
            created_at: "2026-01-01T00:00:00+00:00".into(), updated_at: "2026-01-01T00:00:00+00:00".into(),
        },
        "projectTree": tree,
        "selectionInfo": selection.clone(),
        "addOutcome": outcome,
        "operationProgress": OperationProgress { phase: OperationPhase::Listing, done: 3, total: None },
        "enqueueProjectOutcome": enqueue,
        "enqueueDocumentOutcome": EnqueueDocumentOutcome { job_status: "pending".into(), failed_to_queue: false },
        "projectMarkdown": ProjectMarkdown { document_id: 3, content: "# t".into(), size_bytes: 3, is_large: false },
        "apiStatus": ApiStatus { reachable: true, port: 8778 },
        "dragDropSignalEnter": DragDropSignal { signal_type: DragDropSignalType::Enter, selection: None },
        "dragDropSignalDrop": DragDropSignal { signal_type: DragDropSignalType::Drop, selection: Some(selection) },
    })
}

/// Erros novos, no formato que a interface recebe (`apiError` com `api`; os demais só `code` e `detail`).
#[cfg(test)]
pub(crate) fn contract_error_samples() -> serde_json::Value {
    use crate::error::ErrorCode;
    let mut map = serde_json::Map::new();
    let mut put = |name: &str, e: AppError| {
        map.insert(name.to_string(), serde_json::to_value(e).unwrap());
    };
    put(
        "apiError",
        AppError::api_error(409, "active_job_exists", "Já existe um job ativo."),
    );
    for (name, code) in [
        ("apiUnavailable", ErrorCode::ApiUnavailable),
        ("dataDirUnavailable", ErrorCode::DataDirUnavailable),
        ("operationInProgress", ErrorCode::OperationInProgress),
        ("selectionExpired", ErrorCode::SelectionExpired),
        ("invalidName", ErrorCode::InvalidName),
        ("projectArchived", ErrorCode::ProjectArchived),
    ] {
        put(name, AppError::new(code, "detalhe técnico"));
    }
    serde_json::Value::Object(map)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::api_types::{EnqueueBatch, Job, Project, SkippedDocument};

    #[test]
    fn serializes_in_camel_case_without_absolute_paths() {
        let samples = contract_samples();
        let tree = &samples["projectTree"];
        assert_eq!(tree["projectId"], 1);
        assert_eq!(tree["notProcessedCount"], 1);
        let source = &tree["sources"][0];
        assert_eq!(source["canRefresh"], true);
        assert_eq!(source["displayName"], "pasta");
        let folder = &source["children"][0];
        assert_eq!(folder["type"], "folder");
        assert!(
            folder.get("documentId").is_none(),
            "campos só de documento ficam ausentes na pasta"
        );
        let doc = &folder["children"][0];
        assert_eq!(doc["type"], "document");
        assert_eq!(doc["relativePath"], "sub/a.pdf");
        assert_eq!(doc["hasResult"], false);
        assert_eq!(doc["missingOnDisk"], false);
        assert!(doc.get("children").is_none());
        let added = &samples["addOutcome"]["sources"][0];
        for key in [
            "displayName",
            "registered",
            "noPdf",
            "created",
            "existing",
            "rejected",
            "nonUtf8Skipped",
            "symlinksIgnored",
            "inaccessible",
            "copyFailures",
            "copiedUnregistered",
            "error",
        ] {
            assert!(added.get(key).is_some(), "falta {key}");
        }
        assert_eq!(samples["operationProgress"]["phase"], "listing");
        assert_eq!(
            samples["operationProgress"]["total"],
            serde_json::Value::Null
        );
        assert_eq!(samples["dragDropSignalEnter"]["type"], "enter");
        assert_eq!(
            samples["dragDropSignalDrop"]["selection"]["selectionId"],
            "sel-1"
        );
        assert!(
            !samples.to_string().contains("\"/Users"),
            "nenhum modelo deve carregar caminho absoluto"
        );
    }

    #[test]
    fn only_active_projects_are_writable() {
        let mk = |status: &str| {
            ProjectSummary::from(Project {
                id: 1,
                name: "n".into(),
                status: status.into(),
                created_at: "t".into(),
                updated_at: "t".into(),
            })
        };
        assert!(mk("active").is_writable());
        assert!(!mk("archived").is_writable());
        assert!(
            !mk("valor-novo").is_writable(),
            "status desconhecido conta como arquivado"
        );
    }

    #[test]
    fn enqueue_batch_converts_to_ipc_outcome() {
        let job = |document_id: i64, err: Option<&str>| Job {
            id: 1,
            project_id: 1,
            document_id,
            requested_engine: "auto".into(),
            status: "failed".into(),
            requested_at: "t".into(),
            started_at: None,
            finished_at: None,
            error_summary: err.map(String::from),
        };
        let out = EnqueueProjectOutcome::from(EnqueueBatch {
            enqueued: vec![job(1, None), job(2, None)],
            skipped: vec![SkippedDocument {
                document_id: 3,
                message: "m".into(),
            }],
            failed: vec![job(4, Some("falha"))],
        });
        assert_eq!(out.enqueued, 2);
        assert_eq!(
            out.skipped,
            vec![SkippedItem {
                document_id: 3,
                message: "m".into()
            }]
        );
        assert_eq!(
            out.failed,
            vec![FailedItem {
                document_id: 4,
                error_summary: Some("falha".into())
            }]
        );
        let json = serde_json::to_value(&out).unwrap();
        assert_eq!(json["failed"][0]["errorSummary"], "falha");
    }

    // Falha proposital do cenário 4.2 do quickstart de desktop-release (tarefa 9.5.2): este commit é revertido.
    #[test]
    fn purposeful_ci_failure_scenario_4_2() {
        assert_eq!(1 + 1, 3, "falha proposital do cenário 4.2");
    }

    #[test]
    fn app_error_detail_is_always_null_in_samples() {
        let errors = contract_error_samples();
        for (name, e) in errors.as_object().unwrap() {
            assert_eq!(e["code"], *name);
            assert_eq!(e["detail"], serde_json::Value::Null, "{name}");
            if name == "apiError" {
                assert_eq!(e["api"]["status"], 409);
            } else {
                assert!(e.get("api").is_none(), "{name}");
            }
        }
    }
}
