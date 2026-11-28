//! Seleções por token e diálogos nativos (FR-010, FR-012, FR-018, FR-019; research Decisions 3 e 4).
//!
//! Os caminhos escolhidos (diálogo ou arrastar e soltar) ficam só aqui, no Rust. A interface recebe
//! um `selectionId` opaco, nomes de exibição e tipos; um id desconhecido, já usado ou expirado é
//! recusado (`selectionExpired`).
use std::collections::hash_map::RandomState;
use std::collections::VecDeque;
use std::fs;
use std::hash::{BuildHasher, Hasher};
use std::path::PathBuf;
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::Mutex;

use tauri::ipc::Channel;
use tauri::{AppHandle, State};
use tauri_plugin_dialog::DialogExt;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::MAX_PENDING_SELECTIONS;
use crate::paths::has_extension;
use crate::project_model::{
    DragDropSignal, DragDropSignalType, SelectionInfo, SelectionItem, SelectionItemKind,
};
use crate::state::AppState;

/// Item pendente: caminho CANÔNICO (atalhos já resolvidos) e o nome com que aparece na interface.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PendingItem {
    pub path: PathBuf,
    pub display_name: String,
    pub kind: SelectionItemKind,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PendingSelection {
    pub items: Vec<PendingItem>,
    pub ignored: Vec<String>,
}

/// Nome de exibição de um caminho (último componente; sem caminho absoluto).
fn display_name_of(path: &std::path::Path) -> String {
    path.file_name()
        .map(|n| n.to_string_lossy().into_owned())
        .unwrap_or_else(|| "(sem nome)".to_string())
}

/// Classifica caminhos escolhidos: pasta e arquivo `.pdf` regular viram itens (pelo caminho
/// canônico, FR-046); o resto vai para `ignored`. Caminho canônico que não é UTF-8 também é
/// ignorado (a API só aceita JSON UTF-8, FR-045). O mesmo destino canônico entra uma única vez.
pub fn classify_paths(paths: Vec<PathBuf>) -> PendingSelection {
    let mut items: Vec<PendingItem> = Vec::new();
    let mut ignored: Vec<String> = Vec::new();
    for path in paths {
        let name = display_name_of(&path);
        let Ok(canonical) = fs::canonicalize(&path) else {
            ignored.push(name);
            continue;
        };
        if canonical.to_str().is_none() {
            ignored.push(name);
            continue;
        }
        let kind = match fs::metadata(&canonical) {
            Ok(m) if m.is_dir() => SelectionItemKind::Folder,
            Ok(m) if m.is_file() && has_extension(&display_name_of(&canonical), "pdf") => {
                SelectionItemKind::Pdf
            }
            _ => {
                ignored.push(name);
                continue;
            }
        };
        if items.iter().any(|i| i.path == canonical) {
            continue;
        }
        items.push(PendingItem {
            path: canonical,
            display_name: name,
            kind,
        });
    }
    PendingSelection { items, ignored }
}

/// Seleções pendentes de uso único; no máximo `MAX_PENDING_SELECTIONS` (a mais antiga sai).
pub struct SelectionStore {
    pending: Mutex<VecDeque<(String, PendingSelection)>>,
    counter: AtomicU64,
}

impl Default for SelectionStore {
    fn default() -> Self {
        Self::new()
    }
}

impl SelectionStore {
    pub fn new() -> Self {
        Self {
            pending: Mutex::new(VecDeque::new()),
            counter: AtomicU64::new(0),
        }
    }

    /// Id opaco e único: contador (nunca repete) misturado a uma semente aleatória do processo.
    fn new_id(&self) -> String {
        let n = self.counter.fetch_add(1, Ordering::SeqCst);
        let mut hasher = RandomState::new().build_hasher();
        hasher.write_u64(n);
        format!("sel-{:016x}{:08x}", hasher.finish(), n)
    }

    /// Guarda a seleção e devolve só o que a interface pode ver.
    pub fn register(&self, selection: PendingSelection) -> SelectionInfo {
        let id = self.new_id();
        let info = SelectionInfo {
            selection_id: id.clone(),
            items: selection
                .items
                .iter()
                .map(|i| SelectionItem {
                    display_name: i.display_name.clone(),
                    kind: i.kind,
                })
                .collect(),
            ignored: selection.ignored.clone(),
        };
        let mut pending = self.pending.lock().unwrap_or_else(|p| p.into_inner());
        pending.push_back((id, selection));
        while pending.len() > MAX_PENDING_SELECTIONS {
            pending.pop_front();
        }
        info
    }

    /// Consome a seleção (uso único). Desconhecida, já usada ou expirada → `selectionExpired`.
    pub fn take(&self, id: &str) -> AppResult<PendingSelection> {
        let mut pending = self.pending.lock().unwrap_or_else(|p| p.into_inner());
        match pending.iter().position(|(k, _)| k == id) {
            Some(index) => Ok(pending
                .remove(index)
                .map(|(_, s)| s)
                .unwrap_or(PendingSelection {
                    items: Vec::new(),
                    ignored: Vec::new(),
                })),
            None => Err(AppError::new(
                ErrorCode::SelectionExpired,
                "seleção desconhecida ou já usada",
            )),
        }
    }

    /// Descarta sem erro (id desconhecido também é aceito).
    pub fn discard(&self, id: &str) {
        let mut pending = self.pending.lock().unwrap_or_else(|p| p.into_inner());
        pending.retain(|(k, _)| k != id);
    }

    pub fn len(&self) -> usize {
        self.pending.lock().unwrap_or_else(|p| p.into_inner()).len()
    }

    pub fn is_empty(&self) -> bool {
        self.len() == 0
    }
}

/// Sinal de arrastar e soltar para a interface; em `Drop` os caminhos viram seleção pendente.
/// Sem canal registrado (`watch_drag_drop` não foi chamado) nada é guardado nem enviado.
pub fn handle_drag_drop(state: &AppState, signal_type: DragDropSignalType, paths: Vec<PathBuf>) {
    let Some(channel) = state.drag_drop_channel() else {
        return;
    };
    let selection = match signal_type {
        DragDropSignalType::Drop => Some(state.selections.register(classify_paths(paths))),
        _ => None,
    };
    // Falha ao enviar (interface fechada) não é erro do app.
    let _ = channel.send(DragDropSignal {
        signal_type,
        selection,
    });
}

/// Abre o diálogo nativo (pasta ou arquivo PDF) e devolve a seleção; cancelar devolve `null`.
#[tauri::command]
pub async fn pick_source(
    app: AppHandle,
    state: State<'_, AppState>,
    kind: String,
) -> Result<Option<SelectionInfo>, AppError> {
    let folder = match kind.as_str() {
        "folder" => true,
        "file" => false,
        _ => {
            return state.logged(Err(AppError::new(
                ErrorCode::Io,
                "tipo de seleção inválido",
            )));
        }
    };
    let picked = tauri::async_runtime::spawn_blocking(move || {
        let dialog = app.dialog().file();
        if folder {
            dialog.blocking_pick_folder()
        } else {
            dialog.add_filter("PDF", &["pdf"]).blocking_pick_file()
        }
    })
    .await
    .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()));
    let result = picked.and_then(|choice| match choice {
        None => Ok(None),
        Some(file) => {
            let path = file
                .into_path()
                .map_err(|e| AppError::new(ErrorCode::Io, e.to_string()))?;
            Ok(Some(state.selections.register(classify_paths(vec![path]))))
        }
    });
    state.logged(result)
}

#[tauri::command]
pub fn discard_selection(
    state: State<'_, AppState>,
    selection_id: String,
) -> Result<Option<()>, AppError> {
    state.selections.discard(&selection_id);
    Ok(None)
}

#[tauri::command]
pub fn watch_drag_drop(
    state: State<'_, AppState>,
    on_event: Channel<DragDropSignal>,
) -> Result<Option<()>, AppError> {
    state.set_drag_drop_channel(Some(on_event));
    Ok(None)
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::os::unix::fs::symlink;

    fn tree() -> (tempfile::TempDir, PathBuf) {
        let tmp = tempfile::tempdir().unwrap();
        let root = fs::canonicalize(tmp.path()).unwrap();
        fs::create_dir_all(root.join("pasta")).unwrap();
        fs::write(root.join("a.pdf"), b"%PDF-1.4").unwrap();
        fs::write(root.join("b.PDF"), b"%PDF-1.4").unwrap();
        fs::write(root.join("nota.txt"), b"x").unwrap();
        (tmp, root)
    }

    fn selection_of(names: &[&str]) -> PendingSelection {
        PendingSelection {
            items: names
                .iter()
                .map(|n| PendingItem {
                    path: PathBuf::from(format!("/tmp/{n}")),
                    display_name: (*n).to_string(),
                    kind: SelectionItemKind::Pdf,
                })
                .collect(),
            ignored: vec![],
        }
    }

    #[test]
    fn selection_is_single_use() {
        let store = SelectionStore::new();
        let info = store.register(selection_of(&["x.pdf"]));
        assert_eq!(info.items.len(), 1);
        assert!(store.take(&info.selection_id).is_ok());
        let e = store.take(&info.selection_id).unwrap_err();
        assert_eq!(e.code, ErrorCode::SelectionExpired);
    }

    #[test]
    fn unknown_id_is_expired_and_discard_is_silent() {
        let store = SelectionStore::new();
        assert_eq!(
            store.take("sel-inexistente").unwrap_err().code,
            ErrorCode::SelectionExpired
        );
        store.discard("sel-inexistente");
        let info = store.register(selection_of(&["x.pdf"]));
        store.discard(&info.selection_id);
        assert!(store.is_empty());
        assert_eq!(
            store.take(&info.selection_id).unwrap_err().code,
            ErrorCode::SelectionExpired
        );
    }

    #[test]
    fn at_most_sixteen_pending_and_the_oldest_leaves() {
        let store = SelectionStore::new();
        let mut ids = Vec::new();
        for i in 0..(MAX_PENDING_SELECTIONS + 3) {
            ids.push(
                store
                    .register(selection_of(&[&format!("{i}.pdf")]))
                    .selection_id,
            );
        }
        assert_eq!(store.len(), MAX_PENDING_SELECTIONS);
        for old in &ids[..3] {
            assert_eq!(
                store.take(old).unwrap_err().code,
                ErrorCode::SelectionExpired
            );
        }
        for recent in &ids[3..] {
            assert!(store.take(recent).is_ok());
        }
    }

    #[test]
    fn ids_are_unique_and_opaque() {
        let store = SelectionStore::new();
        let a = store.register(selection_of(&["a.pdf"])).selection_id;
        let b = store.register(selection_of(&["a.pdf"])).selection_id;
        assert_ne!(a, b);
        assert!(a.starts_with("sel-"));
        assert!(!a.contains('/'));
    }

    #[test]
    fn interface_never_sees_absolute_paths() {
        let (_t, root) = tree();
        let store = SelectionStore::new();
        let info = store.register(classify_paths(vec![root.join("a.pdf"), root.join("pasta")]));
        let json = serde_json::to_string(&info).unwrap();
        assert!(!json.contains(root.to_str().unwrap()));
        assert_eq!(info.items[0].display_name, "a.pdf");
        assert_eq!(info.items[1].kind, SelectionItemKind::Folder);
    }

    #[test]
    fn items_that_are_not_folder_nor_pdf_go_to_ignored() {
        let (_t, root) = tree();
        let sel = classify_paths(vec![
            root.join("a.pdf"),
            root.join("b.PDF"),
            root.join("nota.txt"),
            root.join("nao-existe.pdf"),
            root.join("pasta"),
        ]);
        let names: Vec<_> = sel.items.iter().map(|i| i.display_name.as_str()).collect();
        assert_eq!(names, ["a.pdf", "b.PDF", "pasta"]);
        assert_eq!(sel.ignored, ["nota.txt", "nao-existe.pdf"]);
    }

    #[test]
    fn standalone_shortcut_to_pdf_uses_the_canonical_path() {
        let (_t, root) = tree();
        symlink(root.join("a.pdf"), root.join("atalho.pdf")).unwrap();
        let sel = classify_paths(vec![root.join("atalho.pdf")]);
        assert_eq!(sel.items.len(), 1);
        assert_eq!(sel.items[0].path, root.join("a.pdf"));
        assert_eq!(sel.items[0].display_name, "atalho.pdf");
        assert_eq!(sel.items[0].kind, SelectionItemKind::Pdf);
    }

    #[test]
    fn shortcut_to_something_that_is_not_a_regular_pdf_is_ignored() {
        let (_t, root) = tree();
        symlink(root.join("nota.txt"), root.join("para-texto.pdf")).unwrap();
        symlink(root.join("nao-existe.pdf"), root.join("quebrado.pdf")).unwrap();
        let sel = classify_paths(vec![root.join("para-texto.pdf"), root.join("quebrado.pdf")]);
        assert!(sel.items.is_empty());
        assert_eq!(sel.ignored, ["para-texto.pdf", "quebrado.pdf"]);
    }

    #[test]
    fn same_canonical_target_enters_once() {
        let (_t, root) = tree();
        symlink(root.join("a.pdf"), root.join("outro.pdf")).unwrap();
        let sel = classify_paths(vec![root.join("a.pdf"), root.join("outro.pdf")]);
        assert_eq!(sel.items.len(), 1);
        assert_eq!(sel.items[0].path, root.join("a.pdf"));
    }

    #[test]
    fn drag_drop_without_channel_keeps_nothing() {
        let tmp = tempfile::tempdir().unwrap();
        let state = AppState::new(tmp.path().join("c"), tmp.path().join("l"));
        handle_drag_drop(
            &state,
            DragDropSignalType::Drop,
            vec![tmp.path().to_path_buf()],
        );
        assert!(state.selections.is_empty());
    }

    /// 4.1.6: nenhum comando novo recebe caminho absoluto, URL, host ou porta como argumento de operação.
    #[test]
    fn new_command_signatures_take_no_path_url_host_or_port() {
        let forbidden_types = ["PathBuf", "&Path", "Path", "Url"];
        let forbidden_names = ["path", "url", "host", "port", "uri", "dir"];
        let mut checked = 0;
        for file in [
            "selection.rs",
            "project_commands.rs",
            "add_commands.rs",
            "project_tree.rs",
        ] {
            let full = std::path::Path::new(env!("CARGO_MANIFEST_DIR"))
                .join("src")
                .join(file);
            let Ok(text) = fs::read_to_string(&full) else {
                continue;
            };
            let mut rest = text.as_str();
            while let Some(i) = rest.find("#[tauri::command]") {
                rest = &rest[i + "#[tauri::command]".len()..];
                let open = rest.find('(').unwrap();
                let close = rest.find(") ->").unwrap_or_else(|| rest.find(")").unwrap());
                let params = &rest[open + 1..close];
                for param in params.split(',') {
                    let Some((name, ty)) = param.split_once(':') else {
                        continue;
                    };
                    let (name, ty) = (name.trim(), ty.trim());
                    assert!(
                        !forbidden_names
                            .iter()
                            .any(|f| name.split('_').any(|p| p == *f)),
                        "{file}: parametro `{name}` suspeito"
                    );
                    assert!(
                        !forbidden_types.contains(&ty),
                        "{file}: tipo `{ty}` suspeito em `{name}`"
                    );
                    checked += 1;
                }
            }
        }
        assert!(checked >= 8, "varredura viu poucos parametros ({checked})");
    }
}
