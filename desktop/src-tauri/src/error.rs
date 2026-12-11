//! Erros do núcleo Rust. Para a interface o erro é sempre `{ code, detail: null }`:
//! o texto técnico (que pode ter caminho absoluto) fica só no log local.

use std::io;

use serde::ser::SerializeStruct;
use serde::{Serialize, Serializer};
use thiserror::Error;

use crate::stack::secret::Masked;

/// Códigos estáveis de erro (contracts/commands.md, "Erros"), serializados em camelCase.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "camelCase")]
pub enum ErrorCode {
    NoFolderOpen,
    FolderUnavailable,
    PermissionDenied,
    NotFound,
    OutsideFolder,
    NotMarkdown,
    NotText,
    UnsupportedFormat,
    TooLarge,
    InvalidSettings,
    Io,
    // Códigos da infraestrutura (contracts/tauri-commands.md, "Error Responses").
    OperationInProgress,
    AnotherInstance,
    DockerNotReady,
    RepoInvalid,
    DataDirInvalid,
    ImagesMissing,
    ConfirmationRequired,
    InsufficientDisk,
    InvalidParams,
    DockerUnavailable,
    PortInUse,
    ServiceUnhealthy,
    StopFailed,
    ScriptFailed,
    ModelsMissing,
    StackNotRunning,
    WorkerExited,
    DownloadFailed,
    InvalidStackSettings,
    // desktop-projects (contracts/commands.md, "Erros").
    ApiUnavailable,
    ApiError,
    DataDirUnavailable,
    SelectionExpired,
    InvalidName,
    ProjectArchived,
    // llm-providers (contracts/desktop-assistant.md): chave do assistente no Keychain.
    KeychainUnavailable,
    // desktop-chat (contracts/tauri-commands.md): condições LOCAIS do chat; os códigos da API chegam em `apiError`.
    ConversationBusy,
    GenerationLimit,
    ValidationFailed,
    // desktop-sharing (contracts/tauri-commands.md, "Error Responses"): túnel do compartilhamento externo.
    TunnelNotConfigured,
    TunnelTokenFileInvalid,
    GatewayUnhealthy,
    TunnelStartFailed,
    TunnelStopFailed,
    TunnelRunning,
    /// `COMPOSE_PROFILES` no `stack/.env` (FR-043, R7): o Compose subiria o `cloudflared` sem o aviso.
    ComposeProfilesSet,
    /// desktop-index (contracts/tauri-commands.md): etapa de modelos de indexação fora de `done`.
    IndexModelsMissing,
}

impl ErrorCode {
    /// Todos os códigos, na ordem de `ERROR_CODES` em `desktop/src/lib/types.ts`.
    pub const ALL: [ErrorCode; 48] = [
        ErrorCode::NoFolderOpen,
        ErrorCode::FolderUnavailable,
        ErrorCode::PermissionDenied,
        ErrorCode::NotFound,
        ErrorCode::OutsideFolder,
        ErrorCode::NotMarkdown,
        ErrorCode::NotText,
        ErrorCode::UnsupportedFormat,
        ErrorCode::TooLarge,
        ErrorCode::InvalidSettings,
        ErrorCode::Io,
        ErrorCode::OperationInProgress,
        ErrorCode::AnotherInstance,
        ErrorCode::DockerNotReady,
        ErrorCode::RepoInvalid,
        ErrorCode::DataDirInvalid,
        ErrorCode::ImagesMissing,
        ErrorCode::ConfirmationRequired,
        ErrorCode::InsufficientDisk,
        ErrorCode::InvalidParams,
        ErrorCode::DockerUnavailable,
        ErrorCode::PortInUse,
        ErrorCode::ServiceUnhealthy,
        ErrorCode::StopFailed,
        ErrorCode::ScriptFailed,
        ErrorCode::ModelsMissing,
        ErrorCode::StackNotRunning,
        ErrorCode::WorkerExited,
        ErrorCode::DownloadFailed,
        ErrorCode::InvalidStackSettings,
        ErrorCode::ApiUnavailable,
        ErrorCode::ApiError,
        ErrorCode::DataDirUnavailable,
        ErrorCode::SelectionExpired,
        ErrorCode::InvalidName,
        ErrorCode::ProjectArchived,
        ErrorCode::KeychainUnavailable,
        ErrorCode::ConversationBusy,
        ErrorCode::GenerationLimit,
        ErrorCode::ValidationFailed,
        ErrorCode::TunnelNotConfigured,
        ErrorCode::TunnelTokenFileInvalid,
        ErrorCode::GatewayUnhealthy,
        ErrorCode::TunnelStartFailed,
        ErrorCode::TunnelStopFailed,
        ErrorCode::TunnelRunning,
        ErrorCode::ComposeProfilesSet,
        ErrorCode::IndexModelsMissing,
    ];

    /// Nome camelCase do código, para o log.
    pub fn as_str(self) -> &'static str {
        match self {
            ErrorCode::NoFolderOpen => "noFolderOpen",
            ErrorCode::FolderUnavailable => "folderUnavailable",
            ErrorCode::PermissionDenied => "permissionDenied",
            ErrorCode::NotFound => "notFound",
            ErrorCode::OutsideFolder => "outsideFolder",
            ErrorCode::NotMarkdown => "notMarkdown",
            ErrorCode::NotText => "notText",
            ErrorCode::UnsupportedFormat => "unsupportedFormat",
            ErrorCode::TooLarge => "tooLarge",
            ErrorCode::InvalidSettings => "invalidSettings",
            ErrorCode::Io => "io",
            ErrorCode::OperationInProgress => "operationInProgress",
            ErrorCode::AnotherInstance => "anotherInstance",
            ErrorCode::DockerNotReady => "dockerNotReady",
            ErrorCode::RepoInvalid => "repoInvalid",
            ErrorCode::DataDirInvalid => "dataDirInvalid",
            ErrorCode::ImagesMissing => "imagesMissing",
            ErrorCode::ConfirmationRequired => "confirmationRequired",
            ErrorCode::InsufficientDisk => "insufficientDisk",
            ErrorCode::InvalidParams => "invalidParams",
            ErrorCode::DockerUnavailable => "dockerUnavailable",
            ErrorCode::PortInUse => "portInUse",
            ErrorCode::ServiceUnhealthy => "serviceUnhealthy",
            ErrorCode::StopFailed => "stopFailed",
            ErrorCode::ScriptFailed => "scriptFailed",
            ErrorCode::ModelsMissing => "modelsMissing",
            ErrorCode::StackNotRunning => "stackNotRunning",
            ErrorCode::WorkerExited => "workerExited",
            ErrorCode::DownloadFailed => "downloadFailed",
            ErrorCode::InvalidStackSettings => "invalidStackSettings",
            ErrorCode::ApiUnavailable => "apiUnavailable",
            ErrorCode::ApiError => "apiError",
            ErrorCode::DataDirUnavailable => "dataDirUnavailable",
            ErrorCode::SelectionExpired => "selectionExpired",
            ErrorCode::InvalidName => "invalidName",
            ErrorCode::ProjectArchived => "projectArchived",
            ErrorCode::KeychainUnavailable => "keychainUnavailable",
            ErrorCode::ConversationBusy => "conversationBusy",
            ErrorCode::GenerationLimit => "generationLimit",
            ErrorCode::ValidationFailed => "validationFailed",
            ErrorCode::TunnelNotConfigured => "tunnelNotConfigured",
            ErrorCode::TunnelTokenFileInvalid => "tunnelTokenFileInvalid",
            ErrorCode::GatewayUnhealthy => "gatewayUnhealthy",
            ErrorCode::TunnelStartFailed => "tunnelStartFailed",
            ErrorCode::TunnelStopFailed => "tunnelStopFailed",
            ErrorCode::TunnelRunning => "tunnelRunning",
            ErrorCode::ComposeProfilesSet => "composeProfilesSet",
            ErrorCode::IndexModelsMissing => "indexModelsMissing",
        }
    }
}

/// Corpo de erro da project-api repassado à interface, só em `apiError` (data-model.md, "AppError (estendido)").
/// `message` é o texto em português da própria API (`http-api.md`, "Corpo de erro"), sem alteração.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ApiErrorInfo {
    pub status: u16,
    pub code: String,
    pub message: String,
}

/// Código de erro da API como entra no log (FR-048): só letras, dígitos e `_`, até 64 caracteres.
/// O corpo vem de um serviço que pode não ser a API esperada; qualquer outro texto (um caminho, por
/// exemplo) não chega ao log.
fn loggable_code(code: &str) -> &str {
    if code.len() <= 64 && code.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'_') {
        code
    } else {
        "invalid"
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Error)]
#[error("{}: {detail}", code.as_str())]
pub struct AppError {
    pub code: ErrorCode,
    detail: String,
    api: Option<ApiErrorInfo>,
}

impl AppError {
    pub fn new(code: ErrorCode, detail: impl Into<String>) -> Self {
        Self {
            code,
            detail: detail.into(),
            api: None,
        }
    }

    /// Erro devolvido pela API (`apiError`). O `detail` de log leva só status e código, nunca o `message`
    /// (que pode citar caminhos do usuário); o `message` segue para a interface em `api`.
    pub fn api_error(status: u16, code: impl Into<String>, message: impl Into<String>) -> Self {
        let code = code.into();
        Self {
            code: ErrorCode::ApiError,
            detail: format!("status={status} code={}", loggable_code(&code)),
            api: Some(ApiErrorInfo {
                status,
                code,
                message: message.into(),
            }),
        }
    }

    pub fn api(&self) -> Option<&ApiErrorInfo> {
        self.api.as_ref()
    }

    /// Erro cujo texto técnico já passou por `Masker::mask` (plan.md M10): é o único construtor
    /// que o módulo `stack/` deve usar com texto vindo de processo externo.
    pub fn from_masked(code: ErrorCode, detail: &Masked) -> Self {
        Self::new(code, detail.as_str())
    }

    /// Texto técnico: só para o log, nunca para a interface.
    pub fn detail(&self) -> &str {
        &self.detail
    }
}

impl Serialize for AppError {
    fn serialize<S: Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        let fields = if self.api.is_some() { 3 } else { 2 };
        let mut state = serializer.serialize_struct("AppError", fields)?;
        state.serialize_field("code", &self.code)?;
        // `detail` é sempre null na interface (gate owasp-security L2).
        state.serialize_field("detail", &Option::<()>::None)?;
        // `api` existe só em `apiError`; nos demais códigos o campo fica ausente (não `null`).
        if let Some(api) = &self.api {
            state.serialize_field("api", api)?;
        }
        state.end()
    }
}

impl From<io::Error> for AppError {
    fn from(e: io::Error) -> Self {
        let code = match e.kind() {
            io::ErrorKind::NotFound | io::ErrorKind::NotADirectory => ErrorCode::NotFound,
            io::ErrorKind::PermissionDenied => ErrorCode::PermissionDenied,
            _ => ErrorCode::Io,
        };
        AppError::new(code, e.to_string())
    }
}

pub type AppResult<T> = Result<T, AppError>;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn serializes_with_null_detail() {
        let err = AppError::new(ErrorCode::OutsideFolder, "/Users/x/segredo");
        let json = serde_json::to_value(&err).unwrap();
        assert_eq!(
            json,
            serde_json::json!({"code": "outsideFolder", "detail": null})
        );
        assert!(!json.to_string().contains("/Users/x"));
    }

    #[test]
    fn maps_io_kinds() {
        let nf: AppError = io::Error::from(io::ErrorKind::NotFound).into();
        assert_eq!(nf.code, ErrorCode::NotFound);
        let pd: AppError = io::Error::from(io::ErrorKind::PermissionDenied).into();
        assert_eq!(pd.code, ErrorCode::PermissionDenied);
        let other: AppError = io::Error::from(io::ErrorKind::TimedOut).into();
        assert_eq!(other.code, ErrorCode::Io);
    }

    #[test]
    fn api_error_carries_body_but_log_detail_has_no_message() {
        let err = AppError::api_error(
            409,
            "active_job_exists",
            "Já existe um job ativo para /Users/x/a.pdf",
        );
        assert_eq!(err.code, ErrorCode::ApiError);
        assert_eq!(err.detail(), "status=409 code=active_job_exists");
        assert!(!err.detail().contains("/Users/x"));
        let json = serde_json::to_value(&err).unwrap();
        assert_eq!(json["code"], "apiError");
        assert_eq!(json["detail"], serde_json::Value::Null);
        assert_eq!(json["api"]["status"], 409);
        assert_eq!(json["api"]["code"], "active_job_exists");
        assert_eq!(
            json["api"]["message"],
            "Já existe um job ativo para /Users/x/a.pdf"
        );
    }

    #[test]
    fn log_detail_keeps_only_a_well_formed_api_code() {
        let hostile = AppError::api_error(500, "/Users/x/segredo.pdf", "msg");
        assert_eq!(hostile.detail(), "status=500 code=invalid");
        let long = AppError::api_error(500, "a".repeat(65), "msg");
        assert_eq!(long.detail(), "status=500 code=invalid");
        let empty = AppError::api_error(502, "", "");
        assert_eq!(empty.detail(), "status=502 code=");
        // A interface continua recebendo o código original.
        assert_eq!(hostile.api().unwrap().code, "/Users/x/segredo.pdf");
    }

    #[test]
    fn non_api_errors_have_no_api_field_and_new_codes_are_camel_case() {
        for (code, name) in [
            (ErrorCode::ApiUnavailable, "apiUnavailable"),
            (ErrorCode::DataDirUnavailable, "dataDirUnavailable"),
            (ErrorCode::SelectionExpired, "selectionExpired"),
            (ErrorCode::InvalidName, "invalidName"),
            (ErrorCode::ProjectArchived, "projectArchived"),
        ] {
            let json = serde_json::to_value(AppError::new(code, "/Users/x/segredo")).unwrap();
            assert_eq!(json, serde_json::json!({"code": name, "detail": null}));
            assert_eq!(code.as_str(), name);
        }
    }

    #[test]
    fn all_codes_serialize_in_camel_case_with_null_detail() {
        for code in ErrorCode::ALL {
            let err = AppError::new(code, "texto técnico /Users/x/segredo");
            let json = serde_json::to_value(&err).unwrap();
            assert_eq!(json["code"], serde_json::json!(code.as_str()));
            assert!(json["detail"].is_null(), "{}", code.as_str());
            assert_eq!(json.as_object().unwrap().len(), 2);
            assert!(!json.to_string().contains("/Users/x"));
            // camelCase: começa em minúscula e não tem separador.
            let name = code.as_str();
            assert!(name.chars().next().unwrap().is_ascii_lowercase());
            assert!(name.chars().all(|c| c.is_ascii_alphanumeric()));
        }
    }

    #[test]
    fn codes_are_unique() {
        let mut names: Vec<&str> = ErrorCode::ALL.iter().map(|c| c.as_str()).collect();
        names.sort_unstable();
        names.dedup();
        assert_eq!(names.len(), ErrorCode::ALL.len());
    }

    /// Paridade com `ERROR_CODES` de `desktop/src/lib/types.ts` (a fonte do lado da interface).
    #[test]
    fn code_set_matches_error_codes_in_types_ts() {
        let ts = include_str!("../../src/lib/types.ts");
        let start = ts
            .find("export const ERROR_CODES = [")
            .expect("ERROR_CODES");
        let body = &ts[start..];
        let body = &body[body.find('[').unwrap() + 1..];
        let body = &body[..body.find("] as const").expect("fim de ERROR_CODES")];
        let ts_codes: Vec<String> = body
            .split(',')
            .map(|piece| piece.trim().trim_matches('"').to_string())
            .filter(|piece| !piece.is_empty())
            .collect();
        let rust_codes: Vec<String> = ErrorCode::ALL
            .iter()
            .map(|c| c.as_str().to_string())
            .collect();
        assert_eq!(rust_codes, ts_codes);
    }

    /// desktop-index 2.2.4 (contracts/tauri-commands.md): `indexModelsMissing` serializa como literal, sem `detail`.
    #[test]
    fn index_models_missing_serializes_as_literal_without_detail() {
        let json = serde_json::to_value(AppError::new(
            ErrorCode::IndexModelsMissing,
            "/Users/x/.cache/huggingface/hub",
        ))
        .unwrap();
        assert_eq!(
            json,
            serde_json::json!({"code": "indexModelsMissing", "detail": null})
        );
        assert_eq!(ErrorCode::IndexModelsMissing.as_str(), "indexModelsMissing");
        assert!(ErrorCode::ALL.contains(&ErrorCode::IndexModelsMissing));
    }

    /// desktop-sharing 2.1.1 (contracts/tauri-commands.md, "Error Responses"): os seis códigos novos do túnel,
    /// serializados como `{code, detail: null}` e presentes em `ErrorCode::ALL`.
    #[test]
    fn tunnel_codes_are_in_all_and_serialize_as_camel_case() {
        let expected = [
            "tunnelNotConfigured",
            "tunnelTokenFileInvalid",
            "gatewayUnhealthy",
            "tunnelStartFailed",
            "tunnelStopFailed",
            "tunnelRunning",
        ];
        let names: Vec<&str> = ErrorCode::ALL.iter().map(|c| c.as_str()).collect();
        for name in expected {
            assert!(names.contains(&name), "{name} ausente de ErrorCode::ALL");
        }
        for code in [
            ErrorCode::TunnelNotConfigured,
            ErrorCode::TunnelTokenFileInvalid,
            ErrorCode::GatewayUnhealthy,
            ErrorCode::TunnelStartFailed,
            ErrorCode::TunnelStopFailed,
            ErrorCode::TunnelRunning,
        ] {
            let json = serde_json::to_value(AppError::new(code, "/Users/x/segredo")).unwrap();
            assert_eq!(json, serde_json::json!({"code": code.as_str(), "detail": null}));
            assert!(expected.contains(&code.as_str()));
        }
    }
}
