//! Modelos do payload IPC e do `settings.json` (data-model.md). Campos snake_case no Rust,
//! camelCase na serialização.

use serde::{Deserialize, Deserializer, Serialize};

pub const SCHEMA_VERSION: u32 = 2;
/// Versão anterior do `settings.json` (desktop-shell), ainda lida e migrada (FR-021).
pub const SCHEMA_VERSION_V1: u32 = 1;
/// Porta padrão da API (`src/artigo2md/infra.py:32`, `stack/.env.example:28`).
pub const API_PORT_DEFAULT: u16 = 8778;
pub const SIDEBAR_WIDTH_MIN: u32 = 200;
pub const SIDEBAR_WIDTH_MAX: u32 = 480;
pub const SIDEBAR_WIDTH_DEFAULT: u32 = 260;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum Appearance {
    System,
    Light,
    Dark,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub enum FontSize {
    Small,
    Medium,
    Large,
}

/// Campo obrigatório que aceita `null`: campo ausente continua sendo erro (FR-023).
fn required_nullable<'de, D, T>(d: D) -> Result<Option<T>, D::Error>
where
    D: Deserializer<'de>,
    T: Deserialize<'de>,
{
    Option::<T>::deserialize(d)
}

/// Conteúdo de `settings.json` e retorno dos comandos de configuração.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AppSettings {
    pub schema_version: u32,
    pub appearance: Appearance,
    pub viewer_font_size: FontSize,
    #[serde(deserialize_with = "required_nullable")]
    pub last_folder: Option<String>,
    pub sidebar_collapsed: bool,
    pub sidebar_width: u32,
    pub api_port: u16,
    /// Pasta de dados do host, canonizada na escolha; só o Rust a grava (`pick_data_dir`).
    #[serde(deserialize_with = "required_nullable")]
    pub data_dir: Option<String>,
}

/// `settings.json` da versão 1 (desktop-shell): lido só para migrar, nunca gravado.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct AppSettingsV1 {
    pub schema_version: u32,
    pub appearance: Appearance,
    pub viewer_font_size: FontSize,
    #[serde(deserialize_with = "required_nullable")]
    pub last_folder: Option<String>,
    pub sidebar_collapsed: bool,
    pub sidebar_width: u32,
}

impl AppSettingsV1 {
    /// Migra para v2: campos novos com padrão (`apiPort = 8778`, `dataDir = null`).
    /// `None` quando a versão ou a largura estão fora do domínio.
    pub fn migrate(self) -> Option<AppSettings> {
        let valid = self.schema_version == SCHEMA_VERSION_V1
            && (SIDEBAR_WIDTH_MIN..=SIDEBAR_WIDTH_MAX).contains(&self.sidebar_width);
        valid.then_some(AppSettings {
            schema_version: SCHEMA_VERSION,
            appearance: self.appearance,
            viewer_font_size: self.viewer_font_size,
            last_folder: self.last_folder,
            sidebar_collapsed: self.sidebar_collapsed,
            sidebar_width: self.sidebar_width,
            api_port: API_PORT_DEFAULT,
            data_dir: None,
        })
    }
}

impl Default for AppSettings {
    fn default() -> Self {
        Self {
            schema_version: SCHEMA_VERSION,
            appearance: Appearance::System,
            viewer_font_size: FontSize::Medium,
            last_folder: None,
            sidebar_collapsed: false,
            sidebar_width: SIDEBAR_WIDTH_DEFAULT,
            api_port: API_PORT_DEFAULT,
            data_dir: None,
        }
    }
}

impl AppSettings {
    /// Regras de valor que o serde não cobre (versão, faixa da largura e porta de 1 a 65535).
    pub fn is_valid(&self) -> bool {
        self.schema_version == SCHEMA_VERSION
            && (SIDEBAR_WIDTH_MIN..=SIDEBAR_WIDTH_MAX).contains(&self.sidebar_width)
            && self.api_port != 0
    }
}

/// Configurações trocadas com a interface: `AppSettings` sem `lastFolder` e sem `dataDir`. É a
/// entrada de `save_settings` e o retorno de `get_startup_state`, `save_settings` e
/// `reset_settings`; nenhum caminho absoluto chega ao webview por aqui (plan.md, "Fronteira de
/// confiança"; a pasta de dados vai à parte, em `DataDirInfo`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "camelCase", deny_unknown_fields)]
pub struct UserSettings {
    pub schema_version: u32,
    pub appearance: Appearance,
    pub viewer_font_size: FontSize,
    pub sidebar_collapsed: bool,
    pub sidebar_width: u32,
    pub api_port: u16,
}

impl From<AppSettings> for UserSettings {
    /// Descarta `lastFolder` e `dataDir`: só o Rust os conhece.
    fn from(s: AppSettings) -> Self {
        Self {
            schema_version: s.schema_version,
            appearance: s.appearance,
            viewer_font_size: s.viewer_font_size,
            sidebar_collapsed: s.sidebar_collapsed,
            sidebar_width: s.sidebar_width,
            api_port: s.api_port,
        }
    }
}

impl UserSettings {
    pub fn is_valid(&self) -> bool {
        self.schema_version == SCHEMA_VERSION
            && (SIDEBAR_WIDTH_MIN..=SIDEBAR_WIDTH_MAX).contains(&self.sidebar_width)
            && self.api_port != 0
    }
}

/// Pasta de dados mostrada em "Configurações" (data-model.md §3). Única exceção à regra de que
/// nenhum caminho absoluto chega ao webview (plan.md, "Fronteira de confiança"): a pessoa precisa
/// comparar o caminho com `ARTIGO2MD_DATA_DIR` da stack.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct DataDirInfo {
    pub path: String,
    /// A pasta existe e é diretório no momento da leitura.
    pub available: bool,
}

/// Retorno de `pick_data_dir`: `null` = diálogo cancelado, nada mudou.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct PickDataDirResponse {
    pub data_dir: Option<DataDirInfo>,
}

/// Retorno de `reset_settings`: os padrões e a pasta de dados já limpa (sempre `null`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ResetSettingsResponse {
    pub settings: UserSettings,
    pub data_dir: Option<DataDirInfo>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum EntryKind {
    Directory,
    File,
    Symlink,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Access {
    Ok,
    Denied,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum SymlinkTarget {
    InsideFile,
    InsideDirectory,
    Outside,
    Broken,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct TreeEntry {
    pub name: String,
    pub relative_path: String,
    pub kind: EntryKind,
    pub access: Access,
    pub is_markdown: bool,
    pub symlink_target: Option<SymlinkTarget>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct MarkdownDocument {
    pub relative_path: String,
    pub content: String,
    pub size_bytes: u64,
    pub is_large: bool,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OpenFolderInfo {
    pub display_name: String,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum Warning {
    SettingsReset,
    LastFolderUnavailable,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct StartupState {
    pub settings: UserSettings,
    pub warnings: Vec<Warning>,
    pub folder: Option<OpenFolderInfo>,
    pub data_dir: Option<DataDirInfo>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct OpenFolderResponse {
    pub folder: Option<OpenFolderInfo>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ListDirResponse {
    pub entries: Vec<TreeEntry>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub struct ResolveLinkResponse {
    pub relative_path: String,
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn app_settings_serialize_camel_case() {
        let json = serde_json::to_value(AppSettings::default()).unwrap();
        assert_eq!(
            json,
            serde_json::json!({
                "schemaVersion": 2,
                "appearance": "system",
                "viewerFontSize": "medium",
                "lastFolder": null,
                "sidebarCollapsed": false,
                "sidebarWidth": 260,
                "apiPort": 8778,
                "dataDir": null
            })
        );
    }

    #[test]
    fn missing_last_folder_is_invalid() {
        let text = r#"{"schemaVersion":2,"appearance":"dark","viewerFontSize":"small","sidebarCollapsed":false,"sidebarWidth":300,"apiPort":8778,"dataDir":null}"#;
        assert!(serde_json::from_str::<AppSettings>(text).is_err());
    }

    #[test]
    fn user_settings_reject_last_folder() {
        let text = r#"{"schemaVersion":2,"appearance":"dark","viewerFontSize":"small","sidebarCollapsed":false,"sidebarWidth":300,"apiPort":8778,"lastFolder":"/x"}"#;
        assert!(serde_json::from_str::<UserSettings>(text).is_err());
    }

    #[test]
    fn user_settings_reject_data_dir() {
        let text = r#"{"schemaVersion":2,"appearance":"dark","viewerFontSize":"small","sidebarCollapsed":false,"sidebarWidth":300,"apiPort":8778,"dataDir":"/x"}"#;
        assert!(serde_json::from_str::<UserSettings>(text).is_err());
    }

    #[test]
    fn missing_data_dir_or_port_is_invalid_in_v2() {
        let no_port = r#"{"schemaVersion":2,"appearance":"dark","viewerFontSize":"small","lastFolder":null,"sidebarCollapsed":false,"sidebarWidth":300,"dataDir":null}"#;
        let no_dir = r#"{"schemaVersion":2,"appearance":"dark","viewerFontSize":"small","lastFolder":null,"sidebarCollapsed":false,"sidebarWidth":300,"apiPort":8778}"#;
        assert!(serde_json::from_str::<AppSettings>(no_port).is_err());
        assert!(serde_json::from_str::<AppSettings>(no_dir).is_err());
    }

    #[test]
    fn v1_migrates_with_new_fields_at_defaults() {
        let text = r#"{"schemaVersion":1,"appearance":"dark","viewerFontSize":"small","lastFolder":"/p","sidebarCollapsed":true,"sidebarWidth":300}"#;
        let m = serde_json::from_str::<AppSettingsV1>(text)
            .unwrap()
            .migrate()
            .unwrap();
        assert_eq!(m.schema_version, 2);
        assert_eq!(m.api_port, 8778);
        assert_eq!(m.data_dir, None);
        assert_eq!(m.last_folder.as_deref(), Some("/p"));
        assert_eq!(m.appearance, Appearance::Dark);
        assert_eq!(m.sidebar_width, 300);
        assert!(m.sidebar_collapsed);
    }

    #[test]
    fn v1_with_width_out_of_range_does_not_migrate() {
        let text = r#"{"schemaVersion":1,"appearance":"dark","viewerFontSize":"small","lastFolder":null,"sidebarCollapsed":true,"sidebarWidth":100}"#;
        assert!(serde_json::from_str::<AppSettingsV1>(text)
            .unwrap()
            .migrate()
            .is_none());
    }

    #[test]
    fn port_zero_is_invalid() {
        let mut s = AppSettings {
            api_port: 0,
            ..AppSettings::default()
        };
        assert!(!s.is_valid());
        s.api_port = 65535;
        assert!(s.is_valid());
    }

    #[test]
    fn user_settings_from_app_settings_never_expose_last_folder() {
        let app = AppSettings {
            last_folder: Some("/Users/x/pasta".into()),
            ..AppSettings::default()
        };
        let json = serde_json::to_value(UserSettings::from(app)).unwrap();
        assert!(json.get("lastFolder").is_none());
        assert!(!json.to_string().contains("/Users/x"));
    }

    #[test]
    fn width_range_is_enforced() {
        let mut s = AppSettings::default();
        assert!(s.is_valid());
        s.sidebar_width = 199;
        assert!(!s.is_valid());
        s.sidebar_width = 481;
        assert!(!s.is_valid());
        s.sidebar_width = 480;
        assert!(s.is_valid());
    }
}
