//! Estado do app: a raiz da pasta aberta fica só no Rust (Decision 6).

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};

use tauri::ipc::Channel;

use crate::cancel::CancelToken;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::log::Logger;
use crate::project_model::DragDropSignal;
use crate::selection::SelectionStore;
use crate::settings::SettingsStore;
use crate::stack::secret::Masked;

pub struct AppState {
    /// Raiz canonizada da pasta aberta; `None` enquanto nenhuma pasta foi aberta.
    pub root: Mutex<Option<PathBuf>>,
    pub settings: SettingsStore,
    pub log: Logger,
    /// Seleções pendentes de uso único (os caminhos ficam só aqui, nunca na interface).
    pub selections: SelectionStore,
    /// Operação de adicionar fontes em andamento (uma por vez; FR-019).
    operation_in_progress: Arc<AtomicBool>,
    /// Pedido de cancelamento da operação em andamento (FR-047); rearmado a cada operação nova.
    pub cancel: CancelToken,
    /// Destino dos sinais de arrastar e soltar (`watch_drag_drop`).
    drag_drop: Mutex<Option<Channel<DragDropSignal>>>,
}

/// Marca de operação em andamento; a liberação acontece no `Drop`, em qualquer saída (inclusive pânico).
pub struct OperationGuard(Arc<AtomicBool>);

impl Drop for OperationGuard {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

impl AppState {
    pub fn new(config_dir: PathBuf, log_dir: PathBuf) -> Self {
        Self {
            root: Mutex::new(None),
            settings: SettingsStore::new(config_dir),
            log: Logger::new(log_dir),
            selections: SelectionStore::new(),
            operation_in_progress: Arc::new(AtomicBool::new(false)),
            cancel: CancelToken::new(),
            drag_drop: Mutex::new(None),
        }
    }

    /// Reserva a operação única; se já houver uma, `operationInProgress`.
    pub fn begin_operation(&self) -> AppResult<OperationGuard> {
        if self
            .operation_in_progress
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
        {
            // Um pedido tardio da operação anterior não pode cancelar esta.
            self.cancel.reset();
            Ok(OperationGuard(Arc::clone(&self.operation_in_progress)))
        } else {
            Err(AppError::new(
                ErrorCode::OperationInProgress,
                "já existe uma operação em andamento",
            ))
        }
    }

    pub fn operation_in_progress(&self) -> bool {
        self.operation_in_progress.load(Ordering::SeqCst)
    }

    /// Pede o cancelamento da operação em andamento (FR-047). Sem operação, não faz nada e
    /// devolve `false` (não é erro).
    pub fn request_cancel(&self) -> bool {
        if self.operation_in_progress() {
            self.cancel.cancel();
            true
        } else {
            false
        }
    }

    pub fn set_drag_drop_channel(&self, channel: Option<Channel<DragDropSignal>>) {
        *self.drag_drop.lock().unwrap_or_else(|p| p.into_inner()) = channel;
    }

    pub fn drag_drop_channel(&self) -> Option<Channel<DragDropSignal>> {
        self.drag_drop
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .clone()
    }

    pub fn set_root(&self, root: Option<PathBuf>) {
        *self.root.lock().unwrap_or_else(|p| p.into_inner()) = root;
    }

    /// Raiz corrente ou `noFolderOpen`.
    pub fn current_root(&self) -> AppResult<PathBuf> {
        self.root
            .lock()
            .unwrap_or_else(|p| p.into_inner())
            .clone()
            .ok_or_else(|| AppError::new(ErrorCode::NoFolderOpen, "nenhuma pasta aberta"))
    }

    /// Registra o texto técnico no log local e devolve o resultado inalterado.
    pub fn logged<T>(&self, result: AppResult<T>) -> AppResult<T> {
        if let Err(e) = &result {
            self.log
                .error(e.code.as_str(), &Masked::non_secret(e.detail()));
        }
        result
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn new_state(tmp: &tempfile::TempDir) -> AppState {
        AppState::new(tmp.path().join("config"), tmp.path().join("logs"))
    }

    #[test]
    fn only_one_operation_at_a_time_and_release_on_drop() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        assert!(!state.operation_in_progress());
        let guard = state.begin_operation().unwrap();
        assert!(state.operation_in_progress());
        let e = state.begin_operation().err().unwrap();
        assert_eq!(e.code, ErrorCode::OperationInProgress);
        drop(guard);
        assert!(!state.operation_in_progress());
        assert!(state.begin_operation().is_ok());
    }

    #[test]
    fn cancel_request_needs_a_running_operation_and_is_rearmed_by_the_next_one() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        // Sem operação em andamento: no-op documentado (não é erro, não arma o sinal).
        assert!(!state.request_cancel());
        assert!(!state.cancel.is_cancelled());
        let guard = state.begin_operation().unwrap();
        assert!(state.request_cancel());
        assert!(state.cancel.is_cancelled());
        drop(guard);
        // A trava foi liberada, e a operação seguinte começa sem o pedido anterior.
        assert!(!state.operation_in_progress());
        let _next = state.begin_operation().unwrap();
        assert!(!state.cancel.is_cancelled());
    }

    #[test]
    fn operation_flag_is_released_when_the_holder_panics() {
        let tmp = tempfile::tempdir().unwrap();
        let state = new_state(&tmp);
        let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _guard = state.begin_operation().unwrap();
            panic!("falha simulada");
        }));
        assert!(result.is_err());
        assert!(!state.operation_in_progress());
    }
}
