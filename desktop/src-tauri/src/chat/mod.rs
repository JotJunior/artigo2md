//! Módulo `chat` do app nativo (feature `desktop-chat`; contracts/tauri-commands.md).
//!
//! O núcleo guarda o token do app e fala com a API; a interface só recebe os tipos de `types` e os eventos do
//! canal. Os nomes dos comandos moram em `commands` (lista fechada, Decision 3 de `research.md`).

pub mod commands;
pub mod events;
pub mod pdf_access;
pub mod send;
pub mod state;
pub mod types;
