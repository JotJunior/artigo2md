//! Eventos do canal de `chat_send` (contracts/tauri-commands.md, "Tipos da ponte"): os cinco eventos SSE de
//! `chat-http.md` mais o evento local `transport_lost`. Só se reconhece o que o contrato publica; evento desconhecido,
//! quadro sem `event` ou sem `data`, `data` que não é objeto JSON do formato esperado e comentários são descartados sem
//! erro (FR-014).

use serde::{Deserialize, Serialize};

use super::types::{ActionProposal, Message};
use crate::sse::RawFrame;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageStarted {
    pub conversation_id: i64,
    pub user_message_id: i64,
    pub message_id: i64,
    pub provider: String,
    pub model: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TextDelta {
    pub message_id: i64,
    pub text: String,
}

/// Uma chamada de ferramenta da rodada: só nome e desfecho (sem argumentos nem resultados).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ToolCall {
    pub name: String,
    pub outcome: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ToolRound {
    pub message_id: i64,
    pub round: i64,
    pub calls: Vec<ToolCall>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ProposalCreated {
    pub proposal: ActionProposal,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageFinal {
    pub message: Message,
}

/// Por que o fluxo terminou sem `message_final` (evento local; a API grava `interrupted`) `[PROPOSTA]`.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum TransportLostReason {
    ConnectionLost,
    AppClosing,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TransportLost {
    pub reason: TransportLostReason,
}

/// União etiquetada por `kind` entregue à interface pelo `Channel` de `chat_send`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ChatEvent {
    MessageStarted(MessageStarted),
    TextDelta(TextDelta),
    ToolRound(ToolRound),
    ProposalCreated(ProposalCreated),
    MessageFinal(MessageFinal),
    TransportLost(TransportLost),
}

impl ChatEvent {
    pub fn transport_lost(reason: TransportLostReason) -> Self {
        ChatEvent::TransportLost(TransportLost { reason })
    }

    /// Interpreta um quadro SSE; `None` descarta (nome desconhecido ou conteúdo fora do formato).
    pub fn from_frame(frame: &RawFrame) -> Option<ChatEvent> {
        let (event, data) = (frame.event.as_deref()?, frame.data.as_deref()?);
        let value: serde_json::Value = serde_json::from_str(data).ok()?;
        if !value.is_object() {
            return None; // o serde aceitaria um array como struct em sequência
        }
        match event {
            "message_started" => serde_json::from_value(value)
                .ok()
                .map(ChatEvent::MessageStarted),
            "text_delta" => serde_json::from_value(value).ok().map(ChatEvent::TextDelta),
            "tool_round" => serde_json::from_value(value).ok().map(ChatEvent::ToolRound),
            "proposal_created" => serde_json::from_value(value)
                .ok()
                .map(ChatEvent::ProposalCreated),
            "message_final" => serde_json::from_value(value)
                .ok()
                .map(ChatEvent::MessageFinal),
            _ => None,
        }
    }
}

/// Agrupa `text_delta` consecutivos da mesma mensagem num só evento, sem reordenar nada. O agrupamento é por pedaço
/// de rede (os quadros que chegaram juntos) e não por janela de tempo: não há temporizador no núcleo sem uma
/// dependência nova, e um agrupamento por pedaço nunca atrasa um delta além da chegada do próprio pedaço.
pub fn coalesce(events: Vec<ChatEvent>) -> Vec<ChatEvent> {
    let mut out: Vec<ChatEvent> = Vec::with_capacity(events.len());
    for event in events {
        if let ChatEvent::TextDelta(next) = &event {
            if let Some(ChatEvent::TextDelta(last)) = out.last_mut() {
                if last.message_id == next.message_id {
                    last.text.push_str(&next.text);
                    continue;
                }
            }
        }
        out.push(event);
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn frame(event: &str, data: serde_json::Value) -> RawFrame {
        RawFrame {
            event: Some(event.to_string()),
            data: Some(data.to_string()),
        }
    }

    fn delta(id: i64, text: &str) -> ChatEvent {
        ChatEvent::TextDelta(TextDelta {
            message_id: id,
            text: text.to_string(),
        })
    }

    #[test]
    fn contract_examples_become_events_and_serialize_with_kind() {
        let started = ChatEvent::from_frame(&frame(
            "message_started",
            json!({"conversation_id": 1, "user_message_id": 2, "message_id": 3, "provider": "anthropic",
                   "model": "claude-haiku", "campo_novo": true}),
        ))
        .unwrap();
        assert_eq!(
            serde_json::to_value(&started).unwrap(),
            json!({"kind": "message_started", "conversation_id": 1, "user_message_id": 2, "message_id": 3,
                   "provider": "anthropic", "model": "claude-haiku"})
        );
        let round = ChatEvent::from_frame(&frame(
            "tool_round",
            json!({"message_id": 3, "round": 1, "calls": [{"name": "search_passages", "outcome": "ok"}]}),
        ))
        .unwrap();
        assert_eq!(
            serde_json::to_value(&round).unwrap()["calls"][0]["name"],
            "search_passages"
        );
        assert_eq!(
            serde_json::to_value(ChatEvent::transport_lost(TransportLostReason::AppClosing))
                .unwrap(),
            json!({"kind": "transport_lost", "reason": "app_closing"})
        );
    }

    #[test]
    fn unknown_and_malformed_frames_are_dropped() {
        for bad in [
            frame("evento_futuro", json!({"x": 1})),
            frame("text_delta", json!({"message_id": "3", "text": "a"})),
            frame("text_delta", json!({"text": "a"})),
            RawFrame {
                event: Some("text_delta".into()),
                data: Some("não é json".into()),
            },
            RawFrame {
                event: Some("text_delta".into()),
                data: Some("[1,2]".into()),
            },
            RawFrame {
                event: Some("text_delta".into()),
                data: None,
            },
            RawFrame {
                event: None,
                data: Some("{}".into()),
            },
        ] {
            assert_eq!(ChatEvent::from_frame(&bad), None, "{bad:?}");
        }
    }

    #[test]
    fn deltas_of_the_same_message_merge_and_order_is_kept() {
        let merged = coalesce(vec![
            delta(1, "Olá"),
            delta(1, ", "),
            delta(1, "mundo"),
            ChatEvent::transport_lost(TransportLostReason::ConnectionLost),
            delta(1, "!"),
            delta(2, "outra"),
        ]);
        assert_eq!(
            merged,
            vec![
                delta(1, "Olá, mundo"),
                ChatEvent::transport_lost(TransportLostReason::ConnectionLost),
                delta(1, "!"),
                delta(2, "outra"),
            ]
        );
        assert_eq!(coalesce(vec![delta(1, "a")]), vec![delta(1, "a")]);
        assert!(coalesce(Vec::new()).is_empty());
    }
}
