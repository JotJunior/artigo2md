//! Lista fechada dos comandos Tauri do módulo `chat` (contracts/tauri-commands.md, tabela "Comandos").
//!
//! O registro em `lib.rs` usa o prefixo `chat::commands::`; cada tarefa de entrega registra o seu comando e o
//! teste confere que nada fora da lista é registrado, que a lista é a do contrato e que nenhum nome contém uma
//! palavra barrada pela guarda de nomes (`project_commands::commands_exist_only_for_the_allowed_operations`).

use std::sync::Arc;

use serde::Serialize;
use tauri::ipc::Channel;
use tauri::State;

use super::events::ChatEvent;
use super::send::{chat_send_with, ChatSendEnd, SendLimits};
use super::state::ChatState;
use super::types::{CancelResult, Conversation, MessageList};
use crate::api_client::assistant::assistant_not_configured_error;
use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult};
use crate::stack::config::{api_port_and_token, StackContext};
use crate::stack::secret::Secret;
use crate::state::AppState;

/// Comandos do módulo `chat`, na ordem da tabela do contrato. `assistant_*` de chave e Ollama já existentes
/// ficam em `assistant::commands` e não entram aqui (Decision 3 e Decision 9).
pub const CHAT_COMMANDS: [&str; 15] = [
    "conversation_list",
    "conversation_create",
    "conversation_get",
    "conversation_messages",
    "conversation_drop",
    "chat_send",
    "chat_stop",
    "proposal_confirm",
    "proposal_decline",
    "assistant_availability_get",
    "assistant_notice_get",
    "assistant_notice_accept",
    "assistant_provider_set",
    "document_pdf_probe",
    "document_pdf_read",
];

// ---- Lógica testável (cliente e token injetados) ----

/// Cliente da API e token do app; sem token, o erro local do assistente (sem tocar a rede).
fn access(stack: &StackContext) -> AppResult<(ApiClient, Secret)> {
    let (port, token) = api_port_and_token(stack)?;
    let token = token.ok_or_else(assistant_not_configured_error)?;
    Ok((ApiClient::new(port)?, token))
}

/// `title` em branco (ou só espaços) é omitido: a API põe o título padrão (contrato, `conversation_create`).
pub fn normalize_title(title: Option<String>) -> Option<String> {
    title.filter(|t| !t.trim().is_empty())
}

/// `{ dropped: true }` de `conversation_drop`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct Dropped {
    pub dropped: bool,
}

pub async fn conversation_create_with(
    client: &ApiClient,
    token: &Secret,
    project_id: Option<u64>,
    title: Option<String>,
) -> AppResult<Conversation> {
    client
        .create_conversation(token, project_id, normalize_title(title).as_deref())
        .await
}

pub async fn conversation_drop_with(
    client: &ApiClient,
    token: &Secret,
    conversation_id: u64,
) -> AppResult<Dropped> {
    client.drop_conversation(token, conversation_id).await?;
    Ok(Dropped { dropped: true })
}

// ---- Comandos Tauri ----

#[tauri::command]
pub async fn conversation_list(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: Option<u64>,
    limit: Option<u32>,
    offset: Option<u32>,
) -> Result<super::types::ConversationList, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        let conversations = client
            .list_conversations(&token, project_id, limit, offset)
            .await?;
        Ok(super::types::ConversationList { conversations })
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn conversation_create(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    project_id: Option<u64>,
    title: Option<String>,
) -> Result<Conversation, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        conversation_create_with(&client, &token, project_id, title).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn conversation_get(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
) -> Result<Conversation, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client.get_conversation(&token, conversation_id).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn conversation_messages(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
    limit: Option<u32>,
    offset: Option<u32>,
) -> Result<MessageList, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client
            .list_messages(&token, conversation_id, limit, offset)
            .await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn conversation_drop(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
) -> Result<Dropped, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        conversation_drop_with(&client, &token, conversation_id).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn chat_send(
    state: State<'_, AppState>,
    chat: State<'_, ChatState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
    content: String,
    on_event: Channel<ChatEvent>,
) -> Result<ChatSendEnd, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        let send: Arc<dyn Fn(ChatEvent) -> bool + Send + Sync> =
            Arc::new(move |event| on_event.send(event).is_ok());
        chat_send_with(
            &chat,
            &client,
            &token,
            conversation_id,
            &content,
            SendLimits::default(),
            send,
        )
        .await
    }
    .await;
    state.logged(result)
}

/// Pede à API o cancelamento da geração (idempotente); a resposta termina em `message_final` com `interrupted`.
#[tauri::command]
pub async fn chat_stop(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
) -> Result<CancelResult, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client.stop_generation(&token, conversation_id).await
    }
    .await;
    state.logged(result)
}

#[cfg(test)]
mod tests {
    use super::*;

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

    fn lib_rs() -> String {
        std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/src/lib.rs")).unwrap()
    }

    /// Nomes da primeira coluna da tabela "Comandos" do contrato (linhas `| \`nome\` | ...`).
    fn contract_command_names() -> Vec<String> {
        let md = std::fs::read_to_string(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../docs/specs/desktop-chat/contracts/tauri-commands.md"
        ))
        .unwrap();
        let start = md
            .find("## Comandos (Svelte → Rust)")
            .expect("seção Comandos");
        let section = &md[start..];
        let end = section[3..]
            .find("\n##")
            .map(|i| i + 3)
            .unwrap_or(section.len());
        section[..end]
            .lines()
            .filter_map(|line| line.strip_prefix("| `"))
            .filter_map(|rest| rest.split('`').next())
            .map(str::to_string)
            .collect()
    }

    #[test]
    fn the_closed_list_is_the_contract_table() {
        let mut from_contract = contract_command_names();
        from_contract.sort_unstable();
        let mut ours: Vec<String> = CHAT_COMMANDS.iter().map(|s| s.to_string()).collect();
        ours.sort_unstable();
        assert_eq!(ours, from_contract);
    }

    #[test]
    fn no_chat_command_name_contains_a_barred_word() {
        for name in CHAT_COMMANDS {
            for word in FORBIDDEN_WORDS {
                assert!(!name.contains(word), "{name} contém {word}");
            }
        }
    }

    #[test]
    fn registered_chat_commands_are_a_subset_of_the_closed_list() {
        let lib = lib_rs();
        let registered: Vec<&str> = lib
            .lines()
            .filter_map(|l| l.trim().strip_prefix("chat::commands::"))
            .map(|l| l.trim_end_matches(','))
            .collect();
        for name in &registered {
            assert!(
                CHAT_COMMANDS.contains(name),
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
    }

    #[test]
    fn registered_chat_lines_are_scanned_by_the_name_guard() {
        // As linhas `chat::commands::` NÃO têm exceção na guarda: um nome com palavra barrada derrubaria
        // `commands_exist_only_for_the_allowed_operations`. Aqui só se confere que a lista não traz exceção.
        let lib = lib_rs();
        for line in lib.lines().filter(|l| l.contains("chat::commands::")) {
            for word in FORBIDDEN_WORDS {
                assert!(!line.contains(word), "{line}");
            }
        }
    }

    #[test]
    fn blank_titles_are_omitted_and_real_ones_kept() {
        assert_eq!(normalize_title(None), None);
        assert_eq!(normalize_title(Some(String::new())), None);
        assert_eq!(normalize_title(Some("  \t\n ".into())), None);
        assert_eq!(
            normalize_title(Some(" Revisão ".into())).as_deref(),
            Some(" Revisão ")
        );
    }
}
