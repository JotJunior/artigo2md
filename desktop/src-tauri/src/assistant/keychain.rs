//! Cofre da chave da Anthropic no Keychain do macOS (spec FR-003, FR-004, FR-027; research D5, S17, S18).
//!
//! `KeyStore` é a fronteira: a implementação real usa `security-framework` (serviço `artigo2md`, conta
//! `anthropic-api-key`); os testes usam `MemoryKeyStore`, nunca o Keychain do usuário. Keychain
//! indisponível ou bloqueado vira `keychainUnavailable` e a chave nunca vai para outro lugar.

use std::sync::Mutex;

use serde::Serialize;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::secret::{Masker, Secret};

/// Serviço e conta do item no Keychain (research D5).
pub const KEYCHAIN_SERVICE: &str = "artigo2md";
pub const KEYCHAIN_ACCOUNT: &str = "anthropic-api-key";

/// Tamanho máximo da chave em bytes (`llm/credentials.py` e `credential_invalid` do contrato HTTP).
pub const MAX_KEY_BYTES: usize = 512;

/// Quantidade de caracteres finais exibidos como `suffix` (contracts/assistant-http.md: "4 últimos").
const SUFFIX_LEN: usize = 4;

/// Fronteira com o cofre. Implementações nunca registram nem formatam a chave.
pub trait KeyStore: Send + Sync {
    /// Grava (ou substitui) a chave. Falha do cofre vira `keychainUnavailable`.
    fn store(&self, key: &Secret) -> AppResult<()>;
    /// Lê a chave; `None` quando não há item.
    fn load(&self) -> AppResult<Option<Secret>>;
    /// Remove a chave; idempotente (sem item não é erro).
    fn remove(&self) -> AppResult<()>;
}

/// Estado da chave devolvido à interface: nunca o valor, só presença e os últimos caracteres.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct KeyStatus {
    pub present: bool,
    pub suffix: Option<String>,
}

impl KeyStatus {
    pub fn absent() -> Self {
        Self {
            present: false,
            suffix: None,
        }
    }
}

fn unavailable(detail: &str) -> AppError {
    // O texto técnico traz só o código do Keychain; a interface recebe `detail: null`.
    AppError::new(ErrorCode::KeychainUnavailable, detail)
}

/// Remove espaços e quebras de linha das pontas e recusa chave vazia (data-model KeychainEntry).
pub fn normalize_key(raw: &str) -> AppResult<Secret> {
    let trimmed = raw.trim();
    if trimmed.is_empty() {
        return Err(AppError::new(ErrorCode::InvalidParams, "chave vazia"));
    }
    // Mesmas regras de `PUT /v1/assistant/credential` (`credential_invalid`): a chave não chega ao
    // Keychain para depois a API a recusar.
    if trimmed.len() > MAX_KEY_BYTES || trimmed.chars().any(char::is_control) {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "chave longa demais ou com caractere de controle",
        ));
    }
    Ok(Secret::new(trimmed))
}

/// Últimos caracteres da chave (por caractere, não por byte).
pub fn suffix_of(key: &Secret) -> String {
    let chars: Vec<char> = key.expose().chars().collect();
    let start = chars.len().saturating_sub(SUFFIX_LEN);
    chars[start..].iter().collect()
}

/// Registra a chave no `Masker` antes de qualquer chamada HTTP (contracts/desktop-assistant.md).
pub fn register_for_masking(masker: &mut Masker, key: &Secret) {
    masker.register(key);
}

/// Guarda a chave normalizada e devolve o estado. A chave não sai deste módulo.
pub fn save_key(store: &dyn KeyStore, raw: &str) -> AppResult<KeyStatus> {
    let key = normalize_key(raw)?;
    store.store(&key)?;
    Ok(KeyStatus {
        present: true,
        suffix: Some(suffix_of(&key)),
    })
}

/// Remove a chave do cofre.
pub fn remove_key(store: &dyn KeyStore) -> AppResult<KeyStatus> {
    store.remove()?;
    Ok(KeyStatus::absent())
}

/// Consulta presença e sufixo sem expor o valor.
pub fn key_status(store: &dyn KeyStore) -> AppResult<KeyStatus> {
    Ok(match store.load()? {
        Some(key) => KeyStatus {
            present: true,
            suffix: Some(suffix_of(&key)),
        },
        None => KeyStatus::absent(),
    })
}

/// Implementação em memória, para testes: sem Keychain real. `set_available(false)` simula o
/// Keychain bloqueado ou indisponível.
#[derive(Default)]
pub struct MemoryKeyStore {
    inner: Mutex<MemoryState>,
}

#[derive(Default)]
struct MemoryState {
    key: Option<Secret>,
    unavailable: bool,
}

impl MemoryKeyStore {
    pub fn new() -> Self {
        Self::default()
    }

    pub fn set_available(&self, available: bool) {
        self.inner.lock().unwrap().unavailable = !available;
    }

    fn state(&self) -> AppResult<std::sync::MutexGuard<'_, MemoryState>> {
        let guard = self.inner.lock().unwrap();
        if guard.unavailable {
            return Err(unavailable("keychain simulado indisponível"));
        }
        Ok(guard)
    }
}

impl KeyStore for MemoryKeyStore {
    fn store(&self, key: &Secret) -> AppResult<()> {
        self.state()?.key = Some(key.clone());
        Ok(())
    }

    fn load(&self) -> AppResult<Option<Secret>> {
        Ok(self.state()?.key.clone())
    }

    fn remove(&self) -> AppResult<()> {
        self.state()?.key = None;
        Ok(())
    }
}

/// Keychain real do macOS (funções de senha genérica, S18).
#[cfg(target_os = "macos")]
pub struct Keychain;

#[cfg(target_os = "macos")]
impl Keychain {
    /// `errSecItemNotFound` (security-framework-sys): não há item.
    const ITEM_NOT_FOUND: i32 = -25300;

    fn map_error(error: security_framework::base::Error) -> AppError {
        unavailable(&format!("keychain: código {}", error.code()))
    }
}

#[cfg(target_os = "macos")]
impl KeyStore for Keychain {
    fn store(&self, key: &Secret) -> AppResult<()> {
        security_framework::passwords::set_generic_password(
            KEYCHAIN_SERVICE,
            KEYCHAIN_ACCOUNT,
            key.expose().as_bytes(),
        )
        .map_err(Self::map_error)
    }

    fn load(&self) -> AppResult<Option<Secret>> {
        use security_framework::passwords::{generic_password, PasswordOptions};
        match generic_password(PasswordOptions::new_generic_password(
            KEYCHAIN_SERVICE,
            KEYCHAIN_ACCOUNT,
        )) {
            Ok(bytes) => {
                let text = String::from_utf8(bytes)
                    .map_err(|_| unavailable("keychain: item com conteúdo inválido"))?;
                Ok(Some(Secret::new(text)))
            }
            Err(e) if e.code() == Self::ITEM_NOT_FOUND => Ok(None),
            Err(e) => Err(Self::map_error(e)),
        }
    }

    fn remove(&self) -> AppResult<()> {
        match security_framework::passwords::delete_generic_password(
            KEYCHAIN_SERVICE,
            KEYCHAIN_ACCOUNT,
        ) {
            Ok(()) => Ok(()),
            Err(e) if e.code() == Self::ITEM_NOT_FOUND => Ok(()),
            Err(e) => Err(Self::map_error(e)),
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    const KEY: &str = "sk-ant-teste-ficticia-1234567890WXYZ";

    #[test]
    fn normalize_trims_and_rejects_empty() {
        let key = normalize_key(&format!("  {KEY}\n")).unwrap();
        assert_eq!(key.expose(), KEY);
        for blank in ["", "   ", "\n\t"] {
            match normalize_key(blank) {
                Err(err) => assert_eq!(err.code, ErrorCode::InvalidParams),
                Ok(_) => panic!("chave vazia aceita"),
            }
        }
    }

    #[test]
    fn oversized_or_control_character_keys_are_refused_before_the_keychain() {
        let store = MemoryKeyStore::new();
        let long = "k".repeat(MAX_KEY_BYTES + 1);
        for bad in [long.as_str(), "abc\u{0}def", "abc\tdef", "abc\ndef"] {
            let err = save_key(&store, bad).unwrap_err();
            assert_eq!(err.code, ErrorCode::InvalidParams);
        }
        assert!(store.load().unwrap().is_none());
        assert!(save_key(&store, &"k".repeat(MAX_KEY_BYTES)).is_ok());
    }

    #[test]
    fn save_replace_status_and_remove() {
        let store = MemoryKeyStore::new();
        assert_eq!(key_status(&store).unwrap(), KeyStatus::absent());

        let status = save_key(&store, KEY).unwrap();
        assert_eq!(
            status,
            KeyStatus {
                present: true,
                suffix: Some("WXYZ".to_string())
            }
        );
        assert_eq!(key_status(&store).unwrap(), status);

        // Substituir: o sufixo acompanha a chave nova.
        let replaced = save_key(&store, "outra-chave-ficticia-ABCD").unwrap();
        assert_eq!(replaced.suffix.as_deref(), Some("ABCD"));
        assert_eq!(key_status(&store).unwrap(), replaced);
        assert_eq!(
            store.load().unwrap().unwrap().expose(),
            "outra-chave-ficticia-ABCD"
        );

        assert_eq!(remove_key(&store).unwrap(), KeyStatus::absent());
        assert_eq!(key_status(&store).unwrap(), KeyStatus::absent());
        // Idempotente.
        assert_eq!(remove_key(&store).unwrap(), KeyStatus::absent());
    }

    #[test]
    fn short_key_suffix_is_the_whole_key() {
        assert_eq!(suffix_of(&Secret::new("ab")), "ab");
        assert_eq!(suffix_of(&Secret::new("ação-ñ")), "ão-ñ");
    }

    #[test]
    fn empty_key_is_never_stored() {
        let store = MemoryKeyStore::new();
        assert!(save_key(&store, "  ").is_err());
        assert!(store.load().unwrap().is_none());
    }

    #[test]
    fn unavailable_keychain_reports_keychain_unavailable_and_stores_nothing() {
        let store = MemoryKeyStore::new();
        store.set_available(false);
        for result in [
            save_key(&store, KEY).map(|_| ()),
            remove_key(&store).map(|_| ()),
            key_status(&store).map(|_| ()),
        ] {
            let err = result.unwrap_err();
            assert_eq!(err.code, ErrorCode::KeychainUnavailable);
        }
        // Voltando a ficar disponível, nada foi gravado antes.
        store.set_available(true);
        assert_eq!(key_status(&store).unwrap(), KeyStatus::absent());
    }

    #[test]
    fn key_never_appears_in_error_status_or_serialization() {
        let store = MemoryKeyStore::new();
        store.set_available(false);
        let err = save_key(&store, KEY).unwrap_err();
        let mut texts = vec![
            format!("{err}"),
            format!("{err:?}"),
            serde_json::to_string(&err).unwrap(),
        ];
        store.set_available(true);
        let status = save_key(&store, KEY).unwrap();
        texts.push(format!("{status:?}"));
        texts.push(serde_json::to_string(&status).unwrap());
        for text in texts {
            assert!(!text.contains(KEY), "vazou em: {text}");
        }
    }

    #[test]
    fn registered_key_is_masked_in_output() {
        let mut masker = Masker::new();
        let key = normalize_key(KEY).unwrap();
        register_for_masking(&mut masker, &key);
        let line = masker.mask(&format!("falha ao enviar x-api-key={KEY}"));
        assert!(!line.as_str().contains(KEY));
    }

    /// Teste do Keychain real: só com `ARTIGO2MD_KEYCHAIN=1` (manual - operador). Usa um item
    /// de serviço próprio, nunca o da chave do usuário, e o remove ao final.
    #[cfg(target_os = "macos")]
    #[test]
    fn real_keychain_roundtrip() {
        if std::env::var("ARTIGO2MD_KEYCHAIN").as_deref() != Ok("1") {
            return;
        }
        use security_framework::passwords::{
            delete_generic_password, generic_password, set_generic_password, PasswordOptions,
        };
        let service = "artigo2md-test";
        let account = "anthropic-api-key-test";
        set_generic_password(service, account, b"valor-ficticio-de-teste").unwrap();
        let got =
            generic_password(PasswordOptions::new_generic_password(service, account)).unwrap();
        assert_eq!(got, b"valor-ficticio-de-teste");
        delete_generic_password(service, account).unwrap();
        let again = generic_password(PasswordOptions::new_generic_password(service, account));
        assert!(again.is_err());
    }
}
