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
use super::pdf_access::{probe_with, read_with, PdfProbe};
use super::send::{chat_send_with, ChatSendEnd, SendLimits};
use super::state::ChatState;
use super::types::{ActionProposal, CancelResult, Conversation, MessageList};
use crate::api_client::assistant::assistant_not_configured_error;
use crate::api_client::ApiClient;
use crate::api_types::{Availability, NoticeInfo};
use crate::assistant::commands::SETTINGS_WRITE;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::MAX_PDF_BYTES;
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

/// `{ provider, remote_model, local_model }` de `assistant_provider_set`: o estado gravado pela API.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct ProviderChoice {
    pub provider: String,
    pub remote_model: String,
    pub local_model: Option<String>,
}

/// Provedores aceitos por `PUT /v1/assistant/settings` (`assistant-http.md`).
const PROVIDERS: [&str; 2] = ["anthropic", "ollama"];

/// Lê as configurações atuais e grava só `provider`, preservando `remote_model` e `local_model`. O ler-e-regravar passa
/// pela mesma trava de `assistant_local_model_set` (`SETTINGS_WRITE`), para um não sobrescrever o outro.
pub async fn provider_set_with(
    client: &ApiClient,
    token: &Secret,
    provider: &str,
) -> AppResult<ProviderChoice> {
    if !PROVIDERS.contains(&provider) {
        return Err(AppError::new(
            ErrorCode::InvalidParams,
            "provedor fora da lista da API",
        ));
    }
    let _writing = SETTINGS_WRITE.lock().await;
    let current = client.get_assistant_settings(token).await?;
    let saved = client
        .put_assistant_settings(
            token,
            provider,
            &current.remote_model,
            current.local_model.as_deref(),
        )
        .await?;
    Ok(ProviderChoice {
        provider: saved.provider,
        remote_model: saved.remote_model,
        local_model: saved.local_model,
    })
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

/// Confirma uma proposta de ação (idempotente na API); a ação só executa depois desta confirmação (FR-031).
#[tauri::command]
pub async fn proposal_confirm(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
    proposal_id: u64,
) -> Result<ActionProposal, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client
            .confirm_proposal(&token, conversation_id, proposal_id)
            .await
    }
    .await;
    state.logged(result)
}

/// Recusa uma proposta de ação (idempotente na API); nada é executado.
#[tauri::command]
pub async fn proposal_decline(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    conversation_id: u64,
    proposal_id: u64,
) -> Result<ActionProposal, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client
            .decline_proposal(&token, conversation_id, proposal_id)
            .await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_availability_get(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<Availability, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client.get_assistant_availability(&token).await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_notice_get(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
) -> Result<NoticeInfo, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client.get_assistant_notice(&token).await
    }
    .await;
    state.logged(result)
}

/// Envia a `version` exibida: se a API já mudou o texto, ela recusa (409 `invalid_transition`) e o aceite não vale.
#[tauri::command]
pub async fn assistant_notice_accept(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    version: i64,
) -> Result<NoticeInfo, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        client
            .put_assistant_notice_acceptance(&token, version)
            .await
    }
    .await;
    state.logged(result)
}

#[tauri::command]
pub async fn assistant_provider_set(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    provider: String,
) -> Result<ProviderChoice, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        provider_set_with(&client, &token, &provider).await
    }
    .await;
    state.logged(result)
}

/// Diz se o PDF do documento pode ser exibido. Recebe só o id; o caminho nunca sai do núcleo (contrato).
#[tauri::command]
pub async fn document_pdf_probe(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
) -> Result<PdfProbe, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        probe_with(&client, &token, document_id, MAX_PDF_BYTES).await
    }
    .await;
    state.logged(result)
}

/// Bytes do PDF em resposta binária (sem JSON), com o mesmo confinamento do `probe`.
#[tauri::command]
pub async fn document_pdf_read(
    state: State<'_, AppState>,
    stack: State<'_, StackContext>,
    document_id: u64,
) -> Result<tauri::ipc::Response, AppError> {
    let result = async {
        let (client, token) = access(&stack)?;
        read_with(&client, &token, document_id, MAX_PDF_BYTES).await
    }
    .await;
    state.logged(result).map(tauri::ipc::Response::new)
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
    fn every_command_of_the_closed_list_is_registered() {
        let lib = lib_rs();
        let registered: Vec<&str> = lib
            .lines()
            .filter_map(|l| l.trim().strip_prefix("chat::commands::"))
            .map(|l| l.trim_end_matches(','))
            .collect();
        // `assistant_*` de chave e Ollama ficam em `assistant::commands`; os do chat são os desta lista.
        for name in CHAT_COMMANDS {
            assert!(
                registered.contains(&name),
                "comando da lista fechada sem registro em lib.rs: {name}"
            );
        }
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

    // ---- Provedor, aviso e serialização do ler-e-regravar (tarefa 2.5) ----

    mod settings_tests {
        use super::*;
        use crate::assistant::commands::local_model_set;
        use crate::assistant::ollama::{LocalModel, StreamingSupport, ToolSupport};
        use crate::test_http::{ok_json, run, Canned, Captured, TestServer};
        use serde_json::{json, Value};
        use std::sync::{Arc, Mutex};
        use std::time::Duration;

        const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";

        fn token() -> Secret {
            Secret::new(TOKEN)
        }

        /// API falsa com as configurações em memória; o `GET` demora para alargar a janela da corrida.
        fn settings_server(initial: Value) -> (TestServer, Arc<Mutex<Value>>) {
            let state = Arc::new(Mutex::new(initial));
            let shared = Arc::clone(&state);
            let server = TestServer::start(move |req: &Captured| {
                match (req.method.as_str(), req.target.as_str()) {
                    ("GET", "/v1/assistant/settings") => {
                        let snapshot = shared.lock().unwrap().clone();
                        std::thread::sleep(Duration::from_millis(80));
                        ok_json(200, snapshot)
                    }
                    ("PUT", "/v1/assistant/settings") => {
                        let body = req.json();
                        *shared.lock().unwrap() = body.clone();
                        ok_json(200, body)
                    }
                    ("PUT", "/v1/assistant/notice-acceptance") => ok_json(
                        200,
                        json!({"version": req.json()["version"], "leaves_machine": ["a"], "stays_local": ["b"],
                               "accepted": true, "accepted_at": "2026-12-08T10:00:00+00:00"}),
                    ),
                    _ => Canned {
                        status: 500,
                        headers: vec![],
                        body: b"{}".to_vec(),
                    },
                }
            });
            (server, state)
        }

        fn settings(provider: &str, remote: &str, local: Option<&str>) -> Value {
            json!({"provider": provider, "remote_model": remote, "local_model": local})
        }

        #[test]
        fn provider_set_changes_only_the_provider_and_keeps_both_models() {
            let (server, state) =
                settings_server(settings("anthropic", "claude-haiku-x", Some("llama3.2:3b")));
            let client = server.client();
            let saved = run(provider_set_with(&client, &token(), "ollama")).unwrap();
            assert_eq!(
                saved,
                ProviderChoice {
                    provider: "ollama".into(),
                    remote_model: "claude-haiku-x".into(),
                    local_model: Some("llama3.2:3b".into()),
                }
            );
            assert_eq!(
                *state.lock().unwrap(),
                settings("ollama", "claude-haiku-x", Some("llama3.2:3b"))
            );
            // `local_model` nulo continua nulo.
            *state.lock().unwrap() = settings("ollama", "claude-haiku-x", None);
            let saved = run(provider_set_with(&client, &token(), "anthropic")).unwrap();
            assert_eq!(saved.local_model, None);
        }

        #[test]
        fn provider_outside_the_list_is_refused_without_calling_the_api() {
            let (server, _) = settings_server(settings("anthropic", "m", None));
            for bad in ["", "openai", "Anthropic", "ollama "] {
                let err = run(provider_set_with(&server.client(), &token(), bad)).unwrap_err();
                assert_eq!(err.code, ErrorCode::InvalidParams, "{bad:?}");
            }
            assert!(server.requests().is_empty());
        }

        #[test]
        fn provider_and_local_model_writes_in_flight_do_not_overwrite_each_other() {
            let (server, state) = settings_server(settings("anthropic", "claude-haiku-x", None));
            let client = server.client();
            let known = vec![LocalModel {
                name: "llama3.2:3b".into(),
                tools: ToolSupport::Unknown,
                streaming: StreamingSupport::Supported,
            }];
            let (c1, c2) = (client.clone(), client.clone());
            let provider = tauri::async_runtime::spawn(async move {
                provider_set_with(&c1, &token(), "ollama").await
            });
            let local = tauri::async_runtime::spawn(async move {
                local_model_set(&c2, Some(&token()), "llama3.2:3b", &known).await
            });
            run(provider).unwrap().unwrap();
            run(local).unwrap().unwrap();
            assert_eq!(
                *state.lock().unwrap(),
                settings("ollama", "claude-haiku-x", Some("llama3.2:3b")),
                "os dois campos sobrevivem, qualquer que seja a ordem"
            );
        }

        #[test]
        fn notice_acceptance_sends_the_displayed_version() {
            let (server, _) = settings_server(settings("anthropic", "m", None));
            let notice = run(server.client().put_assistant_notice_acceptance(&token(), 3)).unwrap();
            assert!(notice.accepted);
            let reqs = server.requests();
            assert_eq!(reqs[0].json(), json!({"version": 3}));
            assert_eq!(
                reqs[0].header("authorization"),
                Some(format!("Bearer {TOKEN}").as_str())
            );
        }
    }
}
