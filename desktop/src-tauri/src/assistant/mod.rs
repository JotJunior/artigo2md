//! Módulo `assistant` do app nativo (feature `llm-providers`, FASE 5; contracts/desktop-assistant.md).
//!
//! A chave do provedor remoto vive só no Keychain do macOS (`keychain`) e na memória da API (entrega
//! por loopback, tarefa 5.4). Nada aqui grava a chave em arquivo, ambiente persistido ou linha de comando.

pub mod commands;
pub mod delivery;
pub mod guide;
pub mod keychain;
pub mod ollama;
