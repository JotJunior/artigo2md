//! `chat_send` (contracts/tauri-commands.md, "Comportamento de `chat_send`"): valida a pergunta, reserva a vaga,
//! abre o `POST` em streaming, lê o SSE numa tarefa e entrega os eventos ao canal. A lógica fica numa função com o
//! cliente, o token, os limites e o `send` injetados, para testar contra o servidor SSE falso sem janela nem stack.

use std::sync::Arc;
use std::time::{Duration, Instant};

use serde::Serialize;

use super::events::{coalesce, ChatEvent, TransportLostReason};
use super::state::ChatState;
use crate::api_client::ApiClient;
use crate::error::{AppError, AppResult, ErrorCode};
use crate::limits::{CHAT_GENERATION_DEADLINE, CHAT_SSE_MAX_FRAME_BYTES, CHAT_SSE_READ_TIMEOUT};
use crate::processing_commands::channel;
use crate::sse::{read_frames, RawFrame};
use crate::stack::secret::Secret;

/// Tamanho máximo da pergunta, em caracteres após remover os espaços das pontas (`MAX_CONTENT_CHARS` em
/// `src/artigo2md/api/routes/conversations.py`; `chat-http.md`, "POST .../messages", item 2).
pub const MAX_CONTENT_CHARS: usize = 4000;

/// Resolução de `chat_send`: `final_received` é falso quando o fluxo terminou sem `message_final`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
pub struct ChatSendEnd {
    pub final_received: bool,
}

/// Limites de uma geração (os valores de produção vêm de `limits.rs`; os testes usam valores curtos).
#[derive(Debug, Clone, Copy)]
pub struct SendLimits {
    pub read_timeout: Duration,
    pub deadline: Duration,
    pub max_frame_bytes: usize,
}

impl Default for SendLimits {
    fn default() -> Self {
        Self {
            read_timeout: CHAT_SSE_READ_TIMEOUT,
            deadline: CHAT_GENERATION_DEADLINE,
            max_frame_bytes: CHAT_SSE_MAX_FRAME_BYTES,
        }
    }
}

/// Repete a checagem barata do contrato (a API é a autoridade, 422): 1 a 4000 caracteres depois de remover os espaços
/// das pontas, sem caractere de controle além de tabulação e quebra de linha (`\n`, `\r`) e sem NUL. Devolve o texto
/// sem os espaços das pontas. O `detail` cita só o campo, nunca o valor; o texto em português é o do catálogo (`validationFailed`).
pub fn validate_content(raw: &str) -> AppResult<String> {
    let text = raw.trim();
    let count = text.chars().count();
    if !(1..=MAX_CONTENT_CHARS).contains(&count) {
        return Err(AppError::new(
            ErrorCode::ValidationFailed,
            format!("o campo content precisa ter entre 1 e {MAX_CONTENT_CHARS} caracteres"),
        ));
    }
    if text
        .chars()
        .any(|c| c.is_control() && !matches!(c, '\t' | '\n' | '\r'))
    {
        return Err(AppError::new(
            ErrorCode::ValidationFailed,
            "o campo content tem um caractere inválido",
        ));
    }
    Ok(text.to_string())
}

/// Lê o corpo SSE até o fim entregando cada evento reconhecido a `send`. Se `send` falhar (interface recarregada), a
/// leitura continua até o fim, sem erro, para não interromper a geração. Devolve se o `message_final` chegou.
async fn pump(
    response: reqwest::Response,
    limits: SendLimits,
    deadline_at: Instant,
    send: Arc<dyn Fn(ChatEvent) -> bool + Send + Sync>,
) -> bool {
    let mut final_received = false;
    read_frames(
        response,
        limits.max_frame_bytes,
        deadline_at,
        |frames: Vec<RawFrame>| {
            let events: Vec<ChatEvent> = frames.iter().filter_map(ChatEvent::from_frame).collect();
            for event in coalesce(events) {
                if matches!(event, ChatEvent::MessageFinal(_)) {
                    final_received = true;
                }
                let _ = send(event); // falha de entrega não para a leitura
            }
            true
        },
    )
    .await;
    if !final_received {
        let _ = send(ChatEvent::transport_lost(
            TransportLostReason::ConnectionLost,
        ));
    }
    final_received
}

/// `chat_send`: recusas antes de abrir o fluxo (validação local, `conversationBusy`/`generationLimit` locais, 400, 404,
/// 409, 422, 503 da API) voltam como erro, sem evento no canal; depois de aberto, o comando só resolve no fim do fluxo.
pub async fn chat_send_with(
    chat: &ChatState,
    client: &ApiClient,
    token: &Secret,
    conversation_id: u64,
    content: &str,
    limits: SendLimits,
    send: Arc<dyn Fn(ChatEvent) -> bool + Send + Sync>,
) -> AppResult<ChatSendEnd> {
    let text = validate_content(content)?;
    let reservation = chat.reserve(conversation_id)?;
    let deadline_at = Instant::now() + limits.deadline;
    let response = client
        .open_message_stream(
            token,
            conversation_id,
            &text,
            limits.read_timeout,
            deadline_at,
        )
        .await?; // a vaga é liberada ao sair (Drop)
    let (reporter, waiter) = channel();
    let handle = tauri::async_runtime::spawn({
        let send = Arc::clone(&send);
        async move {
            reporter.send(pump(response, limits, deadline_at, send).await);
        }
    });
    reservation.attach(handle);
    match waiter.await {
        Some(final_received) => Ok(ChatSendEnd { final_received }),
        None => {
            // Tarefa abortada: o app está fechando. Sem `cancel`; a API grava `interrupted` pela desconexão.
            let _ = send(ChatEvent::transport_lost(TransportLostReason::AppClosing));
            Ok(ChatSendEnd {
                final_received: false,
            })
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::test_http::{error_json, run};
    use crate::test_sse::{self, Reply, SseServer, Step};
    use serde_json::{json, Value};
    use std::sync::Mutex;

    #[test]
    fn content_is_trimmed_and_limited_like_the_contract() {
        assert_eq!(validate_content("  oi \n").unwrap(), "oi");
        assert_eq!(validate_content("a\tb\nc\r\nd").unwrap(), "a\tb\nc\r\nd");
        assert!(validate_content(&"é".repeat(MAX_CONTENT_CHARS)).is_ok());
        for bad in [
            String::new(),
            "   \n\t ".to_string(),
            "é".repeat(MAX_CONTENT_CHARS + 1),
            "a\u{0}b".to_string(),
            "a\u{7}b".to_string(),
            "a\u{85}b".to_string(),
        ] {
            let err = validate_content(&bad).unwrap_err();
            assert_eq!(err.code, ErrorCode::ValidationFailed, "{bad:?}");
            assert!(!err.detail().contains(bad.trim()) || bad.trim().is_empty());
        }
    }

    const TOKEN: &str = "tok-ficticio-do-app-0123456789abcdef0123456789abcdef";

    fn token() -> Secret {
        Secret::new(TOKEN)
    }

    fn quick() -> SendLimits {
        SendLimits {
            read_timeout: Duration::from_secs(5),
            deadline: Duration::from_secs(30),
            max_frame_bytes: 64 * 1024,
        }
    }

    type Log = Arc<Mutex<Vec<ChatEvent>>>;

    fn collector() -> (Log, Arc<dyn Fn(ChatEvent) -> bool + Send + Sync>) {
        let log: Log = Arc::default();
        let sink = Arc::clone(&log);
        (
            log,
            Arc::new(move |event| {
                sink.lock().unwrap().push(event);
                true
            }),
        )
    }

    fn message_json(id: i64, status: &str, content: &str) -> Value {
        json!({"id": id, "conversation_id": 4, "role": "assistant", "content": content, "status": status,
               "status_reason": null, "error": null, "provider": "anthropic", "model": "claude-haiku",
               "usage": null, "cost": null, "annotations": null, "notices": [], "proposals": [],
               "created_at": "2026-12-08T10:00:00+00:00"})
    }

    fn started() -> Vec<u8> {
        test_sse::frame(
            "message_started",
            &json!({"conversation_id": 4, "user_message_id": 8, "message_id": 9, "provider": "anthropic",
                    "model": "claude-haiku"}),
        )
    }

    fn delta(text: &str) -> Vec<u8> {
        test_sse::frame("text_delta", &json!({"message_id": 9, "text": text}))
    }

    fn final_frame(status: &str, content: &str) -> Vec<u8> {
        test_sse::frame(
            "message_final",
            &json!({"message": message_json(9, status, content)}),
        )
    }

    fn kinds(log: &Log) -> Vec<&'static str> {
        log.lock()
            .unwrap()
            .iter()
            .map(|e| match e {
                ChatEvent::MessageStarted(_) => "message_started",
                ChatEvent::TextDelta(_) => "text_delta",
                ChatEvent::ToolRound(_) => "tool_round",
                ChatEvent::ProposalCreated(_) => "proposal_created",
                ChatEvent::MessageFinal(_) => "message_final",
                ChatEvent::TransportLost(_) => "transport_lost",
            })
            .collect()
    }

    #[test]
    fn a_full_generation_delivers_the_events_in_order_and_resolves_with_the_final() {
        let mut burst = delta("Olá");
        burst.extend(delta(", "));
        burst.extend(test_sse::keep_alive());
        burst.extend(test_sse::frame("evento_futuro", &json!({"x": 1})));
        let server = SseServer::streaming(vec![
            Step::Raw(started()),
            Step::Raw(burst),
            Step::Raw(test_sse::frame(
                "tool_round",
                &json!({"message_id": 9, "round": 1, "calls": [{"name": "search_passages", "outcome": "ok"}]}),
            )),
            Step::Raw(delta("mundo")),
            Step::Raw(final_frame("complete", "Olá, mundo")),
            Step::Close,
        ]);
        let chat = ChatState::default();
        let (log, send) = collector();
        let client = ApiClient::new(server.port).unwrap();
        let end = run(chat_send_with(
            &chat,
            &client,
            &token(),
            4,
            "  Quais artigos? ",
            quick(),
            send,
        ))
        .unwrap();
        assert!(end.final_received);
        assert_eq!(
            kinds(&log),
            [
                "message_started",
                "text_delta",
                "tool_round",
                "text_delta",
                "message_final"
            ]
        );
        // Os dois deltas que chegaram juntos viraram um só, na mesma ordem.
        match &log.lock().unwrap()[1] {
            ChatEvent::TextDelta(d) => assert_eq!(d.text, "Olá, "),
            other => panic!("{other:?}"),
        }
        assert_eq!(chat.active(), 0, "a vaga é liberada no fim");
        let reqs = server.requests();
        assert_eq!(reqs[0].json(), json!({"content": "Quais artigos?"}));
    }

    #[test]
    fn stopping_ends_with_an_interrupted_final_and_the_stop_goes_through_the_cancel_route() {
        let server = SseServer::streaming(vec![
            Step::Raw(started()),
            Step::Raw(delta("parcial")),
            Step::Raw(final_frame("interrupted", "parcial")),
            Step::Close,
        ]);
        let chat = ChatState::default();
        let (log, send) = collector();
        let client = ApiClient::new(server.port).unwrap();
        let end = run(chat_send_with(
            &chat,
            &client,
            &token(),
            4,
            "oi",
            quick(),
            send,
        ))
        .unwrap();
        assert!(end.final_received);
        match log.lock().unwrap().last().unwrap() {
            ChatEvent::MessageFinal(f) => assert_eq!(f.message.status, "interrupted"),
            other => panic!("{other:?}"),
        }
        // `chat_stop` usa a rota de cancelamento da API (testada contra o servidor falso em `api_client/chat.rs`).
        assert_eq!(
            crate::api_client::chat::route::cancel(4),
            "/v1/conversations/4/cancel"
        );
    }

    #[test]
    fn a_stream_that_ends_without_the_final_reports_transport_lost() {
        for ending in [Step::Close, Step::Abort] {
            let server =
                SseServer::streaming(vec![Step::Raw(started()), Step::Raw(delta("a")), ending]);
            let chat = ChatState::default();
            let (log, send) = collector();
            let client = ApiClient::new(server.port).unwrap();
            let end = run(chat_send_with(
                &chat,
                &client,
                &token(),
                4,
                "oi",
                quick(),
                send,
            ))
            .unwrap();
            assert!(!end.final_received);
            assert_eq!(
                kinds(&log),
                ["message_started", "text_delta", "transport_lost"]
            );
            let last = log.lock().unwrap().last().cloned().unwrap();
            match last {
                ChatEvent::TransportLost(t) => {
                    assert_eq!(t.reason, TransportLostReason::ConnectionLost)
                }
                other => panic!("{other:?}"),
            }
        }
    }

    #[test]
    fn silence_and_an_endless_frame_end_in_transport_lost_without_a_final() {
        let silent = SseServer::streaming(vec![Step::Raw(started()), Step::Hold]);
        let endless = SseServer::streaming(vec![
            Step::Raw(started()),
            Step::Raw(format!("event: message_final\ndata: {}", "x".repeat(2048)).into_bytes()),
            Step::Hold,
        ]);
        for (server, limits) in [
            (
                &silent,
                SendLimits {
                    read_timeout: Duration::from_millis(250),
                    ..quick()
                },
            ),
            (
                &endless,
                SendLimits {
                    max_frame_bytes: 1024,
                    ..quick()
                },
            ),
        ] {
            let chat = ChatState::default();
            let (log, send) = collector();
            let client = ApiClient::new(server.port).unwrap();
            let end = run(chat_send_with(
                &chat,
                &client,
                &token(),
                4,
                "oi",
                limits,
                send,
            ))
            .unwrap();
            assert!(!end.final_received);
            assert_eq!(kinds(&log), ["message_started", "transport_lost"]);
        }
    }

    #[test]
    fn a_failing_channel_does_not_stop_the_reading() {
        let server = SseServer::streaming(vec![
            Step::Raw(started()),
            Step::Raw(delta("a")),
            Step::Pause(Duration::from_millis(30)),
            Step::Raw(final_frame("complete", "a")),
            Step::Close,
        ]);
        let chat = ChatState::default();
        let calls = Arc::new(Mutex::new(0usize));
        let counter = Arc::clone(&calls);
        let send: Arc<dyn Fn(ChatEvent) -> bool + Send + Sync> = Arc::new(move |_| {
            *counter.lock().unwrap() += 1;
            false // interface recarregada: o envio ao canal falha
        });
        let client = ApiClient::new(server.port).unwrap();
        let end = run(chat_send_with(
            &chat,
            &client,
            &token(),
            4,
            "oi",
            quick(),
            send,
        ))
        .unwrap();
        assert!(end.final_received, "leu até o fim e viu o final");
        assert_eq!(*calls.lock().unwrap(), 3, "os três eventos foram tentados");
    }

    #[test]
    fn refusals_before_the_stream_reject_the_command_without_events_and_free_the_slot() {
        let server = SseServer::start(|i, _| match i {
            0 => Reply::Json(error_json(
                409,
                "conversation_busy",
                "Esta conversa já está gerando uma resposta.",
            )),
            1 => Reply::Json(error_json(
                409,
                "project_archived",
                "O projeto desta conversa está arquivado.",
            )),
            2 => Reply::Json(error_json(
                422,
                "validation_failed",
                "O campo content tem um caractere inválido.",
            )),
            _ => Reply::Json(error_json(
                503,
                "assistant_unavailable",
                "O assistente não está pronto.",
            )),
        });
        let chat = ChatState::default();
        let client = ApiClient::new(server.port).unwrap();
        for (status, code) in [
            (409, "conversation_busy"),
            (409, "project_archived"),
            (422, "validation_failed"),
            (503, "assistant_unavailable"),
        ] {
            let (log, send) = collector();
            let err = run(chat_send_with(
                &chat,
                &client,
                &token(),
                4,
                "oi",
                quick(),
                send,
            ))
            .unwrap_err();
            let api = err.api().unwrap();
            assert_eq!((api.status, api.code.as_str()), (status, code));
            assert!(log.lock().unwrap().is_empty(), "nenhum evento no canal");
            assert_eq!(chat.active(), 0, "a vaga volta depois da recusa");
        }
    }

    #[test]
    fn local_validation_refuses_before_any_connection() {
        let server = SseServer::streaming(vec![Step::Close]);
        let chat = ChatState::default();
        let client = ApiClient::new(server.port).unwrap();
        let (_, send) = collector();
        let err = run(chat_send_with(
            &chat,
            &client,
            &token(),
            4,
            "   ",
            quick(),
            send,
        ))
        .unwrap_err();
        assert_eq!(err.code, ErrorCode::ValidationFailed);
        assert!(server.requests().is_empty());
    }

    #[test]
    fn a_second_send_in_the_same_conversation_and_the_fifth_overall_are_refused_without_connecting()
    {
        let server = SseServer::streaming(vec![Step::Raw(started()), Step::Hold]);
        let chat = Arc::new(ChatState::default());
        let client = ApiClient::new(server.port).unwrap();
        let mut running = Vec::new();
        for id in 1..=4u64 {
            let (chat, client) = (Arc::clone(&chat), client.clone());
            let (_, send) = collector();
            running.push(tauri::async_runtime::spawn(async move {
                chat_send_with(&chat, &client, &token(), id, "oi", quick(), send).await
            }));
        }
        let waited = Instant::now();
        while server.requests().len() < 4 {
            assert!(
                waited.elapsed() < Duration::from_secs(10),
                "as 4 conexões não abriram"
            );
            std::thread::sleep(Duration::from_millis(10));
        }
        let (_, send) = collector();
        let same = run(chat_send_with(
            &chat,
            &client,
            &token(),
            2,
            "de novo",
            quick(),
            Arc::clone(&send),
        ))
        .unwrap_err();
        assert_eq!(same.code, ErrorCode::ConversationBusy);
        let fifth = run(chat_send_with(
            &chat,
            &client,
            &token(),
            5,
            "oi",
            quick(),
            send,
        ))
        .unwrap_err();
        assert_eq!(fifth.code, ErrorCode::GenerationLimit);
        assert_eq!(
            server.requests().len(),
            4,
            "nenhuma conexão nova para as recusadas"
        );

        // Fechamento do app: as conexões caem, os comandos resolvem sem `final` e nenhum `cancel` é enviado.
        assert_eq!(chat.abort_all(), 4);
        for handle in running {
            let end = run(handle).unwrap().unwrap();
            assert!(!end.final_received);
        }
        assert!(server
            .requests()
            .iter()
            .all(|r| r.method == "POST" && r.target.ends_with("/messages")));
        assert_eq!(chat.active(), 0);
    }
}
