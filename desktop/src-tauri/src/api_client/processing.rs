//! Rotas da área de processamento (contracts/project-api-usage.md, A1..A11) como `impl ApiClient` num submódulo, para
//! reusar `execute`, `json`, `check_id` e `classify_error` do cliente herdado sem alterá-lo (research Decisions 2 e 6).
//! Todas as rotas saem só de ids inteiros e de `limit`/`offset` inteiros; nenhum texto livre entra na URL.

use std::time::Duration;

use reqwest::{Client, Method, Response};
use serde_json::{json, Value};

use super::{check_id, classify_error, unavailable, ApiClient};
use crate::api_types::Job;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::API_CONNECT_TIMEOUT_MS;
use crate::processing_model::HISTORY_PAGE_SIZE;
use crate::processing_types::{
    AttemptList, ConsumerStatus, DocumentResult, DocumentStatusDetailed,
    DocumentStatusDetailedList, HistoryPage, JobAttempt,
};

/// Motores aceitos por `POST /v1/documents/{id}/jobs` (fonte: `store/models.py`, `REQUESTED_ENGINES`).
pub const REQUESTED_ENGINES: [&str; 5] = ["auto", "docling", "pymupdf", "mineru", "markitdown"];

/// `code` do 503 que traz o `job` registrado como falho (`routes/jobs.py`; igual ao tratamento herdado).
const BROKER_UNAVAILABLE: &str = "broker_unavailable";

/// Leitura parada do fluxo SSE: 3 vezes o keep-alive de 15 s (`live.py`, `KEEPALIVE_SECONDS`) [PROPOSTA].
pub const SSE_READ_TIMEOUT: Duration = Duration::from_secs(45);
/// Leitura parada da exportação: a API monta o zip antes de responder [PROPOSTA].
pub const EXPORT_READ_TIMEOUT: Duration = Duration::from_secs(120);

/// Caminhos exatos de A1..A11.
pub mod route {
    /// A1.
    pub fn documents(project_id: u64) -> String {
        super::super::route::documents(project_id)
    }
    /// A2.
    pub fn events(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/events")
    }
    /// A3.
    pub fn job(job_id: u64) -> String {
        format!("/v1/jobs/{job_id}")
    }
    /// A4.
    pub fn cancel_job(job_id: u64) -> String {
        format!("/v1/jobs/{job_id}/cancel")
    }
    /// A5.
    pub fn job_attempts(job_id: u64) -> String {
        format!("/v1/jobs/{job_id}/attempts")
    }
    /// A6.
    pub fn document_result(document_id: u64) -> String {
        format!("/v1/documents/{document_id}/result")
    }
    /// A7 (listada no contrato, sem uso obrigatório).
    pub fn job_result(job_id: u64) -> String {
        format!("/v1/jobs/{job_id}/result")
    }
    /// A8.
    pub fn document_history(document_id: u64, limit: u64, offset: u64) -> String {
        format!("/v1/documents/{document_id}/history?limit={limit}&offset={offset}")
    }
    /// A9.
    pub fn document_jobs(document_id: u64) -> String {
        super::super::route::document_jobs(document_id)
    }
    /// A10.
    pub fn export(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/export")
    }
    /// A11.
    pub fn status() -> String {
        "/v1/status".to_string()
    }
}

/// Confere `engine` contra a lista fixa antes de qualquer chamada (FR-002).
pub fn check_engine(engine: &str) -> AppResult<&str> {
    if REQUESTED_ENGINES.contains(&engine) {
        Ok(engine)
    } else {
        Err(AppError::new(
            ErrorCode::InvalidParams,
            "motor fora da lista da API",
        ))
    }
}

/// Resultado de `POST /v1/documents/{id}/jobs`: o `Job` e se a publicação na fila não foi confirmada.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Enqueued {
    pub job: Job,
    pub failed_to_queue: bool,
}

impl ApiClient {
    // ---- Leituras ----

    /// A3.
    pub async fn get_job(&self, job_id: u64) -> AppResult<Job> {
        self.json(Method::GET, &route::job(check_id(job_id)?), None)
            .await
    }

    /// A4: sem corpo. 409 `invalid_transition` (job já final) volta como `apiError`.
    pub async fn cancel_job(&self, job_id: u64) -> AppResult<Job> {
        self.json(Method::POST, &route::cancel_job(check_id(job_id)?), None)
            .await
    }

    /// A5: tentativas por `position` crescente (ordem da API).
    pub async fn job_attempts(&self, job_id: u64) -> AppResult<Vec<JobAttempt>> {
        let list: AttemptList = self
            .json(Method::GET, &route::job_attempts(check_id(job_id)?), None)
            .await?;
        Ok(list.attempts)
    }

    /// A6: 404 `no_result` e 404 `not_found` voltam como `apiError` (quem chama distingue pelo código).
    pub async fn document_result(&self, document_id: u64) -> AppResult<DocumentResult> {
        self.json(
            Method::GET,
            &route::document_result(check_id(document_id)?),
            None,
        )
        .await
    }

    /// A8 com `limit` fixo `HISTORY_PAGE_SIZE` e o `offset` pedido.
    pub async fn document_history(&self, document_id: u64, offset: u64) -> AppResult<HistoryPage> {
        self.json(
            Method::GET,
            &route::document_history(check_id(document_id)?, HISTORY_PAGE_SIZE, offset),
            None,
        )
        .await
    }

    /// A11.
    pub async fn consumer_status(&self) -> AppResult<ConsumerStatus> {
        self.json(Method::GET, &route::status(), None).await
    }

    /// A1 lida com os campos que o monitor precisa.
    pub async fn list_documents_detailed(
        &self,
        project_id: u64,
    ) -> AppResult<Vec<DocumentStatusDetailed>> {
        let list: DocumentStatusDetailedList = self
            .json(Method::GET, &route::documents(check_id(project_id)?), None)
            .await?;
        Ok(list.documents)
    }

    // ---- A9: pedido de job com motor ----

    /// Resposta crua do `POST /v1/documents/{id}/jobs` com `{"engine": <motor>}`; o motor é conferido antes.
    /// O corpo não leva nenhum outro campo (a API recusa extras, `JobBody` com `extra="forbid"`).
    pub async fn enqueue_document_engine_raw(
        &self,
        document_id: u64,
        engine: &str,
    ) -> AppResult<(u16, Vec<u8>)> {
        let engine = check_engine(engine)?;
        let document_id = check_id(document_id)?;
        let body = json!({ "engine": engine });
        let reply = self
            .execute(
                Method::POST,
                &route::document_jobs(document_id),
                Some(&body),
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
            )
            .await?;
        Ok((reply.status, reply.body))
    }

    /// Como `enqueue_document_with` da `desktop-projects`: o 503 `broker_unavailable` com `job` no corpo não
    /// rejeita (devolve `failed_to_queue: true`); 404, 409 e 422 viram `apiError`.
    pub async fn enqueue_document_engine(
        &self,
        document_id: u64,
        engine: &str,
    ) -> AppResult<Enqueued> {
        let (status, body) = self
            .enqueue_document_engine_raw(document_id, engine)
            .await?;
        if (200..300).contains(&status) {
            let job: Job = serde_json::from_slice(&body).map_err(|_| {
                AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
            })?;
            return Ok(Enqueued {
                job,
                failed_to_queue: false,
            });
        }
        if status == 503 {
            let value: Value = serde_json::from_slice(&body).unwrap_or_default();
            let code = value["error"]["code"].as_str().unwrap_or_default();
            if code == BROKER_UNAVAILABLE {
                if let Ok(job) = serde_json::from_value::<Job>(value["job"].clone()) {
                    return Ok(Enqueued {
                        job,
                        failed_to_queue: true,
                    });
                }
            }
        }
        Err(classify_error(status, &body))
    }

    // ---- Streaming (A2 e A10) ----

    /// Cliente de streaming: mesma base, sem proxy, sem seguir redirecionamento, `connect_timeout` herdado, sem
    /// timeout total (o fluxo vive por tempo indeterminado) e só `read_timeout` entre pedaços.
    pub(super) fn stream_client(&self, read_timeout: Duration) -> AppResult<Client> {
        Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_millis(API_CONNECT_TIMEOUT_MS))
            .read_timeout(read_timeout)
            .build()
            .map_err(|e| AppError::new(ErrorCode::Io, format!("cliente HTTP: {e}")))
    }

    /// GET que devolve a resposta sem ler o corpo quando é 2xx; fora disso lê o corpo de erro (com o teto de JSON)
    /// e o classifica como qualquer outra rota.
    async fn open_stream(&self, path: &str, read_timeout: Duration) -> AppResult<Response> {
        let client = self.stream_client(read_timeout)?;
        let response = client
            .get(format!("{}{path}", self.base))
            .send()
            .await
            .map_err(unavailable)?;
        self.accept_stream(response, classify_error).await
    }

    /// Entrega a resposta de um fluxo aberto quando é 2xx; fora disso lê o corpo de erro (com o teto de JSON) e o
    /// classifica com `classify` (o chat usa a classificação do assistente).
    pub(super) async fn accept_stream(
        &self,
        mut response: Response,
        classify: fn(u16, &[u8]) -> AppError,
    ) -> AppResult<Response> {
        let status = response.status().as_u16();
        if (200..300).contains(&status) {
            return Ok(response);
        }
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(unavailable)? {
            if (body.len() + chunk.len()) as u64 > self.max_json_bytes {
                return Err(AppError::new(
                    ErrorCode::ApiUnavailable,
                    "resposta acima do teto",
                ));
            }
            body.extend_from_slice(&chunk);
        }
        Err(classify(status, &body))
    }

    /// A2: abre `text/event-stream` do projeto; 404 e 503 chegam como `apiError` antes de abrir. A resposta é lida
    /// pelo chamador por `chunk()`.
    pub async fn open_events(&self, project_id: u64) -> AppResult<Response> {
        self.open_events_with_read_timeout(project_id, SSE_READ_TIMEOUT)
            .await
    }

    /// A2 com a leitura parada configurável (os testes usam um valor curto para provocar `readTimeout`).
    pub async fn open_events_with_read_timeout(
        &self,
        project_id: u64,
        read_timeout: Duration,
    ) -> AppResult<Response> {
        self.open_stream(&route::events(check_id(project_id)?), read_timeout)
            .await
    }

    /// A10: abre o zip do projeto para leitura por `chunk()`; `Content-Length` e o teto são conferidos por quem grava.
    pub async fn open_export(&self, project_id: u64) -> AppResult<Response> {
        self.open_stream(&route::export(check_id(project_id)?), EXPORT_READ_TIMEOUT)
            .await
    }
}

#[cfg(test)]
mod conformance;

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;
    use crate::test_sse::{self, SseServer, Step};

    fn attempt_json() -> Value {
        json!({"id": 1, "job_id": 5, "position": 1, "engine": "docling", "seconds": 1.5, "quality": null,
               "error": null, "created_at": "2026-01-01T00:00:00+00:00"})
    }

    fn history_json() -> Value {
        json!({"events": [{"id": 1, "project_id": 7, "document_id": 3, "job_id": null,
                           "event_type": "job_created", "occurred_at": "2026-01-01T00:00:00+00:00",
                           "message": "Job criado."}]})
    }

    #[test]
    fn routes_are_the_exact_paths_of_the_usage_contract() {
        assert_eq!(route::documents(7), "/v1/projects/7/documents");
        assert_eq!(route::events(7), "/v1/projects/7/events");
        assert_eq!(route::job(5), "/v1/jobs/5");
        assert_eq!(route::cancel_job(5), "/v1/jobs/5/cancel");
        assert_eq!(route::job_attempts(5), "/v1/jobs/5/attempts");
        assert_eq!(route::document_result(3), "/v1/documents/3/result");
        assert_eq!(route::job_result(5), "/v1/jobs/5/result");
        assert_eq!(
            route::document_history(3, 100, 200),
            "/v1/documents/3/history?limit=100&offset=200"
        );
        assert_eq!(route::document_jobs(3), "/v1/documents/3/jobs");
        assert_eq!(route::export(7), "/v1/projects/7/export");
        assert_eq!(route::status(), "/v1/status");
    }

    #[test]
    fn every_route_sends_the_exact_method_path_and_body() {
        let server = TestServer::start(|req| match (req.method.as_str(), req.target.as_str()) {
            ("GET", "/v1/projects/7/documents") => ok_json(200, json!({"documents": []})),
            ("GET", "/v1/jobs/5") | ("POST", "/v1/jobs/5/cancel") => {
                ok_json(200, job_json(5, 3, "cancelled"))
            }
            ("GET", "/v1/jobs/5/attempts") => ok_json(200, json!({"attempts": [attempt_json()]})),
            ("GET", "/v1/documents/3/result") => ok_json(
                200,
                json!({"result": {"job_id": 5, "markdown_path": "/d/x.md", "engine": "docling",
                                  "quality": null, "warnings": [], "created_at": "2026-01-01T00:00:00+00:00"},
                       "attempts": [attempt_json()]}),
            ),
            ("GET", "/v1/documents/3/history?limit=100&offset=200") => ok_json(200, history_json()),
            ("GET", "/v1/status") => ok_json(
                200,
                json!({"consumer": {"connected": true, "last_event_at": null},
                       "publisher": {"connected": true}}),
            ),
            ("POST", "/v1/documents/3/jobs") => ok_json(202, job_json(6, 3, "pending")),
            (m, t) => error_json(500, "inesperado", &format!("{m} {t}")),
        });
        let c = server.client();
        run(async {
            assert!(c.list_documents_detailed(7).await.unwrap().is_empty());
            assert_eq!(c.get_job(5).await.unwrap().id, 5);
            assert_eq!(c.cancel_job(5).await.unwrap().status, "cancelled");
            assert_eq!(c.job_attempts(5).await.unwrap().len(), 1);
            assert_eq!(c.document_result(3).await.unwrap().result.job_id, 5);
            assert_eq!(c.document_history(3, 200).await.unwrap().events.len(), 1);
            assert!(c.consumer_status().await.unwrap().consumer.connected);
            let queued = c.enqueue_document_engine(3, "mineru").await.unwrap();
            assert_eq!((queued.job.id, queued.failed_to_queue), (6, false));
        });
        let reqs = server.requests();
        let sent: Vec<(&str, &str)> = reqs
            .iter()
            .map(|r| (r.method.as_str(), r.target.as_str()))
            .collect();
        assert_eq!(
            sent,
            vec![
                ("GET", "/v1/projects/7/documents"),
                ("GET", "/v1/jobs/5"),
                ("POST", "/v1/jobs/5/cancel"),
                ("GET", "/v1/jobs/5/attempts"),
                ("GET", "/v1/documents/3/result"),
                ("GET", "/v1/documents/3/history?limit=100&offset=200"),
                ("GET", "/v1/status"),
                ("POST", "/v1/documents/3/jobs"),
            ]
        );
        assert!(
            reqs[2].body.is_empty(),
            "o cancelamento não envia corpo (A4)"
        );
        assert_eq!(reqs[7].json(), json!({"engine": "mineru"}));
        for r in &reqs {
            assert_eq!(
                r.header("host"),
                Some(format!("127.0.0.1:{}", server.port).as_str())
            );
            assert!(r.header("origin").is_none());
        }
    }

    #[test]
    fn every_documented_error_code_reaches_the_caller_as_api_error() {
        // (status, code) de A1..A11 conforme a coluna "Erros tratados" do contrato.
        let cases: [(u16, &str); 13] = [
            (400, "invalid_request"),
            (404, "not_found"),
            (404, "no_result"),
            (409, "invalid_transition"),
            (409, "active_job_exists"),
            (409, "export_in_progress"),
            (413, "payload_too_large"),
            (422, "validation_failed"),
            (503, "broker_unavailable"),
            (503, "data_dir_unavailable"),
            (503, "data_dir_permission_denied"),
            (503, "too_many_streams"),
            (500, "internal_error"),
        ];
        for (status, code) in cases {
            let server = TestServer::start(move |_| error_json(status, code, "Mensagem da API."));
            let c = server.client();
            let errors = run(async {
                vec![
                    c.list_documents_detailed(7).await.map(|_| ()),
                    c.get_job(5).await.map(|_| ()),
                    c.cancel_job(5).await.map(|_| ()),
                    c.job_attempts(5).await.map(|_| ()),
                    c.document_result(3).await.map(|_| ()),
                    c.document_history(3, 0).await.map(|_| ()),
                    c.consumer_status().await.map(|_| ()),
                    c.enqueue_document_engine(3, "auto").await.map(|_| ()),
                    c.open_events(7).await.map(|_| ()),
                    c.open_export(7).await.map(|_| ()),
                ]
            });
            for e in errors {
                let e = e.unwrap_err();
                assert_eq!(e.code, ErrorCode::ApiError, "{status} {code}");
                let info = e.api().unwrap();
                assert_eq!((info.status, info.code.as_str()), (status, code));
                assert_eq!(info.message, "Mensagem da API.");
            }
        }
    }

    #[test]
    fn broker_unavailable_with_job_is_not_a_rejection() {
        let server = TestServer::start(|_| {
            ok_json(
                503,
                json!({"error": {"code": "broker_unavailable", "message": "Fila fora do ar."},
                       "job": job_json(8, 3, "failed")}),
            )
        });
        let queued = run(server.client().enqueue_document_engine(3, "docling")).unwrap();
        assert_eq!(
            (
                queued.job.id,
                queued.job.status.as_str(),
                queued.failed_to_queue
            ),
            (8, "failed", true)
        );
        // 503 com outro código, ou sem `job`, continua erro.
        let server = TestServer::start(|_| error_json(503, "broker_unavailable", "sem job"));
        let err = run(server.client().enqueue_document_engine(3, "docling")).unwrap_err();
        assert_eq!(err.api().unwrap().code, "broker_unavailable");
        let server = TestServer::start(|_| error_json(409, "active_job_exists", "Já há job."));
        let err = run(server.client().enqueue_document_engine(3, "docling")).unwrap_err();
        assert_eq!(err.api().unwrap().status, 409);
    }

    #[test]
    fn engine_outside_the_five_values_and_id_zero_never_call_the_api() {
        let server = TestServer::start(|_| error_json(500, "internal_error", "não deveria chamar"));
        let c = server.client();
        run(async {
            for engine in ["", "AUTO", "tesseract", "docling ", "auto\n"] {
                let e = c.enqueue_document_engine(3, engine).await.unwrap_err();
                assert_eq!(e.code, ErrorCode::InvalidParams, "{engine:?}");
            }
            for engine in REQUESTED_ENGINES {
                assert_eq!(check_engine(engine).unwrap(), engine);
            }
            for e in [
                c.get_job(0).await.map(|_| ()),
                c.cancel_job(0).await.map(|_| ()),
                c.job_attempts(0).await.map(|_| ()),
                c.document_result(0).await.map(|_| ()),
                c.document_history(0, 0).await.map(|_| ()),
                c.list_documents_detailed(0).await.map(|_| ()),
                c.enqueue_document_engine(0, "auto").await.map(|_| ()),
                c.open_events(0).await.map(|_| ()),
                c.open_export(0).await.map(|_| ()),
            ] {
                assert_eq!(e.unwrap_err().code, ErrorCode::NotFound);
            }
        });
        assert!(server.requests().is_empty());
    }

    #[test]
    fn open_events_returns_the_stream_and_reads_chunks() {
        let server = SseServer::streaming(vec![
            Step::Raw(test_sse::progress(5, 3, 1, "Convertendo")),
            Step::Close,
        ]);
        let c = ApiClient::new(server.port).unwrap();
        let text = run(async {
            let mut response = c.open_events(7).await.unwrap();
            let mut all = Vec::new();
            while let Some(chunk) = response.chunk().await.unwrap() {
                all.extend_from_slice(&chunk);
            }
            String::from_utf8(all).unwrap()
        });
        assert!(text.starts_with("event: progress\ndata: {"));
        let reqs = server.requests();
        assert_eq!(
            (reqs[0].method.as_str(), reqs[0].target.as_str()),
            ("GET", "/v1/projects/7/events")
        );
        assert!(reqs[0].header("origin").is_none());
    }

    #[test]
    fn open_events_classifies_json_refusals_before_opening() {
        let server = SseServer::start(|i, _| {
            if i == 0 {
                test_sse::not_found()
            } else {
                test_sse::too_many_streams()
            }
        });
        let c = ApiClient::new(server.port).unwrap();
        let first = run(c.open_events(7)).unwrap_err();
        let second = run(c.open_events(7)).unwrap_err();
        assert_eq!(
            (
                first.api().unwrap().status,
                first.api().unwrap().code.as_str()
            ),
            (404, "not_found")
        );
        assert_eq!(
            (
                second.api().unwrap().status,
                second.api().unwrap().code.as_str()
            ),
            (503, "too_many_streams")
        );
    }

    #[test]
    fn streaming_clients_do_not_follow_redirects_and_ignore_proxies() {
        let server = TestServer::start(|_| Canned {
            status: 302,
            headers: vec![("Location", "/v1/outra".into())],
            body: vec![],
        });
        let c = server.client();
        let sse = run(c.open_events(7)).unwrap_err();
        let export = run(c.open_export(7)).unwrap_err();
        assert_eq!(sse.code, ErrorCode::ApiUnavailable);
        assert_eq!(export.code, ErrorCode::ApiUnavailable);
        assert_eq!(
            server.requests().len(),
            2,
            "um pedido por tentativa, sem seguir o Location"
        );
        // A base do cliente de streaming é a mesma, sempre em loopback.
        assert_eq!(c.base_url(), format!("http://127.0.0.1:{}", server.port));
    }

    #[test]
    fn open_export_exposes_content_length_for_the_caller() {
        let server = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![
                ("Content-Type", "application/zip".into()),
                (
                    "Content-Disposition",
                    "attachment; filename=\"projeto-7.zip\"".into(),
                ),
            ],
            body: b"PK-conteudo".to_vec(),
        });
        let (length, body) = run(async {
            let mut response = server.client().open_export(7).await.unwrap();
            let length = response.content_length();
            let mut all = Vec::new();
            while let Some(chunk) = response.chunk().await.unwrap() {
                all.extend_from_slice(&chunk);
            }
            (length, all)
        });
        assert_eq!(length, Some(11));
        assert_eq!(body, b"PK-conteudo");
        assert_eq!(server.requests()[0].target, "/v1/projects/7/export");
    }

    #[test]
    fn stalled_stream_ends_by_read_timeout_not_by_a_total_timeout() {
        let server = SseServer::streaming(vec![Step::Raw(test_sse::keep_alive()), Step::Hold]);
        let c = ApiClient::new(server.port).unwrap();
        let err = run(async {
            let client = c.stream_client(Duration::from_millis(200)).unwrap();
            let mut response = client
                .get(format!("{}{}", c.base_url(), route::events(7)))
                .send()
                .await
                .unwrap();
            let _ = response.chunk().await.unwrap();
            response.chunk().await.unwrap_err()
        });
        assert!(err.is_timeout());
    }
}
