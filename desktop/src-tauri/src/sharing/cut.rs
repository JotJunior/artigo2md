//! Corte de todo acesso externo (`sharing_cut_all`, contracts/tauri-commands.md "Corte"; FR-014 a FR-017, SC-003;
//! research D8): desliga o túnel E revoga todos os tokens ativos, as duas partes independentes e em paralelo (a
//! falha de uma nunca impede a outra). O resultado traz cada parte separadamente e `complete` só é verdadeiro
//! quando as duas deram certo (`alreadyOff` conta como certo). As contagens `revokedTokens` e
//! `cancelledGenerations` vêm só da resposta da API de revogar todos (`null` se a revogação falhou, nunca
//! estimadas). Nada aqui liga o túnel nem a infraestrutura (FR-017).

use std::future::Future;

use serde::Serialize;
use serde_json::Value;

use crate::api_client::gateway::RevokeAllResult;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::lifecycle::LifecycleOutcome;
use crate::stack::ops;

/// Resultado da parte "desligar o túnel" (data-model `CutResult.tunnel`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum TunnelCut {
    Stopped,
    AlreadyOff,
    Failed,
    Busy,
}

/// Resultado da parte "revogar os tokens" (data-model `CutResult.tokens`).
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum TokensCut {
    Revoked,
    Failed,
}

/// A parte do túnel: o resultado e, quando falhou, o comando manual de desligar (research D5).
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TunnelPart {
    pub cut: TunnelCut,
    pub manual_command: Option<String>,
}

impl TunnelPart {
    fn failed(manual_command: Option<String>) -> Self {
        Self {
            cut: TunnelCut::Failed,
            manual_command,
        }
    }
}

/// A parte dos tokens: contagens só da resposta da API.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct TokensPart {
    pub cut: TokensCut,
    pub revoked_tokens: Option<i64>,
    pub cancelled_generations: Option<i64>,
    pub error_code: Option<String>,
}

/// `CutResult` (data-model), em camelCase no IPC.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct CutResult {
    pub tunnel: TunnelCut,
    pub tunnel_manual_command: Option<String>,
    pub tokens: TokensCut,
    pub revoked_tokens: Option<i64>,
    pub cancelled_generations: Option<i64>,
    pub tokens_error_code: Option<String>,
    pub complete: bool,
    pub nothing_to_cut: bool,
}

/// A confirmação precisa ser exatamente `true`; qualquer outro valor é `confirmationRequired` e nada é feito.
pub fn require_confirmed(confirmed: Option<&Value>) -> AppResult<()> {
    ops::require_confirmed(confirmed)
}

/// Traduz o desligar do túnel. Gate ocupado (outra operação ou outra instância) é `busy`, sem comando
/// manual (FR-033, exceção do corte); qualquer outra falha é `failed` com o comando manual, quando existe.
pub fn tunnel_part(
    result: AppResult<LifecycleOutcome>,
    manual_command: impl FnOnce() -> Option<String>,
) -> TunnelPart {
    match result {
        Ok(outcome) if outcome.already_in_state => TunnelPart {
            cut: TunnelCut::AlreadyOff,
            manual_command: None,
        },
        Ok(_) => TunnelPart {
            cut: TunnelCut::Stopped,
            manual_command: None,
        },
        Err(e)
            if matches!(
                e.code,
                ErrorCode::OperationInProgress | ErrorCode::AnotherInstance
            ) =>
        {
            TunnelPart {
                cut: TunnelCut::Busy,
                manual_command: None,
            }
        }
        Err(_) => TunnelPart::failed(manual_command()),
    }
}

/// Código de erro da falha: o da API quando ela respondeu com um, senão o código local.
fn error_code_of(error: &AppError) -> String {
    match error.api() {
        Some(info) if !info.code.is_empty() => info.code.clone(),
        _ => error.code.as_str().to_string(),
    }
}

/// Traduz a resposta de `revoke-all`: as contagens são as da API; falha deixa as duas `null`.
pub fn tokens_part(result: AppResult<RevokeAllResult>) -> TokensPart {
    match result {
        Ok(done) => TokensPart {
            cut: TokensCut::Revoked,
            revoked_tokens: Some(done.revoked_tokens),
            cancelled_generations: Some(done.cancelled_generations),
            error_code: None,
        },
        Err(e) => TokensPart {
            cut: TokensCut::Failed,
            revoked_tokens: None,
            cancelled_generations: None,
            error_code: Some(error_code_of(&e)),
        },
    }
}

/// Junta as duas partes. `complete` exige as duas certas; `nothingToCut` (FR-016) é "túnel já desligado e
/// nenhum token revogado agora".
pub fn assemble(tunnel: TunnelPart, tokens: TokensPart) -> CutResult {
    let tunnel_ok = matches!(tunnel.cut, TunnelCut::Stopped | TunnelCut::AlreadyOff);
    let complete = tunnel_ok && tokens.cut == TokensCut::Revoked;
    let nothing_to_cut = tunnel.cut == TunnelCut::AlreadyOff && tokens.revoked_tokens == Some(0);
    CutResult {
        tunnel: tunnel.cut,
        tunnel_manual_command: tunnel.manual_command,
        tokens: tokens.cut,
        revoked_tokens: tokens.revoked_tokens,
        cancelled_generations: tokens.cancelled_generations,
        tokens_error_code: tokens.error_code,
        complete,
        nothing_to_cut,
    }
}

/// Executa as duas partes sem uma depender da outra: o túnel numa thread de trabalho bloqueante e a revogação
/// na tarefa corrente, ao mesmo tempo. Uma thread do túnel que cai (pânico) é falha do túnel, nunca impede o
/// resultado da revogação.
pub async fn cut_all_with<T, R>(tunnel: T, revoke: R) -> CutResult
where
    T: FnOnce() -> TunnelPart + Send + 'static,
    R: Future<Output = AppResult<RevokeAllResult>>,
{
    let handle = tauri::async_runtime::spawn_blocking(tunnel);
    let tokens = tokens_part(revoke.await);
    let tunnel = handle.await.unwrap_or_else(|_| TunnelPart::failed(None));
    assemble(tunnel, tokens)
}

#[cfg(test)]
mod tests {
    use std::sync::atomic::{AtomicUsize, Ordering};
    use std::sync::Arc;
    use std::time::{Duration, Instant};

    use serde_json::{json, Value};

    use super::*;
    use crate::api_client::gateway::RevokeAllResult;
    use crate::error::{AppError, AppResult, ErrorCode};
    use crate::stack::lifecycle::LifecycleOutcome;
    use crate::stack::secret::Secret;
    use crate::test_http::*;

    const APP_TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const MANUAL: &str = "docker compose ... stop cloudflared";

    fn stopped() -> AppResult<LifecycleOutcome> {
        Ok(LifecycleOutcome {
            already_in_state: false,
        })
    }

    fn already_off() -> AppResult<LifecycleOutcome> {
        Ok(LifecycleOutcome {
            already_in_state: true,
        })
    }

    fn revoke_server(revoked: i64, cancelled: i64) -> TestServer {
        TestServer::start(
            move |req| match (req.method.as_str(), req.target.as_str()) {
                ("POST", "/v1/gateway/tokens/revoke-all") => ok_json(
                    200,
                    json!({"revoked_tokens": revoked, "cancelled_generations": cancelled}),
                ),
                _ => error_json(404, "not_found", "x"),
            },
        )
    }

    async fn cut(tunnel: AppResult<LifecycleOutcome>, server: &TestServer) -> CutResult {
        let client = server.client();
        let token = Secret::new(APP_TOKEN);
        cut_all_with(
            move || tunnel_part(tunnel, || Some(MANUAL.to_string())),
            async move { client.revoke_all_gateway_tokens(&token).await },
        )
        .await
    }

    fn err(code: ErrorCode) -> AppResult<LifecycleOutcome> {
        Err(AppError::new(code, "teste"))
    }

    #[test]
    fn everything_ok_stops_the_tunnel_and_reports_the_counts_from_the_api_only() {
        let server = revoke_server(7, 2);
        let r = run(cut(stopped(), &server));
        assert_eq!(r.tunnel, TunnelCut::Stopped);
        assert_eq!(r.tunnel_manual_command, None);
        assert_eq!(r.tokens, TokensCut::Revoked);
        assert_eq!(
            (r.revoked_tokens, r.cancelled_generations),
            (Some(7), Some(2))
        );
        assert_eq!(r.tokens_error_code, None);
        assert!(r.complete);
        assert!(!r.nothing_to_cut);
    }

    #[test]
    fn api_down_with_docker_ok_cuts_the_tunnel_and_reports_the_token_failure() {
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        let client = crate::api_client::ApiClient::new(port).unwrap();
        let token = Secret::new(APP_TOKEN);
        let r = run(cut_all_with(
            move || tunnel_part(stopped(), || Some(MANUAL.to_string())),
            async move { client.revoke_all_gateway_tokens(&token).await },
        ));
        assert_eq!(r.tunnel, TunnelCut::Stopped);
        assert_eq!(r.tokens, TokensCut::Failed);
        assert_eq!(r.tokens_error_code.as_deref(), Some("apiUnavailable"));
        // Nunca estimado: sem resposta da API, as contagens são nulas (não zero).
        assert_eq!((r.revoked_tokens, r.cancelled_generations), (None, None));
        assert!(!r.complete && !r.nothing_to_cut);
    }

    #[test]
    fn docker_unavailable_with_api_ok_revokes_and_gives_the_manual_command() {
        let server = revoke_server(3, 0);
        let r = run(cut(err(ErrorCode::DockerNotReady), &server));
        assert_eq!(r.tunnel, TunnelCut::Failed);
        assert_eq!(r.tunnel_manual_command.as_deref(), Some(MANUAL));
        assert_eq!(r.tokens, TokensCut::Revoked);
        assert_eq!(
            (r.revoked_tokens, r.cancelled_generations),
            (Some(3), Some(0))
        );
        assert!(!r.complete);
        // Qualquer outra falha do desligar também é `failed` com o comando manual.
        for code in [ErrorCode::TunnelStopFailed, ErrorCode::RepoInvalid] {
            let r = run(cut(err(code), &server));
            assert_eq!(r.tunnel, TunnelCut::Failed, "{code:?}");
            assert_eq!(r.tunnel_manual_command.as_deref(), Some(MANUAL));
        }
    }

    #[test]
    fn nothing_on_and_no_tokens_is_a_success_that_says_so_and_is_idempotent() {
        let server = revoke_server(0, 0);
        for _ in 0..2 {
            let r = run(cut(already_off(), &server));
            assert_eq!(r.tunnel, TunnelCut::AlreadyOff);
            assert_eq!(r.tokens, TokensCut::Revoked);
            assert_eq!(r.revoked_tokens, Some(0));
            assert!(r.complete);
            assert!(r.nothing_to_cut);
        }
        // Túnel já desligado mas com tokens revogados agora: completo, porém havia o que cortar.
        let server = revoke_server(2, 0);
        let r = run(cut(already_off(), &server));
        assert!(r.complete && !r.nothing_to_cut);
    }

    #[test]
    fn a_busy_gate_reports_busy_without_a_manual_command_and_still_revokes() {
        for code in [ErrorCode::OperationInProgress, ErrorCode::AnotherInstance] {
            let server = revoke_server(4, 1);
            let r = run(cut(err(code), &server));
            assert_eq!(r.tunnel, TunnelCut::Busy, "{code:?}");
            assert_eq!(r.tunnel_manual_command, None);
            assert_eq!(r.tokens, TokensCut::Revoked);
            assert_eq!(
                (r.revoked_tokens, r.cancelled_generations),
                (Some(4), Some(1))
            );
            assert!(!r.complete);
            let posts: Vec<_> = server
                .requests()
                .into_iter()
                .filter(|q| q.method == "POST" && q.target.ends_with("/revoke-all"))
                .collect();
            assert_eq!(posts.len(), 1, "a revogação é tentada assim mesmo");
        }
    }

    #[test]
    fn both_parts_failing_is_reported_without_a_total_success() {
        let server = TestServer::start(|_| error_json(401, "app_token_invalid", "x"));
        let r = run(cut(err(ErrorCode::DockerNotReady), &server));
        assert_eq!((r.tunnel, r.tokens), (TunnelCut::Failed, TokensCut::Failed));
        assert_eq!(r.tokens_error_code.as_deref(), Some("app_token_invalid"));
        assert!(!r.complete && !r.nothing_to_cut);
        // Corpo da API sem código: o código local `apiError` identifica a falha.
        let server = TestServer::start(|_| Canned {
            status: 500,
            headers: vec![],
            body: b"x".to_vec(),
        });
        let r = run(cut(stopped(), &server));
        assert_eq!(r.tokens_error_code.as_deref(), Some("apiError"));
    }

    #[test]
    fn a_panicking_tunnel_part_is_a_failure_and_the_tokens_are_still_revoked() {
        let server = revoke_server(1, 0);
        let client = server.client();
        let token = Secret::new(APP_TOKEN);
        let r = run(cut_all_with(
            || -> TunnelPart { panic!("falha simulada") },
            async move { client.revoke_all_gateway_tokens(&token).await },
        ));
        assert_eq!(r.tunnel, TunnelCut::Failed);
        assert_eq!(r.tokens, TokensCut::Revoked);
        assert!(!r.complete);
    }

    #[test]
    fn the_two_parts_run_in_parallel_not_one_after_the_other() {
        let server = TestServer::start(|_| {
            std::thread::sleep(Duration::from_millis(400));
            ok_json(
                200,
                json!({"revoked_tokens": 1, "cancelled_generations": 0}),
            )
        });
        let client = server.client();
        let token = Secret::new(APP_TOKEN);
        let started = Instant::now();
        let r = run(cut_all_with(
            || {
                std::thread::sleep(Duration::from_millis(400));
                tunnel_part(stopped(), || None)
            },
            async move { client.revoke_all_gateway_tokens(&token).await },
        ));
        let elapsed = started.elapsed();
        assert!(r.complete);
        assert!(elapsed < Duration::from_millis(780), "{elapsed:?}");
    }

    #[test]
    fn the_cut_measures_far_under_the_ten_second_goal_with_the_fake_server() {
        // SC-003: meta de 10 s com a infraestrutura saudável. Medição com servidor falso, registrada na tarefa 4.3.5
        // para a conferência real do cenário 5 do quickstart.
        let server = revoke_server(5, 1);
        let started = Instant::now();
        let r = run(cut(stopped(), &server));
        let elapsed = started.elapsed();
        eprintln!("corte com servidor falso: {} ms", elapsed.as_millis());
        assert!(r.complete);
        assert!(elapsed < Duration::from_secs(10), "{elapsed:?}");
    }

    #[test]
    fn nothing_is_turned_on_again_by_the_cut() {
        // FR-017: só desliga e revoga. Uma única chamada ao túnel (o desligar) e um único pedido à API (revoke-all).
        let calls = Arc::new(AtomicUsize::new(0));
        let counter = Arc::clone(&calls);
        let server = revoke_server(1, 0);
        let client = server.client();
        let token = Secret::new(APP_TOKEN);
        let r = run(cut_all_with(
            move || {
                counter.fetch_add(1, Ordering::SeqCst);
                tunnel_part(stopped(), || None)
            },
            async move { client.revoke_all_gateway_tokens(&token).await },
        ));
        assert!(r.complete);
        assert_eq!(calls.load(Ordering::SeqCst), 1);
        let seen = server.requests();
        assert_eq!(seen.len(), 1);
        assert_eq!(
            (seen[0].method.as_str(), seen[0].target.as_str()),
            ("POST", "/v1/gateway/tokens/revoke-all")
        );
        // O código de produção do corte não referencia nenhum caminho de ligar.
        let source = include_str!("cut.rs");
        let (production, _) = source.split_once("#[cfg(test)]").unwrap();
        for word in ["start_tunnel", "tunnel_start", "StartTunnel", "start_stack"] {
            assert!(!production.contains(word), "{word}");
        }
    }

    #[test]
    fn only_a_literal_true_confirms_the_cut() {
        assert!(require_confirmed(Some(&json!(true))).is_ok());
        for bad in [
            None,
            Some(&json!(false)),
            Some(&json!("true")),
            Some(&json!(1)),
            Some(&Value::Null),
        ] {
            assert_eq!(
                require_confirmed(bad).unwrap_err().code,
                ErrorCode::ConfirmationRequired
            );
        }
    }

    #[test]
    fn the_result_serializes_in_camel_case_with_the_data_model_fields() {
        let server = revoke_server(2, 1);
        let r = run(cut(stopped(), &server));
        let v = serde_json::to_value(&r).unwrap();
        let mut keys: Vec<&str> = v.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort_unstable();
        assert_eq!(
            keys,
            [
                "cancelledGenerations",
                "complete",
                "nothingToCut",
                "revokedTokens",
                "tokens",
                "tokensErrorCode",
                "tunnel",
                "tunnelManualCommand",
            ]
        );
        assert_eq!(v["tunnel"], "stopped");
        assert_eq!(v["tokens"], "revoked");
        assert_eq!(v["revokedTokens"], 2);
        for (cut, text) in [
            (TunnelCut::AlreadyOff, "alreadyOff"),
            (TunnelCut::Failed, "failed"),
            (TunnelCut::Busy, "busy"),
        ] {
            assert_eq!(serde_json::to_value(cut).unwrap(), text);
        }
        assert_eq!(serde_json::to_value(TokensCut::Failed).unwrap(), "failed");
    }

    #[test]
    fn the_api_revoke_all_result_keeps_its_two_counts_untouched() {
        // Espelho do contrato: os valores são repassados sem conversão.
        let parsed: RevokeAllResult =
            serde_json::from_value(json!({"revoked_tokens": 9, "cancelled_generations": 4}))
                .unwrap();
        let part = tokens_part(Ok(parsed));
        assert_eq!(
            (part.revoked_tokens, part.cancelled_generations),
            (Some(9), Some(4))
        );
    }
}
