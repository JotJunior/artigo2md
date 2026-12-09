//! Rotas `/v1/assistant` da API local (llm-providers, contracts/assistant-http.md) como `impl ApiClient` num
//! submódulo, reusando `execute_with` e `classify_error` do cliente herdado. Toda chamada leva
//! `Authorization: Bearer <token do app>` (o token vem por chamada, em `Secret`) e nunca envia `Origin`.
//! Nenhum texto livre entra na URL; a chave só trafega no corpo do `PUT /v1/assistant/credential`.

use reqwest::Method;
use serde::de::DeserializeOwned;
use serde_json::{json, Value};

use super::{classify_error, ApiClient};
use crate::api_types::{
    AssistantSettings, Availability, CredentialStatus, LocalProviderProbe, NoticeInfo,
};
use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::secret::Secret;

/// Caminhos exatos de `contracts/assistant-http.md`.
pub mod route {
    pub fn credential() -> &'static str {
        "/v1/assistant/credential"
    }
    pub fn notice() -> &'static str {
        "/v1/assistant/notice"
    }
    pub fn notice_acceptance() -> &'static str {
        "/v1/assistant/notice-acceptance"
    }
    pub fn settings() -> &'static str {
        "/v1/assistant/settings"
    }
    pub fn availability() -> &'static str {
        "/v1/assistant/availability"
    }
    pub fn local_provider() -> &'static str {
        "/v1/assistant/local-provider"
    }
}

/// Códigos de erro novos da API (`api/errors.py`, `ASSISTANT_ERROR_CODES`).
pub const APP_TOKEN_INVALID: &str = "app_token_invalid";
pub const ASSISTANT_NOT_CONFIGURED: &str = "assistant_not_configured";
pub const CREDENTIAL_INVALID: &str = "credential_invalid";

/// Mensagem em português para cada código novo; o texto da API não é repassado para estes três.
fn assistant_message(code: &str) -> Option<&'static str> {
    match code {
        APP_TOKEN_INVALID => Some("O pedido não veio do app do artigo2md."),
        ASSISTANT_NOT_CONFIGURED => Some(
            "O assistente não está configurado nesta API. Suba a stack pelo app, que gera o token.",
        ),
        CREDENTIAL_INVALID => Some(
            "A chave informada é inválida: ela não pode ficar vazia, passar de 512 bytes nem ter caracteres de controle.",
        ),
        _ => None,
    }
}

/// Erro de quem ainda não tem o token do app (stack/.env sem `ARTIGO2MD_API_APP_TOKEN`): a mesma resposta
/// da API sem token configurado, sem chamar a rede.
pub fn assistant_not_configured_error() -> AppError {
    AppError::api_error(
        503,
        ASSISTANT_NOT_CONFIGURED,
        assistant_message(ASSISTANT_NOT_CONFIGURED).unwrap_or_default(),
    )
}

/// Como `classify_error`, mas os três códigos do assistente saem com mensagem própria em português
/// (`apiError` com o status e o código da API); os demais seguem a classificação herdada.
pub fn classify_assistant_error(status: u16, body: &[u8]) -> AppError {
    let classified = classify_error(status, body);
    if let Some(info) = classified.api() {
        if let Some(message) = assistant_message(&info.code) {
            return AppError::api_error(status, info.code.clone(), message);
        }
    }
    classified
}

impl ApiClient {
    pub(super) async fn assistant_json<T: DeserializeOwned>(
        &self,
        method: Method,
        path: &str,
        body: Option<&Value>,
        token: &Secret,
    ) -> AppResult<T> {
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
        if !(200..300).contains(&reply.status) {
            return Err(classify_assistant_error(reply.status, &reply.body));
        }
        serde_json::from_slice(&reply.body).map_err(|_| {
            AppError::new(ErrorCode::ApiUnavailable, "corpo que não é o JSON esperado")
        })
    }

    /// `PUT /v1/assistant/credential`: entrega a chave por loopback (FR-028). A API normaliza e valida.
    pub async fn put_assistant_credential(
        &self,
        token: &Secret,
        api_key: &Secret,
    ) -> AppResult<CredentialStatus> {
        let body = json!({ "api_key": api_key.expose() });
        self.assistant_json(Method::PUT, route::credential(), Some(&body), token)
            .await
    }

    /// `DELETE /v1/assistant/credential`: descarta a chave da memória da API (idempotente).
    pub async fn delete_assistant_credential(&self, token: &Secret) -> AppResult<CredentialStatus> {
        self.assistant_json(Method::DELETE, route::credential(), None, token)
            .await
    }

    pub async fn get_assistant_credential(&self, token: &Secret) -> AppResult<CredentialStatus> {
        self.assistant_json(Method::GET, route::credential(), None, token)
            .await
    }

    pub async fn get_assistant_notice(&self, token: &Secret) -> AppResult<NoticeInfo> {
        self.assistant_json(Method::GET, route::notice(), None, token)
            .await
    }

    pub async fn put_assistant_notice_acceptance(
        &self,
        token: &Secret,
        version: i64,
    ) -> AppResult<NoticeInfo> {
        let body = json!({ "version": version });
        self.assistant_json(Method::PUT, route::notice_acceptance(), Some(&body), token)
            .await
    }

    pub async fn get_assistant_settings(&self, token: &Secret) -> AppResult<AssistantSettings> {
        self.assistant_json(Method::GET, route::settings(), None, token)
            .await
    }

    /// `local_model` ausente vira `null` (a API o trata como opcional).
    pub async fn put_assistant_settings(
        &self,
        token: &Secret,
        provider: &str,
        remote_model: &str,
        local_model: Option<&str>,
    ) -> AppResult<AssistantSettings> {
        let body = json!({
            "provider": provider,
            "remote_model": remote_model,
            "local_model": local_model,
        });
        self.assistant_json(Method::PUT, route::settings(), Some(&body), token)
            .await
    }

    pub async fn get_assistant_availability(&self, token: &Secret) -> AppResult<Availability> {
        self.assistant_json(Method::GET, route::availability(), None, token)
            .await
    }

    /// Sonda do Ollama feita de dentro do container (tempo-limite de 4 s na API).
    pub async fn get_assistant_local_provider(
        &self,
        token: &Secret,
    ) -> AppResult<LocalProviderProbe> {
        self.assistant_json(Method::GET, route::local_provider(), None, token)
            .await
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::*;

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const KEY: &str = "sk-ant-teste-ficticia-1234567890WXYZ";

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    fn credential_json(present: bool) -> Value {
        if present {
            json!({"present": true, "suffix": "WXYZ", "delivered_at": "2026-01-01T00:00:00+00:00"})
        } else {
            json!({"present": false, "suffix": null, "delivered_at": null})
        }
    }

    fn notice_json(accepted: bool) -> Value {
        json!({"version": 1, "leaves_machine": ["a pergunta"], "stays_local": ["os documentos"],
               "accepted": accepted, "accepted_at": if accepted { json!("2026-01-01T00:00:00+00:00") } else { Value::Null }})
    }

    fn settings_json() -> Value {
        json!({"provider": "ollama", "remote_model": "modelo-remoto-ficticio", "local_model": "modelo-local-ficticio"})
    }

    fn availability_json() -> Value {
        json!({"provider": "anthropic", "state": "unavailable", "missing": ["credential_not_delivered"],
               "message": "Assistente indisponível.",
               "remote": {"credential_present": false, "notice_accepted": true},
               "local": {"reachable": null, "model_present": null}})
    }

    fn probe_json() -> Value {
        json!({"reachable": true, "version": "0.0.0-teste",
               "models": [{"name": "modelo-local-ficticio", "tools": "unknown", "streaming": "supported"}],
               "checked_at": "2026-01-01T00:00:00+00:00"})
    }

    fn router(req: &Captured) -> Canned {
        match (req.method.as_str(), req.target.as_str()) {
            ("PUT", "/v1/assistant/credential") | ("GET", "/v1/assistant/credential") => {
                ok_json(200, credential_json(true))
            }
            ("DELETE", "/v1/assistant/credential") => ok_json(200, credential_json(false)),
            ("GET", "/v1/assistant/notice") | ("PUT", "/v1/assistant/notice-acceptance") => {
                ok_json(200, notice_json(true))
            }
            ("GET", "/v1/assistant/settings") | ("PUT", "/v1/assistant/settings") => {
                ok_json(200, settings_json())
            }
            ("GET", "/v1/assistant/availability") => ok_json(200, availability_json()),
            ("GET", "/v1/assistant/local-provider") => ok_json(200, probe_json()),
            _ => error_json(404, "not_found", "rota inesperada"),
        }
    }

    #[test]
    fn routes_are_the_exact_paths_of_the_contract() {
        assert_eq!(route::credential(), "/v1/assistant/credential");
        assert_eq!(route::notice(), "/v1/assistant/notice");
        assert_eq!(
            route::notice_acceptance(),
            "/v1/assistant/notice-acceptance"
        );
        assert_eq!(route::settings(), "/v1/assistant/settings");
        assert_eq!(route::availability(), "/v1/assistant/availability");
        assert_eq!(route::local_provider(), "/v1/assistant/local-provider");
    }

    #[test]
    fn every_call_uses_the_method_path_body_bearer_and_no_origin() {
        let server = TestServer::start(router);
        let c = server.client();
        let (t, k) = (token(), Secret::new(KEY));

        run(async {
            let put = c.put_assistant_credential(&t, &k).await.unwrap();
            assert_eq!((put.present, put.suffix.as_deref()), (true, Some("WXYZ")));
            assert!(c.get_assistant_credential(&t).await.unwrap().present);
            let gone = c.delete_assistant_credential(&t).await.unwrap();
            assert_eq!(
                (gone.present, gone.suffix, gone.delivered_at),
                (false, None, None)
            );
            assert!(c.get_assistant_notice(&t).await.unwrap().accepted);
            assert_eq!(
                c.put_assistant_notice_acceptance(&t, 1)
                    .await
                    .unwrap()
                    .version,
                1
            );
            assert_eq!(
                c.get_assistant_settings(&t).await.unwrap().provider,
                "ollama"
            );
            let saved = c
                .put_assistant_settings(
                    &t,
                    "ollama",
                    "modelo-remoto-ficticio",
                    Some("modelo-local-ficticio"),
                )
                .await
                .unwrap();
            assert_eq!(saved.local_model.as_deref(), Some("modelo-local-ficticio"));
            let av = c.get_assistant_availability(&t).await.unwrap();
            assert_eq!(av.missing, vec!["credential_not_delivered".to_string()]);
            assert_eq!(av.local.reachable, None);
            let probe = c.get_assistant_local_provider(&t).await.unwrap();
            assert!(probe.reachable);
            assert_eq!(probe.models[0].name, "modelo-local-ficticio");
        });

        let seen = server.requests();
        let routes: Vec<(&str, &str)> = seen
            .iter()
            .map(|r| (r.method.as_str(), r.target.as_str()))
            .collect();
        assert_eq!(
            routes,
            vec![
                ("PUT", "/v1/assistant/credential"),
                ("GET", "/v1/assistant/credential"),
                ("DELETE", "/v1/assistant/credential"),
                ("GET", "/v1/assistant/notice"),
                ("PUT", "/v1/assistant/notice-acceptance"),
                ("GET", "/v1/assistant/settings"),
                ("PUT", "/v1/assistant/settings"),
                ("GET", "/v1/assistant/availability"),
                ("GET", "/v1/assistant/local-provider"),
            ]
        );
        for r in &seen {
            assert_eq!(
                r.header("authorization"),
                Some(format!("Bearer {TOKEN}").as_str())
            );
            assert!(r.header("origin").is_none(), "o app nunca envia Origin");
        }
        assert_eq!(seen[0].json(), json!({"api_key": KEY}));
        assert_eq!(seen[4].json(), json!({"version": 1}));
        assert_eq!(
            seen[6].json(),
            json!({"provider": "ollama", "remote_model": "modelo-remoto-ficticio",
                   "local_model": "modelo-local-ficticio"})
        );
        assert!(seen[1].body.is_empty() && seen[2].body.is_empty());
    }

    #[test]
    fn settings_without_local_model_sends_null() {
        let server = TestServer::start(router);
        let c = server.client();
        run(async {
            c.put_assistant_settings(&token(), "anthropic", "modelo-remoto-ficticio", None)
                .await
                .unwrap();
        });
        assert_eq!(server.requests()[0].json()["local_model"], Value::Null);
    }

    #[test]
    fn status_401_and_503_and_422_map_to_portuguese_messages() {
        for (status, code, expected) in [
            (
                401,
                APP_TOKEN_INVALID,
                "O pedido não veio do app do artigo2md.",
            ),
            (
                503,
                ASSISTANT_NOT_CONFIGURED,
                "O assistente não está configurado nesta API.",
            ),
            (422, CREDENTIAL_INVALID, "A chave informada é inválida"),
        ] {
            // A mensagem da API é ignorada para estes três códigos.
            let server = TestServer::start(move |_| error_json(status, code, "texto da API"));
            let c = server.client();
            let err = run(c.put_assistant_credential(&token(), &Secret::new(KEY))).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiError);
            let info = err.api().unwrap();
            assert_eq!((info.status, info.code.as_str()), (status, code));
            assert!(info.message.starts_with(expected), "{}", info.message);
            assert_eq!(err.detail(), format!("status={status} code={code}"));
        }
    }

    #[test]
    fn other_errors_keep_the_inherited_classification() {
        let server = TestServer::start(|_| error_json(503, "database_unavailable", "Banco fora."));
        let err = run(server.client().get_assistant_notice(&token())).unwrap_err();
        let info = err.api().unwrap();
        assert_eq!(
            (info.status, info.code.as_str(), info.message.as_str()),
            (503, "database_unavailable", "Banco fora.")
        );

        // Corpo sem o envelope esperado: `apiError` genérico, sem inventar código.
        let server = TestServer::start(|_| Canned {
            status: 503,
            headers: vec![],
            body: b"fora do ar".to_vec(),
        });
        let err = run(server.client().get_assistant_notice(&token())).unwrap_err();
        assert_eq!(err.api().unwrap().code, "");
    }

    #[test]
    fn unexpected_body_or_missing_field_is_an_error_never_an_invented_value() {
        // Campo obrigatório ausente (inclusive os que aceitam null).
        let cases = [
            json!({"present": true, "suffix": "WXYZ"}),
            json!({"suffix": "WXYZ", "delivered_at": null}),
            json!([1, 2]),
        ];
        for body in cases {
            let server = TestServer::start(move |_| ok_json(200, body.clone()));
            let err = run(server.client().get_assistant_credential(&token())).unwrap_err();
            assert_eq!(err.code, ErrorCode::ApiUnavailable);
        }
        let server =
            TestServer::start(|_| ok_json(200, json!({"provider": "ollama", "remote_model": "x"})));
        assert!(run(server.client().get_assistant_settings(&token())).is_err());
        let server = TestServer::start(|_| {
            let mut v = availability_json();
            v.as_object_mut().unwrap().remove("local");
            ok_json(200, v)
        });
        assert!(run(server.client().get_assistant_availability(&token())).is_err());
        let server = TestServer::start(|_| ok_json(200, json!({"reachable": true})));
        assert!(run(server.client().get_assistant_local_provider(&token())).is_err());
        // Corpo que nem é JSON.
        let server = TestServer::start(|_| Canned {
            status: 200,
            headers: vec![],
            body: b"<html>".to_vec(),
        });
        assert!(run(server.client().get_assistant_notice(&token())).is_err());
    }

    #[test]
    fn extra_fields_are_ignored_and_null_credential_fields_are_accepted() {
        let server = TestServer::start(|_| {
            let mut v = credential_json(false);
            v["campo_novo"] = json!(1);
            ok_json(200, v)
        });
        let status = run(server.client().get_assistant_credential(&token())).unwrap();
        assert!(!status.present && status.suffix.is_none());
    }

    #[test]
    fn token_and_key_never_appear_in_errors_or_debug_output() {
        let server = TestServer::start(|_| error_json(401, APP_TOKEN_INVALID, "x"));
        let c = server.client();
        let err = run(c.put_assistant_credential(&token(), &Secret::new(KEY))).unwrap_err();
        let texts = [
            format!("{err:?}"),
            err.detail().to_string(),
            serde_json::to_string(&err).unwrap(),
            format!("{c:?}"),
        ];
        for text in texts {
            assert!(
                !text.contains(TOKEN) && !text.contains(KEY),
                "vazou: {text}"
            );
        }
    }

    #[test]
    fn unreachable_api_is_api_unavailable() {
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let c = ApiClient::new(port).unwrap();
        let err = run(c.get_assistant_availability(&token())).unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
    }
}
