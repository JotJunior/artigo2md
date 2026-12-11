//! Comandos Tauri do índice do projeto (desktop-index; contracts/tauri-commands.md, tabela "Índice do projeto"). Os
//! comandos são finos: leem a porta das configurações, montam o `ApiClient` (sempre 127.0.0.1, sem token) e delegam
//! às funções `*_with`, que os testes exercitam contra o servidor simulado (`test_http.rs`). Nenhum comando repete
//! pedido sozinho, nenhum fala com outra rota além das oito de `api_client/index.rs` e nenhum recebe, devolve ou
//! registra credencial.
//!
//! Conferências locais, todas ANTES de qualquer chamada de rede: `projectId` inteiro > 0 (id 0 é `notFound`),
//! `limit` 1–500, `offset` ≥ 0, `state` na lista do contrato, `documentIds` com 1 a 100 itens (→ `invalidParams`) e
//! `confirmed` de `confirm_index_full_load` conferido à mão (ausente, não booleano ou `false` →
//! `confirmationRequired`, SC-006).
//!
//! Registro do app (FR-036): só o nome do comando e o que `AppError::detail` já carrega (status HTTP e `code` da
//! API, ou o texto fixo de uma conferência local). Nunca o caminho de um documento nem a `message` bruta da API.

use serde_json::Value;
use tauri::State;

use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::index_types::{
    FullLoadRequested, IndexDocumentPage, IndexStatus, RetryRequested, SampleProposal,
    SampleRequested, SampleResult,
};
use crate::project_config::client_for;
use crate::stack::config::StackContext;
use crate::stack::ops::require_confirmed;
use crate::stack::secret::Masked;
use crate::state::AppState;

/// Registra a falha de um comando do índice: código do erro e `"<comando> <detail>"`, em que `detail` é o texto
/// técnico do `AppError` (para `apiError`, só `status=<n> code=<código>`; nunca `message` nem caminho).
fn logged<T>(state: &AppState, command: &str, result: AppResult<T>) -> AppResult<T> {
    if let Err(e) = &result {
        state.log.error(
            e.code.as_str(),
            &Masked::non_secret(&format!("{command} {}", e.detail())),
        );
    }
    result
}

/// `limit` e `offset` chegam como inteiros com sinal para que um valor negativo seja `invalidParams` (e não um erro
/// de desserialização do IPC): `limit` entre 1 e 500, `offset` ≥ 0.
fn check_page(limit: Option<i64>, offset: Option<i64>) -> AppResult<(Option<u64>, Option<u64>)> {
    let invalid = |what: &'static str| AppError::new(ErrorCode::InvalidParams, what);
    let limit = match limit {
        None => None,
        Some(n) => Some(u64::try_from(n).map_err(|_| invalid("limit negativo"))?),
    };
    let offset = match offset {
        None => None,
        Some(n) => Some(u64::try_from(n).map_err(|_| invalid("offset negativo"))?),
    };
    Ok((limit, offset))
}

/// `get_index_status`: `GET /index`.
pub async fn get_index_status_with(client: &ApiClient, project_id: u64) -> AppResult<IndexStatus> {
    client.index_status(project_id).await
}

/// `list_index_documents`: `GET /index/documents` com `limit`, `offset` e `state` conferidos antes de chamar.
pub async fn list_index_documents_with(
    client: &ApiClient,
    project_id: u64,
    state: Option<&str>,
    limit: Option<i64>,
    offset: Option<i64>,
) -> AppResult<IndexDocumentPage> {
    if project_id == 0 {
        // Mesma ordem do cliente: id 0 é `notFound` mesmo com outro parâmetro inválido.
        return Err(AppError::new(ErrorCode::NotFound, "id 0 nunca existe"));
    }
    let (limit, offset) = check_page(limit, offset)?;
    client
        .index_documents(project_id, state, limit, offset)
        .await
}

/// `get_index_sample_proposal`: `GET /index/sample-proposal`.
pub async fn get_index_sample_proposal_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<SampleProposal> {
    client.index_sample_proposal(project_id).await
}

/// `request_index_sample`: `POST /index/sample` sem corpo (a amostra é a proposta, FR-023).
pub async fn request_index_sample_with(
    client: &ApiClient,
    project_id: u64,
) -> AppResult<SampleRequested> {
    client.request_index_sample(project_id).await
}

/// `get_index_sample`: `GET /index/sample`. O 404 `not_found` (sem amostra pedida) volta como `apiError` para a
/// interface decidir (index-api-usage.md).
pub async fn get_index_sample_with(client: &ApiClient, project_id: u64) -> AppResult<SampleResult> {
    client.index_sample(project_id).await
}

/// `confirm_index_full_load`: sem `confirmed = true` não há chamada de rede (SC-006); com ele, o corpo exato do
/// contrato é `{"confirm": true, "sample_request_id": n}`.
pub async fn confirm_index_full_load_with(
    client: &ApiClient,
    project_id: u64,
    sample_request_id: u64,
    confirmed: Option<&Value>,
) -> AppResult<FullLoadRequested> {
    require_confirmed(confirmed)?;
    client
        .confirm_index_full_load(project_id, sample_request_id)
        .await
}

/// `retry_index_documents`: sem lista, todos os falhos; com lista, de 1 a 100 ids (→ `invalidParams` fora disso).
pub async fn retry_index_documents_with(
    client: &ApiClient,
    project_id: u64,
    document_ids: Option<&[u64]>,
) -> AppResult<RetryRequested> {
    client.retry_index_documents(project_id, document_ids).await
}

/// `set_index_auto`: `PATCH /index/settings`; devolve o status que a API devolveu.
pub async fn set_index_auto_with(
    client: &ApiClient,
    project_id: u64,
    auto_index: bool,
) -> AppResult<IndexStatus> {
    client.set_index_auto(project_id, auto_index).await
}

#[tauri::command]
pub async fn get_index_status(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<IndexStatus, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_index_status_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    logged(&state, "get_index_status", result)
}

/// O parâmetro `state` do contrato (`{ projectId, state?, limit?, offset? }`) é o filtro por estado do documento;
/// o `State` do Tauri entra como `app_state` para os nomes não colidirem.
#[tauri::command]
pub async fn list_index_documents(
    app_state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    state: Option<String>,
    limit: Option<i64>,
    offset: Option<i64>,
) -> Result<IndexDocumentPage, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => list_index_documents_with(&c, project_id, state.as_deref(), limit, offset).await,
        Err(e) => Err(e),
    };
    logged(&app_state, "list_index_documents", result)
}

#[tauri::command]
pub async fn get_index_sample_proposal(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<SampleProposal, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_index_sample_proposal_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    logged(&state, "get_index_sample_proposal", result)
}

#[tauri::command]
pub async fn request_index_sample(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<SampleRequested, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => request_index_sample_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    logged(&state, "request_index_sample", result)
}

#[tauri::command]
pub async fn get_index_sample(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
) -> Result<SampleResult, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => get_index_sample_with(&c, project_id).await,
        Err(e) => Err(e),
    };
    logged(&state, "get_index_sample", result)
}

#[tauri::command]
pub async fn confirm_index_full_load(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    sample_request_id: u64,
    confirmed: Option<Value>,
) -> Result<FullLoadRequested, AppError> {
    // A confirmação é conferida antes até de montar o cliente: sem `true`, nada além do erro acontece.
    if let Err(e) = require_confirmed(confirmed.as_ref()) {
        return logged(&state, "confirm_index_full_load", Err(e));
    }
    let result = match client_for(&stack) {
        Ok(c) => {
            confirm_index_full_load_with(&c, project_id, sample_request_id, confirmed.as_ref())
                .await
        }
        Err(e) => Err(e),
    };
    logged(&state, "confirm_index_full_load", result)
}

#[tauri::command]
pub async fn retry_index_documents(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    document_ids: Option<Vec<u64>>,
) -> Result<RetryRequested, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => retry_index_documents_with(&c, project_id, document_ids.as_deref()).await,
        Err(e) => Err(e),
    };
    logged(&state, "retry_index_documents", result)
}

#[tauri::command]
pub async fn set_index_auto(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: u64,
    auto_index: bool,
) -> Result<IndexStatus, AppError> {
    let result = match client_for(&stack) {
        Ok(c) => set_index_auto_with(&c, project_id, auto_index).await,
        Err(e) => Err(e),
    };
    logged(&state, "set_index_auto", result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::{error_json, ok_json, TestServer};
    use serde_json::json;

    fn run<F: std::future::Future>(f: F) -> F::Output {
        tauri::async_runtime::block_on(f)
    }

    fn status_body() -> Value {
        json!({
            "project_id": 3,
            "embedding_model": {"name": "m", "revision": "r", "dimension": 768},
            "counts": {"total": 1, "eligible": 1, "indexed": 0, "failed": 1, "pending": 0, "in_progress": 0,
                       "outdated": 0, "not_eligible": 0, "absent": 0},
            "searchable_chunks": 0, "auto_index": true, "full_load_confirmed_at": null,
            "current_request": null
        })
    }

    fn api_state(tmp: &tempfile::TempDir) -> AppState {
        AppState::new(tmp.path().join("config"), tmp.path().join("logs"))
    }

    fn log_text(tmp: &tempfile::TempDir) -> String {
        std::fs::read_to_string(tmp.path().join("logs").join("artigo2md.log")).unwrap_or_default()
    }

    #[test]
    fn each_command_calls_its_route_with_the_expected_verb_and_body() {
        let server = TestServer::start(|req| match (req.method.as_str(), req.target.as_str()) {
            ("GET", "/v1/projects/3/index") | ("PATCH", "/v1/projects/3/index/settings") => {
                ok_json(200, status_body())
            }
            ("GET", t) if t.starts_with("/v1/projects/3/index/documents") => ok_json(
                200,
                json!({"documents": [], "total": 0, "limit": 50, "offset": 10}),
            ),
            ("GET", "/v1/projects/3/index/sample-proposal") => ok_json(
                200,
                json!({"document_ids": [1], "size": 5, "eligible": 1, "is_full_load": true}),
            ),
            ("POST", "/v1/projects/3/index/sample") => ok_json(
                202,
                json!({"request_id": 4, "kind": "sample", "document_count": 1, "is_full_load": true}),
            ),
            ("GET", "/v1/projects/3/index/sample") => ok_json(
                200,
                json!({"request_id": 4, "finished": true, "documents": 1, "indexed": 1, "failed": 0,
                       "failure_rate": 0.0, "measured": {"seconds": 1.5, "bytes": 10, "chunks": 2},
                       "full_load_estimate": {"label": "estimativa derivada do medido", "documents": 0,
                                              "seconds": 0.0, "bytes": 0}}),
            ),
            ("POST", "/v1/projects/3/index/full-load") => ok_json(
                202,
                json!({"request_id": 5, "kind": "full_load", "document_count": 0}),
            ),
            ("POST", "/v1/projects/3/index/retry") => {
                ok_json(202, json!({"request_id": 6, "document_count": 1}))
            }
            other => error_json(500, "fora_do_contrato", &format!("{other:?}")),
        });
        let client = server.client();
        run(get_index_status_with(&client, 3)).unwrap();
        run(list_index_documents_with(
            &client,
            3,
            Some("pending"),
            Some(50),
            Some(10),
        ))
        .unwrap();
        run(get_index_sample_proposal_with(&client, 3)).unwrap();
        run(request_index_sample_with(&client, 3)).unwrap();
        run(get_index_sample_with(&client, 3)).unwrap();
        run(confirm_index_full_load_with(
            &client,
            3,
            4,
            Some(&json!(true)),
        ))
        .unwrap();
        run(retry_index_documents_with(&client, 3, Some(&[7]))).unwrap();
        run(set_index_auto_with(&client, 3, true)).unwrap();
        let seen: Vec<(String, String)> = server
            .requests()
            .iter()
            .map(|r| (r.method.clone(), r.target.clone()))
            .collect();
        assert_eq!(
            seen,
            [
                ("GET", "/v1/projects/3/index"),
                (
                    "GET",
                    "/v1/projects/3/index/documents?limit=50&offset=10&state=pending"
                ),
                ("GET", "/v1/projects/3/index/sample-proposal"),
                ("POST", "/v1/projects/3/index/sample"),
                ("GET", "/v1/projects/3/index/sample"),
                ("POST", "/v1/projects/3/index/full-load"),
                ("POST", "/v1/projects/3/index/retry"),
                ("PATCH", "/v1/projects/3/index/settings"),
            ]
            .map(|(m, t)| (m.to_string(), t.to_string()))
        );
        let reqs = server.requests();
        assert!(reqs[3].body.is_empty());
        assert_eq!(
            reqs[5].json(),
            json!({"confirm": true, "sample_request_id": 4})
        );
        assert_eq!(reqs[6].json(), json!({"document_ids": [7]}));
        assert_eq!(reqs[7].json(), json!({"auto_index": true}));
    }

    #[test]
    fn local_validations_refuse_without_touching_the_network() {
        let server = TestServer::start(|_| ok_json(200, status_body()));
        let client = server.client();
        let invalid = ErrorCode::InvalidParams;
        // id 0 → notFound em todos os comandos de leitura e de ação.
        assert_eq!(
            run(get_index_status_with(&client, 0)).unwrap_err().code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(list_index_documents_with(
                &client,
                0,
                Some("bogus"),
                Some(0),
                Some(-1)
            ))
            .unwrap_err()
            .code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(get_index_sample_proposal_with(&client, 0))
                .unwrap_err()
                .code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(request_index_sample_with(&client, 0)).unwrap_err().code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(get_index_sample_with(&client, 0)).unwrap_err().code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(confirm_index_full_load_with(
                &client,
                0,
                4,
                Some(&json!(true))
            ))
            .unwrap_err()
            .code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(retry_index_documents_with(&client, 0, None))
                .unwrap_err()
                .code,
            ErrorCode::NotFound
        );
        assert_eq!(
            run(set_index_auto_with(&client, 0, true)).unwrap_err().code,
            ErrorCode::NotFound
        );
        // limit, offset, state e documentIds fora do domínio → invalidParams.
        for (limit, offset) in [
            (Some(0), None),
            (Some(501), None),
            (Some(-5), None),
            (None, Some(-1)),
        ] {
            assert_eq!(
                run(list_index_documents_with(&client, 3, None, limit, offset))
                    .unwrap_err()
                    .code,
                invalid,
                "limit {limit:?} offset {offset:?}"
            );
        }
        assert_eq!(
            run(list_index_documents_with(
                &client,
                3,
                Some("done"),
                None,
                None
            ))
            .unwrap_err()
            .code,
            invalid
        );
        let too_many: Vec<u64> = (1..=101).collect();
        assert_eq!(
            run(retry_index_documents_with(&client, 3, Some(&too_many)))
                .unwrap_err()
                .code,
            invalid
        );
        assert_eq!(
            run(retry_index_documents_with(&client, 3, Some(&[])))
                .unwrap_err()
                .code,
            invalid
        );
        assert!(
            server.requests().is_empty(),
            "nenhuma validação local chama a rede"
        );
    }

    #[test]
    fn list_boundaries_are_accepted() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"documents": [], "total": 0, "limit": 500, "offset": 0}),
            )
        });
        let client = server.client();
        run(list_index_documents_with(
            &client,
            3,
            None,
            Some(1),
            Some(0),
        ))
        .unwrap();
        run(list_index_documents_with(
            &client,
            3,
            None,
            Some(500),
            Some(0),
        ))
        .unwrap();
        for state in [
            "indexed",
            "failed",
            "pending",
            "in_progress",
            "outdated",
            "not_eligible",
            "absent",
        ] {
            run(list_index_documents_with(
                &client,
                3,
                Some(state),
                None,
                None,
            ))
            .unwrap();
        }
        assert_eq!(server.requests().len(), 9);
    }

    #[test]
    fn full_load_without_an_exact_true_never_calls_the_api() {
        let server = TestServer::start(|_| {
            ok_json(
                202,
                json!({"request_id": 5, "kind": "full_load", "document_count": 0}),
            )
        });
        let client = server.client();
        for confirmed in [
            None,
            Some(json!(false)),
            Some(json!("true")),
            Some(json!(1)),
            Some(Value::Null),
        ] {
            let e = run(confirm_index_full_load_with(
                &client,
                3,
                4,
                confirmed.as_ref(),
            ))
            .unwrap_err();
            assert_eq!(e.code, ErrorCode::ConfirmationRequired, "{confirmed:?}");
        }
        assert!(
            server.requests().is_empty(),
            "SC-006: sem confirmação não há chamada"
        );
        run(confirm_index_full_load_with(
            &client,
            3,
            4,
            Some(&json!(true)),
        ))
        .unwrap();
        assert_eq!(server.requests().len(), 1);
    }

    #[test]
    fn api_errors_409_422_503_arrive_with_status_code_and_message() {
        for (status, code) in [
            (409, "invalid_transition"),
            (409, "index_sample_required"),
            (422, "validation_failed"),
            (503, "index_queue_unavailable"),
            (503, "database_unavailable"),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, "mensagem da API"));
            let e = run(request_index_sample_with(&server.client(), 3)).unwrap_err();
            assert_eq!(e.code, ErrorCode::ApiError);
            let api = e.api().unwrap();
            assert_eq!(
                (api.status, api.code.as_str(), api.message.as_str()),
                (status, code, "mensagem da API")
            );
        }
    }

    #[test]
    fn a_dead_transport_is_api_unavailable() {
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let client = ApiClient::new(port).unwrap();
        assert_eq!(
            run(get_index_status_with(&client, 3)).unwrap_err().code,
            ErrorCode::ApiUnavailable
        );
        assert_eq!(
            run(set_index_auto_with(&client, 3, false))
                .unwrap_err()
                .code,
            ErrorCode::ApiUnavailable
        );
    }

    #[test]
    fn the_app_log_has_the_command_status_and_code_but_never_the_message_or_a_path() {
        let tmp = tempfile::tempdir().unwrap();
        let state = api_state(&tmp);
        // A API devolve uma mensagem com caminho de documento (cenário hostil); só o `code` e o status podem ir ao log.
        let server = TestServer::start(|_| {
            error_json(
                409,
                "invalid_transition",
                "Falhou em /Users/pessoa/Documentos/contrato-secreto.pdf",
            )
        });
        let result = run(request_index_sample_with(&server.client(), 3));
        let err = logged(&state, "request_index_sample", result).unwrap_err();
        // A interface ainda recebe a mensagem (é para exibir)...
        assert!(err.api().unwrap().message.contains("contrato-secreto.pdf"));
        // ...mas o registro do app não.
        let log = log_text(&tmp);
        assert!(log.contains("request_index_sample"), "{log}");
        assert!(log.contains("status=409 code=invalid_transition"), "{log}");
        assert!(!log.contains("contrato-secreto"), "{log}");
        assert!(!log.contains("/Users/pessoa"), "{log}");
        assert!(!log.contains("Falhou em"), "{log}");
    }

    #[test]
    fn a_successful_result_writes_nothing_to_the_log_and_a_listing_path_never_reaches_it() {
        let tmp = tempfile::tempdir().unwrap();
        let state = api_state(&tmp);
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"documents": [{"document_id": 1, "path": "/Users/pessoa/a-secreto.pdf", "state": "failed",
                                      "reason": null, "message": "mensagem fixa", "attempts": 1,
                                      "failed_at": null, "indexed_job_id": null, "chunk_count": 0}],
                       "total": 1, "limit": 100, "offset": 0}),
            )
        });
        let page = logged(
            &state,
            "list_index_documents",
            run(list_index_documents_with(
                &server.client(),
                3,
                None,
                None,
                None,
            )),
        )
        .unwrap();
        assert_eq!(page.documents[0].path, "/Users/pessoa/a-secreto.pdf");
        assert_eq!(
            log_text(&tmp),
            "",
            "sucesso não registra nada, nem o caminho"
        );
        // Falha local de validação: só o texto fixo da conferência.
        let e = logged(
            &state,
            "list_index_documents",
            run(list_index_documents_with(
                &server.client(),
                3,
                Some("x"),
                None,
                None,
            )),
        )
        .unwrap_err();
        assert_eq!(e.code, ErrorCode::InvalidParams);
        let log = log_text(&tmp);
        assert!(log.contains("invalidParams list_index_documents"), "{log}");
        assert!(!log.contains("a-secreto"), "{log}");
    }

    #[test]
    fn registered_index_commands_are_exactly_the_closed_list() {
        // Lista fechada (contracts/tauri-commands.md, "Índice do projeto"): um comando novo (ou de exclusão, busca ou
        // reindexação) no registro do Tauri precisa mudar esta lista de propósito.
        let lib =
            std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap();
        let start = lib.find("generate_handler![").unwrap();
        let end = start + lib[start..].find("])").unwrap();
        let mut registered: Vec<&str> = lib[start..end]
            .lines()
            .filter_map(|line| {
                line.trim()
                    .strip_prefix("index_commands::")
                    .map(|name| name.trim_end_matches(','))
            })
            .collect();
        registered.sort_unstable();
        let mut expected = vec![
            "get_index_status",
            "list_index_documents",
            "get_index_sample_proposal",
            "request_index_sample",
            "get_index_sample",
            "confirm_index_full_load",
            "retry_index_documents",
            "set_index_auto",
        ];
        expected.sort_unstable();
        assert_eq!(registered, expected);
        for name in &registered {
            assert!(
                !name.contains("delete")
                    && !name.contains("remove")
                    && !name.contains("search")
                    && !name.contains("rebuild"),
                "comando fora do contrato registrado: {name}"
            );
        }
    }
}
