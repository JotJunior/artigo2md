//! Comandos da project-api (contracts/commands.md, "API local", "Projetos", "Árvore e resultado" e
//! "Processar"). Os comandos são finos: leem a porta das configurações, montam o `ApiClient` (sempre
//! 127.0.0.1) e delegam às funções `*_with`, que os testes exercitam contra um servidor simulado.
//! Nenhum comando repete pedido sozinho (FR-034) e este módulo não tem comando de exclusão,
//! cancelamento, nova tentativa, escolha de motor, histórico ou fluxo ao vivo (FR-020, FR-035): os
//! de processamento ficam em `processing_commands`, da feature `desktop-processing`.

use tauri::State;

use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::LARGE_FILE_THRESHOLD_BYTES;
use crate::project_config::{self, client_for};
use crate::project_model::{
    ApiStatus, ArchiveOutcome, EnqueueDocumentOutcome, EnqueueProjectOutcome, ProjectListResponse,
    ProjectMarkdown, ProjectSummary,
};
use crate::stack::config::StackContext;
use crate::state::AppState;

/// Código da API que acompanha o `Job` falho no 503 de `POST /v1/documents/{id}/jobs`.
const BROKER_UNAVAILABLE: &str = "broker_unavailable";

/// Nome vazio ou só com espaços é recusado antes de chamar a API (FR-004); o nome segue como digitado.
fn require_name(name: &str) -> AppResult<()> {
    if name.trim().is_empty() {
        Err(AppError::new(ErrorCode::InvalidName, "nome vazio"))
    } else {
        Ok(())
    }
}

fn count(n: usize) -> u32 {
    u32::try_from(n).unwrap_or(u32::MAX)
}

// ---- Funções testáveis ----

/// `GET /health`: acessível = 200 e `status == "ok"`; qualquer outra coisa → `reachable: false`.
pub async fn check_api_with(client: &AppResult<ApiClient>, port: u16) -> ApiStatus {
    let reachable = match client {
        Ok(c) => c.health().await.is_ok_and(|h| h.status == "ok"),
        Err(_) => false,
    };
    ApiStatus { reachable, port }
}

pub async fn list_projects_with(
    client: &ApiClient,
    include_archived: bool,
) -> AppResult<ProjectListResponse> {
    let projects = client.list_projects(include_archived).await?;
    Ok(ProjectListResponse {
        projects: projects.into_iter().map(ProjectSummary::from).collect(),
    })
}

pub async fn create_project_with(client: &ApiClient, name: &str) -> AppResult<ProjectSummary> {
    require_name(name)?;
    client.create_project(name).await.map(ProjectSummary::from)
}

pub async fn rename_project_with(
    client: &ApiClient,
    project_id: u64,
    name: &str,
) -> AppResult<ProjectSummary> {
    require_name(name)?;
    client
        .rename_project(project_id, name)
        .await
        .map(ProjectSummary::from)
}

pub async fn archive_project_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<ArchiveOutcome> {
    let result = client.archive_project(project_id).await?;
    Ok(ArchiveOutcome {
        project: result.project.into(),
        cancelled_jobs: count(result.cancelled_job_ids.len()),
    })
}

pub async fn unarchive_project_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<ProjectSummary> {
    client
        .unarchive_project(project_id)
        .await
        .map(ProjectSummary::from)
}

/// `GET /v1/documents/{id}/markdown`: acima de `MAX_MARKDOWN_BYTES` → `tooLarge`; UTF-8 inválido → `notText`;
/// `no_result`, `not_found`, `path_not_allowed` e `data_dir_unavailable` seguem como `apiError`.
pub async fn read_project_markdown_with(
    client: &ApiClient,
    document_id: u64,
) -> AppResult<ProjectMarkdown> {
    let bytes = client.markdown_bytes(document_id).await?;
    let size_bytes = bytes.len() as u64;
    let content = String::from_utf8(bytes)
        .map_err(|_| AppError::new(ErrorCode::NotText, "o Markdown da API não é UTF-8"))?;
    Ok(ProjectMarkdown {
        document_id: i64::try_from(document_id).unwrap_or(i64::MAX),
        content,
        size_bytes,
        is_large: size_bytes > LARGE_FILE_THRESHOLD_BYTES,
    })
}

/// `POST /v1/projects/{id}/jobs` com o corpo fixo `{"engine": "auto", "not_processed": true}`.
pub async fn enqueue_project_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<EnqueueProjectOutcome> {
    client
        .enqueue_project(project_id)
        .await
        .map(EnqueueProjectOutcome::from)
}

/// `POST /v1/documents/{id}/jobs` sem corpo. O 503 `broker_unavailable` com o `Job` falho NÃO rejeita:
/// devolve `failedToQueue: true` e o `jobStatus` do job; 404, 409 e 422 viram `apiError`.
pub async fn enqueue_document_with(
    client: &ApiClient,
    document_id: u64,
) -> AppResult<EnqueueDocumentOutcome> {
    let (status, body) = client.enqueue_document_raw(document_id).await?;
    if (200..300).contains(&status) {
        let job: crate::api_types::Job = serde_json::from_slice(&body).map_err(|_| {
            AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
        })?;
        return Ok(EnqueueDocumentOutcome {
            job_status: job.status,
            failed_to_queue: false,
        });
    }
    if status == 503 {
        let value: serde_json::Value = serde_json::from_slice(&body).unwrap_or_default();
        let code = value["error"]["code"].as_str().unwrap_or_default();
        if code == BROKER_UNAVAILABLE {
            if let Ok(job) = serde_json::from_value::<crate::api_types::Job>(value["job"].clone()) {
                return Ok(EnqueueDocumentOutcome {
                    job_status: job.status,
                    failed_to_queue: true,
                });
            }
        }
    }
    Err(crate::api_client::classify_error(status, &body))
}

// ---- Comandos Tauri ----

#[tauri::command]
pub async fn check_api(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<ApiStatus, AppError> {
    let port = match project_config::load(&stack) {
        Ok(cfg) => cfg.api_port,
        Err(e) => return state.logged(Err(e)),
    };
    let status = check_api_with(&ApiClient::new(port), port).await;
    // llm-providers: com a API no ar, confere a chave do Keychain contra a memória da API a cada /health ok e só entrega se divergir.
    crate::assistant::commands::after_health_check(&state, &stack, status.reachable).await;
    Ok(status)
}

#[tauri::command]
pub async fn list_projects(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    include_archived: bool,
) -> Result<ProjectListResponse, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => list_projects_with(&c, include_archived).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn create_project(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    name: String,
) -> Result<ProjectSummary, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => create_project_with(&c, &name).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn rename_project(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    name: String,
) -> Result<ProjectSummary, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => rename_project_with(&c, project_id, &name).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn archive_project(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<ArchiveOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => archive_project_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn unarchive_project(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<ProjectSummary, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => unarchive_project_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn read_project_markdown(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
) -> Result<ProjectMarkdown, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => read_project_markdown_with(&c, document_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn enqueue_project(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<EnqueueProjectOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => enqueue_project_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn enqueue_document(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
) -> Result<EnqueueDocumentOutcome, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => enqueue_document_with(&c, document_id).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;
    use serde_json::json;
    use std::net::TcpListener;

    fn project(id: i64, name: &str, status: &str) -> serde_json::Value {
        project_json(id, name, status)
    }

    #[test]
    fn check_api_is_reachable_only_with_200_and_status_ok() {
        let ok = TestServer::start(|_| {
            ok_json(
                200,
                json!({"status": "ok", "service": "artigo2md-api", "version": "0"}),
            )
        });
        let status = run(check_api_with(&Ok(ok.client()), ok.port));
        assert_eq!((status.reachable, status.port), (true, ok.port));

        let other = TestServer::start(|_| ok_json(200, json!({"status": "degraded"})));
        assert!(!run(check_api_with(&Ok(other.client()), other.port)).reachable);
        let not_200 = TestServer::start(|_| ok_json(201, json!({"status": "ok"})));
        assert!(!run(check_api_with(&Ok(not_200.client()), not_200.port)).reachable);
        let err = TestServer::start(|_| error_json(503, "database_unavailable", "x"));
        assert!(!run(check_api_with(&Ok(err.client()), err.port)).reachable);

        // API fora: nunca rejeita, devolve `reachable: false`.
        let port = TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        let down = run(check_api_with(&ApiClient::new(port), port));
        assert_eq!((down.reachable, down.port), (false, port));
    }

    #[test]
    fn projects_list_create_rename_archive_unarchive() {
        let server = TestServer::start(|req| match (req.method.as_str(), req.target.as_str()) {
            ("GET", "/v1/projects?include_archived=true") => ok_json(
                200,
                json!({"projects": [project(1, "A", "active"), project(2, "B", "archived")]}),
            ),
            ("POST", "/v1/projects") => ok_json(201, project(3, "Novo", "active")),
            ("PATCH", "/v1/projects/3") => ok_json(200, project(3, "Outro", "active")),
            ("POST", "/v1/projects/3/archive") => ok_json(
                200,
                json!({"project": project(3, "Outro", "archived"), "cancelled_job_ids": [10, 11, 12]}),
            ),
            ("POST", "/v1/projects/3/unarchive") => ok_json(200, project(3, "Outro", "active")),
            _ => error_json(404, "not_found", "rota inesperada"),
        });
        let c = server.client();
        run(async {
            let list = list_projects_with(&c, true).await.unwrap();
            assert_eq!(list.projects.len(), 2);
            assert!(!list.projects[1].is_writable());
            assert_eq!(create_project_with(&c, "Novo").await.unwrap().id, 3);
            assert_eq!(
                rename_project_with(&c, 3, "Outro").await.unwrap().name,
                "Outro"
            );
            let archived = archive_project_with(&c, 3).await.unwrap();
            assert_eq!(
                (archived.project.status.as_str(), archived.cancelled_jobs),
                ("archived", 3)
            );
            assert_eq!(
                unarchive_project_with(&c, 3).await.unwrap().status,
                "active"
            );
        });
    }

    #[test]
    fn blank_name_is_invalid_name_without_calling_the_api() {
        let server = TestServer::start(|_| error_json(500, "internal_error", "não deveria chamar"));
        let c = server.client();
        run(async {
            for name in ["", "   ", "\t\n "] {
                assert_eq!(
                    create_project_with(&c, name).await.unwrap_err().code,
                    ErrorCode::InvalidName
                );
                assert_eq!(
                    rename_project_with(&c, 1, name).await.unwrap_err().code,
                    ErrorCode::InvalidName
                );
            }
        });
        assert!(server.requests().is_empty());
    }

    #[test]
    fn name_is_sent_as_typed_and_conflicts_and_validation_are_api_errors() {
        let server = TestServer::start(|req| {
            if req.json()["name"] == "  Repetido  " {
                error_json(
                    409,
                    "project_name_taken",
                    "Já existe um projeto com esse nome.",
                )
            } else {
                error_json(422, "validation_failed", "Nome longo demais.")
            }
        });
        let c = server.client();
        let taken = run(create_project_with(&c, "  Repetido  ")).unwrap_err();
        assert_eq!(taken.api().unwrap().code, "project_name_taken");
        assert_eq!(server.requests()[0].json(), json!({"name": "  Repetido  "}));
        let invalid = run(rename_project_with(&c, 1, "x")).unwrap_err();
        assert_eq!(
            (
                invalid.api().unwrap().status,
                invalid.api().unwrap().code.as_str()
            ),
            (422, "validation_failed")
        );
    }

    #[test]
    fn id_zero_is_not_found_without_calling_the_api() {
        let server = TestServer::start(|_| error_json(500, "internal_error", "x"));
        let c = server.client();
        run(async {
            assert_eq!(
                archive_project_with(&c, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert_eq!(
                unarchive_project_with(&c, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert_eq!(
                rename_project_with(&c, 0, "ok").await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert_eq!(
                enqueue_project_with(&c, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert_eq!(
                enqueue_document_with(&c, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert_eq!(
                read_project_markdown_with(&c, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
        });
        assert!(server.requests().is_empty());
    }

    #[test]
    fn project_enqueue_sends_the_exact_body_and_returns_the_counts() {
        let server = TestServer::start(|_| {
            ok_json(
                202,
                json!({
                    "enqueued": [job_json(1, 11, "pending"), job_json(2, 12, "pending")],
                    "skipped": [{"document_id": 13, "message": "O documento já tem um job pendente ou em andamento."}],
                    "failed": [{"id": 3, "project_id": 7, "document_id": 14, "requested_engine": "auto",
                                "status": "failed", "requested_at": "2026-01-01T00:00:00+00:00",
                                "started_at": null, "finished_at": null, "error_summary": "Fila indisponível."}]
                }),
            )
        });
        let out = run(enqueue_project_with(&server.client(), 7)).unwrap();
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("POST", "/v1/projects/7/jobs")
        );
        assert_eq!(req.json(), json!({"engine": "auto", "not_processed": true}));
        assert_eq!(out.enqueued, 2);
        assert_eq!(out.skipped.len(), 1);
        assert_eq!(out.skipped[0].document_id, 13);
        assert_eq!(out.failed.len(), 1);
        assert_eq!(
            out.failed[0].error_summary.as_deref(),
            Some("Fila indisponível.")
        );
        // Chaves de JSON para a interface em camelCase.
        let wire = serde_json::to_value(&out).unwrap();
        assert_eq!(wire["skipped"][0]["documentId"], 13);
        assert_eq!(wire["failed"][0]["errorSummary"], "Fila indisponível.");
    }

    #[test]
    fn project_enqueue_errors_are_api_errors() {
        for (status, code) in [
            (404, "not_found"),
            (413, "payload_too_large"),
            (422, "validation_failed"),
            (400, "invalid_request"),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, "msg"));
            let err = run(enqueue_project_with(&server.client(), 7)).unwrap_err();
            assert_eq!(
                (err.api().unwrap().status, err.api().unwrap().code.as_str()),
                (status, code)
            );
        }
    }

    #[test]
    fn document_enqueue_sends_no_body_and_reports_the_job_status() {
        let server = TestServer::start(|_| ok_json(202, job_json(5, 9, "pending")));
        let out = run(enqueue_document_with(&server.client(), 9)).unwrap();
        assert_eq!(
            (out.job_status.as_str(), out.failed_to_queue),
            ("pending", false)
        );
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("POST", "/v1/documents/9/jobs")
        );
        assert!(req.body.is_empty());
        assert!(req.header("content-type").is_none());
    }

    #[test]
    fn document_enqueue_503_with_job_is_not_rejected() {
        let server = TestServer::start(|_| {
            ok_json(
                503,
                json!({"error": {"code": "broker_unavailable", "message": "A fila de conversão está indisponível."},
                       "job": job_json(6, 9, "failed")}),
            )
        });
        let out = run(enqueue_document_with(&server.client(), 9)).unwrap();
        assert_eq!(
            (out.job_status.as_str(), out.failed_to_queue),
            ("failed", true)
        );
        let wire = serde_json::to_value(&out).unwrap();
        assert_eq!(wire, json!({"jobStatus": "failed", "failedToQueue": true}));
    }

    #[test]
    fn document_enqueue_other_errors_are_api_errors() {
        for (status, code) in [
            (404, "not_found"),
            (409, "active_job_exists"),
            (422, "validation_failed"),
            (503, "database_unavailable"),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, "msg"));
            let err = run(enqueue_document_with(&server.client(), 9)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError, "{status} {code}");
            assert_eq!(
                (err.api().unwrap().status, err.api().unwrap().code.as_str()),
                (status, code)
            );
        }
        // 503 `broker_unavailable` sem `job` também não é tratado como sucesso.
        let server = TestServer::start(|_| error_json(503, "broker_unavailable", "x"));
        let err = run(enqueue_document_with(&server.client(), 9)).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiError);
    }

    #[test]
    fn markdown_is_returned_with_size_and_large_flag() {
        let server = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![("Content-Type", "text/markdown; charset=utf-8".into())],
            body: "# Título\n\nTexto.\n".as_bytes().to_vec(),
        });
        let md = run(read_project_markdown_with(&server.client(), 9)).unwrap();
        assert_eq!(md.content, "# Título\n\nTexto.\n");
        assert_eq!((md.document_id, md.is_large), (9, false));
        assert_eq!(md.size_bytes, "# Título\n\nTexto.\n".len() as u64);
    }

    #[test]
    fn markdown_invalid_utf8_is_not_text_and_errors_stay_api_errors() {
        let bad = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![],
            body: vec![0xff, 0xfe, 0xc3, 0x28],
        });
        assert_eq!(
            run(read_project_markdown_with(&bad.client(), 9))
                .unwrap_err()
                .code,
            ErrorCode::NotText
        );
        for (status, code) in [
            (404, "no_result"),
            (404, "not_found"),
            (403, "path_not_allowed"),
            (503, "data_dir_unavailable"),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, "msg"));
            let err = run(read_project_markdown_with(&server.client(), 9)).unwrap_err();
            assert_eq!(
                (err.code, err.api().unwrap().code.as_str()),
                (ErrorCode::ApiError, code)
            );
        }
    }

    #[test]
    fn markdown_above_the_ceiling_is_too_large() {
        let server = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![],
            body: vec![b'a'; 300],
        });
        let tiny = server.client().with_limits_for_test(1_000, 100);
        assert_eq!(
            run(read_project_markdown_with(&tiny, 9)).unwrap_err().code,
            ErrorCode::TooLarge
        );
    }

    const FORBIDDEN_COMMAND_WORDS: [&str; 9] = [
        "delete",
        "remove",
        "cancel",
        "retry",
        "reprocess",
        "engine",
        "history",
        "events",
        "stream",
    ];

    /// Texto do registro que o guarda confere: sem `cancel_operation` e sem as linhas da área de processamento e do índice;
    /// só a linha cujo comando é exatamente `assistant_key_remove` sai da conferência.
    fn guard_registry(handlers: &str) -> String {
        handlers
            .replace("cancel_operation", "")
            .lines()
            .filter(|line| !line.contains("processing_commands::") && !line.contains("index_commands::"))
            .map(|line| {
                // Exceção por nome EXATO do comando (o token inteiro da linha), nunca por trecho do nome.
                let exact = line
                    .trim()
                    .strip_prefix("assistant::commands::")
                    .map(|name| name.trim_end_matches(','));
                if exact == Some("assistant_key_remove") {
                    String::new()
                } else {
                    line.to_string()
                }
            })
            .collect::<Vec<_>>()
            .join("\n")
    }

    fn forbidden_words_in(registered: &str) -> Vec<&'static str> {
        FORBIDDEN_COMMAND_WORDS
            .into_iter()
            .filter(|word| registered.contains(word))
            .collect()
    }

    #[test]
    fn the_command_guard_exempts_only_the_literal_assistant_key_remove() {
        let guarded = |text: &str| forbidden_words_in(&guard_registry(text));
        // a exceção declarada (dec-038) passa
        assert!(guarded("assistant::commands::assistant_key_remove,").is_empty());
        // os demais comandos do assistente seguem sujeitos a todas as palavras proibidas
        assert_eq!(guarded("assistant::commands::assistant_key_delete,"), ["delete"]);
        assert_eq!(guarded("assistant::commands::assistant_settings_remove,"), ["remove"]);
        assert_eq!(guarded("assistant::commands::assistant_cancel,"), ["cancel"]);
        assert_eq!(guarded("assistant::commands::assistant_retry,"), ["retry"]);
        assert_eq!(guarded("assistant::commands::assistant_reprocess,"), ["reprocess"]);
        assert_eq!(guarded("assistant::commands::assistant_engine_set,"), ["engine"]);
        assert_eq!(guarded("assistant::commands::assistant_history,"), ["history"]);
        assert_eq!(guarded("assistant::commands::assistant_events,"), ["events"]);
        assert_eq!(guarded("assistant::commands::assistant_stream,"), ["stream"]);
        // a isenção não se estende a um nome parecido nem a outra palavra no mesmo comando
        assert_eq!(guarded("assistant::commands::assistant_key_remove_all,"), ["remove"]);
        assert_eq!(guarded("assistant::commands::assistant_key_remove,\nassistant::commands::assistant_key_delete,"), ["delete"]);
        // fora do assistente, `assistant_key_remove` não tem isenção
        assert_eq!(guarded("commands::assistant_key_remove,"), ["remove"]);
        // a área de processamento continua isenta por linha
        assert!(guarded("processing_commands::retry_job,").is_empty());
        // a área do índice (desktop-index) também, com lista fechada própria em `index_commands`
        assert!(guarded("index_commands::retry_index_documents,").is_empty());
    }

    #[test]
    fn commands_exist_only_for_the_allowed_operations() {
        // FR-020 e FR-035: nenhum comando de exclusão, cancelamento de job, nova tentativa, escolha de
        // motor, histórico ou fluxo ao vivo no registro do Tauri. A única exceção é `cancel_operation`
        // (FR-047, dec-042), que só interrompe a operação LOCAL de listar/copiar e não fala com a API.
        let lib =
            std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap();
        let start = lib.find("generate_handler![").unwrap();
        let end = start + lib[start..].find("])").unwrap();
        // Os comandos da área de processamento (desktop-processing) são o escopo de outra feature e têm a própria
        // lista fechada em `processing_commands`. Os do assistente (llm-providers) têm a lista fechada em
        // `assistant::commands` (teste `registered_assistant_commands_are_exactly_the_contract_list`) e valem as
        // mesmas palavras proibidas, com UMA exceção: o literal `assistant_key_remove` (dec-038), que apaga a chave
        // do Keychain (FR-004) e nunca dado de projeto, isento só da palavra `remove`.
        let registered = guard_registry(&lib[start..end]);
        assert!(
            forbidden_words_in(&registered).is_empty(),
            "comando proibido registrado: {:?}",
            forbidden_words_in(&registered)
        );
        for required in [
            "check_api",
            "list_projects",
            "create_project",
            "rename_project",
            "archive_project",
            "unarchive_project",
            "read_project_markdown",
            "enqueue_project",
            "enqueue_document",
            "cancel_operation",
        ] {
            assert!(
                lib[start..end].contains(required),
                "falta registrar {required}"
            );
        }
    }

    /// Parte do arquivo antes do primeiro `#[cfg(test)]` (código de produção).
    fn production_part(text: &str) -> &str {
        text.split("#[cfg(test)]").next().unwrap()
    }

    /// `/v1/projects/{id}/jobs` → `/v1/projects/{}/jobs`.
    fn normalize_route(lit: &str) -> String {
        let mut out = String::new();
        let mut depth = 0;
        for c in lit.chars() {
            match c {
                '{' => {
                    depth += 1;
                    if depth == 1 {
                        out.push_str("{}");
                    }
                }
                '}' => depth -= 1,
                _ if depth == 0 => out.push(c),
                _ => {}
            }
        }
        out
    }

    fn string_literals(text: &str) -> Vec<String> {
        let mut out = Vec::new();
        let mut chars = text.chars().peekable();
        while let Some(c) = chars.next() {
            if c == '"' {
                let mut lit = String::new();
                while let Some(d) = chars.next() {
                    match d {
                        '\\' => {
                            chars.next();
                        }
                        '"' => break,
                        _ => lit.push(d),
                    }
                }
                out.push(lit);
            }
        }
        out
    }

    /// FR-035 e 3.3.7: nenhum módulo monta corpo com `engine` diferente de `"auto"` nem rota fora de
    /// `project-api-usage.md`.
    #[test]
    fn no_module_builds_another_engine_or_a_route_outside_the_usage_contract() {
        let allowed: std::collections::BTreeSet<&str> = [
            "/health",
            "/v1/projects?include_archived={}",
            "/v1/projects",
            "/v1/projects/{}",
            "/v1/projects/{}/archive",
            "/v1/projects/{}/unarchive",
            "/v1/projects/{}/sources",
            "/v1/projects/{}/sources/{}/documents",
            "/v1/projects/{}/documents",
            "/v1/projects/{}/jobs",
            "/v1/documents/{}/jobs",
            "/v1/documents/{}/markdown",
        ]
        .into_iter()
        .collect();
        let mut routes = std::collections::BTreeSet::new();
        let src = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("src");
        let mut engine_values = 0;
        for entry in std::fs::read_dir(&src).unwrap() {
            let path = entry.unwrap().path();
            if path.extension().is_none_or(|e| e != "rs") || path.ends_with("test_http.rs") {
                continue;
            }
            let text = std::fs::read_to_string(&path).unwrap();
            let literals = string_literals(production_part(&text));
            for (i, lit) in literals.iter().enumerate() {
                if lit.starts_with("/v1/") || lit == "/health" {
                    assert!(
                        path.ends_with("api_client.rs"),
                        "rota fora do api_client: {}",
                        path.display()
                    );
                    routes.insert(normalize_route(lit));
                }
                if lit == "engine" {
                    // O valor vem logo depois da chave no mesmo `json!`; o único aceito é "auto".
                    assert_eq!(
                        literals.get(i + 1).map(String::as_str),
                        Some("auto"),
                        "{}",
                        path.display()
                    );
                    engine_values += 1;
                }
            }
        }
        assert_eq!(
            routes
                .iter()
                .map(String::as_str)
                .collect::<std::collections::BTreeSet<_>>(),
            allowed
        );
        assert_eq!(
            engine_values, 1,
            "o único corpo com `engine` é o de enqueue_project"
        );
    }
}
