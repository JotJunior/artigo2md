//! Comandos Tauri do compartilhamento externo (contracts/tauri-commands.md): túnel, arquivo do token,
//! configurações e saída do app.
//!
//! O registro em `lib.rs` usa o prefixo `sharing::commands::` e o teste confere que nada fora da lista
//! fechada `SHARING_COMMANDS` é registrado e que nenhum nome contém palavra barrada pela guarda de nomes
//! (`project_commands::commands_exist_only_for_the_allowed_operations`). Convenções herdadas: trabalho
//! bloqueante em `run_blocking`, resultado por `AppState::logged` (registro mascarado), erro serializado como
//! `{code, detail: null}`. Nenhuma resposta traz o token do app nem o conteúdo do arquivo do token do túnel:
//! só o caminho registrado e o resultado da validação.

use std::sync::Arc;

use serde::Serialize;
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::commands::run_blocking;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::sharing::exit::{ExitChoice, ExitCoordinator, ExitPrompt};
use crate::sharing::settings::{SharingSettings, SharingSettingsStore};
use crate::sharing::TunnelConfig;
use crate::stack::config::StackContext;
use crate::stack::lifecycle::LifecycleOutcome;
use crate::stack::ops;
use crate::stack::InfraState;
use crate::state::AppState;

/// Comandos do módulo `sharing`, na ordem do contrato. Os da gestão de tokens, do registro de acessos e do
/// corte entram nas tarefas das fases seguintes.
pub const SHARING_COMMANDS: [&str; 9] = [
    "tunnel_start",
    "tunnel_stop",
    "tunnel_manual_stop_command",
    "tunnel_token_file_pick",
    "tunnel_token_file_save",
    "sharing_settings_get",
    "sharing_settings_save",
    "sharing_exit_watch",
    "sharing_exit_decide",
];

// ---- Lógica testável (contexto injetado) ----

/// `{ command }` de `tunnel_manual_stop_command`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ManualStopCommand {
    pub command: String,
}

/// `{ path, check }` de `tunnel_token_file_pick`. `path` é `null` se o seletor foi fechado.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct TokenFilePick {
    pub path: Option<String>,
    pub check: TunnelConfig,
}

/// Texto do comando manual de desligar (research D5). Sem repositório conhecido não há o que mostrar.
pub fn manual_stop_command_of(ctx: &StackContext) -> AppResult<ManualStopCommand> {
    ops::tunnel_manual_stop_command(ctx)
        .map(|command| ManualStopCommand { command })
        .ok_or_else(|| {
            AppError::new(
                ErrorCode::RepoInvalid,
                "sem a pasta do repositório não há comando manual para mostrar",
            )
        })
}

/// Resultado do seletor: o caminho escolhido já validado agora (nada é gravado); seletor fechado devolve a
/// configuração atual.
pub fn pick_result(ctx: &StackContext, picked: Option<String>) -> TokenFilePick {
    match picked {
        Some(path) => TokenFilePick {
            check: ops::tunnel_config_for_path(ctx, &path),
            path: Some(path),
        },
        None => TokenFilePick {
            path: None,
            check: ops::tunnel_config_now(ctx),
        },
    }
}

/// A escolha chega como texto e é conferida à mão: valor desconhecido é `invalidParams`.
pub fn parse_choice(choice: &str) -> AppResult<ExitChoice> {
    serde_json::from_value(Value::String(choice.to_string()))
        .map_err(|_| AppError::new(ErrorCode::InvalidParams, "escolha de saída desconhecida"))
}

// ---- Comandos ----

/// `tunnel_start`: a operação roda em segundo plano e o estado `starting` aparece em `InfraSnapshot.tunnel`.
#[tauri::command]
pub async fn tunnel_start(
    app: AppHandle,
    state: State<'_, AppState>,
    privacy_notice_confirmed: Option<Value>,
) -> Result<LifecycleOutcome, AppError> {
    let result = run_blocking(move || {
        let stack = app.state::<StackContext>();
        let infra = app.state::<InfraState>();
        ops::start_tunnel(&stack, &infra, privacy_notice_confirmed.as_ref())
    })
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn tunnel_stop(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<LifecycleOutcome, AppError> {
    let result = run_blocking(move || {
        let stack = app.state::<StackContext>();
        let infra = app.state::<InfraState>();
        ops::stop_tunnel(&stack, &infra)
    })
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn tunnel_manual_stop_command(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<ManualStopCommand, AppError> {
    let result = run_blocking(move || manual_stop_command_of(&app.state::<StackContext>())).await;
    state.logged(result)
}

/// Abre o seletor de arquivo nativo (o caminho nunca vem da interface) e valida; não grava nada.
#[tauri::command]
pub async fn tunnel_token_file_pick(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<TokenFilePick, AppError> {
    let result = run_blocking(move || {
        let picked = match app.dialog().file().blocking_pick_file() {
            None => None,
            Some(file) => Some(
                file.into_path()
                    .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?
                    .to_str()
                    .map(str::to_string)
                    .ok_or_else(|| {
                        AppError::new(ErrorCode::Io, "caminho do arquivo não é UTF-8")
                    })?,
            ),
        };
        Ok(pick_result(&app.state::<StackContext>(), picked))
    })
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn tunnel_token_file_save(
    app: AppHandle,
    state: State<'_, AppState>,
    path: String,
) -> Result<TunnelConfig, AppError> {
    let result = run_blocking(move || {
        let stack = app.state::<StackContext>();
        let infra = app.state::<InfraState>();
        ops::save_tunnel_token_file(&stack, &infra, &path)
    })
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn sharing_settings_get(
    store: State<'_, SharingSettingsStore>,
) -> Result<SharingSettings, AppError> {
    Ok(store.load().settings)
}

/// O JSON da interface é conferido à mão (`deny_unknown_fields`): esquema inválido é `invalidSettings`.
#[tauri::command]
pub async fn sharing_settings_save(
    state: State<'_, AppState>,
    store: State<'_, SharingSettingsStore>,
    settings: Value,
) -> Result<SharingSettings, AppError> {
    state.logged(store.save_from_ui(&settings))
}

/// Registrado uma vez pela interface ao montar; substitui o canal anterior.
#[tauri::command]
pub async fn sharing_exit_watch(
    coordinator: State<'_, ExitCoordinator>,
    on_prompt: Channel<ExitPrompt>,
) -> Result<Option<()>, AppError> {
    coordinator.watch(Arc::new(on_prompt));
    Ok(None)
}

#[tauri::command]
pub async fn sharing_exit_decide(
    app: AppHandle,
    state: State<'_, AppState>,
    choice: String,
) -> Result<Option<()>, AppError> {
    let result = run_blocking(move || {
        let choice = parse_choice(&choice)?;
        // `stopAndExit`/`retry` desligam o túnel e podem retomar o fechamento: fora da thread da interface.
        app.state::<ExitCoordinator>().decide(choice);
        Ok(None)
    })
    .await;
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::sharing::token_file::TokenFileStatus;
    use crate::stack::instance_lock::{self, InstanceGate};
    use crate::stack::locate::Located;
    use std::fs;
    use std::path::PathBuf;

    const FORBIDDEN_WORDS: [&str; 9] = [
        "delete",
        "remove",
        "cancel",
        "retry",
        "reprocess",
        "engine",
        "history",
        "events",
        "stream",
    ];
    const TOKEN_MARKER: &str = "MARCADOR-SECRETO-DO-ARQUIVO-DO-TOKEN-0123456789";

    fn lib_rs() -> String {
        fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap()
    }

    fn contract() -> String {
        fs::read_to_string(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../docs/specs/desktop-sharing/contracts/tauri-commands.md"
        ))
        .unwrap()
    }

    fn registered() -> Vec<String> {
        lib_rs()
            .lines()
            .filter_map(|l| l.trim().strip_prefix("sharing::commands::"))
            .map(|l| l.trim_end_matches(',').to_string())
            .collect()
    }

    struct Fx {
        _tmp: tempfile::TempDir,
        repo: PathBuf,
        ctx: StackContext,
    }

    fn fx(with_repo: bool) -> Fx {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        let (repo, home) = (root.join("repo"), root.join("home"));
        fs::create_dir_all(repo.join("stack")).unwrap();
        fs::create_dir_all(&home).unwrap();
        let outcome = instance_lock::acquire(&root.join("appdata")).unwrap();
        let ctx = StackContext::with_located(
            root.join("config"),
            home,
            InstanceGate::new(outcome),
            Located::default(),
        );
        if with_repo {
            ctx.settings
                .set_repo_path(Some(repo.to_str().unwrap().to_string()))
                .unwrap();
        }
        Fx {
            _tmp: tmp,
            repo,
            ctx,
        }
    }

    // ---- lista fechada e guarda de nomes ----

    #[test]
    fn the_closed_list_names_are_contract_headings() {
        let md = contract();
        let headings: Vec<String> = md
            .lines()
            .filter_map(|l| l.strip_prefix("### "))
            .flat_map(|h| {
                h.split(" / ")
                    .map(|n| n.trim().to_string())
                    .collect::<Vec<_>>()
            })
            .collect();
        for name in SHARING_COMMANDS {
            assert!(
                headings.iter().any(|h| h == name),
                "{name} não é título do contrato"
            );
        }
        let mut sorted = SHARING_COMMANDS.to_vec();
        sorted.sort_unstable();
        sorted.dedup();
        assert_eq!(
            sorted.len(),
            SHARING_COMMANDS.len(),
            "nome repetido na lista"
        );
    }

    #[test]
    fn no_sharing_command_name_contains_a_barred_word() {
        for name in SHARING_COMMANDS {
            for word in FORBIDDEN_WORDS {
                assert!(!name.contains(word), "{name} contém {word}");
            }
        }
        // As linhas registradas também passam pela guarda de `project_commands` sem exceção.
        for line in lib_rs()
            .lines()
            .filter(|l| l.contains("sharing::commands::"))
        {
            for word in FORBIDDEN_WORDS {
                assert!(!line.contains(word), "{line}");
            }
        }
    }

    #[test]
    fn registered_sharing_commands_are_exactly_the_closed_list() {
        let registered = registered();
        for name in &registered {
            assert!(
                SHARING_COMMANDS.contains(&name.as_str()),
                "comando fora da lista: {name}"
            );
        }
        let mut sorted = registered.clone();
        sorted.sort_unstable();
        sorted.dedup();
        assert_eq!(
            sorted.len(),
            registered.len(),
            "comando registrado duas vezes"
        );
        for name in SHARING_COMMANDS {
            assert!(
                registered.iter().any(|r| r == name),
                "comando da lista sem registro em lib.rs: {name}"
            );
        }
    }

    // ---- erro e respostas ----

    #[test]
    fn errors_serialize_as_code_and_a_null_detail() {
        let err = parse_choice("sair").unwrap_err();
        assert_eq!(err.code, ErrorCode::InvalidParams);
        let json = serde_json::to_value(&err).unwrap();
        let mut keys: Vec<&str> = json
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        keys.sort_unstable();
        assert_eq!(keys, ["code", "detail"]);
        assert_eq!(json["detail"], Value::Null);
        assert_eq!(json["code"], "invalidParams");
    }

    #[test]
    fn the_five_exit_choices_parse_and_anything_else_is_invalid_params() {
        for (text, choice) in [
            ("stopAndExit", ExitChoice::StopAndExit),
            ("exitWithoutStopping", ExitChoice::ExitWithoutStopping),
            ("cancel", ExitChoice::Cancel),
            ("retry", ExitChoice::Retry),
            ("exitAnyway", ExitChoice::ExitAnyway),
        ] {
            assert_eq!(parse_choice(text).unwrap(), choice);
        }
        for bad in [
            "",
            "exit",
            "StopAndExit",
            " cancel",
            "cancel ",
            "sair",
            "null",
        ] {
            assert_eq!(
                parse_choice(bad).unwrap_err().code,
                ErrorCode::InvalidParams,
                "{bad:?}"
            );
        }
    }

    #[test]
    fn the_manual_command_is_text_from_the_repository_and_absent_without_one() {
        let with = fx(true);
        let out = manual_stop_command_of(&with.ctx).unwrap();
        assert!(
            out.command.ends_with("--profile tunnel stop cloudflared"),
            "{}",
            out.command
        );
        assert!(out
            .command
            .contains(&format!("'{}/stack'", with.repo.display())));
        assert_eq!(
            serde_json::to_value(&out).unwrap(),
            serde_json::json!({ "command": out.command })
        );
        let without = fx(false);
        assert_eq!(
            manual_stop_command_of(&without.ctx).unwrap_err().code,
            ErrorCode::RepoInvalid
        );
    }

    #[test]
    fn picking_validates_the_candidate_without_writing_and_never_carries_the_content() {
        let fx = fx(true);
        let env = fx.repo.join("stack/.env");
        fs::write(&env, "ARTIGO2MD_API_PORT=8778\n").unwrap();
        let token = fx.ctx.home.join("token");
        fs::write(&token, TOKEN_MARKER).unwrap();
        let pick = pick_result(&fx.ctx, token.to_str().map(str::to_string));
        assert_eq!(pick.path.as_deref(), token.to_str());
        assert_eq!(pick.check.status, TokenFileStatus::Ok);
        assert!(!serde_json::to_string(&pick).unwrap().contains(TOKEN_MARKER));
        assert_eq!(
            fs::read_to_string(&env).unwrap(),
            "ARTIGO2MD_API_PORT=8778\n"
        );
        // Um caminho que não serve volta com o motivo, sem erro.
        let bad = pick_result(&fx.ctx, Some("relativo".to_string()));
        assert_eq!(bad.check.status, TokenFileStatus::NotAbsolute);
        // Seletor fechado: `path` nulo e a configuração atual (nada registrado ainda).
        let closed = pick_result(&fx.ctx, None);
        assert_eq!(closed.path, None);
        assert_eq!(closed.check.status, TokenFileStatus::NotConfigured);
        let json = serde_json::to_value(&closed).unwrap();
        assert_eq!(json["path"], Value::Null);
        assert_eq!(json["check"]["status"], "notConfigured");
    }

    #[test]
    fn no_command_response_type_has_a_field_that_could_hold_a_secret() {
        // Os tipos de resposta desta área só têm os campos do data-model (caminho, estado, texto de comando).
        let pick = TokenFilePick {
            path: None,
            check: TunnelConfig::not_configured(),
        };
        let mut keys: Vec<String> = serde_json::to_value(&pick)
            .unwrap()
            .as_object()
            .unwrap()
            .keys()
            .cloned()
            .collect();
        keys.sort_unstable();
        assert_eq!(keys, ["check", "path"]);
        let cfg = serde_json::to_value(TunnelConfig::not_configured()).unwrap();
        let mut cfg_keys: Vec<&str> = cfg
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        cfg_keys.sort_unstable();
        assert_eq!(cfg_keys, ["status", "tokenFile", "wideMode"]);
        let settings = serde_json::to_value(SharingSettings::default()).unwrap();
        let mut set_keys: Vec<&str> = settings
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        set_keys.sort_unstable();
        assert_eq!(set_keys, ["exitPolicy", "publicAddress", "schemaVersion"]);
    }
}
