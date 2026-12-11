//! Rotas do índice (desktop-index; contracts/index-api-usage.md) como `impl ApiClient` num submódulo, para reusar
//! `json`, `check_id` e `classify_error` do cliente herdado sem alterá-lo (research Decision 8). Um método por rota
//! consumida e nenhuma outra: ficam de fora a busca, a remoção do índice, a reindexação total e a indexação de um documento avulso.
//!
//! Todas as rotas saem só de ids inteiros > 0, de `limit`/`offset` inteiros e de `state` conferido contra a lista
//! fechada da fonte (`http-index.md`, "GET .../index/documents"); nenhum texto livre entra na URL. Os corpos são
//! exatamente os do contrato: sem corpo na amostra, `{"confirm": true, "sample_request_id": n}` na carga completa,
//! `{"document_ids": [...]}` ou sem corpo na nova tentativa e `{"auto_index": bool}` nas configurações. Erro HTTP
//! volta como `apiError {status, code, message}` e transporte falho como `apiUnavailable` (`classify_error`).

use reqwest::Method;
use serde_json::json;

use super::{check_id, ApiClient};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::index_types::{
    FullLoadRequested, IndexDocumentPage, IndexStatus, RetryRequested, SampleProposal,
    SampleRequested, SampleResult,
};

/// `limit` padrão da listagem (`index.py`, `bounded_int(... default=100 ...)`; `http-index.md`: "`limit` 1–500
/// (padrão 100)").
pub const DEFAULT_LIMIT: u64 = 100;
/// Teto de `limit` (`http-index.md`: `MAX_PAGE_LIMIT = 500`).
pub const MAX_LIMIT: u64 = 500;
/// Teto de `document_ids` no pedido de nova tentativa (`index.py`, `MAX_DOCUMENT_IDS`; `http-index.md`: 100).
pub const MAX_DOCUMENT_IDS: usize = 100;
/// Valores de `state` aceitos pela listagem (`http-index.md`, "GET .../index/documents").
pub const DOCUMENT_STATES: [&str; 7] = [
    "indexed",
    "failed",
    "pending",
    "in_progress",
    "outdated",
    "not_eligible",
    "absent",
];

/// Caminhos exatos das oito rotas consumidas, montados só de ids e números inteiros.
pub mod route {
    use super::DOCUMENT_STATES;

    /// `GET /v1/projects/{project_id}/index` e `PATCH .../index/settings` (nesta última o sufixo muda).
    pub fn status(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index")
    }
    /// `GET .../index/documents?limit=&offset=[&state=]`; `state` já conferido contra `DOCUMENT_STATES`.
    pub fn documents(project_id: u64, limit: u64, offset: u64, state: Option<&str>) -> String {
        let mut path =
            format!("/v1/projects/{project_id}/index/documents?limit={limit}&offset={offset}");
        if let Some(state) = state.filter(|s| DOCUMENT_STATES.contains(s)) {
            path.push_str("&state=");
            path.push_str(state);
        }
        path
    }
    /// `GET .../index/sample-proposal`.
    pub fn sample_proposal(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index/sample-proposal")
    }
    /// `POST` e `GET .../index/sample`.
    pub fn sample(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index/sample")
    }
    /// `POST .../index/full-load`.
    pub fn full_load(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index/full-load")
    }
    /// `POST .../index/retry`.
    pub fn retry(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index/retry")
    }
    /// `PATCH .../index/settings`.
    pub fn settings(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/index/settings")
    }
}

/// `limit` entre 1 e 500; ausente = o padrão da API (100). Fora disso, `invalidParams` sem chamar a API.
pub fn check_limit(limit: Option<u64>) -> AppResult<u64> {
    match limit {
        None => Ok(DEFAULT_LIMIT),
        Some(n) if (1..=MAX_LIMIT).contains(&n) => Ok(n),
        Some(_) => Err(AppError::new(
            ErrorCode::InvalidParams,
            "limit fora do intervalo 1 a 500",
        )),
    }
}

/// `state` na lista fechada da fonte; ausente = sem filtro. Texto fora da lista é `invalidParams`.
pub fn check_state(state: Option<&str>) -> AppResult<Option<&str>> {
    match state {
        None => Ok(None),
        Some(s) if DOCUMENT_STATES.contains(&s) => Ok(Some(s)),
        Some(_) => Err(AppError::new(
            ErrorCode::InvalidParams,
            "state fora da lista do contrato",
        )),
    }
}

/// `document_ids` do pedido de nova tentativa: de 1 a 100 inteiros > 0. Lista vazia seria um pedido sem alvo (o
/// "todos os falhos" é o pedido SEM lista) e mais de 100 a API recusa (422); ambos viram `invalidParams` aqui.
pub fn check_document_ids(ids: &[u64]) -> AppResult<()> {
    if ids.is_empty() {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "document_ids vazio: use o pedido sem lista",
        ));
    }
    if ids.len() > MAX_DOCUMENT_IDS {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "document_ids acima de 100 itens",
        ));
    }
    if ids.contains(&0) {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "document_ids só aceita ids maiores que zero",
        ));
    }
    Ok(())
}

impl ApiClient {
    /// `GET /v1/projects/{project_id}/index`.
    pub async fn index_status(&self, project_id: u64) -> AppResult<IndexStatus> {
        self.json(Method::GET, &route::status(check_id(project_id)?), None)
            .await
    }

    /// `GET .../index/documents`: `limit` 1–500 (padrão 100), `offset` já inteiro ≥ 0 e `state` da lista fechada;
    /// o que está fora do domínio é `invalidParams` antes de qualquer chamada.
    pub async fn index_documents(
        &self,
        project_id: u64,
        state: Option<&str>,
        limit: Option<u64>,
        offset: Option<u64>,
    ) -> AppResult<IndexDocumentPage> {
        let id = check_id(project_id)?;
        let state = check_state(state)?;
        let limit = check_limit(limit)?;
        self.json(
            Method::GET,
            &route::documents(id, limit, offset.unwrap_or(0), state),
            None,
        )
        .await
    }

    /// `GET .../index/sample-proposal`.
    pub async fn index_sample_proposal(&self, project_id: u64) -> AppResult<SampleProposal> {
        self.json(
            Method::GET,
            &route::sample_proposal(check_id(project_id)?),
            None,
        )
        .await
    }

    /// `POST .../index/sample` SEM corpo: a amostra é a própria proposta (FR-023). 409 `invalid_transition`,
    /// 409 `project_archived` e 503 `index_queue_unavailable` voltam como `apiError`.
    pub async fn request_index_sample(&self, project_id: u64) -> AppResult<SampleRequested> {
        self.json(Method::POST, &route::sample(check_id(project_id)?), None)
            .await
    }

    /// `GET .../index/sample`: 404 `not_found` (projeto inexistente OU nenhuma amostra pedida) volta como
    /// `apiError`; quem chama decide o que fazer (index-api-usage.md).
    pub async fn index_sample(&self, project_id: u64) -> AppResult<SampleResult> {
        self.json(Method::GET, &route::sample(check_id(project_id)?), None)
            .await
    }

    /// `POST .../index/full-load` com o corpo exato `{"confirm": true, "sample_request_id": n}`; `n` é o
    /// `request_id` do resultado da amostra corrente (id > 0). 409 `index_sample_required` e o 422
    /// `validation_failed` da troca de amostra voltam como `apiError`.
    pub async fn confirm_index_full_load(
        &self,
        project_id: u64,
        sample_request_id: u64,
    ) -> AppResult<FullLoadRequested> {
        let id = check_id(project_id)?;
        if sample_request_id == 0 {
            return Err(AppError::new(
                ErrorCode::InvalidParams,
                "sample_request_id precisa ser maior que zero",
            ));
        }
        let body = json!({ "confirm": true, "sample_request_id": sample_request_id });
        self.json(Method::POST, &route::full_load(id), Some(&body))
            .await
    }

    /// `POST .../index/retry`: sem lista = todos os falhos (sem corpo); com lista, `{"document_ids": [...]}` de 1
    /// a 100 ids (conferido antes de qualquer chamada).
    pub async fn retry_index_documents(
        &self,
        project_id: u64,
        document_ids: Option<&[u64]>,
    ) -> AppResult<RetryRequested> {
        let id = check_id(project_id)?;
        match document_ids {
            None => self.json(Method::POST, &route::retry(id), None).await,
            Some(ids) => {
                check_document_ids(ids)?;
                let body = json!({ "document_ids": ids });
                self.json(Method::POST, &route::retry(id), Some(&body))
                    .await
            }
        }
    }

    /// `PATCH .../index/settings` com `{"auto_index": bool}`; devolve o mesmo objeto de `GET /index`.
    pub async fn set_index_auto(
        &self,
        project_id: u64,
        auto_index: bool,
    ) -> AppResult<IndexStatus> {
        let body = json!({ "auto_index": auto_index });
        self.json(
            Method::PATCH,
            &route::settings(check_id(project_id)?),
            Some(&body),
        )
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::{error_json, ok_json, TestServer};
    use serde_json::Value;

    fn run<F: std::future::Future>(f: F) -> F::Output {
        tauri::async_runtime::block_on(f)
    }

    fn status_body() -> Value {
        json!({
            "project_id": 3,
            "embedding_model": {"name": "m", "revision": "r", "dimension": 768},
            "counts": {"total": 2, "eligible": 2, "indexed": 1, "failed": 0, "pending": 1, "in_progress": 0,
                       "outdated": 0, "not_eligible": 0, "absent": 0},
            "searchable_chunks": 9, "auto_index": true, "full_load_confirmed_at": null,
            "current_request": null
        })
    }

    #[test]
    fn index_status_gets_the_status_route() {
        let server = TestServer::start(|_| ok_json(200, status_body()));
        let status = run(server.client().index_status(3)).unwrap();
        assert_eq!(status.counts.indexed, 1);
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("GET", "/v1/projects/3/index")
        );
        assert!(req.body.is_empty());
    }

    #[test]
    fn index_documents_sends_the_default_page_and_the_state_filter() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"documents": [], "total": 0, "limit": 100, "offset": 0}),
            )
        });
        let client = server.client();
        let page = run(client.index_documents(3, None, None, None)).unwrap();
        assert_eq!((page.total, page.limit, page.offset), (0, 100, 0));
        run(client.index_documents(3, Some("failed"), Some(500), Some(1000))).unwrap();
        let targets: Vec<String> = server.requests().iter().map(|r| r.target.clone()).collect();
        assert_eq!(
            targets,
            [
                "/v1/projects/3/index/documents?limit=100&offset=0",
                "/v1/projects/3/index/documents?limit=500&offset=1000&state=failed"
            ]
        );
        assert!(server.requests().iter().all(|r| r.method == "GET"));
    }

    #[test]
    fn sample_proposal_gets_and_sample_post_has_no_body() {
        let server = TestServer::start(|req| {
            if req.method == "GET" {
                ok_json(
                    200,
                    json!({"document_ids": [1, 2], "size": 5, "eligible": 2, "is_full_load": true}),
                )
            } else {
                ok_json(
                    202,
                    json!({"request_id": 8, "kind": "sample", "document_count": 2, "is_full_load": true}),
                )
            }
        });
        let client = server.client();
        let proposal = run(client.index_sample_proposal(3)).unwrap();
        assert!(proposal.is_full_load);
        let requested = run(client.request_index_sample(3)).unwrap();
        assert_eq!(requested.request_id, 8);
        let reqs = server.requests();
        assert_eq!(
            (reqs[0].method.as_str(), reqs[0].target.as_str()),
            ("GET", "/v1/projects/3/index/sample-proposal")
        );
        assert_eq!(
            (reqs[1].method.as_str(), reqs[1].target.as_str()),
            ("POST", "/v1/projects/3/index/sample")
        );
        assert!(reqs[1].body.is_empty(), "a amostra não leva corpo");
        assert!(reqs[1].header("content-type").is_none());
    }

    #[test]
    fn index_sample_gets_the_result_route() {
        let server = TestServer::start(|_| {
            ok_json(
                200,
                json!({"request_id": 8, "finished": false, "documents": 2, "indexed": 0, "failed": 0,
                       "failure_rate": 0.0, "measured": {"seconds": 0.0, "bytes": 0, "chunks": 0},
                       "full_load_estimate": {"label": "estimativa derivada do medido", "documents": 0,
                                              "seconds": 0.0, "bytes": 0}}),
            )
        });
        let result = run(server.client().index_sample(3)).unwrap();
        assert!(!result.finished);
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("GET", "/v1/projects/3/index/sample")
        );
    }

    #[test]
    fn full_load_posts_the_exact_confirm_body() {
        let server = TestServer::start(|_| {
            ok_json(
                202,
                json!({"request_id": 9, "kind": "full_load", "document_count": 4}),
            )
        });
        let out = run(server.client().confirm_index_full_load(3, 8)).unwrap();
        assert_eq!((out.request_id, out.kind.as_str()), (9, "full_load"));
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("POST", "/v1/projects/3/index/full-load")
        );
        assert_eq!(req.json(), json!({"confirm": true, "sample_request_id": 8}));
    }

    #[test]
    fn retry_sends_no_body_for_all_and_the_list_when_given() {
        let server =
            TestServer::start(|_| ok_json(202, json!({"request_id": 10, "document_count": 2})));
        let client = server.client();
        run(client.retry_index_documents(3, None)).unwrap();
        run(client.retry_index_documents(3, Some(&[4, 5]))).unwrap();
        let reqs = server.requests();
        assert!(reqs
            .iter()
            .all(|r| r.method == "POST" && r.target == "/v1/projects/3/index/retry"));
        assert!(reqs[0].body.is_empty());
        assert_eq!(reqs[1].json(), json!({"document_ids": [4, 5]}));
    }

    #[test]
    fn settings_patches_auto_index_and_returns_the_status_object() {
        let server = TestServer::start(|_| ok_json(200, status_body()));
        let status = run(server.client().set_index_auto(3, false)).unwrap();
        assert_eq!(status.project_id, 3);
        let req = &server.requests()[0];
        assert_eq!(
            (req.method.as_str(), req.target.as_str()),
            ("PATCH", "/v1/projects/3/index/settings")
        );
        assert_eq!(req.json(), json!({"auto_index": false}));
    }

    #[test]
    fn http_errors_arrive_as_api_error_with_status_code_and_message() {
        for (status, code, message) in [
            (
                409,
                "invalid_transition",
                "Já existe uma amostra em andamento.",
            ),
            (409, "project_archived", "O projeto está arquivado."),
            (
                422,
                "validation_failed",
                "O campo sample_request_id não é a amostra corrente.",
            ),
            (
                503,
                "index_queue_unavailable",
                "A fila de indexação não está disponível.",
            ),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, message));
            let e = run(server.client().confirm_index_full_load(3, 8)).unwrap_err();
            assert_eq!(e.code, ErrorCode::ApiError);
            let api = e.api().unwrap();
            assert_eq!(
                (api.status, api.code.as_str(), api.message.as_str()),
                (status, code, message)
            );
            assert_eq!(e.detail(), format!("status={status} code={code}"));
        }
    }

    #[test]
    fn sample_404_not_found_is_forwarded_as_an_api_error() {
        let server = TestServer::start(|_| error_json(404, "not_found", "Nenhuma amostra."));
        let e = run(server.client().index_sample(3)).unwrap_err();
        let api = e.api().unwrap();
        assert_eq!((api.status, api.code.as_str()), (404, "not_found"));
    }

    #[test]
    fn a_dead_transport_is_api_unavailable_and_a_non_json_body_too() {
        // Porta sem ninguém ouvindo: abre e fecha um listener para obter uma porta livre.
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let client = ApiClient::new(port).unwrap();
        assert_eq!(
            run(client.index_status(3)).unwrap_err().code,
            ErrorCode::ApiUnavailable
        );
        let server = TestServer::start(|_| ok_json(200, json!("não é o objeto esperado")));
        assert_eq!(
            run(server.client().index_status(3)).unwrap_err().code,
            ErrorCode::ApiUnavailable
        );
    }

    #[test]
    fn local_validations_refuse_before_any_request() {
        let server = TestServer::start(|_| ok_json(200, status_body()));
        let client = server.client();
        let code = |e: AppError| e.code;
        assert_eq!(
            code(run(client.index_status(0)).unwrap_err()),
            ErrorCode::NotFound
        );
        assert_eq!(
            code(run(client.index_documents(0, None, None, None)).unwrap_err()),
            ErrorCode::NotFound
        );
        assert_eq!(
            code(run(client.request_index_sample(0)).unwrap_err()),
            ErrorCode::NotFound
        );
        assert_eq!(
            code(run(client.set_index_auto(0, true)).unwrap_err()),
            ErrorCode::NotFound
        );
        for limit in [0, 501] {
            assert_eq!(
                code(run(client.index_documents(3, None, Some(limit), None)).unwrap_err()),
                ErrorCode::InvalidParams
            );
        }
        assert_eq!(
            code(run(client.index_documents(3, Some("bogus&x=1"), None, None)).unwrap_err()),
            ErrorCode::InvalidParams
        );
        assert_eq!(
            code(run(client.confirm_index_full_load(3, 0)).unwrap_err()),
            ErrorCode::InvalidParams
        );
        let too_many: Vec<u64> = (1..=101).collect();
        assert_eq!(
            code(run(client.retry_index_documents(3, Some(&too_many))).unwrap_err()),
            ErrorCode::InvalidParams
        );
        assert_eq!(
            code(run(client.retry_index_documents(3, Some(&[]))).unwrap_err()),
            ErrorCode::InvalidParams
        );
        assert_eq!(
            code(run(client.retry_index_documents(3, Some(&[1, 0]))).unwrap_err()),
            ErrorCode::InvalidParams
        );
        assert!(
            server.requests().is_empty(),
            "nenhuma validação local chama a rede"
        );
        // Exatamente 100 ids é aceito.
        let hundred: Vec<u64> = (1..=100).collect();
        let accepting =
            TestServer::start(|_| ok_json(202, json!({"request_id": 1, "document_count": 100})));
        run(accepting.client().retry_index_documents(3, Some(&hundred))).unwrap();
        assert_eq!(accepting.requests().len(), 1);
    }

    #[test]
    fn this_module_calls_only_the_eight_contract_routes() {
        // Guarda do contrato (index-api-usage.md): `search`, `rebuild`, `DELETE /index` e `POST /v1/documents/{id}/index`
        // não são rotas deste cliente. O código de produção só monta caminhos de `route::*`.
        let source = include_str!("index.rs");
        let production = source.split("#[cfg(test)]").next().unwrap();
        for forbidden in ["/search", "/rebuild", "/v1/documents", "Method::DELETE"] {
            assert!(
                !production.contains(forbidden),
                "rota fora do contrato: {forbidden}"
            );
        }
    }
}
