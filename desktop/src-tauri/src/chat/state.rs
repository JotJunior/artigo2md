//! Estado das gerações em andamento (contracts/tauri-commands.md, "Comportamento de `chat_send`", itens 4 e 5).
//!
//! Uma geração por conversa (a API também recusaria com 409 `conversation_busy`) e um teto local de gerações
//! simultâneas que protege memória e conexões do núcleo; o teto não é teto de custo (FR-022). A vaga é reservada
//! antes de abrir a conexão, então a geração acima do teto nunca abre conexão nova. O fechamento do app só encerra as
//! conexões (a tarefa é abortada e a conexão cai); nenhum `cancel` é enviado (a API grava `interrupted`).

use std::collections::HashMap;
use std::sync::Mutex;

use tauri::async_runtime::JoinHandle;

use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::CHAT_MAX_CONCURRENT_GENERATIONS;

// A mensagem em português de `conversationBusy` e `generationLimit` vem do catálogo da interface (`messages.ts`);
// o `detail` do erro é só para o log.

struct Running {
    /// Identifica a reserva: o `finish` de uma reserva velha não derruba a de uma mais nova da mesma conversa.
    token: u64,
    handle: Option<JoinHandle<()>>,
}

#[derive(Default)]
struct Inner {
    next_token: u64,
    running: HashMap<u64, Running>,
}

/// Gerações em andamento, por `conversation_id`. Gerido pelo Tauri (`app.manage`).
pub struct ChatState {
    inner: Mutex<Inner>,
    max_concurrent: usize,
}

impl Default for ChatState {
    fn default() -> Self {
        Self::with_max(CHAT_MAX_CONCURRENT_GENERATIONS)
    }
}

/// Vaga reservada; liberada (e a tarefa abortada, se ainda houver) ao sair de escopo.
pub struct Reservation<'a> {
    state: &'a ChatState,
    conversation_id: u64,
    token: u64,
}

impl ChatState {
    pub fn with_max(max_concurrent: usize) -> Self {
        Self {
            inner: Mutex::new(Inner::default()),
            max_concurrent,
        }
    }

    fn lock(&self) -> std::sync::MutexGuard<'_, Inner> {
        self.inner.lock().unwrap_or_else(|e| e.into_inner())
    }

    /// Reserva a vaga da conversa: recusa localmente se ela já gera (`conversationBusy`) ou se o teto de gerações
    /// simultâneas foi atingido (`generationLimit`). Nenhuma conexão é aberta antes desta chamada.
    pub fn reserve(&self, conversation_id: u64) -> AppResult<Reservation<'_>> {
        let mut inner = self.lock();
        if inner.running.contains_key(&conversation_id) {
            return Err(AppError::new(
                ErrorCode::ConversationBusy,
                "a conversa já tem uma geração em andamento",
            ));
        }
        if inner.running.len() >= self.max_concurrent {
            return Err(AppError::new(
                ErrorCode::GenerationLimit,
                "teto local de gerações simultâneas atingido",
            ));
        }
        inner.next_token += 1;
        let token = inner.next_token;
        inner.running.insert(
            conversation_id,
            Running {
                token,
                handle: None,
            },
        );
        Ok(Reservation {
            state: self,
            conversation_id,
            token,
        })
    }

    fn finish(&self, conversation_id: u64, token: u64) {
        let mut inner = self.lock();
        if inner
            .running
            .get(&conversation_id)
            .is_some_and(|r| r.token == token)
        {
            if let Some(Running {
                handle: Some(handle),
                ..
            }) = inner.running.remove(&conversation_id)
            {
                handle.abort(); // já terminada: não faz nada
            }
        }
    }

    /// Gerações em andamento (reservadas ou lendo).
    pub fn active(&self) -> usize {
        self.lock().running.len()
    }

    /// Fechamento do app: aborta toda tarefa de leitura (as conexões caem); não envia `cancel`. Idempotente.
    pub fn abort_all(&self) -> usize {
        let mut inner = self.lock();
        let mut aborted = 0;
        for running in inner.running.values_mut() {
            if let Some(handle) = running.handle.take() {
                handle.abort();
                aborted += 1;
            }
        }
        aborted
    }
}

impl Reservation<'_> {
    /// Guarda a tarefa de leitura da vaga; se a vaga já foi liberada, a tarefa é abortada.
    pub fn attach(&self, handle: JoinHandle<()>) {
        let mut inner = self.state.lock();
        match inner.running.get_mut(&self.conversation_id) {
            Some(running) if running.token == self.token => running.handle = Some(handle),
            _ => handle.abort(),
        }
    }
}

impl Drop for Reservation<'_> {
    fn drop(&mut self) {
        self.state.finish(self.conversation_id, self.token);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn a_conversation_has_one_generation_at_a_time() {
        let state = ChatState::default();
        let first = state.reserve(7).unwrap();
        let err = state.reserve(7).err().unwrap();
        assert_eq!(err.code, ErrorCode::ConversationBusy);
        drop(first);
        assert!(
            state.reserve(7).is_ok(),
            "a vaga volta quando a geração acaba"
        );
    }

    #[test]
    fn the_fifth_generation_hits_the_local_cap_and_a_free_slot_reopens_it() {
        let state = ChatState::default();
        let held: Vec<_> = (1..=4).map(|id| state.reserve(id).unwrap()).collect();
        assert_eq!(state.active(), 4);
        let err = state.reserve(5).err().unwrap();
        assert_eq!(err.code, ErrorCode::GenerationLimit);
        drop(held);
        assert_eq!(state.active(), 0);
        assert!(state.reserve(5).is_ok());
    }

    #[test]
    fn a_stale_reservation_never_frees_a_newer_one_of_the_same_conversation() {
        let state = ChatState::default();
        let first = state.reserve(1).unwrap();
        // Simula a vaga trocada: o `finish` com token antigo não remove a atual.
        state.finish(1, first.token + 100);
        assert_eq!(state.active(), 1);
    }

    #[test]
    fn abort_all_with_nothing_attached_is_a_noop() {
        let state = ChatState::default();
        let _held = state.reserve(1).unwrap();
        assert_eq!(state.abort_all(), 0);
        assert_eq!(state.abort_all(), 0, "idempotente");
    }
}
