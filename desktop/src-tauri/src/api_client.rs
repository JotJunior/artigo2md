//! Cliente HTTP da project-api (contracts/project-api-usage.md, "Conexão"). Só o núcleo Rust fala com a
//! API, sempre em `http://127.0.0.1:<porta>`: o tipo recebe apenas a porta (nunca host nem URL), não usa
//! proxy, não segue redirecionamento e lê as respostas com teto de bytes.

use std::time::Duration;

use reqwest::header::CONTENT_TYPE;
use reqwest::{Client, Method};
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

use crate::api_types::{
    AddSourceResult, ApiErrorEnvelope, ArchiveResult, DocumentList, DocumentOutcomes, EnqueueBatch,
    Health, Job, Project, ProjectList, SourceList,
};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::{
    API_CONNECT_TIMEOUT_MS, API_REQUEST_TIMEOUT_MS, MAX_API_JSON_BYTES, MAX_BATCH_BODY_BYTES,
    MAX_MARKDOWN_BYTES, MAX_PATHS_PER_BATCH,
};

// Rotas da área de processamento (desktop-processing): `impl ApiClient` num submódulo, sem tocar o restante.
pub mod processing;
// Rotas `/v1/assistant` (llm-providers, contracts/assistant-http.md): mesmo padrão, token do app por chamada.
pub mod assistant;
pub mod chat;
// Rotas do índice (desktop-index, index-api-usage.md): mesmo padrão, sem token.
pub mod index;
// Rotas `/v1/gateway` de gestão local (desktop-sharing, gateway-local-http.md): token do app por chamada.
pub mod gateway;
/// Reserva para os campos fora da lista `documents` no corpo de um lote (`kind`, `mode`, `path` de até
/// 1 024 bytes UTF-8 escapados em JSON, chaves): mantém o corpo inteiro abaixo de `MAX_BATCH_BODY_BYTES`.
pub const BATCH_ENVELOPE_RESERVE_BYTES: u64 = 16_384;

/// Caminhos exatos de `project-api-usage.md`, montados só a partir de ids inteiros e da única querystring
/// (`include_archived`); nenhum texto livre entra na URL.
pub mod route {
    pub fn health() -> String {
        "/health".to_string()
    }
    pub fn projects(include_archived: bool) -> String {
        format!("/v1/projects?include_archived={include_archived}")
    }
    pub fn create_project() -> String {
        "/v1/projects".to_string()
    }
    pub fn project(id: u64) -> String {
        format!("/v1/projects/{id}")
    }
    pub fn archive(id: u64) -> String {
        format!("/v1/projects/{id}/archive")
    }
    pub fn unarchive(id: u64) -> String {
        format!("/v1/projects/{id}/unarchive")
    }
    pub fn sources(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/sources")
    }
    pub fn source_documents(project_id: u64, source_id: u64) -> String {
        format!("/v1/projects/{project_id}/sources/{source_id}/documents")
    }
    pub fn documents(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/documents")
    }
    pub fn project_jobs(project_id: u64) -> String {
        format!("/v1/projects/{project_id}/jobs")
    }
    pub fn document_jobs(document_id: u64) -> String {
        format!("/v1/documents/{document_id}/jobs")
    }
    pub fn document_markdown(document_id: u64) -> String {
        format!("/v1/documents/{document_id}/markdown")
    }
}

/// Id de caminho: inteiro > 0 (`ProjectId = Path(gt=0, ...)` da API); `0` é `notFound` sem chamar a API.
fn check_id(id: u64) -> AppResult<u64> {
    if id == 0 {
        Err(AppError::new(ErrorCode::NotFound, "id 0 nunca existe"))
    } else {
        Ok(id)
    }
}

#[derive(Debug, Clone)]
pub struct ApiClient {
    base: String,
    http: Client,
    max_json_bytes: u64,
    max_markdown_bytes: u64,
}

struct Reply {
    status: u16,
    body: Vec<u8>,
}

impl ApiClient {
    /// A base é sempre `http://127.0.0.1:{port}`; sem proxy e sem seguir redirecionamento.
    pub fn new(port: u16) -> AppResult<Self> {
        Self::with_timeouts(port, API_CONNECT_TIMEOUT_MS, API_REQUEST_TIMEOUT_MS)
    }

    fn with_timeouts(port: u16, connect_ms: u64, request_ms: u64) -> AppResult<Self> {
        let http = Client::builder()
            .no_proxy()
            .redirect(reqwest::redirect::Policy::none())
            .connect_timeout(Duration::from_millis(connect_ms))
            .timeout(Duration::from_millis(request_ms))
            .build()
            .map_err(|e| AppError::new(ErrorCode::Io, format!("cliente HTTP: {e}")))?;
        Ok(Self {
            base: format!("http://127.0.0.1:{port}"),
            http,
            max_json_bytes: MAX_API_JSON_BYTES,
            max_markdown_bytes: MAX_MARKDOWN_BYTES,
        })
    }

    #[cfg(test)]
    pub(crate) fn with_limits_for_test(self, max_json_bytes: u64, max_markdown_bytes: u64) -> Self {
        self.with_limits(max_json_bytes, max_markdown_bytes)
    }

    #[cfg(test)]
    fn with_limits(mut self, max_json_bytes: u64, max_markdown_bytes: u64) -> Self {
        self.max_json_bytes = max_json_bytes;
        self.max_markdown_bytes = max_markdown_bytes;
        self
    }

    pub fn base_url(&self) -> &str {
        &self.base
    }

    /// Envia o pedido e lê a resposta em streaming até `limit` bytes; acima disso devolve `overflow`.
    async fn execute(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        limit: u64,
        overflow: ErrorCode,
    ) -> AppResult<Reply> {
        self.execute_with(method, path, body, limit, overflow, None)
            .await
    }

    /// Como `execute`, com `Authorization: Bearer` opcional (rotas do assistente, llm-providers). O token
    /// vem por chamada e nunca é guardado no cliente (que é `Debug` e `Clone`). Nenhum `Origin` é enviado.
    async fn execute_with(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        limit: u64,
        overflow: ErrorCode,
        bearer: Option<&str>,
    ) -> AppResult<Reply> {
        let mut request = self.http.request(method, format!("{}{path}", self.base));
        if let Some(token) = bearer {
            request = request.bearer_auth(token);
        }
        if let Some(value) = body {
            // O corpo é medido antes de enviar (research Decision 9).
            let bytes = serde_json::to_vec(value)
                .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?;
            if bytes.len() as u64 > MAX_BATCH_BODY_BYTES {
                return Err(AppError::new(
                    ErrorCode::TooLarge,
                    "corpo do pedido acima do limite da API",
                ));
            }
            request = request.header(CONTENT_TYPE, "application/json").body(bytes);
        }
        let mut response = request.send().await.map_err(unavailable)?;
        let status = response.status().as_u16();
        if response.content_length().is_some_and(|n| n > limit) {
            return Err(AppError::new(overflow, "resposta acima do teto"));
        }
        let mut body = Vec::new();
        while let Some(chunk) = response.chunk().await.map_err(unavailable)? {
            if (body.len() + chunk.len()) as u64 > limit {
                return Err(AppError::new(overflow, "resposta acima do teto"));
            }
            body.extend_from_slice(&chunk);
        }
        Ok(Reply { status, body })
    }

    async fn json<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
    ) -> AppResult<T> {
        let reply = self
            .execute(
                method,
                path,
                body,
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
            )
            .await?;
        if !(200..300).contains(&reply.status) {
            return Err(classify_error(reply.status, &reply.body));
        }
        serde_json::from_slice(&reply.body).map_err(|_| {
            AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
        })
    }

    // ---- GET /health ----

    /// Sucesso só com 200 (`check_api`, FR-003); qualquer outra resposta não é o `/health` esperado.
    pub async fn health(&self) -> AppResult<Health> {
        let reply = self
            .execute(
                Method::GET,
                &route::health(),
                None,
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
            )
            .await?;
        if reply.status != 200 {
            return Err(classify_error(reply.status, &reply.body));
        }
        serde_json::from_slice(&reply.body).map_err(|_| {
            AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
        })
    }

    // ---- Projetos ----

    pub async fn list_projects(&self, include_archived: bool) -> AppResult<Vec<Project>> {
        let list: ProjectList = self
            .json(Method::GET, &route::projects(include_archived), None)
            .await?;
        Ok(list.projects)
    }

    pub async fn create_project(&self, name: &str) -> AppResult<Project> {
        let body = json!({ "name": name });
        self.json(Method::POST, &route::create_project(), Some(&body))
            .await
    }

    pub async fn get_project(&self, id: u64) -> AppResult<Project> {
        self.json(Method::GET, &route::project(check_id(id)?), None)
            .await
    }

    pub async fn rename_project(&self, id: u64, name: &str) -> AppResult<Project> {
        let body = json!({ "name": name });
        self.json(Method::PATCH, &route::project(check_id(id)?), Some(&body))
            .await
    }

    pub async fn archive_project(&self, id: u64) -> AppResult<ArchiveResult> {
        self.json(Method::POST, &route::archive(check_id(id)?), None)
            .await
    }

    pub async fn unarchive_project(&self, id: u64) -> AppResult<Project> {
        self.json(Method::POST, &route::unarchive(check_id(id)?), None)
            .await
    }

    // ---- Fontes e documentos ----

    pub async fn list_sources(&self, project_id: u64) -> AppResult<SourceList> {
        self.json(Method::GET, &route::sources(check_id(project_id)?), None)
            .await
    }

    /// `kind`: `"folder"` ou `"file"`; `mode`: `"in_place"` ou `"copied"` (valores da API).
    pub async fn add_source(
        &self,
        project_id: u64,
        kind: &str,
        mode: &str,
        path: &str,
        documents: &[String],
    ) -> AppResult<AddSourceResult> {
        let body = json!({ "kind": kind, "mode": mode, "path": path, "documents": documents });
        self.json(
            Method::POST,
            &route::sources(check_id(project_id)?),
            Some(&body),
        )
        .await
    }

    pub async fn add_documents(
        &self,
        project_id: u64,
        source_id: u64,
        documents: &[String],
    ) -> AppResult<DocumentOutcomes> {
        let body = json!({ "documents": documents });
        self.json(
            Method::POST,
            &route::source_documents(check_id(project_id)?, check_id(source_id)?),
            Some(&body),
        )
        .await
    }

    pub async fn list_documents(&self, project_id: u64) -> AppResult<DocumentList> {
        self.json(Method::GET, &route::documents(check_id(project_id)?), None)
            .await
    }

    // ---- Jobs: só os dois pedidos de "Processar" (FR-030, FR-035) ----

    /// Corpo fixo `{"engine": "auto", "not_processed": true}`: o app nunca escolhe motor nem documentos.
    pub async fn enqueue_project(&self, project_id: u64) -> AppResult<EnqueueBatch> {
        let body = json!({ "engine": "auto", "not_processed": true });
        self.json(
            Method::POST,
            &route::project_jobs(check_id(project_id)?),
            Some(&body),
        )
        .await
    }

    /// Sem corpo (motor padrão `auto` na API). 202 com `Job`; o 503 `broker_unavailable` com o `Job`
    /// falho é tratado por quem chama (tarefa 3.3.3) a partir do erro devolvido.
    pub async fn enqueue_document(&self, document_id: u64) -> AppResult<Job> {
        self.json(
            Method::POST,
            &route::document_jobs(check_id(document_id)?),
            None,
        )
        .await
    }

    /// Resposta crua do `POST /v1/documents/{id}/jobs`: status e corpo, para o tratamento do 503 com `job`.
    pub async fn enqueue_document_raw(&self, document_id: u64) -> AppResult<(u16, Vec<u8>)> {
        let reply = self
            .execute(
                Method::POST,
                &route::document_jobs(check_id(document_id)?),
                None,
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
            )
            .await?;
        Ok((reply.status, reply.body))
    }

    // ---- Markdown do resultado vigente ----

    /// Bytes do Markdown, até `MAX_MARKDOWN_BYTES`; acima disso `tooLarge`, sem decodificar.
    pub async fn markdown_bytes(&self, document_id: u64) -> AppResult<Vec<u8>> {
        let reply = self
            .execute(
                Method::GET,
                &route::document_markdown(check_id(document_id)?),
                None,
                self.max_markdown_bytes,
                ErrorCode::TooLarge,
            )
            .await?;
        if (200..300).contains(&reply.status) {
            Ok(reply.body)
        } else {
            Err(classify_error(reply.status, &reply.body))
        }
    }
}

/// Falha de transporte (conexão recusada, timeout, reset): a API não respondeu.
fn unavailable(e: reqwest::Error) -> AppError {
    let kind = if e.is_timeout() {
        "timeout"
    } else if e.is_connect() {
        "conexão recusada"
    } else {
        "falha de transporte"
    };
    AppError::new(ErrorCode::ApiUnavailable, kind)
}

/// Resposta não 2xx: 3xx e 405 são `apiUnavailable` (não é a API esperada); com o corpo
/// `{"error": {"code", "message"}}` vira `apiError`; qualquer outro corpo vira `apiError` com
/// `code = ""` e `message = ""` (a interface mostra o texto genérico).
pub fn classify_error(status: u16, body: &[u8]) -> AppError {
    if (300..400).contains(&status) || status == 405 {
        return AppError::new(
            ErrorCode::ApiUnavailable,
            format!("resposta inesperada: status={status}"),
        );
    }
    match serde_json::from_slice::<ApiErrorEnvelope>(body) {
        Ok(env) => AppError::api_error(status, env.error.code, env.error.message),
        Err(_) => AppError::api_error(status, "", ""),
    }
}

/// Divide `paths` em lotes de no máximo `MAX_PATHS_PER_BATCH` caminhos e `MAX_BATCH_BODY_BYTES` de JSON
/// serializado por pedido (descontada `BATCH_ENVELOPE_RESERVE_BYTES` dos demais campos), preservando a
/// ordem. Um caminho que sozinho já passa do limite vai num lote só dele (a API o recusa).
pub fn split_batches(paths: &[String]) -> Vec<Vec<String>> {
    let budget = MAX_BATCH_BODY_BYTES.saturating_sub(BATCH_ENVELOPE_RESERVE_BYTES);
    let mut batches: Vec<Vec<String>> = Vec::new();
    let mut current: Vec<String> = Vec::new();
    let mut bytes: u64 = 0;
    for path in paths {
        // Texto JSON do caminho + vírgula.
        let size = serde_json::to_string(path).map_or(0, |s| s.len() as u64) + 1;
        if !current.is_empty() && (current.len() >= MAX_PATHS_PER_BATCH || bytes + size > budget) {
            batches.push(std::mem::take(&mut current));
            bytes = 0;
        }
        current.push(path.clone());
        bytes += size;
    }
    if !current.is_empty() {
        batches.push(current);
    }
    batches
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;
    use serde_json::json;
    use std::net::TcpListener;

    #[test]
    fn routes_are_the_exact_paths_of_the_usage_contract() {
        assert_eq!(route::health(), "/health");
        assert_eq!(
            route::projects(false),
            "/v1/projects?include_archived=false"
        );
        assert_eq!(route::projects(true), "/v1/projects?include_archived=true");
        assert_eq!(route::create_project(), "/v1/projects");
        assert_eq!(route::project(7), "/v1/projects/7");
        assert_eq!(route::archive(7), "/v1/projects/7/archive");
        assert_eq!(route::unarchive(7), "/v1/projects/7/unarchive");
        assert_eq!(route::sources(7), "/v1/projects/7/sources");
        assert_eq!(
            route::source_documents(7, 3),
            "/v1/projects/7/sources/3/documents"
        );
        assert_eq!(route::documents(7), "/v1/projects/7/documents");
        assert_eq!(route::project_jobs(7), "/v1/projects/7/jobs");
        assert_eq!(route::document_jobs(9), "/v1/documents/9/jobs");
        assert_eq!(route::document_markdown(9), "/v1/documents/9/markdown");
    }

    #[test]
    fn base_is_always_loopback_with_the_given_port_only() {
        assert_eq!(
            ApiClient::new(8778).unwrap().base_url(),
            "http://127.0.0.1:8778"
        );
        assert_eq!(ApiClient::new(1).unwrap().base_url(), "http://127.0.0.1:1");
    }

    #[test]
    fn every_route_uses_the_exact_method_path_and_body() {
        let server = TestServer::start(|req| match (req.method.as_str(), req.target.as_str()) {
            ("GET", "/health") => ok_json(
                200,
                json!({"status": "ok", "service": "artigo2md-api", "version": "0"}),
            ),
            ("GET", t) if t.starts_with("/v1/projects?") => ok_json(
                200,
                json!({"projects": [project_json(7, "Alfa", "active")]}),
            ),
            ("POST", "/v1/projects") => ok_json(201, project_json(7, "Alfa", "active")),
            ("GET", "/v1/projects/7") | ("PATCH", "/v1/projects/7") => {
                ok_json(200, project_json(7, "Beta", "active"))
            }
            ("POST", "/v1/projects/7/archive") => ok_json(
                200,
                json!({"project": project_json(7, "Beta", "archived"), "cancelled_job_ids": [4, 5]}),
            ),
            ("POST", "/v1/projects/7/unarchive") => ok_json(200, project_json(7, "Beta", "active")),
            ("GET", "/v1/projects/7/sources") => ok_json(200, json!({"sources": [source_json(3)]})),
            ("POST", "/v1/projects/7/sources") => ok_json(
                201,
                json!({"source": source_json(3),
                       "documents": {"created": [], "existing": [], "rejected": []}}),
            ),
            ("POST", "/v1/projects/7/sources/3/documents") => {
                ok_json(200, json!({"created": [], "existing": [], "rejected": []}))
            }
            ("GET", "/v1/projects/7/documents") => ok_json(200, json!({"documents": []})),
            ("POST", "/v1/projects/7/jobs") => ok_json(
                202,
                json!({"enqueued": [job_json(1, 9, "pending")],
                       "skipped": [{"document_id": 8, "message": "ocupado"}], "failed": []}),
            ),
            ("POST", "/v1/documents/9/jobs") => ok_json(202, job_json(2, 9, "pending")),
            ("GET", "/v1/documents/9/markdown") => Canned {
                status: 200,
                headers: vec![("Content-Type", "text/markdown; charset=utf-8".into())],
                body: "# Olá\n".as_bytes().to_vec(),
            },
            _ => error_json(404, "not_found", "rota inesperada"),
        });
        let c = server.client();
        let docs = vec!["/d/a.pdf".to_string(), "/d/b.pdf".to_string()];

        run(async {
            assert_eq!(c.health().await.unwrap().status, "ok");
            assert_eq!(c.list_projects(false).await.unwrap()[0].name, "Alfa");
            assert_eq!(c.list_projects(true).await.unwrap().len(), 1);
            assert_eq!(c.create_project("  Alfa  ").await.unwrap().id, 7);
            assert_eq!(c.get_project(7).await.unwrap().id, 7);
            assert_eq!(c.rename_project(7, "Beta").await.unwrap().name, "Beta");
            let archived = c.archive_project(7).await.unwrap();
            assert_eq!(archived.cancelled_job_ids, vec![4, 5]);
            assert_eq!(c.unarchive_project(7).await.unwrap().status, "active");
            assert_eq!(c.list_sources(7).await.unwrap().sources.len(), 1);
            let added = c
                .add_source(7, "folder", "in_place", "/d", &docs)
                .await
                .unwrap();
            assert_eq!(added.source.id, 3);
            assert!(c
                .add_documents(7, 3, &docs)
                .await
                .unwrap()
                .created
                .is_empty());
            assert!(c.list_documents(7).await.unwrap().documents.is_empty());
            let batch = c.enqueue_project(7).await.unwrap();
            assert_eq!((batch.enqueued.len(), batch.skipped.len()), (1, 1));
            assert_eq!(c.enqueue_document(9).await.unwrap().status, "pending");
            assert_eq!(c.markdown_bytes(9).await.unwrap(), "# Olá\n".as_bytes());
        });

        let seen: Vec<(String, String)> = server
            .requests()
            .iter()
            .map(|r| (r.method.clone(), r.target.clone()))
            .collect();
        let expected = [
            ("GET", "/health"),
            ("GET", "/v1/projects?include_archived=false"),
            ("GET", "/v1/projects?include_archived=true"),
            ("POST", "/v1/projects"),
            ("GET", "/v1/projects/7"),
            ("PATCH", "/v1/projects/7"),
            ("POST", "/v1/projects/7/archive"),
            ("POST", "/v1/projects/7/unarchive"),
            ("GET", "/v1/projects/7/sources"),
            ("POST", "/v1/projects/7/sources"),
            ("POST", "/v1/projects/7/sources/3/documents"),
            ("GET", "/v1/projects/7/documents"),
            ("POST", "/v1/projects/7/jobs"),
            ("POST", "/v1/documents/9/jobs"),
            ("GET", "/v1/documents/9/markdown"),
        ];
        let expected: Vec<(String, String)> = expected
            .iter()
            .map(|(m, p)| (m.to_string(), p.to_string()))
            .collect();
        assert_eq!(seen, expected);

        let reqs = server.requests();
        // O nome segue como digitado (a API remove os espaços das pontas).
        assert_eq!(reqs[3].json(), json!({"name": "  Alfa  "}));
        assert_eq!(reqs[5].json(), json!({"name": "Beta"}));
        assert_eq!(
            reqs[9].json(),
            json!({"kind": "folder", "mode": "in_place", "path": "/d",
                   "documents": ["/d/a.pdf", "/d/b.pdf"]})
        );
        assert_eq!(
            reqs[10].json(),
            json!({"documents": ["/d/a.pdf", "/d/b.pdf"]})
        );
        assert_eq!(
            reqs[12].json(),
            json!({"engine": "auto", "not_processed": true})
        );
        // Pedidos sem corpo (GET, archive, unarchive, POST de job de documento): nada de corpo nem Content-Type.
        for i in [0, 1, 2, 4, 6, 7, 8, 11, 13, 14] {
            assert!(
                reqs[i].body.is_empty(),
                "{} {}",
                reqs[i].method,
                reqs[i].target
            );
            assert!(
                reqs[i].header("content-type").is_none(),
                "{}",
                reqs[i].target
            );
        }
        // Com corpo: JSON.
        for i in [3, 5, 9, 10, 12] {
            assert_eq!(reqs[i].header("content-type"), Some("application/json"));
        }
    }

    #[test]
    fn requests_have_loopback_host_and_no_origin() {
        let server = TestServer::start(|_| ok_json(200, json!({"status": "ok"})));
        run(server.client().health()).unwrap();
        let req = &server.requests()[0];
        assert_eq!(
            req.header("host"),
            Some(format!("127.0.0.1:{}", server.port).as_str())
        );
        assert!(req.header("origin").is_none());
    }

    #[test]
    fn id_zero_is_not_found_without_calling_the_api() {
        let server = TestServer::start(|_| error_json(500, "internal_error", "não deveria chamar"));
        let c = server.client();
        run(async {
            for e in [
                c.get_project(0).await.map(|_| ()),
                c.archive_project(0).await.map(|_| ()),
                c.list_sources(0).await.map(|_| ()),
                c.enqueue_document(0).await.map(|_| ()),
                c.markdown_bytes(0).await.map(|_| ()),
                c.add_documents(7, 0, &[]).await.map(|_| ()),
            ] {
                assert_eq!(e.unwrap_err().code, ErrorCode::NotFound);
            }
        });
        assert!(server.requests().is_empty());
    }

    #[test]
    fn documented_error_statuses_become_api_error_with_the_message_untouched() {
        let cases = [
            (400, "invalid_request", "Pedido inválido."),
            (403, "path_not_allowed", "Caminho não permitido."),
            (404, "not_found", "Não encontrado."),
            (
                409,
                "project_name_taken",
                "Já existe um projeto com esse nome.",
            ),
            (413, "payload_too_large", "Pedido grande demais."),
            (422, "validation_failed", "Dados inválidos."),
            (503, "database_unavailable", "Banco indisponível."),
            (500, "internal_error", "Erro interno."),
        ];
        for (status, code, message) in cases {
            let server = TestServer::start(move |_| error_json(status, code, message));
            let err = run(server.client().get_project(1)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError, "{status}");
            let api = err.api().unwrap();
            assert_eq!(
                (api.status, api.code.as_str(), api.message.as_str()),
                (status, code, message)
            );
            // O log leva só status e código, nunca a mensagem.
            assert!(!err.detail().contains(message));
        }
    }

    #[test]
    fn error_body_outside_the_format_is_api_error_with_empty_code() {
        let server = TestServer::start(|_| Canned {
            status: 500,
            headers: vec![("Content-Type", "text/html".into())],
            body: b"<html>oops</html>".to_vec(),
        });
        let err = run(server.client().get_project(1)).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiError);
        let api = err.api().unwrap();
        assert_eq!(
            (api.status, api.code.as_str(), api.message.as_str()),
            (500, "", "")
        );
    }

    #[test]
    fn status_405_and_non_json_success_are_api_unavailable() {
        let server = TestServer::start(|req| {
            if req.target == "/v1/projects/1" {
                error_json(405, "method_not_allowed", "x")
            } else {
                Canned {
                    status: 200,
                    headers: vec![],
                    body: b"nao e json".to_vec(),
                }
            }
        });
        let c = server.client();
        run(async {
            assert_eq!(
                c.get_project(1).await.unwrap_err().code,
                ErrorCode::ApiUnavailable
            );
            assert_eq!(
                c.health().await.unwrap_err().code,
                ErrorCode::ApiUnavailable
            );
        });
    }

    #[test]
    fn redirect_is_not_followed() {
        let server = TestServer::start(|_| Canned {
            status: 302,
            headers: vec![("Location", "/v1/outra".into())],
            body: vec![],
        });
        let err = run(server.client().get_project(1)).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
        assert_eq!(server.requests().len(), 1, "o redirecionamento foi seguido");
    }

    #[test]
    fn a_server_that_never_answers_ends_in_api_unavailable_by_timeout() {
        // Aceita a conexão e nunca responde: só o timeout do cliente encerra o pedido. O teste usa um
        // timeout curto no mesmo construtor de `ApiClient::new` (que usa as constantes de `limits.rs`).
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let holder = std::thread::spawn(move || {
            let held = listener.accept();
            std::thread::sleep(Duration::from_millis(1500));
            drop(held);
        });
        let started = std::time::Instant::now();
        let err = run(ApiClient::with_timeouts(port, 300, 300).unwrap().health()).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
        assert!(
            started.elapsed() < Duration::from_millis(1400),
            "o timeout não encerrou o pedido: {:?}",
            started.elapsed()
        );
        holder.join().unwrap();
    }

    #[test]
    fn connection_refused_is_api_unavailable() {
        let port = {
            let l = TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let err = run(ApiClient::new(port).unwrap().health()).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
    }

    #[test]
    fn json_over_the_ceiling_is_api_unavailable_and_markdown_over_it_is_too_large() {
        let server = TestServer::start(|req| {
            if req.target.ends_with("/markdown") {
                Canned {
                    status: 200,
                    headers: vec![],
                    body: vec![b'a'; 200],
                }
            } else {
                ok_json(200, json!({"projects": [], "padding": "x".repeat(200)}))
            }
        });
        let c = server.client().with_limits(100, 100);
        run(async {
            assert_eq!(
                c.list_projects(false).await.unwrap_err().code,
                ErrorCode::ApiUnavailable
            );
            assert_eq!(
                c.markdown_bytes(1).await.unwrap_err().code,
                ErrorCode::TooLarge
            );
        });
        // No teto exato ainda passa.
        let ok = server.client().with_limits(100_000, 200);
        assert_eq!(run(ok.markdown_bytes(1)).unwrap().len(), 200);
    }

    #[test]
    fn markdown_error_bodies_keep_their_api_code() {
        for (status, code) in [
            (404, "no_result"),
            (404, "not_found"),
            (403, "path_not_allowed"),
            (503, "data_dir_unavailable"),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, "msg"));
            let err = run(server.client().markdown_bytes(1)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError);
            assert_eq!(err.api().unwrap().code, code);
        }
    }

    #[test]
    fn proxy_environment_variables_are_ignored() {
        let server = TestServer::start(|_| ok_json(200, json!({"status": "ok"})));
        // Um proxy que não existe: se o cliente o usasse, a chamada falharia.
        std::env::set_var("HTTP_PROXY", "http://127.0.0.1:1");
        std::env::set_var("http_proxy", "http://127.0.0.1:1");
        std::env::set_var("ALL_PROXY", "http://127.0.0.1:1");
        let result = run(server.client().health());
        std::env::remove_var("HTTP_PROXY");
        std::env::remove_var("http_proxy");
        std::env::remove_var("ALL_PROXY");
        assert_eq!(result.unwrap().status, "ok");
    }

    #[test]
    fn broker_failure_on_document_job_keeps_status_and_body_for_the_caller() {
        let server = TestServer::start(|_| {
            ok_json(
                503,
                json!({"error": {"code": "broker_unavailable", "message": "Fila fora do ar."},
                       "job": job_json(6, 9, "failed")}),
            )
        });
        let (status, body) = run(server.client().enqueue_document_raw(9)).unwrap();
        assert_eq!(status, 503);
        let v: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(v["job"]["status"], "failed");
        // Pelo caminho tipado o mesmo 503 é um `apiError`.
        let err = run(server.client().enqueue_document(9)).unwrap_err();
        assert_eq!(err.api().unwrap().code, "broker_unavailable");
    }

    #[test]
    fn batches_split_by_count_and_keep_order() {
        let paths: Vec<String> = (0..25_000).map(|i| format!("/d/{i}.pdf")).collect();
        let batches = split_batches(&paths);
        assert_eq!(
            batches.iter().map(Vec::len).collect::<Vec<_>>(),
            vec![10_000, 10_000, 5_000]
        );
        assert_eq!(batches.concat(), paths);
        assert!(split_batches(&[]).is_empty());
        assert_eq!(split_batches(&paths[..1]).len(), 1);
    }

    #[test]
    fn batches_split_by_serialized_bytes_below_16_mib() {
        // 5 000 caminhos de ~4 000 bytes: ~20 MB, acima de 16 MiB, mesmo abaixo de 10 000 caminhos.
        let paths: Vec<String> = (0..5_000)
            .map(|i| format!("/d/{i}/{}.pdf", "a".repeat(4_000)))
            .collect();
        let batches = split_batches(&paths);
        assert!(batches.len() >= 2);
        for batch in &batches {
            let body = serde_json::to_vec(&json!({"kind": "folder", "mode": "copied",
                "path": "/d", "documents": batch}))
            .unwrap();
            assert!(body.len() as u64 <= MAX_BATCH_BODY_BYTES);
            assert!(batch.len() <= MAX_PATHS_PER_BATCH);
        }
        assert_eq!(batches.concat(), paths);
        // O último lote é o menor.
        assert!(batches.last().unwrap().len() <= batches[0].len());
    }

    #[test]
    fn oversized_request_body_is_refused_before_sending() {
        let server = TestServer::start(|_| ok_json(200, json!({})));
        let huge = vec!["x".repeat(MAX_BATCH_BODY_BYTES as usize + 1)];
        let err = run(server.client().add_documents(1, 1, &huge)).unwrap_err();
        assert_eq!(err.code, ErrorCode::TooLarge);
        assert!(server.requests().is_empty());
    }
}
