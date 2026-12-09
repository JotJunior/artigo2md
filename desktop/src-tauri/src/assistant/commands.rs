//! Comandos Tauri do assistente (contracts/desktop-assistant.md "Comandos"; spec FR-004, FR-019..FR-021).
//!
//! A lógica fica em funções com o cofre (`KeyStore`), o cliente da API e o token injetados, para testar
//! sem Keychain real, sem janela e sem stack; os comandos `#[tauri::command]` só montam essas peças. Nenhuma
//! saída devolve a chave: só `present`, `suffix` e `delivered`.

use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;

use serde::Serialize;
use tauri::State;

use crate::api_client::assistant::assistant_not_configured_error;
use crate::api_client::ApiClient;
use crate::assistant::delivery::{self, DeliveryLog, KeyState};
use crate::assistant::guide::{self, GuideStep};
use crate::assistant::keychain::{key_status, remove_key, save_key, KeyStore};
use crate::assistant::ollama::{self, LocalModel, OllamaDiagnosis, OllamaState};
use crate::async_lock::AsyncLock;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::config::{
    api_port_and_token, ollama_port, ollama_port_editable, save_ollama_port, StackContext,
};
use crate::stack::runtime::RuntimeKind;
use crate::stack::secret::{Masker, Secret};
use crate::stack::InfraState;
use crate::state::AppState;

/// Regra do nome de modelo local (`contracts/assistant-http.md`: `^[A-Za-z0-9._:-]{1,128}$`).
pub fn is_valid_model_name(name: &str) -> bool {
    (1..=128).contains(&name.len())
        && name
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'_' | b':' | b'-'))
}

/// Cofre de produção: Keychain no macOS; em outro sistema o cofre fica indisponível (nunca texto claro).
pub fn system_store() -> Box<dyn KeyStore> {
    #[cfg(target_os = "macos")]
    {
        Box::new(crate::assistant::keychain::Keychain)
    }
    #[cfg(not(target_os = "macos"))]
    {
        Box::new(UnavailableStore)
    }
}

#[cfg(not(target_os = "macos"))]
struct UnavailableStore;

#[cfg(not(target_os = "macos"))]
impl KeyStore for UnavailableStore {
    fn store(&self, _key: &Secret) -> AppResult<()> {
        Err(AppError::new(
            ErrorCode::KeychainUnavailable,
            "sem Keychain neste sistema",
        ))
    }
    fn load(&self) -> AppResult<Option<Secret>> {
        Err(AppError::new(
            ErrorCode::KeychainUnavailable,
            "sem Keychain neste sistema",
        ))
    }
    fn remove(&self) -> AppResult<()> {
        Err(AppError::new(
            ErrorCode::KeychainUnavailable,
            "sem Keychain neste sistema",
        ))
    }
}

// ---- Chave ----

/// `assistant_key_save`. Sem token do app (`.env` ainda sem ele) a chave é guardada e a entrega fica pendente.
pub async fn key_save(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: Option<&Secret>,
    log: &dyn DeliveryLog,
    raw: &str,
) -> AppResult<KeyState> {
    match token {
        Some(token) => {
            delivery::save_and_deliver(store, api, token, &mut Masker::new(), log, raw).await
        }
        None => {
            let status = save_key(store, raw)?;
            Ok(KeyState {
                present: status.present,
                suffix: status.suffix,
                delivered: false,
            })
        }
    }
}

/// `assistant_key_remove`.
pub async fn key_remove(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: Option<&Secret>,
    log: &dyn DeliveryLog,
) -> AppResult<KeyState> {
    match token {
        Some(token) => delivery::remove_and_revoke(store, api, token, log).await,
        None => {
            remove_key(store)?;
            Ok(KeyState {
                present: false,
                suffix: None,
                delivered: false,
            })
        }
    }
}

/// `assistant_key_status`.
pub async fn key_state(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: Option<&Secret>,
) -> AppResult<KeyState> {
    match token {
        Some(token) => delivery::key_state(store, api, token).await,
        None => {
            let status = key_status(store)?;
            Ok(KeyState {
                present: status.present,
                suffix: status.suffix,
                delivered: false,
            })
        }
    }
}

// ---- Configurações ----

/// `{ provider, remote_model, local_model, notice_accepted }` de `assistant_settings_get`. `remote_model` é o campo
/// aditivo da tarefa 11.4: vem de `GET /v1/assistant/settings`, nunca de um valor fixo do app.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct SettingsView {
    pub provider: String,
    pub remote_model: String,
    pub local_model: Option<String>,
    pub notice_accepted: bool,
}

pub async fn settings_get(api: &ApiClient, token: Option<&Secret>) -> AppResult<SettingsView> {
    let token = token.ok_or_else(assistant_not_configured_error)?;
    let settings = api.get_assistant_settings(token).await?;
    let notice = api.get_assistant_notice(token).await?;
    Ok(SettingsView {
        provider: settings.provider,
        remote_model: settings.remote_model,
        local_model: settings.local_model,
        notice_accepted: notice.accepted,
    })
}

/// Serializa o "ler e regravar" de `PUT /v1/assistant/settings` (regrava `provider`, `remote_model` e `local_model` de
/// uma vez): `assistant_local_model_set` e `assistant_provider_set` passam por ela para não sobrescrever o campo um do
/// outro (research Decision 12 H4).
pub static SETTINGS_WRITE: AsyncLock = AsyncLock::new();

/// `{ local_model }` de `assistant_local_model_set`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct LocalModelChoice {
    pub local_model: String,
}

/// Lê as configurações atuais e grava só `local_model`. O nome segue a regra do contrato e precisa estar
/// na lista diagnosticada (`known`); fora dela é `invalidParams`, sem chamar a API.
pub async fn local_model_set(
    api: &ApiClient,
    token: Option<&Secret>,
    local_model: &str,
    known: &[LocalModel],
) -> AppResult<LocalModelChoice> {
    if !is_valid_model_name(local_model) {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "nome de modelo local inválido",
        ));
    }
    if !known.iter().any(|m| m.name == local_model) {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "modelo local fora da lista diagnosticada",
        ));
    }
    let token = token.ok_or_else(assistant_not_configured_error)?;
    let _writing = SETTINGS_WRITE.lock().await;
    let current = api.get_assistant_settings(token).await?;
    let saved = api
        .put_assistant_settings(
            token,
            &current.provider,
            &current.remote_model,
            Some(local_model),
        )
        .await?;
    Ok(LocalModelChoice {
        local_model: saved.local_model.unwrap_or_else(|| local_model.to_string()),
    })
}

// ---- Diagnóstico ----

/// `ollama_diagnose`: diagnóstico local (5 s) e, quando há token, a sonda do container. Falha da consulta à
/// stack não apaga o resultado local: só marca `stack_query_failed`.
pub async fn diagnose(
    port: u16,
    installed: Arc<dyn Fn() -> bool + Send + Sync>,
    runtime: Option<RuntimeKind>,
    api: &ApiClient,
    token: Option<&Secret>,
) -> OllamaDiagnosis {
    let mut stack_query_failed = false;
    let mut container_reachable = None;
    let mut diagnosis = ollama::diagnose(port, installed, runtime, None).await;
    if let Some(token) = token {
        match api.get_assistant_local_provider(token).await {
            Ok(probe) => container_reachable = Some(probe.reachable),
            Err(_) => stack_query_failed = true,
        }
    }
    diagnosis.container_reachable = container_reachable;
    diagnosis.stack_query_failed = stack_query_failed;
    diagnosis
}

/// Porta do Ollama para a interface (dec-047): a configurada, a padrão e se há `stack/.env` onde gravá-la.
/// Só a porta: o host é sempre `127.0.0.1` no Mac e nenhum comando aceita host ou endereço.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct OllamaPortView {
    pub port: u16,
    pub default_port: u16,
    /// `false` sem `stack/.env`: a porta fica no padrão e ainda não pode ser alterada.
    pub editable: bool,
}

pub fn ollama_port_view(stack: &StackContext) -> AppResult<OllamaPortView> {
    Ok(OllamaPortView {
        port: ollama_port(stack)?,
        default_port: ollama::OLLAMA_PORT,
        editable: ollama_port_editable(stack),
    })
}

/// `assistant_ollama_port_set`: valida (inteiro de 1 a 65535, senão `invalidParams`), grava só a linha
/// `ARTIGO2MD_OLLAMA_PORT` do `stack/.env` e devolve a porta salva. A API só lê a porta ao iniciar.
pub fn ollama_port_save(stack: &StackContext, port: i64) -> AppResult<OllamaPortView> {
    save_ollama_port(stack, port)?;
    ollama_port_view(stack)
}

/// `ollama_guide`: todos os passos, ou só os da situação quando o estado é informado.
pub fn guide_steps(
    state: Option<OllamaState>,
    container_reachable: Option<bool>,
) -> Vec<GuideStep> {
    match state {
        None => guide::all_steps().to_vec(),
        Some(state) => guide::steps_for(state, container_reachable)
            .into_iter()
            .cloned()
            .collect(),
    }
}

// ---- Entrega depois de cada /health ok ----

/// Só deduplica o registro de erro entre consultas seguidas: um problema que persiste (por exemplo Keychain
/// bloqueado) é registrado uma vez, não a cada `/health`.
static ERROR_REPORTED: AtomicBool = AtomicBool::new(false);

/// Reconciliação de uma consulta de `/health`. `sync` confere a presença e o sufixo na API a CADA `/health` ok
/// e só entrega, reentrega ou descarta quando há divergência (contracts/desktop-assistant.md "Reentrega"): um
/// reinício da API entre duas consultas, ou uma chave trocada por outro processo, é pego na consulta seguinte.
/// Devolve o erro a registrar: erro de transporte sempre; qualquer outro só na primeira vez em sequência.
pub(crate) async fn reconcile_after_health(
    healthy: bool,
    store: &dyn KeyStore,
    api: &ApiClient,
    token: &Secret,
    masker: &mut Masker,
    log: &dyn DeliveryLog,
    reported: &AtomicBool,
) -> Option<AppError> {
    if !healthy {
        reported.store(false, Ordering::SeqCst);
        return None;
    }
    match delivery::sync(store, api, token, masker, log).await {
        Ok(_) => {
            reported.store(false, Ordering::SeqCst);
            None
        }
        Err(e) if e.code == ErrorCode::ApiUnavailable => {
            reported.store(false, Ordering::SeqCst);
            Some(e)
        }
        Err(e) => (!reported.swap(true, Ordering::SeqCst)).then_some(e),
    }
}

/// Chamada por `check_api` depois de consultar `/health`: com a API no ar reconcilia o Keychain com a memória
/// da API (entrega, reentrega, descarte). Falha nunca derruba o comando.
pub async fn after_health_check(state: &AppState, stack: &StackContext, healthy: bool) {
    if !healthy {
        ERROR_REPORTED.store(false, Ordering::SeqCst);
        return;
    }
    let outcome = async {
        let (port, token) = api_port_and_token(stack)?;
        let Some(token) = token else {
            return Ok(None);
        };
        let api = ApiClient::new(port)?;
        let store = system_store();
        Ok::<_, AppError>(
            reconcile_after_health(
                healthy,
                store.as_ref(),
                &api,
                &token,
                &mut Masker::new(),
                &state.log,
                &ERROR_REPORTED,
            )
            .await,
        )
    }
    .await;
    match outcome {
        Ok(None) => {}
        Ok(Some(e)) | Err(e) => {
            let _ = state.logged::<()>(Err(e));
        }
    }
}

// ---- Comandos Tauri ----

fn access(stack: &StackContext) -> AppResult<(u16, ApiClient, Option<Secret>)> {
    let (port, token) = api_port_and_token(stack)?;
    Ok((port, ApiClient::new(port)?, token))
}

#[tauri::command]
pub async fn assistant_key_save(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    api_key: String,
) -> Result<KeyState, AppError> {
    let result = async {
        let (_, api, token) = access(&stack)?;
        let store = system_store();
        key_save(store.as_ref(), &api, token.as_ref(), &state.log, &api_key).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_key_remove(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<KeyState, AppError> {
    let result = async {
        let (_, api, token) = access(&stack)?;
        let store = system_store();
        key_remove(store.as_ref(), &api, token.as_ref(), &state.log).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_key_status(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<KeyState, AppError> {
    let result = async {
        let (_, api, token) = access(&stack)?;
        let store = system_store();
        key_state(store.as_ref(), &api, token.as_ref()).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn ollama_diagnose(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    infra: State<'_, InfraState>,
) -> Result<OllamaDiagnosis, AppError> {
    let (_, api, token) = state.logged(access(&stack))?;
    let runtime = infra.snapshot().and_then(|s| s.runtime.in_use);
    let port = state.logged(ollama_port(&stack))?;
    Ok(diagnose(
        port,
        ollama::system_installed(),
        runtime,
        &api,
        token.as_ref(),
    )
    .await)
}

#[tauri::command]
pub fn assistant_ollama_port_get(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<OllamaPortView, AppError> {
    state.logged(ollama_port_view(&stack))
}

#[tauri::command]
pub fn assistant_ollama_port_set(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    port: i64,
) -> Result<OllamaPortView, AppError> {
    state.logged(ollama_port_save(&stack, port))
}

#[tauri::command]
pub fn ollama_guide(
    state: Option<OllamaState>,
    container_reachable: Option<bool>,
) -> Vec<GuideStep> {
    guide_steps(state, container_reachable)
}

#[tauri::command]
pub async fn assistant_settings_get(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<SettingsView, AppError> {
    let result = async {
        let (_, api, token) = access(&stack)?;
        settings_get(&api, token.as_ref()).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_local_model_set(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    infra: State<'_, InfraState>,
    local_model: String,
) -> Result<LocalModelChoice, AppError> {
    let result = async {
        // O nome inválido é recusado antes de qualquer diagnóstico ou chamada.
        if !is_valid_model_name(&local_model) {
            return Err(AppError::new(
                ErrorCode::InvalidParams,
                "nome de modelo local inválido",
            ));
        }
        let (_, api, token) = access(&stack)?;
        let runtime = infra.snapshot().and_then(|s| s.runtime.in_use);
        let diagnosis = diagnose(
            ollama_port(&stack)?,
            ollama::system_installed(),
            runtime,
            &api,
            None,
        )
        .await;
        local_model_set(&api, token.as_ref(), &local_model, &diagnosis.models).await
    }
    .await;
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assistant::keychain::MemoryKeyStore;
    use crate::assistant::ollama::{StreamingSupport, ToolSupport};
    use crate::test_http::*;
    use serde_json::{json, Value};
    use std::sync::Mutex;

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const KEY: &str = "sk-ant-teste-ficticia-1234567890WXYZ";

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    #[derive(Default)]
    struct CaptureLog(Mutex<Vec<String>>);
    impl DeliveryLog for CaptureLog {
        fn event(&self, code: &str, detail: &str) {
            self.0.lock().unwrap().push(format!("{code} {detail}"));
        }
    }

    fn dead_api() -> ApiClient {
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        ApiClient::new(port).unwrap()
    }

    fn model(name: &str) -> LocalModel {
        LocalModel {
            name: name.to_string(),
            tools: ToolSupport::Unknown,
            streaming: StreamingSupport::Supported,
        }
    }

    fn settings_server(seen_put: Arc<Mutex<Option<Value>>>) -> TestServer {
        TestServer::start(
            move |req| match (req.method.as_str(), req.target.as_str()) {
                ("GET", "/v1/assistant/settings") => ok_json(
                    200,
                    json!({"provider": "anthropic", "remote_model": "modelo-remoto-ficticio", "local_model": null}),
                ),
                ("PUT", "/v1/assistant/settings") => {
                    *seen_put.lock().unwrap() = Some(req.json());
                    ok_json(200, req.json())
                }
                ("GET", "/v1/assistant/notice") => ok_json(
                    200,
                    json!({"version": 1, "leaves_machine": [], "stays_local": [], "accepted": true,
                       "accepted_at": "2026-01-01T00:00:00+00:00"}),
                ),
                _ => error_json(404, "not_found", "rota"),
            },
        )
    }

    #[test]
    fn model_name_rule_matches_the_contract() {
        for ok in ["a", "llama3.2:3b", "qwen_2-5:7B", &"a".repeat(128)] {
            assert!(is_valid_model_name(ok), "{ok}");
        }
        for bad in ["", "tem espaço", "a/b", "a;b", "açaí", &"a".repeat(129)] {
            assert!(!is_valid_model_name(bad), "{bad}");
        }
    }

    #[test]
    fn key_commands_succeed_with_a_fake_store_and_never_return_the_key() {
        let (store, log) = (MemoryKeyStore::new(), CaptureLog::default());
        let key_in_api = Arc::new(Mutex::new(None::<String>));
        let kc = Arc::clone(&key_in_api);
        let server = TestServer::start(move |req| {
            let status = |k: &Option<String>| match k {
                Some(k) => {
                    json!({"present": true, "suffix": &k[k.len() - 4..], "delivered_at": "2026-01-01T00:00:00+00:00"})
                }
                None => json!({"present": false, "suffix": null, "delivered_at": null}),
            };
            let mut guard = kc.lock().unwrap();
            match req.method.as_str() {
                "PUT" => *guard = req.json()["api_key"].as_str().map(str::to_string),
                "DELETE" => *guard = None,
                _ => {}
            }
            ok_json(200, status(&guard))
        });
        let api = server.client();
        run(async {
            let saved = key_save(&store, &api, Some(&token()), &log, KEY)
                .await
                .unwrap();
            assert_eq!(
                saved,
                KeyState {
                    present: true,
                    suffix: Some("WXYZ".into()),
                    delivered: true
                }
            );
            let status = key_state(&store, &api, Some(&token())).await.unwrap();
            assert_eq!(status, saved);
            let removed = key_remove(&store, &api, Some(&token()), &log)
                .await
                .unwrap();
            assert!(!removed.present && !removed.delivered);
            assert!(
                !key_state(&store, &api, Some(&token()))
                    .await
                    .unwrap()
                    .present
            );
        });
        let json = serde_json::to_string(&KeyState {
            present: true,
            suffix: Some("WXYZ".into()),
            delivered: true,
        })
        .unwrap();
        assert!(!json.contains(KEY));
        assert!(key_in_api.lock().unwrap().is_none());
    }

    const OTHER_KEY: &str = "sk-ant-outra-ficticia-9876543210ABCD";

    /// API simulada com a chave só em memória (como a real): trocar o conteúdo equivale a reiniciar a API
    /// (`None`) ou a outro processo ter entregado outra chave.
    fn credential_server(key_in_api: Arc<Mutex<Option<String>>>) -> TestServer {
        TestServer::start(move |req| {
            let mut guard = key_in_api.lock().unwrap();
            let status = |k: &Option<String>| match k {
                Some(k) => {
                    json!({"present": true, "suffix": &k[k.len() - 4..], "delivered_at": "2026-01-01T00:00:00+00:00"})
                }
                None => json!({"present": false, "suffix": null, "delivered_at": null}),
            };
            match (req.method.as_str(), req.target.as_str()) {
                ("PUT", "/v1/assistant/credential") => {
                    *guard = req.json()["api_key"].as_str().map(str::to_string);
                    ok_json(200, status(&guard))
                }
                ("DELETE", "/v1/assistant/credential") => {
                    *guard = None;
                    ok_json(200, status(&guard))
                }
                ("GET", "/v1/assistant/credential") => ok_json(200, status(&guard)),
                ("GET", "/v1/assistant/availability") => ok_json(
                    200,
                    json!({"provider": "anthropic", "state": "unavailable",
                           "missing": if guard.is_some() { json!([]) } else { json!(["credential_not_delivered"]) },
                           "message": "x",
                           "remote": {"credential_present": guard.is_some(), "notice_accepted": true},
                           "local": {"reachable": null, "model_present": null}}),
                ),
                _ => error_json(404, "not_found", "rota inesperada"),
            }
        })
    }

    async fn healthy_check(
        store: &MemoryKeyStore,
        api: &ApiClient,
        log: &CaptureLog,
        reported: &AtomicBool,
    ) -> Option<AppError> {
        reconcile_after_health(
            true,
            store,
            api,
            &token(),
            &mut Masker::new(),
            log,
            reported,
        )
        .await
    }

    #[test]
    fn api_restart_without_a_failed_health_is_redelivered_on_the_next_healthy_check() {
        let (store, log, reported) = (
            MemoryKeyStore::new(),
            CaptureLog::default(),
            AtomicBool::new(false),
        );
        store.store(&Secret::new(KEY)).unwrap();
        let key_in_api = Arc::new(Mutex::new(None::<String>));
        let server = credential_server(Arc::clone(&key_in_api));
        let api = server.client();
        run(async {
            // primeira consulta ok: a API ainda não tinha a chave
            assert!(healthy_check(&store, &api, &log, &reported).await.is_none());
            assert_eq!(key_in_api.lock().unwrap().as_deref(), Some(KEY));
            // reinício da API entre duas consultas: nenhum /health falho no meio
            *key_in_api.lock().unwrap() = None;
            assert!(healthy_check(&store, &api, &log, &reported).await.is_none());
            assert_eq!(
                key_in_api.lock().unwrap().as_deref(),
                Some(KEY),
                "a segunda consulta ok tem de reentregar a chave"
            );
        });
        let lines = log.0.lock().unwrap().clone();
        assert!(
            lines.iter().all(|l| !l.contains(KEY) && !l.contains(TOKEN)),
            "{lines:?}"
        );
    }

    #[test]
    fn suffix_swapped_mid_session_is_restored_on_the_next_healthy_check() {
        let (store, log, reported) = (
            MemoryKeyStore::new(),
            CaptureLog::default(),
            AtomicBool::new(false),
        );
        store.store(&Secret::new(KEY)).unwrap();
        let key_in_api = Arc::new(Mutex::new(None::<String>));
        let server = credential_server(Arc::clone(&key_in_api));
        let api = server.client();
        run(async {
            assert!(healthy_check(&store, &api, &log, &reported).await.is_none());
            *key_in_api.lock().unwrap() = Some(OTHER_KEY.to_string()); // outro processo trocou a chave da API
            assert!(healthy_check(&store, &api, &log, &reported).await.is_none());
            assert_eq!(key_in_api.lock().unwrap().as_deref(), Some(KEY));
        });
        let lines = log.0.lock().unwrap().clone();
        assert!(
            lines
                .iter()
                .any(|l| l.starts_with("assistantKeySuffixMismatch")),
            "{lines:?}"
        );
        assert!(
            lines
                .iter()
                .all(|l| !l.contains(KEY) && !l.contains(OTHER_KEY)),
            "{lines:?}"
        );
    }

    #[test]
    fn healthy_checks_in_sync_do_not_redeliver_or_log() {
        let (store, log, reported) = (
            MemoryKeyStore::new(),
            CaptureLog::default(),
            AtomicBool::new(false),
        );
        store.store(&Secret::new(KEY)).unwrap();
        let key_in_api = Arc::new(Mutex::new(Some(KEY.to_string())));
        let puts = Arc::new(Mutex::new(0usize));
        let (kc, pc) = (Arc::clone(&key_in_api), Arc::clone(&puts));
        let server = TestServer::start(move |req| {
            if req.method == "PUT" {
                *pc.lock().unwrap() += 1;
            }
            let guard = kc.lock().unwrap();
            match (req.method.as_str(), req.target.as_str()) {
                ("GET", "/v1/assistant/credential") => ok_json(
                    200,
                    json!({"present": true, "suffix": &guard.as_ref().unwrap()[guard.as_ref().unwrap().len() - 4..],
                           "delivered_at": "2026-01-01T00:00:00+00:00"}),
                ),
                ("GET", "/v1/assistant/availability") => ok_json(
                    200,
                    json!({"provider": "anthropic", "state": "available", "missing": [], "message": "x",
                           "remote": {"credential_present": true, "notice_accepted": true},
                           "local": {"reachable": null, "model_present": null}}),
                ),
                _ => error_json(404, "not_found", "rota inesperada"),
            }
        });
        let api = server.client();
        run(async {
            for _ in 0..3 {
                assert!(healthy_check(&store, &api, &log, &reported).await.is_none());
            }
        });
        assert_eq!(*puts.lock().unwrap(), 0, "sem divergência não há entrega");
        assert!(log.0.lock().unwrap().is_empty());
    }

    #[test]
    fn unhealthy_check_does_nothing_and_a_persistent_error_is_reported_only_once() {
        let (store, log, reported) = (
            MemoryKeyStore::new(),
            CaptureLog::default(),
            AtomicBool::new(false),
        );
        store.set_available(false); // Keychain bloqueado: erro que não é de transporte
        let server = credential_server(Arc::new(Mutex::new(None)));
        let api = server.client();
        run(async {
            let first = healthy_check(&store, &api, &log, &reported).await;
            assert_eq!(first.map(|e| e.code), Some(ErrorCode::KeychainUnavailable));
            assert!(
                healthy_check(&store, &api, &log, &reported).await.is_none(),
                "o mesmo problema não é registrado de novo a cada /health"
            );
            // API fora do ar reabre o registro; ao voltar, o erro é relatado outra vez
            assert!(reconcile_after_health(
                false,
                &store,
                &api,
                &token(),
                &mut Masker::new(),
                &log,
                &reported
            )
            .await
            .is_none());
            let again = healthy_check(&store, &api, &log, &reported).await;
            assert_eq!(again.map(|e| e.code), Some(ErrorCode::KeychainUnavailable));
        });
    }

    #[test]
    fn transport_error_after_a_healthy_check_is_reported_every_time() {
        let (store, log, reported) = (
            MemoryKeyStore::new(),
            CaptureLog::default(),
            AtomicBool::new(false),
        );
        store.store(&Secret::new(KEY)).unwrap();
        let api = dead_api();
        run(async {
            for _ in 0..2 {
                let e = healthy_check(&store, &api, &log, &reported).await;
                assert_eq!(e.map(|e| e.code), Some(ErrorCode::ApiUnavailable));
            }
        });
    }

    #[test]
    fn key_save_with_unavailable_keychain_fails_with_keychain_unavailable() {
        let (store, log) = (MemoryKeyStore::new(), CaptureLog::default());
        store.set_available(false);
        let server = TestServer::start(|_| error_json(500, "x", "nunca deveria ser chamado"));
        let api = server.client();
        run(async {
            for token in [Some(token()), None] {
                let err = key_save(&store, &api, token.as_ref(), &log, KEY)
                    .await
                    .unwrap_err();
                assert_eq!(err.code, ErrorCode::KeychainUnavailable);
                assert!(!err.detail().contains(KEY));
            }
        });
        assert!(server.requests().is_empty(), "nada é entregue sem o cofre");
    }

    #[test]
    fn key_commands_with_the_stack_down_keep_the_key_pending() {
        let (store, log) = (MemoryKeyStore::new(), CaptureLog::default());
        let api = dead_api();
        run(async {
            let saved = key_save(&store, &api, Some(&token()), &log, KEY)
                .await
                .unwrap();
            assert_eq!(
                saved,
                KeyState {
                    present: true,
                    suffix: Some("WXYZ".into()),
                    delivered: false
                }
            );
            // Sem token (stack/.env ainda sem ele): mesmo resultado, sem chamar a rede.
            let no_token = key_save(&store, &api, None, &log, KEY).await.unwrap();
            assert!(no_token.present && !no_token.delivered);
            assert!(key_state(&store, &api, None).await.unwrap().present);
            assert!(!key_remove(&store, &api, None, &log).await.unwrap().present);
            assert!(
                !key_state(&store, &api, Some(&token()))
                    .await
                    .unwrap()
                    .present
            );
        });
    }

    #[test]
    fn settings_get_combines_settings_and_notice() {
        let server = settings_server(Arc::default());
        let view = run(settings_get(&server.client(), Some(&token()))).unwrap();
        assert_eq!(
            view,
            SettingsView {
                provider: "anthropic".into(),
                remote_model: "modelo-remoto-ficticio".into(),
                local_model: None,
                notice_accepted: true
            }
        );
        assert_eq!(
            serde_json::to_value(&view).unwrap(),
            json!({"provider": "anthropic", "remote_model": "modelo-remoto-ficticio", "local_model": null, "notice_accepted": true})
        );
        // Sem token: erro de assistente não configurado, sem rede.
        let err = run(settings_get(&dead_api(), None)).unwrap_err();
        assert_eq!(err.api().unwrap().code, "assistant_not_configured");
    }

    #[test]
    fn local_model_set_writes_only_local_model_keeping_the_rest() {
        let put = Arc::new(Mutex::new(None));
        let server = settings_server(Arc::clone(&put));
        let choice = run(local_model_set(
            &server.client(),
            Some(&token()),
            "llama3.2:3b",
            &[model("llama3.2:3b"), model("outro:1b")],
        ))
        .unwrap();
        assert_eq!(
            choice,
            LocalModelChoice {
                local_model: "llama3.2:3b".into()
            }
        );
        assert_eq!(
            put.lock().unwrap().clone().unwrap(),
            json!({"provider": "anthropic", "remote_model": "modelo-remoto-ficticio", "local_model": "llama3.2:3b"})
        );
    }

    #[test]
    fn local_model_set_refuses_invalid_or_undiagnosed_names_without_calling_the_api() {
        let server = settings_server(Arc::default());
        let known = [model("llama3.2:3b")];
        for bad in ["", "com espaço", "a/b", &"x".repeat(129)] {
            let err = run(local_model_set(
                &server.client(),
                Some(&token()),
                bad,
                &known,
            ))
            .unwrap_err();
            assert_eq!(err.code, ErrorCode::InvalidParams, "{bad}");
        }
        let err = run(local_model_set(
            &server.client(),
            Some(&token()),
            "fora-da-lista:1b",
            &known,
        ))
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::InvalidParams);
        let err = run(local_model_set(
            &server.client(),
            Some(&token()),
            "llama3.2:3b",
            &[],
        ))
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::InvalidParams);
        assert!(server.requests().is_empty());
    }

    #[test]
    fn local_model_set_with_the_stack_down_reports_api_unavailable() {
        let err = run(local_model_set(
            &dead_api(),
            Some(&token()),
            "m:1b",
            &[model("m:1b")],
        ))
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::ApiUnavailable);
        let err = run(local_model_set(&dead_api(), None, "m:1b", &[model("m:1b")])).unwrap_err();
        assert_eq!(err.api().unwrap().code, "assistant_not_configured");
    }

    fn closed_port() -> u16 {
        std::net::TcpListener::bind("127.0.0.1:0")
            .unwrap()
            .local_addr()
            .unwrap()
            .port()
    }

    #[test]
    fn diagnose_adds_the_container_probe_and_survives_its_failure() {
        let installed: Arc<dyn Fn() -> bool + Send + Sync> = Arc::new(|| true);
        let ok = TestServer::start(|_| {
            ok_json(
                200,
                json!({"reachable": false, "version": null, "models": [], "checked_at": "2026-01-01T00:00:00+00:00"}),
            )
        });
        let d = run(diagnose(
            closed_port(),
            Arc::clone(&installed),
            Some(RuntimeKind::Colima),
            &ok.client(),
            Some(&token()),
        ));
        assert_eq!(d.state, OllamaState::InstalledStopped);
        assert_eq!(
            (d.container_reachable, d.stack_query_failed),
            (Some(false), false)
        );
        assert_eq!(d.runtime, Some(RuntimeKind::Colima));

        // Falha da consulta à stack: o resultado local fica, com o aviso próprio.
        let d = run(diagnose(
            closed_port(),
            Arc::clone(&installed),
            None,
            &dead_api(),
            Some(&token()),
        ));
        assert_eq!(d.state, OllamaState::InstalledStopped);
        assert_eq!((d.container_reachable, d.stack_query_failed), (None, true));

        // Sem token a stack nem é consultada.
        let d = run(diagnose(closed_port(), installed, None, &dead_api(), None));
        assert_eq!((d.container_reachable, d.stack_query_failed), (None, false));
    }

    // ---- Porta do Ollama (dec-047) ----

    fn port_fixture() -> (tempfile::TempDir, StackContext, std::path::PathBuf) {
        use crate::stack::instance_lock::InstanceGate;
        use crate::stack::instance_lock::{self, LockOutcome};
        let tmp = tempfile::tempdir().unwrap();
        let root = std::fs::canonicalize(tmp.path()).unwrap();
        let home = root.join("home");
        let repo = home.join("repo");
        std::fs::create_dir_all(repo.join("stack")).unwrap();
        let data = home.join("dados");
        std::fs::create_dir(&data).unwrap();
        let lock = match instance_lock::acquire(&root.join("appdata")).unwrap() {
            LockOutcome::Acquired(l) => l,
            LockOutcome::Busy => panic!("lock ocupado"),
        };
        let ctx = StackContext::new(
            root.join("config"),
            home,
            InstanceGate::new(LockOutcome::Acquired(lock)),
        );
        crate::stack::config::apply_picked_repo(&ctx, Some(&repo)).unwrap();
        let env = repo.join("stack/.env");
        std::fs::write(
            &env,
            format!(
                "ARTIGO2MD_DATA_DIR={}\nARTIGO2MD_POSTGRES_PORT=5432\nARTIGO2MD_RABBITMQ_PORT=5672\n\
                 ARTIGO2MD_API_PORT=8778\nPOSTGRES_USER=artigo2md\nPOSTGRES_PASSWORD=pg-Segredo-Muito-Longo-123\n\
                 POSTGRES_DB=artigo2md\nRABBITMQ_DEFAULT_USER=artigo2md\n\
                 RABBITMQ_DEFAULT_PASS=mq-Segredo-Muito-Longo-456\n",
                data.display()
            ),
        )
        .unwrap();
        (tmp, ctx, env)
    }

    #[test]
    fn the_port_view_and_save_use_only_a_port_validated_on_the_app_side() {
        let (_tmp, ctx, env) = port_fixture();
        let view = ollama_port_view(&ctx).unwrap();
        assert_eq!(
            view,
            OllamaPortView {
                port: 11434,
                default_port: 11434,
                editable: true
            }
        );
        assert_eq!(ollama_port_save(&ctx, 12345).unwrap().port, 12345);
        assert!(std::fs::read_to_string(&env)
            .unwrap()
            .ends_with("ARTIGO2MD_OLLAMA_PORT=12345\n"));
        let before = std::fs::read_to_string(&env).unwrap();
        for bad in [0_i64, -5, 65536, 1_000_000] {
            assert_eq!(
                ollama_port_save(&ctx, bad).unwrap_err().code,
                ErrorCode::InvalidParams,
                "{bad}"
            );
        }
        assert_eq!(std::fs::read_to_string(&env).unwrap(), before);
        let json = serde_json::to_value(ollama_port_view(&ctx).unwrap()).unwrap();
        assert_eq!(
            json,
            json!({"port": 12345, "default_port": 11434, "editable": true})
        );
    }

    #[test]
    fn the_diagnosis_follows_the_port_the_user_saved_and_hints_to_check_it_when_stopped() {
        let (_tmp, ctx, _env) = port_fixture();
        let ollama_up = TestServer::start(|req| match req.target.as_str() {
            "/api/version" => ok_json(200, json!({"version": "0.0.0-teste"})),
            "/api/tags" => ok_json(200, json!({"models": []})),
            _ => error_json(404, "x", "y"),
        });
        let installed: Arc<dyn Fn() -> bool + Send + Sync> = Arc::new(|| true);
        // Porta salva = a do servidor: em execução, sem modelos.
        ollama_port_save(&ctx, i64::from(ollama_up.port)).unwrap();
        let port = ollama_port(&ctx).unwrap();
        let d = run(diagnose(
            port,
            Arc::clone(&installed),
            None,
            &dead_api(),
            None,
        ));
        assert_eq!(
            (d.state, d.port),
            (OllamaState::RunningNoModels, ollama_up.port)
        );
        // Porta salva diferente da do servidor (sem resposta): instalado e parado, com a dica da porta.
        let closed = closed_port();
        ollama_port_save(&ctx, i64::from(closed)).unwrap();
        let port = ollama_port(&ctx).unwrap();
        let before = ollama_up.requests().len();
        let d = run(diagnose(port, installed, None, &dead_api(), None));
        assert_eq!((d.state, d.port), (OllamaState::InstalledStopped, closed));
        assert_eq!(
            ollama_up.requests().len(),
            before,
            "outra porta foi consultada"
        );
        let ids: Vec<&str> = guide_steps(Some(d.state), d.container_reachable)
            .iter()
            .map(|s| s.id)
            .collect();
        assert!(ids.contains(&"check_port"));
    }

    #[test]
    fn no_command_accepts_a_host_or_address_for_the_ollama() {
        // dec-047: o host é sempre 127.0.0.1; os comandos da porta só recebem a porta.
        let source = include_str!("commands.rs");
        let production = source.split("#[cfg(test)]").next().unwrap();
        let start = production
            .find("pub fn assistant_ollama_port_set(")
            .unwrap();
        let signature = &production[start..production[start..].find(") ->").unwrap() + start];
        for forbidden in ["host", "url", "address", "endereco", "addr"] {
            assert!(
                !signature.to_lowercase().contains(forbidden),
                "assinatura aceita {forbidden}"
            );
        }
        assert!(signature.contains("port: i64"));
        let get_start = production
            .find("pub fn assistant_ollama_port_get(")
            .unwrap();
        let get_sig =
            &production[get_start..production[get_start..].find(") ->").unwrap() + get_start];
        assert!(!get_sig.contains("port:"));
    }

    #[test]
    fn guide_command_returns_all_steps_or_the_ones_for_the_state() {
        assert_eq!(guide_steps(None, None).len(), guide::all_steps().len());
        let ids: Vec<&str> = guide_steps(Some(OllamaState::InstalledStopped), None)
            .iter()
            .map(|s| s.id)
            .collect();
        assert_eq!(ids, ["start", "check_port", "get_model"]);
        assert!(guide_steps(Some(OllamaState::Ready), Some(true)).is_empty());
    }

    #[test]
    fn registered_assistant_commands_are_exactly_the_contract_list() {
        let lib =
            std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap();
        let mut registered: Vec<&str> = lib
            .lines()
            .filter_map(|l| l.trim().strip_prefix("assistant::commands::"))
            .map(|l| l.trim_end_matches(','))
            .collect();
        registered.sort_unstable();
        // contracts/desktop-assistant.md "Comandos": nada além destes, e nenhum devolve a chave.
        assert_eq!(
            registered,
            [
                "assistant_key_remove",
                "assistant_key_save",
                "assistant_key_status",
                "assistant_local_model_set",
                "assistant_ollama_port_get",
                "assistant_ollama_port_set",
                "assistant_settings_get",
                "ollama_diagnose",
                "ollama_guide",
            ]
        );
    }

    #[test]
    fn the_state_enum_arrives_from_the_interface_in_snake_case() {
        let parsed: OllamaState = serde_json::from_value(json!("installed_stopped")).unwrap();
        assert_eq!(parsed, OllamaState::InstalledStopped);
    }
}
