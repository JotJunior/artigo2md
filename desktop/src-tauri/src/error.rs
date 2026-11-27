//! Erros do núcleo Rust. Para a interface o erro é sempre `{ code, detail: null }`:
//! o texto técnico (que pode ter caminho absoluto) fica só no log local.

use std::io;

use serde::ser::SerializeStruct;
use serde::{Serialize, Serializer};
use thiserror::Error;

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
    // desktop-projects (contracts/commands.md, "Erros")
    ApiUnavailable,
    ApiError,
    DataDirMissing,
    DataDirUnavailable,
    OperationInProgress,
    SelectionExpired,
    InvalidPort,
    InvalidName,
    ProjectArchived,
    InvalidDataDir,
}

impl ErrorCode {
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
            ErrorCode::ApiUnavailable => "apiUnavailable",
            ErrorCode::ApiError => "apiError",
            ErrorCode::DataDirMissing => "dataDirMissing",
            ErrorCode::DataDirUnavailable => "dataDirUnavailable",
            ErrorCode::OperationInProgress => "operationInProgress",
            ErrorCode::SelectionExpired => "selectionExpired",
            ErrorCode::InvalidPort => "invalidPort",
            ErrorCode::InvalidName => "invalidName",
            ErrorCode::ProjectArchived => "projectArchived",
            ErrorCode::InvalidDataDir => "invalidDataDir",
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
            (ErrorCode::DataDirMissing, "dataDirMissing"),
            (ErrorCode::DataDirUnavailable, "dataDirUnavailable"),
            (ErrorCode::OperationInProgress, "operationInProgress"),
            (ErrorCode::SelectionExpired, "selectionExpired"),
            (ErrorCode::InvalidPort, "invalidPort"),
            (ErrorCode::InvalidName, "invalidName"),
            (ErrorCode::ProjectArchived, "projectArchived"),
            (ErrorCode::InvalidDataDir, "invalidDataDir"),
        ] {
            let json = serde_json::to_value(AppError::new(code, "/Users/x/segredo")).unwrap();
            assert_eq!(json, serde_json::json!({"code": name, "detail": null}));
            assert_eq!(code.as_str(), name);
        }
    }
}
