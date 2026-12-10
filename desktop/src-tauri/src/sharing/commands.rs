//! Comandos Tauri do compartilhamento externo (contracts/tauri-commands.md): túnel, arquivo do token,
//! configurações e saída do app.
//!
//! O registro em `lib.rs` usa o prefixo `sharing::commands::` e o teste confere que nada fora da lista
//! fechada `SHARING_COMMANDS` é registrado e que nenhum nome contém palavra barrada pela guarda de nomes
//! (`project_commands::commands_exist_only_for_the_allowed_operations`). Convenções herdadas: trabalho
//! bloqueante em `run_blocking`, resultado por `AppState::logged` (registro mascarado), erro serializado como
//! `{code, detail: null}`. Nenhuma resposta traz o token do app nem o conteúdo do arquivo do token do túnel:
//! só o caminho registrado e o resultado da validação.

use std::collections::HashSet;
use std::sync::Arc;

use serde::{Deserialize, Serialize};
use serde_json::Value;
use tauri::ipc::Channel;
use tauri::{AppHandle, Manager, State};
use tauri_plugin_dialog::DialogExt;

use crate::api_client::assistant::assistant_not_configured_error;
use crate::api_client::gateway::{
    AccessRecordPage, IssueTokenBody, IssuedToken, RevokeTokenResult, TokenList,
};
use crate::api_client::ApiClient;
use crate::commands::run_blocking;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::sharing::cut::{self, CutResult};
use crate::sharing::exit::{ExitChoice, ExitCoordinator, ExitPrompt};
use crate::sharing::settings::{SharingSettings, SharingSettingsStore};
use crate::sharing::TunnelConfig;
use crate::stack::config::{api_port_and_token, StackContext};
use crate::stack::lifecycle::LifecycleOutcome;
use crate::stack::ops;
use crate::stack::secret::{Masker, Secret};
use crate::stack::InfraState;
use crate::state::AppState;

/// Comandos do módulo `sharing`, na ordem do contrato.
pub const SHARING_COMMANDS: [&str; 15] = [
    "tunnel_start",
    "tunnel_stop",
    "tunnel_manual_stop_command",
    "tunnel_token_file_pick",
    "tunnel_token_file_save",
    "sharing_settings_get",
    "sharing_settings_save",
    "sharing_exit_watch",
    "sharing_exit_decide",
    "gateway_token_issue",
    "gateway_token_list",
    "gateway_token_revoke",
    "gateway_access_records_list",
    "gateway_access_records_clear",
    "sharing_cut_all",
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

// ---- Tokens e registros (API local; contracts/tauri-commands.md, "Tokens e registros") ----

/// Cliente da API e token do app; sem token, o erro local do assistente (sem tocar a rede).
pub fn api_access(stack: &StackContext) -> AppResult<(ApiClient, Secret)> {
    let (port, token) = api_port_and_token(stack)?;
    let token = token.ok_or_else(assistant_not_configured_error)?;
    Ok((ApiClient::new(port)?, token))
}

/// Limite de tamanho do rótulo, em caracteres (`gateway-local-http.md`, "Códigos de erro": 1 a 200).
const LABEL_MAX_CHARS: usize = 200;

/// `IssueTokenInput` (data-model): os quatro campos da emissão, em camelCase no IPC.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct IssueTokenInput {
    pub label: String,
    pub project_ids: Vec<i64>,
    pub expires_at: String,
    pub cost_cap_usd: String,
}

/// Formato de `cost_cap_usd` na entrada (`gateway-local-http.md`): dígitos, ponto opcional e 1 a 6 casas depois
/// dele, ao menos um dígito antes do ponto, sem sinal, expoente, espaço nem vírgula, e valor maior que zero.
fn valid_cost_cap(text: &str) -> bool {
    let (int, frac) = match text.split_once('.') {
        Some((i, f)) => (i, Some(f)),
        None => (text, None),
    };
    let digits = |s: &str| s.bytes().all(|b| b.is_ascii_digit());
    if int.is_empty() || !digits(int) {
        return false;
    }
    if let Some(f) = frac {
        if !(1..=6).contains(&f.len()) || !digits(f) {
            return false;
        }
    }
    text.bytes().any(|b| (b'1'..=b'9').contains(&b))
}

fn invalid(detail: &'static str) -> AppError {
    AppError::new(ErrorCode::InvalidParams, detail)
}

/// Regras do app antes de enviar (data-model, `IssueTokenInput`): rótulo aparado de 1 a 200 caracteres sem
/// controle, ao menos um projeto sem repetição, validade preenchida e teto no formato do contrato. Os limites
/// superiores de validade e de teto NÃO existem aqui (FR-019): vêm da recusa da API.
impl TryFrom<IssueTokenInput> for IssueTokenBody {
    type Error = AppError;

    fn try_from(input: IssueTokenInput) -> AppResult<Self> {
        let label = input.label.trim().to_string();
        let chars = label.chars().count();
        if chars == 0 || chars > LABEL_MAX_CHARS || label.chars().any(char::is_control) {
            return Err(invalid("rótulo fora de 1 a 200 caracteres ou com controle"));
        }
        let mut seen = HashSet::new();
        if input.project_ids.is_empty()
            || input
                .project_ids
                .iter()
                .any(|id| *id <= 0 || !seen.insert(*id))
        {
            return Err(invalid("projetos ausentes, inválidos ou repetidos"));
        }
        let expires_at = input.expires_at.trim().to_string();
        if expires_at.is_empty() {
            return Err(invalid("validade ausente"));
        }
        if !valid_cost_cap(&input.cost_cap_usd) {
            return Err(invalid("teto fora do formato do contrato"));
        }
        Ok(IssueTokenBody {
            label,
            project_ids: input.project_ids,
            expires_at,
            cost_cap_usd: input.cost_cap_usd,
        })
    }
}

/// Emite o token. Nada é enviado se a entrada não passa nas regras do app; o valor devolvido é registrado em
/// `masker` pelo cliente antes de qualquer outro uso. Emitir não é repetido (falha de transporte = resultado
/// desconhecido; a interface manda conferir a lista).
pub async fn token_issue_with(
    client: &ApiClient,
    token: &Secret,
    masker: &mut Masker,
    input: IssueTokenInput,
) -> AppResult<IssuedToken> {
    let body = IssueTokenBody::try_from(input)?;
    client.issue_gateway_token(token, &body, masker).await
}

pub async fn token_list_with(
    client: &ApiClient,
    token: &Secret,
    limit: u32,
    offset: u32,
) -> AppResult<TokenList> {
    client.list_gateway_tokens(token, limit, offset).await
}

pub async fn token_revoke_with(
    client: &ApiClient,
    token: &Secret,
    token_id: u64,
) -> AppResult<RevokeTokenResult> {
    client.revoke_gateway_token(token, token_id).await
}

pub async fn records_list_with(
    client: &ApiClient,
    token: &Secret,
    token_id: u64,
    limit: u32,
    offset: u32,
) -> AppResult<AccessRecordPage> {
    client
        .list_access_records(token, token_id, limit, offset)
        .await
}

/// `null` (204 da API): só os registros do token somem; o token e o custo ficam.
pub async fn records_clear_with(
    client: &ApiClient,
    token: &Secret,
    token_id: u64,
) -> AppResult<Option<()>> {
    client.clear_access_records(token, token_id).await?;
    Ok(None)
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

#[tauri::command]
pub async fn gateway_token_issue(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    label: String,
    project_ids: Vec<i64>,
    expires_at: String,
    cost_cap_usd: String,
) -> Result<IssuedToken, AppError> {
    let result = async {
        let (client, token) = api_access(&stack)?;
        let input = IssueTokenInput {
            label,
            project_ids,
            expires_at,
            cost_cap_usd,
        };
        token_issue_with(&client, &token, &mut Masker::new(), input).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn gateway_token_list(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    limit: u32,
    offset: u32,
) -> Result<TokenList, AppError> {
    let result = async {
        let (client, token) = api_access(&stack)?;
        token_list_with(&client, &token, limit, offset).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn gateway_token_revoke(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    token_id: u64,
) -> Result<RevokeTokenResult, AppError> {
    let result = async {
        let (client, token) = api_access(&stack)?;
        token_revoke_with(&client, &token, token_id).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn gateway_access_records_list(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    token_id: u64,
    limit: u32,
    offset: u32,
) -> Result<AccessRecordPage, AppError> {
    let result = async {
        let (client, token) = api_access(&stack)?;
        records_list_with(&client, &token, token_id, limit, offset).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn gateway_access_records_clear(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    token_id: u64,
) -> Result<Option<()>, AppError> {
    let result = async {
        let (client, token) = api_access(&stack)?;
        records_clear_with(&client, &token, token_id).await
    }
    .await;
    state.logged(result)
}

/// Corta todo acesso externo: desliga o túnel (operação `CutAccess` do gate) e revoga todos os tokens ativos,
/// as duas partes independentes e em paralelo (FR-014, FR-015). Só um `confirmed` literalmente `true` executa
/// (`confirmationRequired` antes de qualquer outra coisa). Falhas ficam dentro do `CutResult`; nada é religado.
#[tauri::command]
pub async fn sharing_cut_all(
    app: AppHandle,
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    confirmed: Option<Value>,
) -> Result<CutResult, AppError> {
    let result = async {
        cut::require_confirmed(confirmed.as_ref())?;
        let access = api_access(&stack);
        let revoke = async move {
            let (client, token) = access?;
            client.revoke_all_gateway_tokens(&token).await
        };
        let tunnel_app = app.clone();
        let tunnel = move || {
            let stack = tunnel_app.state::<StackContext>();
            let infra = tunnel_app.state::<InfraState>();
            cut::tunnel_part(ops::cut_tunnel(&stack, &infra), || {
                ops::tunnel_manual_stop_command(&stack)
            })
        };
        Ok(cut::cut_all_with(tunnel, revoke).await)
    }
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
        // Títulos `### nome` e, na tabela "Tokens e registros", a primeira coluna `| \`nome\` |`.
        let mut headings: Vec<String> = md
            .lines()
            .filter_map(|l| l.strip_prefix("### "))
            .flat_map(|h| {
                h.split(" / ")
                    .map(|n| n.trim().to_string())
                    .collect::<Vec<_>>()
            })
            .collect();
        headings.extend(md.lines().filter_map(|l| {
            l.strip_prefix("| `")
                .and_then(|rest| rest.split_once("` |"))
                .map(|(name, _)| name.to_string())
        }));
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

    // ---- tokens e registros (tarefa 4.2) ----

    use crate::api_client::gateway::{AccessRecordPage, IssueTokenBody};
    use crate::stack::secret::{Masker, Secret};
    use crate::test_http::{error_json, ok_json, run, Canned, Captured, TestServer};
    use serde_json::json;

    const APP_TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";
    const ISSUED_VALUE: &str = "a2m_gw_valor-ficticio-de-teste-0123456789";

    fn gw_token(id: i64, state: &str) -> Value {
        json!({
            "id": id, "label": "Revisor", "project_ids": [1], "expires_at": "2026-12-31T00:00:00+00:00",
            "cost_cap_usd": "5.25", "state": state, "computed_usd": "0", "unpriced_responses": 0,
            "unpriced_limit": 3, "local_zero_responses": 0, "blocked_reason": null,
            "created_at": "2026-12-01T00:00:00+00:00",
            "revoked_at": if state == "revoked" { json!("2026-12-02T00:00:00+00:00") } else { Value::Null },
            "last_used_at": null
        })
    }

    fn gw_router(req: &Captured) -> Canned {
        let t = req.target.as_str();
        match (req.method.as_str(), t) {
            ("POST", "/v1/gateway/tokens") => {
                let mut v = gw_token(9, "active");
                v["token"] = json!(ISSUED_VALUE);
                ok_json(201, v)
            }
            ("GET", t) if t.starts_with("/v1/gateway/tokens?") => {
                ok_json(200, json!({"tokens": [gw_token(9, "active")]}))
            }
            ("POST", "/v1/gateway/tokens/9/revoke") => ok_json(
                200,
                json!({"token": gw_token(9, "revoked"), "cancelled_generations": 0}),
            ),
            ("GET", t) if t.starts_with("/v1/gateway/tokens/9/access-records?") => ok_json(
                200,
                json!({"token": gw_token(9, "active"), "access_records": [{
                    "id": 1, "occurred_at": "2026-12-02T00:00:00+00:00", "method": "PATCH",
                    "route": "/rota/{x}", "status": 299, "outcome": "resultado_novo",
                    "origin": null, "occurrences": 2, "source": "borda"}]}),
            ),
            ("DELETE", "/v1/gateway/tokens/9/access-records") => Canned {
                status: 204,
                headers: vec![],
                body: vec![],
            },
            _ => error_json(404, "not_found", "x"),
        }
    }

    fn input() -> IssueTokenInput {
        IssueTokenInput {
            label: "  Revisor externo  ".into(),
            project_ids: vec![1, 2],
            expires_at: "2026-12-31T12:00:00-03:00".into(),
            cost_cap_usd: "5.25".into(),
        }
    }

    #[test]
    fn the_five_token_and_record_commands_are_in_the_closed_list() {
        for name in [
            "gateway_token_issue",
            "gateway_token_list",
            "gateway_token_revoke",
            "gateway_access_records_list",
            "gateway_access_records_clear",
        ] {
            assert!(SHARING_COMMANDS.contains(&name), "{name}");
        }
    }

    #[test]
    fn issue_sends_the_contract_body_with_the_label_trimmed_and_returns_the_value_once() {
        let server = TestServer::start(gw_router);
        let mut masker = Masker::new();
        let issued = run(token_issue_with(
            &server.client(),
            &Secret::new(APP_TOKEN),
            &mut masker,
            input(),
        ))
        .unwrap();
        assert_eq!(issued.token, ISSUED_VALUE);
        assert_eq!(
            server.requests()[0].json(),
            json!({"label": "Revisor externo", "project_ids": [1, 2],
                   "expires_at": "2026-12-31T12:00:00-03:00", "cost_cap_usd": "5.25"})
        );
        assert!(!masker.mask(ISSUED_VALUE).as_str().contains(ISSUED_VALUE));
    }

    #[test]
    fn invalid_input_is_refused_before_any_request() {
        let server = TestServer::start(gw_router);
        let c = server.client();
        let bad: Vec<IssueTokenInput> = vec![
            IssueTokenInput {
                label: "   ".into(),
                ..input()
            },
            IssueTokenInput {
                label: "a".repeat(201),
                ..input()
            },
            IssueTokenInput {
                label: "com\ncontrole".into(),
                ..input()
            },
            IssueTokenInput {
                project_ids: vec![],
                ..input()
            },
            IssueTokenInput {
                project_ids: vec![1, 1],
                ..input()
            },
            IssueTokenInput {
                project_ids: vec![0],
                ..input()
            },
            IssueTokenInput {
                expires_at: " ".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "1,5".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "1e2".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: ".5".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "-1".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "1.1234567".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "0".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "0.00".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: " 5".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "1 000".into(),
                ..input()
            },
            IssueTokenInput {
                cost_cap_usd: "5.".into(),
                ..input()
            },
        ];
        for item in bad {
            let label = item.label.clone();
            let cap = item.cost_cap_usd.clone();
            let err = run(token_issue_with(
                &c,
                &Secret::new(APP_TOKEN),
                &mut Masker::new(),
                item,
            ))
            .unwrap_err();
            assert_eq!(err.code, ErrorCode::InvalidParams, "{label:?} {cap:?}");
        }
        assert!(server.requests().is_empty());
        for ok in ["5", "5.25", "0.000001", "10", "0.5"] {
            let item = IssueTokenInput {
                cost_cap_usd: ok.into(),
                ..input()
            };
            assert!(IssueTokenBody::try_from(item).is_ok(), "{ok}");
        }
    }

    #[test]
    fn list_uses_the_limit_and_offset_asked_and_returns_only_items() {
        let server = TestServer::start(gw_router);
        let list = run(token_list_with(
            &server.client(),
            &Secret::new(APP_TOKEN),
            100,
            200,
        ))
        .unwrap();
        assert_eq!(list.tokens.len(), 1);
        assert_eq!(
            server.requests()[0].target,
            "/v1/gateway/tokens?limit=100&offset=200"
        );
    }

    #[test]
    fn revoking_an_already_revoked_token_is_a_success_without_a_new_effect() {
        let server = TestServer::start(gw_router);
        let c = server.client();
        let t = Secret::new(APP_TOKEN);
        for _ in 0..2 {
            let r = run(token_revoke_with(&c, &t, 9)).unwrap();
            assert_eq!(r.token.state, "revoked");
            assert_eq!(r.cancelled_generations, 0);
        }
    }

    #[test]
    fn unknown_outcome_method_and_source_cross_the_ipc_without_error() {
        let server = TestServer::start(gw_router);
        let page: AccessRecordPage = run(records_list_with(
            &server.client(),
            &Secret::new(APP_TOKEN),
            9,
            100,
            0,
        ))
        .unwrap();
        let ipc = serde_json::to_value(&page).unwrap();
        let rec = &ipc["access_records"][0];
        assert_eq!(rec["outcome"], "resultado_novo");
        assert_eq!(rec["method"], "PATCH");
        assert_eq!(rec["source"], "borda");
        assert_eq!(rec["origin"], Value::Null);
        assert_eq!(rec["status"], 299);
    }

    #[test]
    fn clearing_records_answers_null_and_is_idempotent() {
        let server = TestServer::start(gw_router);
        let c = server.client();
        let t = Secret::new(APP_TOKEN);
        for _ in 0..2 {
            let r = run(records_clear_with(&c, &t, 9)).unwrap();
            assert_eq!(serde_json::to_value(r).unwrap(), Value::Null);
        }
    }

    #[test]
    fn without_the_app_token_the_error_is_local_and_the_network_is_not_touched() {
        let f = fx(true);
        let err = api_access(&f.ctx).err().unwrap();
        let info = err.api().unwrap();
        assert_eq!(
            (info.status, info.code.as_str()),
            (503, "assistant_not_configured")
        );
    }

    #[test]
    fn the_issue_response_is_the_only_type_that_carries_a_token_value() {
        let server = TestServer::start(gw_router);
        let issued = run(token_issue_with(
            &server.client(),
            &Secret::new(APP_TOKEN),
            &mut Masker::new(),
            input(),
        ))
        .unwrap();
        let ipc = serde_json::to_value(&issued).unwrap();
        let mut keys: Vec<&str> = ipc
            .as_object()
            .unwrap()
            .keys()
            .map(String::as_str)
            .collect();
        keys.sort_unstable();
        assert_eq!(keys, ["gatewayToken", "token"]);
        assert!(!ipc.to_string().contains(APP_TOKEN));
    }

    #[test]
    fn the_cut_command_is_in_the_list_and_confirms_before_touching_anything() {
        assert!(SHARING_COMMANDS.contains(&"sharing_cut_all"));
        let source = include_str!("commands.rs");
        let (production, _) = source.split_once("#[cfg(test)]").unwrap();
        let body = production
            .split("pub async fn sharing_cut_all")
            .nth(1)
            .expect("comando sharing_cut_all");
        let confirm = body.find("cut::require_confirmed").expect("confirmação");
        for later in ["api_access", "cut_tunnel", "cut_all_with"] {
            let at = body.find(later).unwrap_or_else(|| panic!("{later}"));
            assert!(confirm < at, "a confirmação vem antes de {later}");
        }
    }
}
