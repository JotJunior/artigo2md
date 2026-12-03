//! Entrega e reentrega da chave do Keychain à API da stack (spec FR-028, US2-6, US2-7; research D6;
//! plan SEC-01; contracts/desktop-assistant.md "Reentrega").
//!
//! A chave viaja só por `PUT /v1/assistant/credential` em loopback: nunca por argumento de linha de
//! comando, ambiente persistido ou arquivo. O Keychain é a fonte; a memória da API é um espelho que
//! se reconcilia a cada `/health` `ok` (`sync`) e a cada mudança (guardar, substituir, remover).
//! Os eventos vão para o log do app só com texto fixo: nunca a chave, o token nem o sufixo.

use crate::api_client::ApiClient;
use crate::api_types::CredentialStatus;
use crate::assistant::keychain::{
    normalize_key, register_for_masking, remove_key, save_key, suffix_of, KeyStatus, KeyStore,
};
use crate::error::{AppResult, ErrorCode};
use crate::log::Logger;
use crate::stack::secret::{Masked, Masker, Secret};

/// Código de `missing` de `GET /v1/assistant/availability` que pede nova entrega.
pub const CREDENTIAL_NOT_DELIVERED: &str = "credential_not_delivered";

/// Destino dos eventos de entrega. Recebe só textos fixos, sem valores.
pub trait DeliveryLog: Send + Sync {
    fn event(&self, code: &str, detail: &str);
}

impl DeliveryLog for Logger {
    fn event(&self, code: &str, detail: &str) {
        self.error(code, &Masked::non_secret(detail));
    }
}

/// Estado da chave visto pela interface: presença e sufixo no Keychain e se a API já a tem.
#[derive(Debug, Clone, PartialEq, Eq, serde::Serialize)]
pub struct KeyState {
    pub present: bool,
    pub suffix: Option<String>,
    pub delivered: bool,
}

/// Por que a chave foi entregue de novo.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum RedeliveryReason {
    /// A API não tinha a chave (reinício da API ou stack recém-subida).
    NotDelivered,
    /// A API tinha outra chave: trocada por outro processo (SEC-01).
    SuffixMismatch,
    /// `availability` apontou `credential_not_delivered` com a chave no Keychain.
    ReportedMissing,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SyncOutcome {
    /// Keychain e API já concordam (ou não há chave em nenhum dos dois).
    InSync,
    Delivered(RedeliveryReason),
    /// Sem chave no Keychain e com chave na API: a API foi esvaziada.
    Revoked,
}

fn is_pending(err: &crate::error::AppError) -> bool {
    // Só a API fora do ar deixa a entrega pendente; outro erro (por exemplo 401) é mostrado.
    err.code == ErrorCode::ApiUnavailable
}

/// Entrega a chave. Sem efeito colateral no Keychain.
async fn put_key(
    api: &ApiClient,
    token: &Secret,
    key: &Secret,
    masker: &mut Masker,
) -> AppResult<CredentialStatus> {
    // Registrada no `Masker` antes de qualquer chamada HTTP (contracts/desktop-assistant.md).
    register_for_masking(masker, key);
    api.put_assistant_credential(token, key).await
}

/// `assistant_key_save`: guarda no Keychain e tenta entregar. Com a stack fora do ar a chave fica
/// guardada e `delivered` volta `false` (a entrega acontece na próxima subida, via `sync`).
pub async fn save_and_deliver(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: &Secret,
    masker: &mut Masker,
    log: &dyn DeliveryLog,
    raw: &str,
) -> AppResult<KeyState> {
    let key = normalize_key(raw)?;
    register_for_masking(masker, &key);
    let KeyStatus { suffix, .. } = save_key(store, raw)?;
    match put_key(api, token, &key, masker).await {
        Ok(_) => {
            log.event(
                "assistantKeyDelivered",
                "chave entregue à API depois de guardar",
            );
            Ok(KeyState {
                present: true,
                suffix,
                delivered: true,
            })
        }
        Err(e) if is_pending(&e) => {
            log.event(
                "assistantKeyDeliveryPending",
                "chave guardada; API fora do ar, entrega na próxima subida",
            );
            Ok(KeyState {
                present: true,
                suffix,
                delivered: false,
            })
        }
        Err(e) => Err(e),
    }
}

/// `assistant_key_remove`: apaga do Keychain e esvazia a API. Com a API fora do ar a remoção local
/// vale (a memória da API some com ela; um `sync` posterior ainda revoga o que sobrar).
pub async fn remove_and_revoke(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: &Secret,
    log: &dyn DeliveryLog,
) -> AppResult<KeyState> {
    remove_key(store)?;
    match api.delete_assistant_credential(token).await {
        Ok(_) => log.event("assistantKeyRemoved", "chave removida do Keychain e da API"),
        Err(e) if is_pending(&e) => log.event(
            "assistantKeyRemovalPending",
            "chave removida do Keychain; API fora do ar",
        ),
        Err(e) => return Err(e),
    }
    Ok(KeyState {
        present: false,
        suffix: None,
        delivered: false,
    })
}

/// `assistant_key_status`: Keychain e API. API fora do ar não é erro: `delivered: false`.
pub async fn key_state(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: &Secret,
) -> AppResult<KeyState> {
    let key = store.load()?;
    let suffix = key.as_ref().map(suffix_of);
    let delivered = match (&key, api.get_assistant_credential(token).await) {
        (Some(_), Ok(remote)) => remote.present && remote.suffix == suffix,
        (_, Err(e)) if is_pending(&e) => false,
        (_, Err(e)) => return Err(e),
        (None, Ok(_)) => false,
    };
    Ok(KeyState {
        present: key.is_some(),
        suffix,
        delivered,
    })
}

/// Reconciliação depois de cada `/health` `ok`: entrega quando a API não tem a chave, quando o
/// sufixo diverge ou quando `availability` pede; revoga quando o Keychain está vazio e a API não.
pub async fn sync(
    store: &dyn KeyStore,
    api: &ApiClient,
    token: &Secret,
    masker: &mut Masker,
    log: &dyn DeliveryLog,
) -> AppResult<SyncOutcome> {
    let key = store.load()?;
    let remote = api.get_assistant_credential(token).await?;
    let Some(key) = key else {
        if remote.present {
            api.delete_assistant_credential(token).await?;
            log.event(
                "assistantKeyRevoked",
                "API tinha chave sem chave no Keychain; chave descartada da API",
            );
            return Ok(SyncOutcome::Revoked);
        }
        return Ok(SyncOutcome::InSync);
    };

    let reason = if !remote.present {
        Some(RedeliveryReason::NotDelivered)
    } else if remote.suffix.as_deref() != Some(suffix_of(&key).as_str()) {
        Some(RedeliveryReason::SuffixMismatch)
    } else {
        let availability = api.get_assistant_availability(token).await?;
        availability
            .missing
            .iter()
            .any(|code| code == CREDENTIAL_NOT_DELIVERED)
            .then_some(RedeliveryReason::ReportedMissing)
    };
    let Some(reason) = reason else {
        return Ok(SyncOutcome::InSync);
    };
    put_key(api, token, &key, masker).await?;
    let (code, detail) = match reason {
        RedeliveryReason::NotDelivered => (
            "assistantKeyRedelivered",
            "chave reentregue: a API não a tinha",
        ),
        RedeliveryReason::SuffixMismatch => (
            "assistantKeySuffixMismatch",
            "chave reentregue: a API tinha uma chave diferente da do Keychain",
        ),
        RedeliveryReason::ReportedMissing => (
            "assistantKeyRedelivered",
            "chave reentregue: a disponibilidade apontou chave não entregue",
        ),
    };
    log.event(code, detail);
    Ok(SyncOutcome::Delivered(reason))
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::assistant::keychain::MemoryKeyStore;
    use crate::test_http::*;
    use serde_json::{json, Value};
    use std::sync::{Arc, Mutex};

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const KEY: &str = "sk-ant-teste-ficticia-1234567890WXYZ";
    const OTHER_KEY: &str = "sk-ant-outra-ficticia-9876543210ABCD";

    /// API simulada com a chave só em memória (como a real): `reset` equivale a reiniciar a API.
    #[derive(Clone, Default)]
    struct FakeApi {
        key: Arc<Mutex<Option<String>>>,
        report_missing: Arc<Mutex<bool>>,
    }

    impl FakeApi {
        fn set(&self, key: Option<&str>) {
            *self.key.lock().unwrap() = key.map(str::to_string);
        }
        fn get(&self) -> Option<String> {
            self.key.lock().unwrap().clone()
        }
        fn credential(&self) -> Value {
            match self.get() {
                Some(k) => {
                    let chars: Vec<char> = k.chars().collect();
                    let suffix: String = chars[chars.len() - 4..].iter().collect();
                    json!({"present": true, "suffix": suffix, "delivered_at": "2026-01-01T00:00:00+00:00"})
                }
                None => json!({"present": false, "suffix": null, "delivered_at": null}),
            }
        }
        fn server(&self) -> TestServer {
            let fake = self.clone();
            TestServer::start(
                move |req| match (req.method.as_str(), req.target.as_str()) {
                    ("PUT", "/v1/assistant/credential") => {
                        let key = req.json()["api_key"].as_str().unwrap().to_string();
                        fake.set(Some(&key));
                        ok_json(200, fake.credential())
                    }
                    ("DELETE", "/v1/assistant/credential") => {
                        fake.set(None);
                        ok_json(200, fake.credential())
                    }
                    ("GET", "/v1/assistant/credential") => ok_json(200, fake.credential()),
                    ("GET", "/v1/assistant/availability") => {
                        let missing =
                            if *fake.report_missing.lock().unwrap() || fake.get().is_none() {
                                json!([CREDENTIAL_NOT_DELIVERED])
                            } else {
                                json!([])
                            };
                        ok_json(
                            200,
                            json!({"provider": "anthropic", "state": "unavailable", "missing": missing,
                                   "message": "x",
                                   "remote": {"credential_present": fake.get().is_some(), "notice_accepted": true},
                                   "local": {"reachable": null, "model_present": null}}),
                        )
                    }
                    _ => error_json(404, "not_found", "rota inesperada"),
                },
            )
        }
    }

    #[derive(Default)]
    struct CaptureLog(Mutex<Vec<String>>);
    impl DeliveryLog for CaptureLog {
        fn event(&self, code: &str, detail: &str) {
            self.0.lock().unwrap().push(format!("{code} {detail}"));
        }
    }
    impl CaptureLog {
        fn lines(&self) -> Vec<String> {
            self.0.lock().unwrap().clone()
        }
        fn codes(&self) -> Vec<String> {
            self.lines()
                .iter()
                .map(|l| l.split(' ').next().unwrap().to_string())
                .collect()
        }
    }

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    fn dead_api() -> ApiClient {
        let port = {
            let l = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            l.local_addr().unwrap().port()
        };
        ApiClient::new(port).unwrap()
    }

    fn assert_no_secret(texts: &[String]) {
        for text in texts {
            for secret in [KEY, OTHER_KEY, TOKEN] {
                assert!(!text.contains(secret), "vazou: {text}");
            }
        }
    }

    #[test]
    fn save_delivers_replaces_and_remove_revokes() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();

        run(async {
            let saved = save_and_deliver(
                &store,
                &api,
                &token(),
                &mut masker,
                &log,
                &format!(" {KEY}\n"),
            )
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
            assert_eq!(fake.get().as_deref(), Some(KEY));

            // Troca: a API passa a ter a chave nova.
            let replaced = save_and_deliver(&store, &api, &token(), &mut masker, &log, OTHER_KEY)
                .await
                .unwrap();
            assert_eq!(replaced.suffix.as_deref(), Some("ABCD"));
            assert_eq!(fake.get().as_deref(), Some(OTHER_KEY));
            assert_eq!(
                key_state(&store, &api, &token()).await.unwrap(),
                KeyState {
                    present: true,
                    suffix: Some("ABCD".into()),
                    delivered: true
                }
            );

            let removed = remove_and_revoke(&store, &api, &token(), &log)
                .await
                .unwrap();
            assert_eq!(
                removed,
                KeyState {
                    present: false,
                    suffix: None,
                    delivered: false
                }
            );
            assert!(fake.get().is_none());
            assert!(store.load().unwrap().is_none());
        });

        // A chave só viajou no corpo do PUT: nunca na URL nem em cabeçalho.
        for r in server.requests() {
            assert!(!r.target.contains(KEY) && !r.target.contains(OTHER_KEY));
            assert!(r
                .headers
                .iter()
                .all(|(_, v)| !v.contains(KEY) && !v.contains(OTHER_KEY)));
        }
        assert_eq!(
            log.codes(),
            vec![
                "assistantKeyDelivered",
                "assistantKeyDelivered",
                "assistantKeyRemoved"
            ]
        );
        assert_no_secret(&log.lines());
    }

    #[test]
    fn redelivers_after_the_api_restarts() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        run(async {
            save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap();
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::InSync
            );

            fake.set(None); // a API reiniciou e perdeu a memória
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::Delivered(RedeliveryReason::NotDelivered)
            );
            assert_eq!(fake.get().as_deref(), Some(KEY));
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::InSync
            );
        });
        assert!(log.codes().contains(&"assistantKeyRedelivered".to_string()));
        assert_no_secret(&log.lines());
    }

    #[test]
    fn redelivers_when_the_suffix_diverges() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        run(async {
            save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap();
            fake.set(Some(OTHER_KEY)); // outro processo trocou a chave da API
            assert!(
                !key_state(&store, &api, &token()).await.unwrap().delivered,
                "sufixo diferente não conta como entregue"
            );
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::Delivered(RedeliveryReason::SuffixMismatch)
            );
            assert_eq!(fake.get().as_deref(), Some(KEY));
        });
        assert!(log
            .codes()
            .contains(&"assistantKeySuffixMismatch".to_string()));
        assert_no_secret(&log.lines());
    }

    #[test]
    fn redelivers_when_availability_reports_the_key_as_not_delivered() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        run(async {
            save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap();
            *fake.report_missing.lock().unwrap() = true;
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::Delivered(RedeliveryReason::ReportedMissing)
            );
        });
        assert_no_secret(&log.lines());
    }

    #[test]
    fn revokes_a_key_left_in_the_api_when_the_keychain_is_empty() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        fake.set(Some(OTHER_KEY));
        run(async {
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::Revoked
            );
            assert!(fake.get().is_none());
            // Nada a fazer quando os dois estão vazios.
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::InSync
            );
        });
        assert!(log.codes().contains(&"assistantKeyRevoked".to_string()));
        assert_no_secret(&log.lines());
    }

    #[test]
    fn stack_down_keeps_the_key_and_leaves_delivery_pending() {
        let (store, log) = (MemoryKeyStore::new(), CaptureLog::default());
        let api = dead_api();
        let mut masker = Masker::new();
        run(async {
            let saved = save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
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
            assert_eq!(store.load().unwrap().unwrap().expose(), KEY);
            assert_eq!(
                key_state(&store, &api, &token()).await.unwrap(),
                KeyState {
                    present: true,
                    suffix: Some("WXYZ".into()),
                    delivered: false
                }
            );
            // Remover com a stack fora do ar vale no Keychain.
            let removed = remove_and_revoke(&store, &api, &token(), &log)
                .await
                .unwrap();
            assert!(!removed.present);
            assert!(store.load().unwrap().is_none());
            // `sync` só roda depois do `/health`: com a API fora do ar devolve o erro, sem inventar estado.
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap_err()
                    .code,
                ErrorCode::ApiUnavailable
            );
        });
        assert_eq!(
            log.codes(),
            vec!["assistantKeyDeliveryPending", "assistantKeyRemovalPending"]
        );
        assert_no_secret(&log.lines());
    }

    #[test]
    fn pending_delivery_happens_on_the_next_start() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let mut masker = Masker::new();
        run(async {
            save_and_deliver(&store, &dead_api(), &token(), &mut masker, &log, KEY)
                .await
                .unwrap();
            let server = fake.server(); // a stack subiu
            let api = server.client();
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap(),
                SyncOutcome::Delivered(RedeliveryReason::NotDelivered)
            );
            assert_eq!(fake.get().as_deref(), Some(KEY));
        });
    }

    #[test]
    fn unavailable_keychain_stores_and_delivers_nothing() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        store.set_available(false);
        run(async {
            let err = save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap_err();
            assert_eq!(err.code, ErrorCode::KeychainUnavailable);
            assert_eq!(
                sync(&store, &api, &token(), &mut masker, &log)
                    .await
                    .unwrap_err()
                    .code,
                ErrorCode::KeychainUnavailable
            );
        });
        assert!(fake.get().is_none());
        assert!(server.requests().iter().all(|r| r.method != "PUT"));
    }

    #[test]
    fn api_errors_other_than_unreachable_are_not_swallowed_and_never_leak() {
        let store = MemoryKeyStore::new();
        let log = CaptureLog::default();
        let server = TestServer::start(|_| error_json(401, "app_token_invalid", "x"));
        let api = server.client();
        let mut masker = Masker::new();
        run(async {
            let err = save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap_err();
            assert_eq!(err.api().unwrap().code, "app_token_invalid");
            assert_no_secret(&[format!("{err:?}"), err.detail().to_string()]);
        });
    }

    #[test]
    fn masker_receives_the_key_before_any_http_call() {
        let (fake, store, log) = (
            FakeApi::default(),
            MemoryKeyStore::new(),
            CaptureLog::default(),
        );
        let server = fake.server();
        let api = server.client();
        let mut masker = Masker::new();
        run(async {
            save_and_deliver(&store, &api, &token(), &mut masker, &log, KEY)
                .await
                .unwrap();
        });
        let masked = masker.mask(&format!("falha com {KEY}"));
        assert!(!masked.as_str().contains(KEY));
    }
}
