// Núcleo Rust do app desktop (plan.md). Todo acesso ao disco e todo confinamento de caminho
// ficam aqui; a interface só recebe dados já validados.

pub mod add_commands;
pub mod api_client;
pub mod api_types;
pub mod cancel;
pub mod commands;
pub mod copy;
pub mod data_dir;
pub mod document;
pub mod error;
pub mod fs_tree;
pub mod image;
pub mod limits;
pub mod link;
pub mod log;
pub mod model;
pub mod paths;
pub mod pdf_scan;
pub mod project_commands;
pub mod project_model;
pub mod project_tree;
pub mod selection;
pub mod settings;
pub mod state;
#[cfg(test)]
mod test_http;

use tauri::webview::NewWindowResponse;
use tauri::{Manager, Url, WebviewWindowBuilder};

/// A janela só navega para a origem do próprio app: o esquema `tauri` em produção e
/// `http://localhost` somente em desenvolvimento (research R9.3, tarefa 2.3.4).
pub fn is_allowed_navigation(url: &Url, dev: bool) -> bool {
    url.scheme() == "tauri"
        || (dev && url.scheme() == "http" && url.host_str() == Some("localhost"))
}

pub fn run() {
    tauri::Builder::default()
        .plugin(tauri_plugin_dialog::init())
        .on_webview_event(|webview, event| {
            if let tauri::WebviewEvent::DragDrop(drag) = event {
                use project_model::DragDropSignalType as Signal;
                let state = webview.state::<state::AppState>();
                match drag {
                    tauri::DragDropEvent::Enter { .. } => {
                        selection::handle_drag_drop(&state, Signal::Enter, Vec::new())
                    }
                    tauri::DragDropEvent::Drop { paths, .. } => {
                        selection::handle_drag_drop(&state, Signal::Drop, paths.clone())
                    }
                    tauri::DragDropEvent::Leave => {
                        selection::handle_drag_drop(&state, Signal::Leave, Vec::new())
                    }
                    // `Over` só move o cursor: a interface não precisa dele.
                    _ => {}
                }
            }
        })
        .setup(|app| {
            let config_dir = app.path().app_config_dir()?;
            let log_dir = app.path().app_log_dir()?;
            app.manage(state::AppState::new(config_dir, log_dir));

            // A janela principal é criada aqui (e não pela config) para poder restringir a
            // navegação e bloquear novas janelas (FR-015).
            let window_config = app
                .config()
                .app
                .windows
                .first()
                .cloned()
                .ok_or("tauri.conf.json sem janela principal")?;
            WebviewWindowBuilder::from_config(app, &window_config)?
                .on_navigation(|url| is_allowed_navigation(url, cfg!(dev)))
                .on_new_window(|_url, _features| NewWindowResponse::Deny)
                .build()?;
            Ok(())
        })
        .invoke_handler(tauri::generate_handler![
            commands::get_startup_state,
            commands::open_folder,
            commands::list_dir,
            commands::read_markdown,
            commands::read_image,
            commands::resolve_link,
            commands::save_settings,
            commands::reset_settings,
            commands::pick_data_dir,
            project_commands::check_api,
            project_commands::list_projects,
            project_commands::create_project,
            project_commands::rename_project,
            project_commands::archive_project,
            project_commands::unarchive_project,
            project_commands::read_project_markdown,
            project_commands::enqueue_project,
            project_commands::enqueue_document,
            selection::pick_source,
            selection::discard_selection,
            selection::watch_drag_drop,
            add_commands::add_selection,
            add_commands::refresh_source,
            add_commands::cancel_operation,
            project_tree::get_project_tree,
        ])
        .run(tauri::generate_context!())
        .expect("erro ao iniciar o aplicativo");
}

#[cfg(test)]
mod tests {
    use super::*;

    fn url(s: &str) -> Url {
        Url::parse(s).unwrap()
    }

    #[test]
    fn production_allows_only_the_app_origin() {
        assert!(is_allowed_navigation(
            &url("tauri://localhost/index.html"),
            false
        ));
        assert!(!is_allowed_navigation(&url("https://example.org/"), false));
        assert!(!is_allowed_navigation(
            &url("http://localhost:1420/"),
            false
        ));
        assert!(!is_allowed_navigation(&url("file:///etc/passwd"), false));
    }

    #[test]
    fn development_also_allows_localhost() {
        assert!(is_allowed_navigation(&url("http://localhost:1420/"), true));
        assert!(!is_allowed_navigation(&url("http://evil.example/"), true));
        assert!(!is_allowed_navigation(&url("https://localhost/"), true));
    }
}
