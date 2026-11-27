//! Comandos Tauri (contracts/commands.md). Os comandos são `async` e finos: a lógica testável
//! fica nas funções puras (`startup_state`, `open_folder_path`) e nos módulos de domínio.

use std::path::Path;

use tauri::{AppHandle, State};
use tauri_plugin_dialog::DialogExt;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::model::{
    ListDirResponse, MarkdownDocument, OpenFolderInfo, OpenFolderResponse, PickDataDirResponse,
    ResetSettingsResponse, ResolveLinkResponse, StartupState, UserSettings, Warning,
};
use crate::paths::canonical_root;
use crate::state::AppState;
use crate::{data_dir, document, fs_tree, image, link};

fn folder_info(root: &Path) -> OpenFolderInfo {
    let display_name = root
        .file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| root.display().to_string());
    OpenFolderInfo { display_name }
}

/// `get_startup_state`: configurações (ou padrões), avisos e a pasta reaberta a partir de
/// `lastFolder` (FR-007, FR-023, FR-028).
pub fn startup_state(state: &AppState) -> AppResult<StartupState> {
    let outcome = state.settings.load();
    let mut warnings = Vec::new();
    if outcome.reset {
        warnings.push(Warning::SettingsReset);
    }
    let settings = outcome.settings;
    let mut folder = None;

    state.set_root(None);
    if let Some(last) = settings.last_folder.clone() {
        match canonical_root(Path::new(&last)) {
            Ok(root) => {
                folder = Some(folder_info(&root));
                state.set_root(Some(root));
            }
            Err(e) => {
                state.log.error(e.code.as_str(), e.detail());
                warnings.push(Warning::LastFolderUnavailable);
                // Só regrava quando o arquivo estava válido: um arquivo inválido não é
                // sobrescrito até a próxima gravação pedida pela pessoa (data-model.md).
                if !outcome.reset {
                    if let Err(w) = state.settings.set_last_folder(None) {
                        state.log.error(w.code.as_str(), w.detail());
                    }
                }
            }
        }
    }
    // A interface recebe as configurações sem `lastFolder` nem `dataDir` (plan.md, "Fronteira de
    // confiança"); a pasta de dados vai à parte, em `DataDirInfo`, com `available` calculado agora.
    let data_dir = data_dir::info(&settings);
    Ok(StartupState {
        settings: settings.into(),
        warnings,
        folder,
        data_dir,
    })
}

/// Efeito de `open_folder` depois que o diálogo devolveu um caminho: guarda a raiz canonizada
/// no estado e grava `lastFolder` (FR-007, FR-022).
pub fn open_folder_path(state: &AppState, picked: &Path) -> AppResult<OpenFolderResponse> {
    let root = canonical_root(picked)?;
    let as_text = root
        .to_str()
        .ok_or_else(|| AppError::new(ErrorCode::Io, "caminho da pasta não é UTF-8"))?
        .to_string();
    let info = folder_info(&root);
    state.set_root(Some(root));
    if let Err(e) = state.settings.set_last_folder(Some(as_text)) {
        // A pasta continua aberta nesta sessão; só a lembrança para a próxima falhou.
        state.log.error(e.code.as_str(), e.detail());
    }
    Ok(OpenFolderResponse { folder: Some(info) })
}

/// Efeito de `pick_data_dir` depois que o diálogo devolveu uma pasta: valida (FR-021), canoniza e
/// grava `dataDir`. Recusada, a configuração anterior fica intacta.
pub fn pick_data_dir_path(
    state: &AppState,
    picked: &Path,
    home: Option<&Path>,
) -> AppResult<PickDataDirResponse> {
    let dir = data_dir::validate_data_dir(picked, home)?;
    let as_text = dir
        .to_str()
        .ok_or_else(|| AppError::new(ErrorCode::Io, "caminho da pasta não é UTF-8"))?
        .to_string();
    let saved = state.settings.set_data_dir(Some(as_text))?;
    Ok(PickDataDirResponse {
        data_dir: data_dir::info(&saved),
    })
}

async fn run_blocking<T, F>(f: F) -> AppResult<T>
where
    T: Send + 'static,
    F: FnOnce() -> AppResult<T> + Send + 'static,
{
    tauri::async_runtime::spawn_blocking(f)
        .await
        .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?
}

#[tauri::command]
pub async fn get_startup_state(state: State<'_, AppState>) -> Result<StartupState, AppError> {
    state.logged(startup_state(&state))
}

#[tauri::command]
pub async fn open_folder(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<OpenFolderResponse, AppError> {
    // O diálogo nativo é aberto pelo Rust; a interface nunca informa o caminho (gate H1).
    let picked = run_blocking(move || Ok(app.dialog().file().blocking_pick_folder())).await;
    let result = match picked {
        Err(e) => Err(e),
        Ok(None) => Ok(OpenFolderResponse { folder: None }),
        Ok(Some(file_path)) => file_path
            .into_path()
            .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))
            .and_then(|path| open_folder_path(&state, &path)),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn list_dir(
    state: State<'_, AppState>,
    relative_path: String,
) -> Result<ListDirResponse, AppError> {
    let result = match state.current_root() {
        Ok(root) => run_blocking(move || fs_tree::list_dir(&root, &relative_path))
            .await
            .map(|entries| ListDirResponse { entries }),
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn read_markdown(
    state: State<'_, AppState>,
    relative_path: String,
) -> Result<MarkdownDocument, AppError> {
    let result = match state.current_root() {
        Ok(root) => run_blocking(move || document::read_markdown(&root, &relative_path)).await,
        Err(e) => Err(e),
    };
    state.logged(result)
}

#[tauri::command]
pub async fn read_image(
    state: State<'_, AppState>,
    document_path: String,
    src: String,
) -> Result<tauri::ipc::Response, AppError> {
    let result = match state.current_root() {
        Ok(root) => run_blocking(move || image::read_image(&root, &document_path, &src)).await,
        Err(e) => Err(e),
    };
    state.logged(result).map(tauri::ipc::Response::new)
}

#[tauri::command]
pub async fn resolve_link(
    state: State<'_, AppState>,
    document_path: String,
    href: String,
) -> Result<ResolveLinkResponse, AppError> {
    let result = match state.current_root() {
        Ok(root) => run_blocking(move || link::resolve_link(&root, &document_path, &href))
            .await
            .map(|relative_path| ResolveLinkResponse { relative_path }),
        Err(e) => Err(e),
    };
    state.logged(result)
}

/// Recebe o JSON cru para devolver `invalidSettings` (e não um erro genérico de deserialização
/// do Tauri) quando o valor foge do esquema.
#[tauri::command]
pub async fn save_settings(
    state: State<'_, AppState>,
    settings: serde_json::Value,
) -> Result<UserSettings, AppError> {
    state.logged(state.settings.save_user(&settings).map(UserSettings::from))
}

#[tauri::command]
pub async fn reset_settings(state: State<'_, AppState>) -> Result<ResetSettingsResponse, AppError> {
    state.logged(state.settings.reset().map(|s| ResetSettingsResponse {
        data_dir: data_dir::info(&s),
        settings: s.into(),
    }))
}

/// Pasta de dados do host (FR-021): o diálogo nativo é aberto pelo Rust; a interface nunca informa
/// o caminho. Cancelar devolve `dataDir: null` sem mudar nada.
#[tauri::command]
pub async fn pick_data_dir(
    app: AppHandle,
    state: State<'_, AppState>,
) -> Result<PickDataDirResponse, AppError> {
    let picked = run_blocking(move || Ok(app.dialog().file().blocking_pick_folder())).await;
    let result = match picked {
        Err(e) => Err(e),
        Ok(None) => Ok(PickDataDirResponse { data_dir: None }),
        Ok(Some(file_path)) => file_path
            .into_path()
            .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))
            .and_then(|path| pick_data_dir_path(&state, &path, data_dir::home_dir().as_deref())),
    };
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::model::AppSettings;
    use serde_json::{json, Value};
    use std::fs;
    use std::os::unix::fs::{symlink, PermissionsExt};

    fn new_state(tmp: &tempfile::TempDir) -> AppState {
        AppState::new(tmp.path().join("config"), tmp.path().join("logs"))
    }

    #[test]
    fn startup_without_settings_has_defaults_and_no_folder() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        let s = startup_state(&state).unwrap();
        assert_eq!(s.settings, UserSettings::from(AppSettings::default()));
        assert!(s.warnings.is_empty());
        assert!(s.folder.is_none());
        assert!(state.current_root().is_err());
    }

    #[test]
    fn startup_exposes_data_dir_info_with_availability() {
        let tmp = tempfile::tempdir().unwrap();
        let dados = tmp.path().join("dados");
        fs::create_dir(&dados).unwrap();
        let state = new_state(&tmp);
        assert!(startup_state(&state).unwrap().data_dir.is_none());

        let picked = pick_data_dir_path(&state, &dados, None).unwrap();
        let info = picked.data_dir.unwrap();
        assert!(info.available);
        assert_eq!(
            info.path,
            fs::canonicalize(&dados).unwrap().to_str().unwrap()
        );

        // Reabrir o app: a mesma pasta continua configurada (SC-011).
        let reopened = startup_state(&new_state(&tmp)).unwrap();
        assert_eq!(reopened.data_dir.as_ref().unwrap().path, info.path);
        assert!(reopened.data_dir.unwrap().available);

        // A pasta some do disco: continua configurada, mas `available: false`.
        fs::remove_dir(&dados).unwrap();
        let gone = startup_state(&new_state(&tmp)).unwrap().data_dir.unwrap();
        assert_eq!(gone.path, info.path);
        assert!(!gone.available);
        assert!(startup_state(&new_state(&tmp)).unwrap().warnings.is_empty());
    }

    #[test]
    fn refused_data_dir_keeps_the_previous_one() {
        let tmp = tempfile::tempdir().unwrap();
        let home = tmp.path().join("home");
        let bom = home.join("dados");
        fs::create_dir_all(&bom).unwrap();
        let arquivo = tmp.path().join("arquivo.txt");
        fs::write(&arquivo, "x").unwrap();
        let state = new_state(&tmp);
        pick_data_dir_path(&state, &bom, Some(&home)).unwrap();
        let before = state.settings.load().settings;

        for (bad, code) in [
            (home.clone(), ErrorCode::InvalidDataDir),
            (Path::new("/").to_path_buf(), ErrorCode::InvalidDataDir),
            (arquivo, ErrorCode::InvalidDataDir),
            (tmp.path().join("nao-existe"), ErrorCode::FolderUnavailable),
        ] {
            let e = pick_data_dir_path(&state, &bad, Some(&home)).unwrap_err();
            assert_eq!(e.code, code, "{}", bad.display());
        }
        assert_eq!(state.settings.load().settings, before);
    }

    #[test]
    fn reset_clears_data_dir_and_returns_it_null() {
        let tmp = tempfile::tempdir().unwrap();
        let dados = tmp.path().join("dados");
        fs::create_dir(&dados).unwrap();
        let state = new_state(&tmp);
        pick_data_dir_path(&state, &dados, None).unwrap();
        let reset = state.settings.reset().unwrap();
        let wire = ResetSettingsResponse {
            data_dir: data_dir::info(&reset),
            settings: reset.into(),
        };
        assert!(wire.data_dir.is_none());
        assert_eq!(wire.settings.api_port, 8778);
        assert!(startup_state(&new_state(&tmp)).unwrap().data_dir.is_none());
    }

    #[test]
    fn open_folder_remembers_last_folder_and_startup_reopens_it() {
        let tmp = tempfile::tempdir().unwrap();
        let sample = tmp.path().join("sample");
        fs::create_dir(&sample).unwrap();
        let state = new_state(&tmp);
        let res = open_folder_path(&state, &sample).unwrap();
        assert_eq!(res.folder.unwrap().display_name, "sample");
        assert!(state.current_root().is_ok());

        // Novo "processo": estado novo sobre o mesmo diretório de configuração.
        let state2 = new_state(&tmp);
        let s = startup_state(&state2).unwrap();
        assert_eq!(s.folder.unwrap().display_name, "sample");
        assert!(s.warnings.is_empty());
        assert!(state2.current_root().is_ok());
    }

    #[test]
    fn removed_last_folder_warns_and_clears_last_folder() {
        let tmp = tempfile::tempdir().unwrap();
        let sample = tmp.path().join("sample");
        fs::create_dir(&sample).unwrap();
        open_folder_path(&new_state(&tmp), &sample).unwrap();
        fs::remove_dir(&sample).unwrap();

        let state = new_state(&tmp);
        let s = startup_state(&state).unwrap();
        assert_eq!(s.warnings, vec![Warning::LastFolderUnavailable]);
        assert!(s.folder.is_none());
        assert_eq!(state.settings.load().settings.last_folder, None);
        assert!(state.current_root().is_err());
        // O aviso não se repete na próxima abertura.
        let s2 = startup_state(&new_state(&tmp)).unwrap();
        assert!(s2.warnings.is_empty());
    }

    #[test]
    fn invalid_settings_file_warns_and_keeps_file_until_next_write() {
        let tmp = tempfile::tempdir().unwrap();
        fs::create_dir_all(tmp.path().join("config")).unwrap();
        fs::write(tmp.path().join("config/settings.json"), "{").unwrap();
        let s = startup_state(&new_state(&tmp)).unwrap();
        assert_eq!(s.warnings, vec![Warning::SettingsReset]);
        assert_eq!(s.settings, UserSettings::from(AppSettings::default()));
        assert_eq!(
            fs::read_to_string(tmp.path().join("config/settings.json")).unwrap(),
            "{"
        );
    }

    #[test]
    fn opening_a_missing_or_denied_folder_fails_without_changing_state() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        let e = open_folder_path(&state, &tmp.path().join("nao-existe")).unwrap_err();
        assert_eq!(e.code, ErrorCode::FolderUnavailable);

        let locked = tmp.path().join("trancada");
        fs::create_dir(&locked).unwrap();
        fs::set_permissions(&locked, fs::Permissions::from_mode(0o000)).unwrap();
        let privileged = fs::read_dir(&locked).is_ok();
        let result = open_folder_path(&state, &locked);
        fs::set_permissions(&locked, fs::Permissions::from_mode(0o755)).unwrap();
        if !privileged {
            assert_eq!(result.unwrap_err().code, ErrorCode::PermissionDenied);
        }
        assert!(state.current_root().is_err());
    }

    #[test]
    fn reading_without_open_folder_is_no_folder_open() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        assert_eq!(
            state.current_root().unwrap_err().code,
            ErrorCode::NoFolderOpen
        );
    }

    #[test]
    fn logged_errors_keep_technical_text_only_in_the_log() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        let r: AppResult<()> = Err(AppError::new(ErrorCode::NotFound, "/Users/x/segredo.md"));
        let err = state.logged(r).unwrap_err();
        let wire = serde_json::to_string(&err).unwrap();
        assert!(!wire.contains("segredo"));
        let log = fs::read_to_string(tmp.path().join("logs/artigo2md.log")).unwrap();
        assert!(log.contains("notFound /Users/x/segredo.md"));
    }

    /// Gera os JSON de exemplo de cada retorno para o teste de contrato do front
    /// (`desktop/tests/contract.test.ts`; quickstart, cenário 9).
    #[test]
    fn write_contract_samples() {
        let tmp = tempfile::tempdir().unwrap();
        let outside = tempfile::tempdir().unwrap();
        let sample = tmp.path().join("sample");
        fs::create_dir_all(sample.join("Artigos/imagens")).unwrap();
        fs::write(sample.join("Artigos/artigo.md"), "# Olá\n").unwrap();
        fs::write(sample.join("Artigos/links.md"), "[outro](artigo.md)").unwrap();
        fs::write(sample.join("binario.md"), [0xff, 0xfe, 0xc3, 0x28]).unwrap();
        fs::write(sample.join("notas.txt"), "x").unwrap();
        fs::write(sample.join(".env"), "x").unwrap();
        symlink(outside.path(), sample.join("atalho-fora")).unwrap();
        fs::create_dir(sample.join("trancada")).unwrap();

        let state = new_state(&tmp);
        let startup_before = serde_json::to_value(startup_state(&state).unwrap()).unwrap();
        let open = serde_json::to_value(open_folder_path(&state, &sample).unwrap()).unwrap();
        let root = state.current_root().unwrap();
        let list = serde_json::to_value(ListDirResponse {
            entries: fs_tree::list_dir(&root, "").unwrap(),
        })
        .unwrap();
        let doc =
            serde_json::to_value(document::read_markdown(&root, "Artigos/artigo.md").unwrap())
                .unwrap();
        let link = serde_json::to_value(ResolveLinkResponse {
            relative_path: link::resolve_link(&root, "Artigos/links.md", "artigo.md").unwrap(),
        })
        .unwrap();
        let saved = serde_json::to_value(
            state
                .settings
                .save_user(&json!({
                    "schemaVersion": 2, "appearance": "dark", "viewerFontSize": "large",
                    "sidebarCollapsed": true, "sidebarWidth": 300, "apiPort": 9001
                }))
                .map(UserSettings::from)
                .unwrap(),
        )
        .unwrap();
        let reset_settings = state.settings.reset().unwrap();
        let reset = serde_json::to_value(ResetSettingsResponse {
            data_dir: data_dir::info(&reset_settings),
            settings: reset_settings.into(),
        })
        .unwrap();
        // Pasta de dados: escolhida (disponível), depois removida (indisponível).
        let dados = tempfile::tempdir().unwrap();
        let picked = pick_data_dir_path(&state, dados.path(), None).unwrap();
        let pick_data_dir = serde_json::to_value(&picked).unwrap();
        let startup_with_data_dir = serde_json::to_value(startup_state(&state).unwrap()).unwrap();
        let canonical_dados = fs::canonicalize(dados.path()).unwrap();
        drop(dados);
        let startup_data_dir_gone = serde_json::to_value(startup_state(&state).unwrap()).unwrap();
        assert!(!canonical_dados.exists());
        state.settings.set_data_dir(None).unwrap();
        let startup_after = serde_json::to_value(startup_state(&new_state(&tmp)).unwrap()).unwrap();

        let mut errors = serde_json::Map::new();
        let err = |e: AppError| serde_json::to_value(e).unwrap();
        errors.insert(
            "outsideFolder".into(),
            err(document::read_markdown(&root, "../../x.md").unwrap_err()),
        );
        errors.insert(
            "notMarkdown".into(),
            err(document::read_markdown(&root, "notas.txt").unwrap_err()),
        );
        errors.insert(
            "notText".into(),
            err(document::read_markdown(&root, "binario.md").unwrap_err()),
        );
        errors.insert(
            "notFound".into(),
            err(document::read_markdown(&root, "nao.md").unwrap_err()),
        );
        errors.insert(
            "invalidPort".into(),
            err(state
                .settings
                .save_user(&json!({
                    "schemaVersion": 2, "appearance": "dark", "viewerFontSize": "large",
                    "sidebarCollapsed": true, "sidebarWidth": 300, "apiPort": 0
                }))
                .unwrap_err()),
        );
        errors.insert(
            "invalidDataDir".into(),
            err(pick_data_dir_path(&state, Path::new("/"), None).unwrap_err()),
        );
        errors.insert(
            "noFolderOpen".into(),
            err(new_state(&tmp).current_root().unwrap_err()),
        );
        errors.insert(
            "invalidSettings".into(),
            err(state
                .settings
                .save_user(&json!({"appearance": "roxo"}))
                .unwrap_err()),
        );

        let samples = json!({
            "getStartupState": startup_before,
            "getStartupStateWithFolder": startup_after,
            "openFolder": open,
            "listDir": list,
            "readMarkdown": doc,
            "resolveLink": link,
            "saveSettings": saved,
            "resetSettings": reset,
            "pickDataDir": pick_data_dir,
            "getStartupStateWithDataDir": startup_with_data_dir,
            "getStartupStateDataDirGone": startup_data_dir_gone,
            "errors": Value::Object(errors),
            // desktop-projects (tarefa 2.3.7): modelos IPC e erros novos, com chaves próprias para não
            // misturar com `errors` do desktop-shell.
            "projectModels": crate::project_model::contract_samples(),
            "projectErrors": crate::project_model::contract_error_samples(),
        });

        // Nenhuma resposta ao webview carrega `lastFolder` nem caminho absoluto da pasta aberta.
        let text = serde_json::to_string_pretty(&samples).unwrap();
        assert!(!text.contains("lastFolder"));
        assert!(!text.contains(tmp.path().to_str().unwrap()));
        // Erros nunca carregam caminho absoluto da máquina para a interface.
        let errors_text = serde_json::to_string(&samples["errors"]).unwrap();
        assert!(!errors_text.contains("/var/") && !errors_text.contains("/private/"));
        let target = Path::new(env!("CARGO_MANIFEST_DIR")).join("target");
        fs::create_dir_all(&target).unwrap();
        fs::write(target.join("contract-samples.json"), text).unwrap();
    }
}
