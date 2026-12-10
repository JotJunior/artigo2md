//! `sharing-settings.json`: configurações do compartilhamento externo (spec FR-008, FR-013(b);
//! research D7; data-model.md `SharingSettings`).
//!
//! Arquivo próprio em `app_config_dir`, no mesmo padrão de `stack/stack_settings.rs`: `camelCase`,
//! `deny_unknown_fields` com `#[serde(default)]` nos campos, `schemaVersion`, escrita atômica
//! (temporário na mesma pasta + rename, modo `0600`) e um `Mutex` para todas as gravações.
//! O arquivo guarda só a política de saída e o endereço público informado; nunca um token.
//! Arquivo ausente, ilegível ou inválido volta aos padrões (o `reset` avisa quem chamou, que registra
//! o aviso no log do app). O endereço público é só texto: nenhuma verificação de rede (FR-008).

use std::fs::{self, File, OpenOptions};
use std::io::{self, Write};
use std::os::unix::fs::OpenOptionsExt;
use std::path::{Path, PathBuf};
use std::sync::{Mutex, MutexGuard};

use serde::{Deserialize, Serialize};

use crate::error::{AppError, AppResult, ErrorCode};
use crate::stack::instance_lock::ensure_private_dir;

pub const FILE_NAME: &str = "sharing-settings.json";
const TEMP_NAME: &str = "sharing-settings.json.tmp";
pub const SCHEMA_VERSION: u32 = 1;

/// Tamanho máximo do endereço público, em caracteres (`[PROPOSTA]` do data-model, a validar).
pub const PUBLIC_ADDRESS_MAX_CHARS: usize = 2048;

/// O que fazer ao fechar o app com o túnel ligado (FR-013(b)); padrão `ask`.
#[derive(Debug, Clone, Copy, Default, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase")]
pub enum ExitPolicy {
    #[default]
    Ask,
    StopAndExit,
    ExitWithoutStopping,
}

fn default_schema_version() -> u32 {
    SCHEMA_VERSION
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct SharingSettings {
    #[serde(default = "default_schema_version")]
    pub schema_version: u32,
    #[serde(default)]
    pub exit_policy: ExitPolicy,
    /// Endereço informado pelo usuário, guardado como texto; nunca verificado nem aberto.
    #[serde(default)]
    pub public_address: Option<String>,
}

impl Default for SharingSettings {
    fn default() -> Self {
        Self {
            schema_version: SCHEMA_VERSION,
            exit_policy: ExitPolicy::Ask,
            public_address: None,
        }
    }
}

/// `publicAddress` válido: 1 a 2048 caracteres, nenhum de controle. Só confere o texto; não resolve,
/// não abre e não consulta a rede (FR-008).
pub fn is_valid_public_address(address: &str) -> bool {
    let count = address.chars().count();
    (1..=PUBLIC_ADDRESS_MAX_CHARS).contains(&count) && !address.chars().any(char::is_control)
}

impl SharingSettings {
    pub fn is_valid(&self) -> bool {
        self.schema_version == SCHEMA_VERSION
            && self
                .public_address
                .as_deref()
                .is_none_or(is_valid_public_address)
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LoadOutcome {
    pub settings: SharingSettings,
    /// `true` quando o arquivo existia mas estava ilegível ou inválido (aviso no registro do app).
    pub reset: bool,
}

pub struct SharingSettingsStore {
    dir: PathBuf,
    lock: Mutex<()>,
}

impl SharingSettingsStore {
    pub fn new(dir: PathBuf) -> Self {
        Self {
            dir,
            lock: Mutex::new(()),
        }
    }

    fn guard(&self) -> MutexGuard<'_, ()> {
        self.lock
            .lock()
            .unwrap_or_else(|poisoned| poisoned.into_inner())
    }

    fn file(&self) -> PathBuf {
        self.dir.join(FILE_NAME)
    }

    fn load_unlocked(&self) -> LoadOutcome {
        let reset = || LoadOutcome {
            settings: SharingSettings::default(),
            reset: true,
        };
        let bytes = match fs::read(self.file()) {
            Ok(b) => b,
            Err(e) if e.kind() == io::ErrorKind::NotFound => {
                return LoadOutcome {
                    settings: SharingSettings::default(),
                    reset: false,
                }
            }
            Err(_) => return reset(),
        };
        match serde_json::from_slice::<SharingSettings>(&bytes) {
            Ok(s) if s.is_valid() => LoadOutcome {
                settings: s,
                reset: false,
            },
            _ => reset(),
        }
    }

    /// Lê as configurações: ausente → padrões sem aviso; ilegível/inválido → padrões com `reset`.
    /// O arquivo inválido não é sobrescrito até a próxima gravação.
    pub fn load(&self) -> LoadOutcome {
        let _g = self.guard();
        self.load_unlocked()
    }

    /// `sharing_settings_save`: valida o JSON recebido da interface (campos desconhecidos recusados)
    /// e grava. Falha com `invalidSettings` sem tocar no arquivo.
    pub fn save_from_ui(&self, value: &serde_json::Value) -> AppResult<SharingSettings> {
        let incoming: SharingSettings = serde_json::from_value(value.clone()).map_err(|e| {
            AppError::new(ErrorCode::InvalidSettings, format!("esquema inválido: {e}"))
        })?;
        self.save(incoming)
    }

    /// Grava um valor já tipado, depois de validar as regras de `SharingSettings`.
    pub fn save(&self, settings: SharingSettings) -> AppResult<SharingSettings> {
        if !settings.is_valid() {
            return Err(AppError::new(
                ErrorCode::InvalidSettings,
                "valor fora das regras de SharingSettings",
            ));
        }
        let _g = self.guard();
        write_atomic(&self.dir, &settings)?;
        Ok(settings)
    }
}

/// Escrita atômica com modo `0600`: temporário na mesma pasta + `fsync` + rename.
fn write_atomic(dir: &Path, settings: &SharingSettings) -> AppResult<()> {
    ensure_private_dir(dir)?;
    let json = serde_json::to_vec_pretty(settings)
        .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?;
    let temp = dir.join(TEMP_NAME);
    {
        let mut f: File = OpenOptions::new()
            .write(true)
            .create(true)
            .truncate(true)
            .mode(0o600)
            .custom_flags(libc::O_NOFOLLOW)
            .open(&temp)?;
        f.write_all(&json)?;
        f.sync_all()?;
    }
    fs::rename(&temp, dir.join(FILE_NAME))?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::os::unix::fs::PermissionsExt;
    use std::sync::Arc;

    fn store(tmp: &tempfile::TempDir) -> SharingSettingsStore {
        SharingSettingsStore::new(tmp.path().join("config"))
    }

    fn mode_of(path: &Path) -> u32 {
        fs::metadata(path).unwrap().permissions().mode() & 0o777
    }

    #[test]
    fn defaults_without_file_are_ask_and_no_address_without_warning() {
        let tmp = tempfile::tempdir().unwrap();
        let out = store(&tmp).load();
        assert!(!out.reset);
        assert_eq!(out.settings.schema_version, 1);
        assert_eq!(out.settings.exit_policy, ExitPolicy::Ask);
        assert_eq!(out.settings.public_address, None);
        assert_eq!(out.settings, SharingSettings::default());
    }

    #[test]
    fn save_then_load_round_trips_and_uses_camel_case_names() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        let saved = store
            .save_from_ui(&json!({
                "schemaVersion": 1,
                "exitPolicy": "stopAndExit",
                "publicAddress": "https://exemplo.invalido/meu-acervo"
            }))
            .unwrap();
        assert_eq!(saved.exit_policy, ExitPolicy::StopAndExit);
        let out = store.load();
        assert!(!out.reset);
        assert_eq!(out.settings, saved);
        let on_disk: serde_json::Value =
            serde_json::from_slice(&fs::read(tmp.path().join("config").join(FILE_NAME)).unwrap())
                .unwrap();
        assert_eq!(on_disk["exitPolicy"], "stopAndExit");
        assert_eq!(on_disk["publicAddress"], "https://exemplo.invalido/meu-acervo");
        let again = store
            .save_from_ui(&json!({"schemaVersion": 1, "exitPolicy": "exitWithoutStopping", "publicAddress": null}))
            .unwrap();
        assert_eq!(again.exit_policy, ExitPolicy::ExitWithoutStopping);
        assert_eq!(store.load().settings.public_address, None);
    }

    #[test]
    fn file_and_directory_have_private_modes_and_no_temp_is_left() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        store.save(SharingSettings::default()).unwrap();
        let dir = tmp.path().join("config");
        assert_eq!(mode_of(&dir), 0o700);
        assert_eq!(mode_of(&dir.join(FILE_NAME)), 0o600);
        assert!(!dir.join(TEMP_NAME).exists());
    }

    #[test]
    fn write_is_atomic_a_failed_save_keeps_the_previous_file() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        let good = store
            .save(SharingSettings {
                exit_policy: ExitPolicy::StopAndExit,
                ..SharingSettings::default()
            })
            .unwrap();
        // Um temporário que é link simbólico faz a gravação falhar (`O_NOFOLLOW`); o arquivo anterior fica intacto.
        let dir = tmp.path().join("config");
        let victim = tmp.path().join("vitima");
        fs::write(&victim, "intacto").unwrap();
        std::os::unix::fs::symlink(&victim, dir.join(TEMP_NAME)).unwrap();
        assert!(store.save(SharingSettings::default()).is_err());
        assert_eq!(fs::read_to_string(&victim).unwrap(), "intacto");
        assert_eq!(store.load().settings, good);
    }

    #[test]
    fn unknown_fields_are_refused_but_missing_fields_take_defaults() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        let err = store
            .save_from_ui(&json!({"schemaVersion": 1, "exitPolicy": "ask", "publicAddress": null, "token": "x"}))
            .unwrap_err();
        assert_eq!(err.code, ErrorCode::InvalidSettings);
        assert!(!tmp.path().join("config").join(FILE_NAME).exists());
        let partial = store.save_from_ui(&json!({"exitPolicy": "stopAndExit"})).unwrap();
        assert_eq!(partial.schema_version, 1);
        assert_eq!(partial.public_address, None);
        let empty = store.save_from_ui(&json!({})).unwrap();
        assert_eq!(empty, SharingSettings::default());
        // No arquivo, um campo desconhecido é arquivo ilegível: padrões com aviso.
        fs::write(
            tmp.path().join("config").join(FILE_NAME),
            br#"{"schemaVersion":1,"exitPolicy":"stopAndExit","extra":1}"#,
        )
        .unwrap();
        let out = store.load();
        assert!(out.reset);
        assert_eq!(out.settings, SharingSettings::default());
    }

    #[test]
    fn unreadable_or_invalid_file_falls_back_to_defaults_with_reset() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        let dir = tmp.path().join("config");
        fs::create_dir_all(&dir).unwrap();
        for content in [
            &b"isto nao e json"[..],
            &b"{\"schemaVersion\":2}"[..],
            &b"{\"exitPolicy\":\"sempre\"}"[..],
            &b"{\"publicAddress\":\"\"}"[..],
            &b""[..],
        ] {
            fs::write(dir.join(FILE_NAME), content).unwrap();
            let out = store.load();
            assert!(out.reset, "{:?}", String::from_utf8_lossy(content));
            assert_eq!(out.settings, SharingSettings::default());
        }
        // Ilegível por ser uma pasta no lugar do arquivo.
        fs::remove_file(dir.join(FILE_NAME)).unwrap();
        fs::create_dir(dir.join(FILE_NAME)).unwrap();
        let out = store.load();
        assert!(out.reset);
        // O arquivo inválido só é substituído pela próxima gravação.
        fs::remove_dir(dir.join(FILE_NAME)).unwrap();
        fs::write(dir.join(FILE_NAME), b"lixo").unwrap();
        assert!(store.load().reset);
        store.save(SharingSettings::default()).unwrap();
        assert!(!store.load().reset);
    }

    #[test]
    fn public_address_rules_are_text_only() {
        assert!(is_valid_public_address("a"));
        assert!(is_valid_public_address("https://exemplo.invalido/caminho?x=1"));
        assert!(is_valid_public_address("endereço com acento e espaço"));
        assert!(is_valid_public_address(&"a".repeat(PUBLIC_ADDRESS_MAX_CHARS)));
        assert!(!is_valid_public_address(""));
        assert!(!is_valid_public_address(&"a".repeat(PUBLIC_ADDRESS_MAX_CHARS + 1)));
        // O limite conta caracteres, não bytes.
        assert!(is_valid_public_address(&"ç".repeat(PUBLIC_ADDRESS_MAX_CHARS)));
        for bad in ["a\nb", "a\tb", "a\0b", "a\u{7f}b", "a\rb", "\u{85}"] {
            assert!(!is_valid_public_address(bad), "{bad:?}");
        }
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        for bad in [json!(""), json!("a\nb"), json!("x".repeat(PUBLIC_ADDRESS_MAX_CHARS + 1))] {
            let err = store
                .save_from_ui(&json!({"exitPolicy": "ask", "publicAddress": bad}))
                .unwrap_err();
            assert_eq!(err.code, ErrorCode::InvalidSettings);
        }
        assert!(!tmp.path().join("config").join(FILE_NAME).exists());
    }

    /// 2.3.3 / FR-008: o endereço nunca é verificado, resolvido nem aberto. O módulo não importa nada de
    /// rede nem de processos; um endereço que não resolve em lugar nenhum é gravado como veio.
    #[test]
    fn public_address_is_stored_as_received_without_any_network_check() {
        let src = include_str!("settings.rs");
        let code = src.split("#[cfg(test)]").next().unwrap();
        for forbidden in [
            "std::net",
            "tokio::net",
            "reqwest",
            "hyper",
            "std::process",
            "tauri_plugin_opener",
            "ToSocketAddrs",
        ] {
            assert!(!code.contains(forbidden), "{forbidden}");
        }
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        let weird = "  host-que-nao-existe.invalid:99999/ não é URL  ";
        let saved = store
            .save_from_ui(&json!({"exitPolicy": "ask", "publicAddress": weird}))
            .unwrap();
        assert_eq!(saved.public_address.as_deref(), Some(weird));
        assert_eq!(store.load().settings.public_address.as_deref(), Some(weird));
    }

    /// 2.3.4: o arquivo guarda só `schemaVersion`, `exitPolicy` e `publicAddress`; nunca tokens.
    #[test]
    fn file_holds_only_the_three_fields_and_never_a_token() {
        let tmp = tempfile::tempdir().unwrap();
        let store = store(&tmp);
        store
            .save(SharingSettings {
                exit_policy: ExitPolicy::ExitWithoutStopping,
                public_address: Some("https://exemplo.invalido".into()),
                ..SharingSettings::default()
            })
            .unwrap();
        let raw = fs::read_to_string(tmp.path().join("config").join(FILE_NAME)).unwrap();
        let value: serde_json::Value = serde_json::from_str(&raw).unwrap();
        let mut keys: Vec<&str> = value.as_object().unwrap().keys().map(String::as_str).collect();
        keys.sort_unstable();
        assert_eq!(keys, ["exitPolicy", "publicAddress", "schemaVersion"]);
        assert!(!raw.to_lowercase().contains("token"));
        // A estrutura em si não tem campo capaz de carregar um token: um campo a mais é recusado.
        for extra in ["token", "appToken", "tunnelToken", "tokenFile", "secret"] {
            let mut v = value.clone();
            v[extra] = json!("valor-secreto");
            let err = store.save_from_ui(&v).unwrap_err();
            assert_eq!(err.code, ErrorCode::InvalidSettings, "{extra}");
        }
    }

    #[test]
    fn concurrent_saves_never_leave_a_torn_file() {
        let tmp = tempfile::tempdir().unwrap();
        let store = Arc::new(store(&tmp));
        let mut handles = Vec::new();
        for i in 0..8 {
            let store = Arc::clone(&store);
            handles.push(std::thread::spawn(move || {
                let policy = if i % 2 == 0 {
                    ExitPolicy::StopAndExit
                } else {
                    ExitPolicy::ExitWithoutStopping
                };
                store
                    .save(SharingSettings {
                        exit_policy: policy,
                        ..SharingSettings::default()
                    })
                    .unwrap();
            }));
        }
        for h in handles {
            h.join().unwrap();
        }
        let out = store.load();
        assert!(!out.reset);
        assert_ne!(out.settings.exit_policy, ExitPolicy::Ask);
    }
}
