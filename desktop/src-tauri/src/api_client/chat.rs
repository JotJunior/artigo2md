//! Rotas de conversa da API local (chat-engine, `docs/specs/chat-engine/contracts/chat-http.md`) e a leitura do
//! documento (`GET /v1/documents/{document_id}`, `docs/specs/project-api/contracts/http-api.md`) como `impl ApiClient`
//! num submódulo, reusando `execute_with` e a classificação de erro do cliente herdado. Toda chamada leva
//! `Authorization: Bearer <token do app>` (por chamada, em `Secret`) e nunca envia `Origin`. Nenhum texto livre
//! entra na URL: só ids inteiros e `limit`/`offset`/`project_id` numéricos.
//!
//! Os códigos da API (`conversation_busy`, `project_archived`, `invalid_transition`, `not_found`,
//! `validation_failed`, `database_unavailable`, `assistant_unavailable`...) chegam como `apiError` com o status,
//! o `code` e a `message` em português da própria API, sem alteração (FR-044); falhas de transporte viram
//! `apiUnavailable` (mecanismo herdado). A leitura do corpo SSE do envio é da tarefa 2.3/2.4.

use std::fmt;

use reqwest::Method;
use serde::de::DeserializeOwned;
use serde::Deserialize;
use serde_json::{json, Value};

use super::assistant::classify_assistant_error;
use super::{check_id, ApiClient};
use crate::chat::types::{
    ActionProposal, CancelResult, Conversation, ConversationList, MessageList,
};
use crate::error::{AppResult, ErrorCode};
use crate::stack::secret::Secret;

/// Caminhos exatos de `chat-http.md` e `http-api.md`, montados só a partir de ids e números inteiros.
pub mod route {
    pub fn conversations() -> String {
        "/v1/conversations".to_string()
    }
    pub fn conversations_page(
        project_id: Option<u64>,
        limit: Option<u32>,
        offset: Option<u32>,
    ) -> String {
        let mut query = Vec::new();
        if let Some(id) = project_id {
            query.push(format!("project_id={id}"));
        }
        if let Some(n) = limit {
            query.push(format!("limit={n}"));
        }
        if let Some(n) = offset {
            query.push(format!("offset={n}"));
        }
        if query.is_empty() {
            conversations()
        } else {
            format!("/v1/conversations?{}", query.join("&"))
        }
    }
    pub fn conversation(id: u64) -> String {
        format!("/v1/conversations/{id}")
    }
    pub fn messages(id: u64) -> String {
        format!("/v1/conversations/{id}/messages")
    }
    pub fn messages_page(id: u64, limit: Option<u32>, offset: Option<u32>) -> String {
        let mut query = Vec::new();
        if let Some(n) = limit {
            query.push(format!("limit={n}"));
        }
        if let Some(n) = offset {
            query.push(format!("offset={n}"));
        }
        if query.is_empty() {
            messages(id)
        } else {
            format!("{}?{}", messages(id), query.join("&"))
        }
    }
    pub fn cancel(id: u64) -> String {
        format!("/v1/conversations/{id}/cancel")
    }
    pub fn proposal_confirm(conversation_id: u64, proposal_id: u64) -> String {
        format!("/v1/conversations/{conversation_id}/proposals/{proposal_id}/confirm")
    }
    pub fn proposal_decline(conversation_id: u64, proposal_id: u64) -> String {
        format!("/v1/conversations/{conversation_id}/proposals/{proposal_id}/decline")
    }
    pub fn document(document_id: u64) -> String {
        format!("/v1/documents/{document_id}")
    }
}

/// Parte de `DocumentStatus` que o núcleo usa para abrir o PDF. O `path` é caminho absoluto do disco do
/// usuário: **não** é `Serialize` (nunca chega à interface) e o `Debug` o omite (nunca entra em log nem erro).
#[derive(Clone, PartialEq, Eq, Deserialize)]
pub struct DocumentLocation {
    pub document_id: i64,
    pub project_id: i64,
    pub path: String,
}

impl fmt::Debug for DocumentLocation {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.debug_struct("DocumentLocation")
            .field("document_id", &self.document_id)
            .field("project_id", &self.project_id)
            .field("path", &"<omitido>")
            .finish()
    }
}

impl ApiClient {
    /// Pedido sem corpo de resposta esperado (`DELETE`: 204). Qualquer status fora de 2xx vira erro da API.
    async fn chat_no_content(&self, method: Method, path: &str, token: &Secret) -> AppResult<()> {
        let reply = self
            .execute_with(
                method,
                path,
                None,
                self.max_json_bytes,
                ErrorCode::ApiUnavailable,
                Some(token.expose()),
            )
            .await?;
        if (200..300).contains(&reply.status) {
            Ok(())
        } else {
            Err(classify_assistant_error(reply.status, &reply.body))
        }
    }

    async fn chat_json<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        token: &Secret,
    ) -> AppResult<T> {
        self.assistant_json(method, path, body, token).await
    }

    /// `GET /v1/conversations` (`project_id` opcional; `limit` 1..500 e `offset` >= 0 validados pela API).
    pub async fn list_conversations(
        &self,
        token: &Secret,
        project_id: Option<u64>,
        limit: Option<u32>,
        offset: Option<u32>,
    ) -> AppResult<Vec<Conversation>> {
        let project_id = project_id.map(check_id).transpose()?;
        let list: ConversationList = self
            .chat_json(
                Method::GET,
                &route::conversations_page(project_id, limit, offset),
                None,
                token,
            )
            .await?;
        Ok(list.conversations)
    }

    /// `POST /v1/conversations`: `mode` é sempre `full`; `title` só vai quando informado (em branco, a API põe o
    /// título padrão); `project_id` nulo = todos os projetos.
    pub async fn create_conversation(
        &self,
        token: &Secret,
        project_id: Option<u64>,
        title: Option<&str>,
    ) -> AppResult<Conversation> {
        let mut body =
            json!({ "mode": "full", "project_id": project_id.map(check_id).transpose()? });
        if let Some(text) = title {
            body["title"] = Value::String(text.to_string());
        }
        self.chat_json(Method::POST, &route::conversations(), Some(&body), token)
            .await
    }

    pub async fn get_conversation(&self, token: &Secret, id: u64) -> AppResult<Conversation> {
        self.chat_json(
            Method::GET,
            &route::conversation(check_id(id)?),
            None,
            token,
        )
        .await
    }

    pub async fn list_messages(
        &self,
        token: &Secret,
        id: u64,
        limit: Option<u32>,
        offset: Option<u32>,
    ) -> AppResult<MessageList> {
        self.chat_json(
            Method::GET,
            &route::messages_page(check_id(id)?, limit, offset),
            None,
            token,
        )
        .await
    }

    /// `DELETE /v1/conversations/{id}` (204; 409 `conversation_busy` com geração ativa).
    pub async fn drop_conversation(&self, token: &Secret, id: u64) -> AppResult<()> {
        self.chat_no_content(Method::DELETE, &route::conversation(check_id(id)?), token)
            .await
    }

    /// `POST /v1/conversations/{id}/cancel` (idempotente).
    pub async fn stop_generation(&self, token: &Secret, id: u64) -> AppResult<CancelResult> {
        self.chat_json(Method::POST, &route::cancel(check_id(id)?), None, token)
            .await
    }

    pub async fn confirm_proposal(
        &self,
        token: &Secret,
        conversation_id: u64,
        proposal_id: u64,
    ) -> AppResult<ActionProposal> {
        let path = route::proposal_confirm(check_id(conversation_id)?, check_id(proposal_id)?);
        self.chat_json(Method::POST, &path, None, token).await
    }

    pub async fn decline_proposal(
        &self,
        token: &Secret,
        conversation_id: u64,
        proposal_id: u64,
    ) -> AppResult<ActionProposal> {
        let path = route::proposal_decline(check_id(conversation_id)?, check_id(proposal_id)?);
        self.chat_json(Method::POST, &path, None, token).await
    }

    /// `GET /v1/documents/{document_id}`: o `path` fica no núcleo (`DocumentLocation` não é `Serialize`).
    pub async fn get_document_location(
        &self,
        token: &Secret,
        document_id: u64,
    ) -> AppResult<DocumentLocation> {
        self.chat_json(
            Method::GET,
            &route::document(check_id(document_id)?),
            None,
            token,
        )
        .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    fn conversation_json() -> Value {
        json!({"id": 1, "project_id": 3, "project_name": "P", "title": "Nova conversa", "mode": "full",
               "created_at": "2026-12-08T10:00:00+00:00", "updated_at": "2026-12-08T10:00:00+00:00",
               "generating": false,
               "cost": {"computed_usd": "0", "computed_messages": 0, "local_zero_messages": 0,
                        "unknown_messages": 0, "unavailable_messages": 0}})
    }

    fn proposal_json(status: &str) -> Value {
        json!({"id": 5, "conversation_id": 1, "message_id": 11, "kind": "convert", "document_id": 7,
               "document_name": "a.pdf", "project_id": 3, "engine": "auto", "reason": "r", "status": status,
               "failure": null, "job": null, "created_at": "2026-12-08T10:00:00+00:00", "decided_at": null})
    }

    fn router(req: &Captured) -> Canned {
        let path = req.target.split('?').next().unwrap_or("");
        match (req.method.as_str(), path) {
            ("GET", "/v1/conversations") => {
                ok_json(200, json!({"conversations": [conversation_json()]}))
            }
            ("POST", "/v1/conversations") => ok_json(201, conversation_json()),
            ("GET", "/v1/conversations/1") => ok_json(200, conversation_json()),
            ("GET", "/v1/conversations/1/messages") => ok_json(200, json!({"messages": []})),
            ("DELETE", "/v1/conversations/1") => Canned {
                status: 204,
                headers: vec![],
                body: Vec::new(),
            },
            ("POST", "/v1/conversations/1/cancel") => {
                ok_json(200, json!({"cancelled": true, "message_id": 12}))
            }
            ("POST", "/v1/conversations/1/proposals/5/confirm") => {
                ok_json(200, proposal_json("confirmed"))
            }
            ("POST", "/v1/conversations/1/proposals/5/decline") => {
                ok_json(200, proposal_json("declined"))
            }
            ("GET", "/v1/documents/7") => ok_json(
                200,
                json!({"document_id": 7, "project_id": 3, "source_id": 1, "path": "/Users/x/segredo/a.pdf",
                       "status": "succeeded", "latest_job_id": null, "latest_job_requested_at": null,
                       "last_result": null}),
            ),
            _ => error_json(404, "not_found", "Conversa não encontrada."),
        }
    }

    #[test]
    fn routes_are_the_exact_paths_of_the_contracts() {
        assert_eq!(route::conversations(), "/v1/conversations");
        assert_eq!(
            route::conversations_page(Some(3), Some(100), Some(200)),
            "/v1/conversations?project_id=3&limit=100&offset=200"
        );
        assert_eq!(
            route::conversations_page(None, None, None),
            "/v1/conversations"
        );
        assert_eq!(
            route::messages_page(1, Some(100), None),
            "/v1/conversations/1/messages?limit=100"
        );
        assert_eq!(route::cancel(1), "/v1/conversations/1/cancel");
        assert_eq!(
            route::proposal_confirm(1, 5),
            "/v1/conversations/1/proposals/5/confirm"
        );
        assert_eq!(
            route::proposal_decline(1, 5),
            "/v1/conversations/1/proposals/5/decline"
        );
        assert_eq!(route::document(7), "/v1/documents/7");
    }

    #[test]
    fn every_call_uses_the_method_path_body_bearer_and_no_origin() {
        let server = TestServer::start(router);
        let c = server.client();
        let t = token();
        run(async {
            assert_eq!(
                c.list_conversations(&t, Some(3), Some(100), Some(0))
                    .await
                    .unwrap()
                    .len(),
                1
            );
            assert_eq!(c.create_conversation(&t, None, None).await.unwrap().id, 1);
            c.create_conversation(&t, Some(3), Some("Meu título"))
                .await
                .unwrap();
            assert_eq!(c.get_conversation(&t, 1).await.unwrap().id, 1);
            assert!(c
                .list_messages(&t, 1, Some(100), Some(0))
                .await
                .unwrap()
                .messages
                .is_empty());
            c.drop_conversation(&t, 1).await.unwrap();
            let stopped = c.stop_generation(&t, 1).await.unwrap();
            assert_eq!((stopped.cancelled, stopped.message_id), (true, Some(12)));
            assert_eq!(
                c.confirm_proposal(&t, 1, 5).await.unwrap().status,
                "confirmed"
            );
            assert_eq!(
                c.decline_proposal(&t, 1, 5).await.unwrap().status,
                "declined"
            );
            let doc = c.get_document_location(&t, 7).await.unwrap();
            assert_eq!(doc.path, "/Users/x/segredo/a.pdf");
        });
        let seen = server.requests();
        let routes: Vec<(&str, &str)> = seen
            .iter()
            .map(|r| (r.method.as_str(), r.target.as_str()))
            .collect();
        assert_eq!(
            routes,
            vec![
                ("GET", "/v1/conversations?project_id=3&limit=100&offset=0"),
                ("POST", "/v1/conversations"),
                ("POST", "/v1/conversations"),
                ("GET", "/v1/conversations/1"),
                ("GET", "/v1/conversations/1/messages?limit=100&offset=0"),
                ("DELETE", "/v1/conversations/1"),
                ("POST", "/v1/conversations/1/cancel"),
                ("POST", "/v1/conversations/1/proposals/5/confirm"),
                ("POST", "/v1/conversations/1/proposals/5/decline"),
                ("GET", "/v1/documents/7"),
            ]
        );
        for r in &seen {
            assert_eq!(
                r.header("authorization"),
                Some(format!("Bearer {TOKEN}").as_str())
            );
            assert!(r.header("origin").is_none(), "o app nunca envia Origin");
        }
        // Sem título: a API grava o padrão; o app não envia `title`. Modo sempre `full`.
        assert_eq!(seen[1].json(), json!({"mode": "full", "project_id": null}));
        assert_eq!(
            seen[2].json(),
            json!({"mode": "full", "project_id": 3, "title": "Meu título"})
        );
    }

    #[test]
    fn the_document_path_never_reaches_debug_or_serialization() {
        let doc = DocumentLocation {
            document_id: 7,
            project_id: 3,
            path: "/Users/x/segredo/a.pdf".into(),
        };
        assert!(!format!("{doc:?}").contains("segredo"));
    }

    #[test]
    fn contract_error_codes_reach_the_caller_as_api_error_with_the_portuguese_message() {
        for (status, code, message) in [
            (
                409,
                "conversation_busy",
                "Esta conversa já está gerando uma resposta.",
            ),
            (409, "project_archived", "O projeto está arquivado."),
            (409, "invalid_transition", "A proposta já foi decidida."),
            (404, "not_found", "Conversa não encontrada."),
            (
                422,
                "validation_failed",
                "O campo title precisa ter entre 1 e 200 caracteres.",
            ),
            (503, "database_unavailable", "Banco fora."),
            (400, "invalid_request", "Pedido inválido."),
        ] {
            let server = TestServer::start(move |_| error_json(status, code, message));
            let err = run(server.client().create_conversation(&token(), None, None)).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError, "{code}");
            let info = err.api().unwrap();
            assert_eq!(
                (info.status, info.code.as_str(), info.message.as_str()),
                (status, code, message)
            );
        }
    }

    #[test]
    fn delete_with_active_generation_is_409_and_a_closed_port_is_api_unavailable() {
        let server = TestServer::start(|_| error_json(409, "conversation_busy", "Ocupada."));
        let err = run(server.client().drop_conversation(&token(), 1)).unwrap_err();
        assert_eq!(err.api().unwrap().code, "conversation_busy");
        let closed = std::net::TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port();
        let err = run(ApiClient::new(closed)
            .unwrap()
            .get_conversation(&token(), 1))
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
    }

    #[test]
    fn id_zero_is_not_found_without_calling_the_api() {
        let server = TestServer::start(router);
        let err = run(server.client().get_conversation(&token(), 0)).unwrap_err();
        assert_eq!(err.code, ErrorCode::NotFound);
        assert!(server.requests().is_empty());
    }
}
