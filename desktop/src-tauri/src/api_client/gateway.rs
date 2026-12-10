//! Rotas de gestão local do gateway (`docs/specs/chat-gateway/contracts/gateway-local-http.md`; implementação em
//! `src/artigo2md/api/routes/gateway_admin.py`) como `impl ApiClient` num submódulo, reusando `execute_with` e
//! `classify_error` do cliente herdado. Toda chamada leva `Authorization: Bearer <token do app>` (por chamada, em
//! `Secret`) e nunca envia `Origin`. Só a API (loopback) é contatada: o app não usa a credencial interna do
//! gateway nem apresenta o token do app a ele (FR-032). Nenhum texto livre entra na URL: só ids e números.
//!
//! O valor do token emitido existe apenas em `IssuedToken.token` (FR-020): o `Debug` o omite e ele é registrado
//! no `Masker` assim que a resposta é lida. Emitir não é idempotente e NÃO é repetido em falha de transporte.
//! Os espelhos não usam `deny_unknown_fields`; decimais ficam `String`; `state`, `blocked_reason`, `outcome`,
//! `method` e `source` ficam `String`, para que valor novo do contrato não quebre a leitura (SC-009).

use std::collections::HashSet;
use std::fmt;

use reqwest::Method;
use serde::de::DeserializeOwned;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use super::{check_id, classify_error, ApiClient};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::secret::{Masker, Secret};

/// Tamanho de página da interface e do carregamento completo (contracts/tauri-commands.md, "Fim da paginação"):
/// o padrão do contrato, dentro da faixa 1 a 500.
pub const PAGE_SIZE: u32 = 100;

/// Regra única de fim de paginação (FR-044): a resposta não traz total nem cursor; página com menos de
/// `PAGE_SIZE` itens é a última. Página cheia mantém "Carregar mais"; a seguinte, vazia, declara o fim.
pub fn is_last_page(count: usize) -> bool {
    count < PAGE_SIZE as usize
}

/// Caminhos exatos de `gateway-local-http.md`, montados só a partir de ids e números inteiros.
pub mod route {
    pub fn tokens() -> String {
        "/v1/gateway/tokens".to_string()
    }
    pub fn tokens_page(limit: u32, offset: u32) -> String {
        format!("{}?limit={limit}&offset={offset}", tokens())
    }
    pub fn token_revoke(token_id: u64) -> String {
        format!("{}/{token_id}/revoke", tokens())
    }
    pub fn revoke_all() -> String {
        format!("{}/revoke-all", tokens())
    }
    pub fn access_records(token_id: u64) -> String {
        format!("{}/{token_id}/access-records", tokens())
    }
    pub fn access_records_page(token_id: u64, limit: u32, offset: u32) -> String {
        format!("{}?limit={limit}&offset={offset}", access_records(token_id))
    }
}

/// Campo que aceita `null` mas precisa estar presente: ausente é corpo inesperado, nunca um valor assumido.
fn required<'de, D, T>(deserializer: D) -> Result<Option<T>, D::Error>
where
    D: serde::Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(deserializer)
}

/// `GatewayToken` do contrato. Nunca traz o valor do token.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct GatewayToken {
    pub id: i64,
    pub label: String,
    pub project_ids: Vec<i64>,
    pub expires_at: String,
    pub cost_cap_usd: String,
    pub state: String,
    pub computed_usd: String,
    pub unpriced_responses: i64,
    pub unpriced_limit: i64,
    pub local_zero_responses: i64,
    #[serde(deserialize_with = "required")]
    pub blocked_reason: Option<String>,
    pub created_at: String,
    #[serde(deserialize_with = "required")]
    pub revoked_at: Option<String>,
    #[serde(deserialize_with = "required")]
    pub last_used_at: Option<String>,
}

/// `{"tokens": [GatewayToken]}` de `GET /v1/gateway/tokens`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TokenList {
    pub tokens: Vec<GatewayToken>,
}

/// Resposta de `POST /v1/gateway/tokens/{id}/revoke` (snake_case: repasse sem transformação).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RevokeTokenResult {
    pub token: GatewayToken,
    pub cancelled_generations: i64,
}

/// Resposta de `POST /v1/gateway/tokens/revoke-all`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct RevokeAllResult {
    pub revoked_tokens: i64,
    pub cancelled_generations: i64,
}

/// Registro de acesso do contrato (sem token, cabeçalho nem conteúdo de conversa).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AccessRecord {
    pub id: i64,
    pub occurred_at: String,
    pub method: String,
    pub route: String,
    pub status: i64,
    pub outcome: String,
    #[serde(deserialize_with = "required")]
    pub origin: Option<String>,
    pub occurrences: i64,
    pub source: String,
}

/// Resposta de `GET /v1/gateway/tokens/{id}/access-records`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct AccessRecordPage {
    pub token: GatewayToken,
    pub access_records: Vec<AccessRecord>,
}

/// Corpo de `POST /v1/gateway/tokens`: os quatro campos do contrato, todos obrigatórios. `cost_cap_usd` segue
/// como texto (nunca número).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct IssueTokenBody {
    pub label: String,
    pub project_ids: Vec<i64>,
    pub expires_at: String,
    pub cost_cap_usd: String,
}

/// Resposta da emissão: o token sem valor e o valor, presente SÓ nesta resposta (FR-008 do chat-gateway, FR-020).
/// O `Debug` omite o valor. No IPC sai como `{ "gatewayToken": ..., "token": "..." }` (data-model).
#[derive(Clone, PartialEq, Eq, Serialize)]
pub struct IssuedToken {
    #[serde(rename = "gatewayToken")]
    pub gateway_token: GatewayToken,
    pub token: String,
}

impl fmt::Debug for IssuedToken {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("IssuedToken")
            .field("gateway_token", &self.gateway_token)
            .field("token", &"<omitido>")
            .finish()
    }
}

/// Itens com `id` próprio, para a deduplicação entre páginas.
pub trait HasId {
    fn item_id(&self) -> i64;
}

impl HasId for GatewayToken {
    fn item_id(&self) -> i64 {
        self.id
    }
}

impl HasId for AccessRecord {
    fn item_id(&self) -> i64 {
        self.id
    }
}

/// Acrescenta os itens de `page` que ainda não estão em `into` (por `id`; novos itens deslocam o `offset` e
/// repetem itens entre páginas). Devolve quantos entraram.
pub fn append_unique<T: HasId>(into: &mut Vec<T>, page: Vec<T>) -> usize {
    let mut seen: HashSet<i64> = into.iter().map(HasId::item_id).collect();
    let before = into.len();
    for item in page {
        if seen.insert(item.item_id()) {
            into.push(item);
        }
    }
    into.len() - before
}

const MSG_APP_TOKEN_INVALID: &str = "A API não reconheceu o token do app. Suba a infraestrutura pelo app, que gera o token, e tente de novo.";
const MSG_NOT_CONFIGURED: &str = "A API não está configurada para a gestão do compartilhamento. Suba a infraestrutura pelo app, que gera o token, e tente de novo.";
const MSG_ORIGIN: &str = "A API recusou o pedido por causa da origem. Gerencie os tokens pelo app desktop; pedidos vindos de um navegador não são aceitos.";
const MSG_NOT_FOUND: &str =
    "O token não foi encontrado. Atualize a lista de tokens e tente de novo.";
const MSG_DATABASE: &str = "O banco de dados da infraestrutura não respondeu. Confira o estado da infraestrutura no app e tente de novo.";
const MSG_INTERNAL: &str =
    "A API falhou ao processar o pedido. Tente de novo; se persistir, consulte o registro do app.";
const MSG_VALIDATION: &str =
    "Algum campo do pedido não é aceito pela API. Confira os dados e tente de novo.";
const MSG_INVALID_REQUEST: &str =
    "O pedido saiu em formato inválido. Confira os dados e tente de novo.";

/// Mensagem fixa em português, com o próximo passo, para as recusas da API sem texto útil ao usuário.
fn gateway_message(code: &str) -> Option<&'static str> {
    match code {
        "app_token_invalid" => Some(MSG_APP_TOKEN_INVALID),
        "assistant_not_configured" => Some(MSG_NOT_CONFIGURED),
        "origin_not_allowed" => Some(MSG_ORIGIN),
        "not_found" => Some(MSG_NOT_FOUND),
        "database_unavailable" => Some(MSG_DATABASE),
        "internal_error" => Some(MSG_INTERNAL),
        _ => None,
    }
}

/// Como `classify_error`, com a mensagem do app para os códigos de infraestrutura e de token inexistente. Em
/// `validation_failed` e `invalid_request` a `message` da API (já em português, só com o NOME do campo) segue
/// intacta; se vier vazia entra a mensagem genérica. Os demais códigos mantêm a classificação herdada.
pub fn classify_gateway_error(status: u16, body: &[u8]) -> AppError {
    let classified = classify_error(status, body);
    if let Some(info) = classified.api() {
        if let Some(message) = gateway_message(&info.code) {
            return AppError::api_error(status, info.code.clone(), message);
        }
        if info.message.trim().is_empty() {
            let fallback = match info.code.as_str() {
                "validation_failed" => Some(MSG_VALIDATION),
                "invalid_request" => Some(MSG_INVALID_REQUEST),
                _ => None,
            };
            if let Some(message) = fallback {
                return AppError::api_error(status, info.code.clone(), message);
            }
        }
    }
    classified
}

fn unexpected_body() -> AppError {
    AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
}

impl ApiClient {
    async fn gateway_reply(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        token: &Secret,
    ) -> AppResult<Vec<u8>> {
        let reply = self
            .execute_with(
                method,
                path,
                body,
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
                Some(token.expose()),
            )
            .await?;
        if (200..300).contains(&reply.status) {
            Ok(reply.body)
        } else {
            Err(classify_gateway_error(reply.status, &reply.body))
        }
    }

    async fn gateway_json<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        token: &Secret,
    ) -> AppResult<T> {
        let bytes = self.gateway_reply(method, path, body, token).await?;
        serde_json::from_slice(&bytes).map_err(|_| unexpected_body())
    }

    /// `POST /v1/gateway/tokens`. Emitir não é idempotente: não há repetição automática. O valor devolvido é
    /// registrado em `masker` antes de qualquer outro uso. A falha de leitura do corpo nunca cita o conteúdo.
    pub async fn issue_gateway_token(
        &self,
        token: &Secret,
        body: &IssueTokenBody,
        masker: &mut Masker,
    ) -> AppResult<IssuedToken> {
        let payload =
            serde_json::to_value(body).map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?;
        let bytes = self
            .gateway_reply(Method::POST, &route::tokens(), Some(&payload), token)
            .await?;
        let mut value: Value = serde_json::from_slice(&bytes).map_err(|_| unexpected_body())?;
        let issued = value
            .as_object_mut()
            .and_then(|o| o.remove("token"))
            .and_then(|v| v.as_str().map(str::to_owned))
            .ok_or_else(unexpected_body)?;
        masker.register(&Secret::new(issued.as_str()));
        let gateway_token: GatewayToken =
            serde_json::from_value(value).map_err(|_| unexpected_body())?;
        Ok(IssuedToken {
            gateway_token,
            token: issued,
        })
    }

    /// `GET /v1/gateway/tokens?limit&offset` (do mais recente ao mais antigo).
    pub async fn list_gateway_tokens(
        &self,
        token: &Secret,
        limit: u32,
        offset: u32,
    ) -> AppResult<TokenList> {
        self.gateway_json(Method::GET, &route::tokens_page(limit, offset), None, token)
            .await
    }

    /// Todas as páginas de `GET /v1/gateway/tokens` pela regra de fim de FR-044: páginas de `PAGE_SIZE`
    /// até uma página curta ou vazia; uma página cheia que não traz nenhum item novo também encerra (sem
    /// progresso), sem inventar um teto de páginas.
    ///
    /// Sem chamador em produção (revisão da fase 9, dec-085): o carregamento completo dos rótulos roda na interface
    /// (`SharingStore.loadAllLabels`, páginas de `GET /v1/gateway/tokens`). Fica como equivalente do núcleo, coberto
    /// pelos testes de FR-044 (`is_last_page` e `append_unique` são o mecanismo único). A parada por "página cheia sem
    /// item novo" é uma guarda defensiva contra servidor que repete a página; FR-044 não a descreve e ela não muda a
    /// regra de fim (página curta ou vazia). Ligar a função a um comando exige tarefa e contrato próprios.
    pub async fn list_all_gateway_tokens(&self, token: &Secret) -> AppResult<Vec<GatewayToken>> {
        let mut all = Vec::new();
        let mut offset: u32 = 0;
        loop {
            let page = self
                .list_gateway_tokens(token, PAGE_SIZE, offset)
                .await?
                .tokens;
            let count = page.len();
            let added = append_unique(&mut all, page);
            if is_last_page(count) || added == 0 {
                return Ok(all);
            }
            offset = offset.saturating_add(PAGE_SIZE);
        }
    }

    /// `POST /v1/gateway/tokens/{id}/revoke`: idempotente na API (token já revogado responde 200).
    pub async fn revoke_gateway_token(
        &self,
        token: &Secret,
        token_id: u64,
    ) -> AppResult<RevokeTokenResult> {
        let path = route::token_revoke(check_id(token_id)?);
        self.gateway_json(Method::POST, &path, None, token).await
    }

    /// `POST /v1/gateway/tokens/revoke-all`: as contagens vêm só da resposta, nunca estimadas.
    pub async fn revoke_all_gateway_tokens(&self, token: &Secret) -> AppResult<RevokeAllResult> {
        self.gateway_json(Method::POST, &route::revoke_all(), None, token)
            .await
    }

    /// `GET /v1/gateway/tokens/{id}/access-records?limit&offset` (mais recentes primeiro).
    pub async fn list_access_records(
        &self,
        token: &Secret,
        token_id: u64,
        limit: u32,
        offset: u32,
    ) -> AppResult<AccessRecordPage> {
        let path = route::access_records_page(check_id(token_id)?, limit, offset);
        self.gateway_json(Method::GET, &path, None, token).await
    }

    /// `DELETE /v1/gateway/tokens/{id}/access-records` (`204`, idempotente; não toca o token).
    pub async fn clear_access_records(&self, token: &Secret, token_id: u64) -> AppResult<()> {
        let path = route::access_records(check_id(token_id)?);
        self.gateway_reply(Method::DELETE, &path, None, token)
            .await
            .map(|_| ())
    }
}

#[cfg(test)]
mod tests {
    use std::io::Read;
    use std::net::TcpListener;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;

    use serde_json::{json, Value};

    use super::*;
    use crate::api_client::ApiClient;
    use crate::error::ErrorCode;
    use crate::stack::secret::{Masker, Secret};
    use crate::test_http::*;

    const APP_TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const ISSUED_VALUE: &str = "a2m_gw_valor-ficticio-de-teste-0123456789";

    fn app_token() -> Secret {
        Secret::new(APP_TOKEN)
    }

    fn token_json(id: i64, state: &str, blocked: Value) -> Value {
        json!({
            "id": id, "label": format!("rótulo-{id}"), "project_ids": [1, 2],
            "expires_at": "2026-12-31T00:00:00+00:00", "cost_cap_usd": "5.25",
            "state": state, "computed_usd": "0.500000", "unpriced_responses": 1,
            "unpriced_limit": 3, "local_zero_responses": 2, "blocked_reason": blocked,
            "created_at": "2026-12-01T00:00:00+00:00", "revoked_at": null, "last_used_at": null
        })
    }

    fn record_json(id: i64) -> Value {
        json!({"id": id, "occurred_at": "2026-12-02T00:00:00+00:00", "method": "POST",
               "route": "/v1/conversations/{conversation_id}/messages", "status": 200,
               "outcome": "accepted", "origin": "203.0.113.7", "occurrences": 1, "source": "gateway"})
    }

    fn issue_body() -> IssueTokenBody {
        IssueTokenBody {
            label: "Revisor externo".into(),
            project_ids: vec![1, 2],
            expires_at: "2026-12-31T12:00:00-03:00".into(),
            cost_cap_usd: "5.25".into(),
        }
    }

    fn router(req: &Captured) -> Canned {
        let target = req.target.as_str();
        match (req.method.as_str(), target) {
            ("POST", "/v1/gateway/tokens") => {
                let mut v = token_json(9, "active", Value::Null);
                v["token"] = json!(ISSUED_VALUE);
                ok_json(201, v)
            }
            ("GET", t) if t.starts_with("/v1/gateway/tokens?") => ok_json(
                200,
                json!({"tokens": [token_json(9, "active", Value::Null)]}),
            ),
            ("POST", "/v1/gateway/tokens/9/revoke") => ok_json(
                200,
                json!({"token": token_json(9, "revoked", Value::Null), "cancelled_generations": 2}),
            ),
            ("POST", "/v1/gateway/tokens/revoke-all") => ok_json(
                200,
                json!({"revoked_tokens": 4, "cancelled_generations": 1}),
            ),
            ("GET", t) if t.starts_with("/v1/gateway/tokens/9/access-records?") => ok_json(
                200,
                json!({"token": token_json(9, "active", Value::Null),
                       "access_records": [record_json(5)]}),
            ),
            ("DELETE", "/v1/gateway/tokens/9/access-records") => Canned {
                status: 204,
                headers: vec![],
                body: vec![],
            },
            _ => error_json(404, "not_found", "rota inesperada"),
        }
    }

    #[test]
    fn routes_are_the_exact_paths_of_the_contract() {
        assert_eq!(route::tokens(), "/v1/gateway/tokens");
        assert_eq!(
            route::tokens_page(100, 200),
            "/v1/gateway/tokens?limit=100&offset=200"
        );
        assert_eq!(route::token_revoke(7), "/v1/gateway/tokens/7/revoke");
        assert_eq!(route::revoke_all(), "/v1/gateway/tokens/revoke-all");
        assert_eq!(
            route::access_records(7),
            "/v1/gateway/tokens/7/access-records"
        );
        assert_eq!(
            route::access_records_page(7, 100, 0),
            "/v1/gateway/tokens/7/access-records?limit=100&offset=0"
        );
    }

    #[test]
    fn every_call_uses_the_method_path_body_bearer_and_no_origin() {
        let server = TestServer::start(router);
        let c = server.client();
        let t = app_token();
        let mut masker = Masker::new();

        run(async {
            let issued = c
                .issue_gateway_token(&t, &issue_body(), &mut masker)
                .await
                .unwrap();
            assert_eq!(issued.gateway_token.id, 9);
            assert_eq!(issued.token, ISSUED_VALUE);
            let list = c.list_gateway_tokens(&t, 100, 0).await.unwrap();
            assert_eq!(list.tokens.len(), 1);
            let revoked = c.revoke_gateway_token(&t, 9).await.unwrap();
            assert_eq!(revoked.token.state, "revoked");
            assert_eq!(revoked.cancelled_generations, 2);
            let all = c.revoke_all_gateway_tokens(&t).await.unwrap();
            assert_eq!((all.revoked_tokens, all.cancelled_generations), (4, 1));
            let page = c.list_access_records(&t, 9, 100, 0).await.unwrap();
            assert_eq!(page.token.id, 9);
            assert_eq!(page.access_records[0].id, 5);
            c.clear_access_records(&t, 9).await.unwrap();
        });

        let seen = server.requests();
        let routes: Vec<(&str, &str)> = seen
            .iter()
            .map(|r| (r.method.as_str(), r.target.as_str()))
            .collect();
        assert_eq!(
            routes,
            vec![
                ("POST", "/v1/gateway/tokens"),
                ("GET", "/v1/gateway/tokens?limit=100&offset=0"),
                ("POST", "/v1/gateway/tokens/9/revoke"),
                ("POST", "/v1/gateway/tokens/revoke-all"),
                (
                    "GET",
                    "/v1/gateway/tokens/9/access-records?limit=100&offset=0"
                ),
                ("DELETE", "/v1/gateway/tokens/9/access-records"),
            ]
        );
        for r in &seen {
            assert_eq!(
                r.header("authorization"),
                Some(format!("Bearer {APP_TOKEN}").as_str())
            );
            assert!(r.header("origin").is_none(), "o app nunca envia Origin");
        }
        assert_eq!(
            seen[0].json(),
            json!({"label": "Revisor externo", "project_ids": [1, 2],
                   "expires_at": "2026-12-31T12:00:00-03:00", "cost_cap_usd": "5.25"})
        );
        for r in &seen[1..] {
            assert!(r.body.is_empty(), "sem corpo: {}", r.target);
        }
    }

    #[test]
    fn id_zero_never_reaches_the_network() {
        let server = TestServer::start(router);
        let c = server.client();
        let t = app_token();
        run(async {
            assert_eq!(
                c.revoke_gateway_token(&t, 0).await.unwrap_err().code,
                ErrorCode::NotFound
            );
            assert!(c.list_access_records(&t, 0, 100, 0).await.is_err());
            assert!(c.clear_access_records(&t, 0).await.is_err());
        });
        assert!(server.requests().is_empty());
    }

    #[test]
    fn mirrors_keep_decimals_as_text_and_unknown_values_as_original_strings() {
        let server = TestServer::start(|_| {
            let mut tok = token_json(3, "paused", json!("novo_motivo"));
            tok["campo_aditivo"] = json!(1);
            tok["cost_cap_usd"] = json!("0.000001");
            tok["computed_usd"] = json!("10");
            let mut rec = record_json(1);
            rec["outcome"] = json!("resultado_novo");
            rec["method"] = json!("PATCH");
            rec["source"] = json!("borda");
            rec["origin"] = Value::Null;
            ok_json(
                200,
                json!({"token": tok, "access_records": [rec], "extra": true}),
            )
        });
        let page = run(server.client().list_access_records(&app_token(), 3, 100, 0)).unwrap();
        let tok = serde_json::to_value(&page.token).unwrap();
        assert_eq!(tok["state"], "paused");
        assert_eq!(tok["blocked_reason"], "novo_motivo");
        assert_eq!(tok["cost_cap_usd"], "0.000001");
        assert_eq!(tok["computed_usd"], "10");
        assert!(tok.get("campo_aditivo").is_none());
        let rec = serde_json::to_value(&page.access_records[0]).unwrap();
        assert_eq!(rec["outcome"], "resultado_novo");
        assert_eq!(rec["method"], "PATCH");
        assert_eq!(rec["source"], "borda");
        assert_eq!(rec["origin"], Value::Null);
    }

    #[test]
    fn unexpected_body_or_missing_field_is_an_error_never_an_invented_value() {
        let mut no_revoked = token_json(1, "active", Value::Null);
        no_revoked.as_object_mut().unwrap().remove("revoked_at");
        let mut no_blocked = token_json(1, "active", Value::Null);
        no_blocked.as_object_mut().unwrap().remove("blocked_reason");
        let mut no_zero = token_json(1, "active", Value::Null);
        no_zero
            .as_object_mut()
            .unwrap()
            .remove("local_zero_responses");
        for bad in [
            no_revoked,
            no_blocked,
            no_zero,
            json!([1]),
            json!({"tokens": 3}),
        ] {
            let server = TestServer::start(move |_| {
                let body = if bad.get("id").is_some() {
                    json!({"tokens": [bad.clone()]})
                } else {
                    bad.clone()
                };
                ok_json(200, body)
            });
            let err = run(server.client().list_gateway_tokens(&app_token(), 100, 0)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiUnavailable);
        }
        let server = TestServer::start(|_| ok_json(200, json!({"revoked_tokens": 1})));
        assert!(run(server.client().revoke_all_gateway_tokens(&app_token())).is_err());
        let server = TestServer::start(|_| ok_json(200, token_json(1, "active", Value::Null)));
        // Emissão sem o campo `token`: nunca devolve valor inventado.
        let mut masker = Masker::new();
        assert!(run(server
            .client()
            .issue_gateway_token(&app_token(), &issue_body(), &mut masker))
        .is_err());
        let server = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![],
            body: b"<html>".to_vec(),
        });
        assert!(run(server.client().list_gateway_tokens(&app_token(), 100, 0)).is_err());
    }

    #[test]
    fn issued_token_is_masked_in_debug_and_registered_in_the_masker() {
        let server = TestServer::start(router);
        let mut masker = Masker::new();
        let issued =
            run(server
                .client()
                .issue_gateway_token(&app_token(), &issue_body(), &mut masker))
            .unwrap();
        let debug = format!("{issued:?}");
        assert!(!debug.contains(ISSUED_VALUE), "vazou no Debug: {debug}");
        assert!(debug.contains("rótulo-9"), "o resto do token segue visível");
        let line = format!("emitido {ISSUED_VALUE} agora");
        assert!(!masker.mask(&line).as_str().contains(ISSUED_VALUE));
        // O IPC leva o valor uma única vez, junto do token sem valor (camelCase do tipo composto).
        let ipc = serde_json::to_value(&issued).unwrap();
        assert_eq!(ipc["token"], ISSUED_VALUE);
        assert_eq!(ipc["gatewayToken"]["id"], 9);
        assert!(ipc["gatewayToken"].get("token").is_none());
    }

    #[test]
    fn issue_is_not_repeated_after_a_transport_failure() {
        let listener = TcpListener::bind("127.0.0.1:0").unwrap();
        let port = listener.local_addr().unwrap().port();
        let accepted = Arc::new(AtomicUsize::new(0));
        let counter = Arc::clone(&accepted);
        std::thread::spawn(move || {
            for stream in listener.incoming() {
                let Ok(mut stream) = stream else { break };
                counter.fetch_add(1, Ordering::SeqCst);
                let mut buf = [0u8; 4096];
                let _ = stream.read(&mut buf);
                drop(stream); // fecha sem responder
            }
        });
        let c = ApiClient::new(port).unwrap();
        let mut masker = Masker::new();
        let err = run(c.issue_gateway_token(&app_token(), &issue_body(), &mut masker)).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
        std::thread::sleep(std::time::Duration::from_millis(300));
        assert_eq!(accepted.load(Ordering::SeqCst), 1, "emitir não é repetido");
        let texts = [format!("{err:?}"), err.detail().to_string()];
        assert!(texts.iter().all(|t| !t.contains(APP_TOKEN)));
    }

    #[test]
    fn refusals_map_to_portuguese_messages_with_a_next_step() {
        for (status, code, expected) in [
            (401, "app_token_invalid", "token do app"),
            (503, "assistant_not_configured", "não está configurada"),
            (403, "origin_not_allowed", "origem"),
            (404, "not_found", "Atualize a lista"),
            (503, "database_unavailable", "banco de dados"),
            (500, "internal_error", "Tente de novo"),
        ] {
            // O texto da API é ignorado nestes seis códigos: a mensagem do app traz o próximo passo.
            let server = TestServer::start(move |_| error_json(status, code, "texto da API"));
            let err = run(server.client().revoke_gateway_token(&app_token(), 9)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError, "{code}");
            let info = err.api().unwrap();
            assert_eq!((info.status, info.code.as_str()), (status, code));
            assert!(info.message.contains(expected), "{code}: {}", info.message);
            assert_ne!(info.message, "texto da API");
            assert_eq!(err.detail(), format!("status={status} code={code}"));
        }
    }

    #[test]
    fn field_refusals_keep_the_api_message_and_fall_back_when_it_is_empty() {
        for (status, code) in [(422, "validation_failed"), (400, "invalid_request")] {
            let server = TestServer::start(move |_| {
                error_json(status, code, "O campo expires_at precisa estar no futuro.")
            });
            let mut m = Masker::new();
            let err = run(server
                .client()
                .issue_gateway_token(&app_token(), &issue_body(), &mut m))
            .unwrap_err();
            let info = err.api().unwrap();
            assert_eq!(
                (info.status, info.code.as_str(), info.message.as_str()),
                (status, code, "O campo expires_at precisa estar no futuro.")
            );
            let server = TestServer::start(move |_| error_json(status, code, ""));
            let mut m = Masker::new();
            let err = run(server
                .client()
                .issue_gateway_token(&app_token(), &issue_body(), &mut m))
            .unwrap_err();
            assert!(!err.api().unwrap().message.is_empty());
        }
    }

    #[test]
    fn other_errors_keep_the_inherited_classification() {
        let server = TestServer::start(|_| error_json(409, "algo_novo", "Mensagem da API."));
        let err = run(server.client().revoke_all_gateway_tokens(&app_token())).unwrap_err();
        let info = err.api().unwrap();
        assert_eq!(
            (info.status, info.code.as_str(), info.message.as_str()),
            (409, "algo_novo", "Mensagem da API.")
        );
        let server = TestServer::start(|_| Canned {
            status: 503,
            headers: vec![],
            body: b"fora do ar".to_vec(),
        });
        let err = run(server.client().revoke_all_gateway_tokens(&app_token())).unwrap_err();
        assert_eq!(err.api().unwrap().code, "");
    }

    #[test]
    fn clear_access_records_is_idempotent_and_returns_nothing() {
        let server = TestServer::start(router);
        let c = server.client();
        run(async {
            c.clear_access_records(&app_token(), 9).await.unwrap();
            c.clear_access_records(&app_token(), 9).await.unwrap();
        });
        assert_eq!(server.requests().len(), 2);
        let server = TestServer::start(|_| error_json(404, "not_found", "x"));
        assert!(run(server.client().clear_access_records(&app_token(), 9)).is_err());
    }

    #[test]
    fn unreachable_api_is_api_unavailable_and_timeouts_are_the_inherited_ones() {
        let port = {
            let l = TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let c = ApiClient::new(port).unwrap();
        let err = run(c.revoke_all_gateway_tokens(&app_token())).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
        // Sem valor novo por rota (contracts/tauri-commands.md, "Tempos-limite").
        assert_eq!(crate::limits::API_CONNECT_TIMEOUT_MS, 2_000);
        assert_eq!(crate::limits::API_REQUEST_TIMEOUT_MS, 60_000);
    }

    #[test]
    fn page_end_rule_is_less_than_a_full_page_of_100() {
        assert_eq!(PAGE_SIZE, 100);
        assert!(is_last_page(0));
        assert!(is_last_page(99));
        assert!(!is_last_page(100));
    }

    #[test]
    fn append_unique_drops_items_repeated_between_pages() {
        let mut acc: Vec<AccessRecord> = Vec::new();
        let rec = |id| serde_json::from_value::<AccessRecord>(record_json(id)).unwrap();
        assert_eq!(append_unique(&mut acc, vec![rec(9), rec(8)]), 2);
        // Um item novo deslocou o offset: o 8 volta na página seguinte.
        assert_eq!(append_unique(&mut acc, vec![rec(8), rec(7)]), 1);
        let ids: Vec<i64> = acc.iter().map(|r| r.id).collect();
        assert_eq!(ids, vec![9, 8, 7]);
    }

    #[test]
    fn list_all_tokens_walks_pages_of_100_until_a_short_or_empty_page() {
        // 200 tokens: a terceira página vem vazia e declara o fim sem erro.
        for total in [0usize, 99, 100, 205, 200] {
            let server = TestServer::start(move |req| {
                let query = req.target.split_once('?').map(|(_, q)| q).unwrap_or("");
                let get = |k: &str| -> usize {
                    query
                        .split('&')
                        .find_map(|p| p.strip_prefix(&format!("{k}=")))
                        .and_then(|v| v.parse().ok())
                        .unwrap()
                };
                let (limit, offset) = (get("limit"), get("offset"));
                let ids: Vec<usize> = (0..total).rev().skip(offset).take(limit).collect();
                let tokens: Vec<Value> = ids
                    .iter()
                    .map(|i| token_json(*i as i64 + 1, "active", Value::Null))
                    .collect();
                ok_json(200, json!({"tokens": tokens}))
            });
            let all = run(server.client().list_all_gateway_tokens(&app_token())).unwrap();
            assert_eq!(all.len(), total, "total={total}");
            assert_eq!(
                all.first().map(|t| t.id),
                (total > 0).then_some(total as i64)
            );
            let expected_calls = total / 100 + 1;
            assert_eq!(server.requests().len(), expected_calls, "total={total}");
        }
    }

    #[test]
    fn list_all_tokens_stops_when_a_full_page_brings_nothing_new() {
        // Servidor que repete sempre a mesma página cheia: sem progresso, o laço termina.
        let server = TestServer::start(|_| {
            let tokens: Vec<Value> = (1..=100)
                .map(|i| token_json(i, "active", Value::Null))
                .collect();
            ok_json(200, json!({"tokens": tokens}))
        });
        let all = run(server.client().list_all_gateway_tokens(&app_token())).unwrap();
        assert_eq!(all.len(), 100);
        assert_eq!(server.requests().len(), 2);
    }

    #[test]
    fn app_never_uses_the_gateway_internal_credential_nor_sends_the_app_token_elsewhere() {
        let server = TestServer::start(router);
        let c = server.client();
        let t = app_token();
        let mut m = Masker::new();
        run(async {
            c.issue_gateway_token(&t, &issue_body(), &mut m)
                .await
                .unwrap();
            c.list_gateway_tokens(&t, 100, 0).await.unwrap();
            c.revoke_gateway_token(&t, 9).await.unwrap();
            c.revoke_all_gateway_tokens(&t).await.unwrap();
            c.list_access_records(&t, 9, 100, 0).await.unwrap();
            c.clear_access_records(&t, 9).await.unwrap();
        });
        for r in server.requests() {
            // Credencial interna do gateway: cabeçalhos `X-Gateway-*` (src/artigo2md/api/security.py:271-272).
            assert!(r.header("x-gateway-token").is_none());
            assert!(r.header("x-gateway-origin").is_none());
            assert!(r.target.starts_with("/v1/gateway/tokens"));
            let only_app_token =
                r.header("authorization") == Some(format!("Bearer {APP_TOKEN}").as_str());
            assert!(only_app_token);
        }
        // O fonte do cliente não conhece a variável da credencial interna (`gateway/config.py:15`).
        let source = include_str!("gateway.rs");
        let (cut, _) = source.split_once("#[cfg(test)]").unwrap();
        let var = ["ARTIGO2MD_GATEWAY", "_ENGINE_KEY"].concat();
        assert!(!cut.contains(&var));
        assert!(!cut.to_lowercase().contains("engine_key"));
    }
}
