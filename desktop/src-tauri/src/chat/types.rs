//! Tipos do chat, em `snake_case`, derivados só dos contratos publicados e do serializador da API:
//! `docs/specs/chat-engine/contracts/chat-http.md` ("Representações"), `docs/specs/llm-providers/contracts/assistant-http.md`
//! e `src/artigo2md/api/chat/serialize.py` (formas de `Message`, `ActionProposal`, `Annotations`). Nenhum campo é
//! inventado. Campos desconhecidos nas respostas são ignorados (sem `deny_unknown_fields`, FR-014), e os valores de
//! `status`, `role`, `kind` e semelhantes ficam como texto para tolerar valores novos.

use serde::{Deserialize, Serialize};

use crate::api_types::Job;

/// Título que a API dá à conversa criada sem título (`DEFAULT_CHAT_TITLE` em `src/artigo2md/store/models.py`). A
/// interface o compara com `Conversation.title` para decidir se mostra o título gerado; o teste abaixo falha se o
/// valor divergir do Python.
pub const DEFAULT_CHAT_TITLE: &str = "Nova conversa";

/// `GET /v1/assistant/availability` (o tipo já existe em `api_types`; é reexportado para a interface).
pub use crate::api_types::Availability;
/// `GET /v1/assistant/notice` e `PUT /v1/assistant/notice-acceptance`.
pub use crate::api_types::NoticeInfo as Notice;

/// Custo acumulado da conversa; `computed_usd` soma só as mensagens `computed` (decimal em texto).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConversationCost {
    pub computed_usd: String,
    pub computed_messages: i64,
    pub local_zero_messages: i64,
    pub unknown_messages: i64,
    pub unavailable_messages: i64,
}

/// `Conversation` (`chat-http.md`). `project_id` e `project_name` nulos = "todos os projetos".
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Conversation {
    pub id: i64,
    pub project_id: Option<i64>,
    pub project_name: Option<String>,
    pub title: String,
    pub mode: String,
    pub created_at: String,
    pub updated_at: String,
    pub generating: bool,
    pub cost: ConversationCost,
    /// Identificador do token do gateway que originou a conversa (`chat-http.md`, emenda aditiva de `chat-gateway`);
    /// `null` = conversa do app. Ausente (API anterior à emenda) lê como `None`.
    #[serde(default)]
    pub gateway_token_id: Option<i64>,
}

/// `{ "conversations": [...] }` de `GET /v1/conversations`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ConversationList {
    pub conversations: Vec<Conversation>,
}

/// Resposta de `POST /v1/conversations/{id}/cancel`: `{"cancelled": true, "message_id": 12}` ou, sem geração,
/// `{"cancelled": false, "message_id": null}` (idempotente).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CancelResult {
    pub cancelled: bool,
    pub message_id: Option<i64>,
}

/// `{ "messages": [...] }` de `GET /v1/conversations/{id}/messages`.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageList {
    pub messages: Vec<Message>,
}

/// `Message.error`: `code` é o `status_reason` (pode faltar) e `message` está em português.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ChatError {
    pub code: Option<String>,
    pub message: String,
}

/// Aviso do servidor (`notices[]`): `code` do contrato e `message` em português.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageNotice {
    pub code: String,
    pub message: String,
}

/// `TokenUsage` de `llm-providers/data-model.md`, com os mesmos nomes.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct TokenUsage {
    pub completeness: String,
    #[serde(default)]
    pub input_tokens: Option<i64>,
    #[serde(default)]
    pub output_tokens: Option<i64>,
    #[serde(default)]
    pub cache_read_input_tokens: Option<i64>,
    #[serde(default)]
    pub cache_creation_input_tokens: Option<i64>,
    #[serde(default)]
    pub cache_creation_5m_tokens: Option<i64>,
    #[serde(default)]
    pub cache_creation_1h_tokens: Option<i64>,
    #[serde(default)]
    pub service_tier: Option<String>,
    #[serde(default)]
    pub speed: Option<String>,
    #[serde(default)]
    pub inference_geo: Option<String>,
}

/// `CostLine` (`llm-providers`): `usd_per_mtok` e `amount_usd` são decimais em texto.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct CostLine {
    pub category: String,
    pub tokens: i64,
    pub usd_per_mtok: String,
    pub amount_usd: String,
}

/// `MessageCost` de uma chamada ao provedor (`cost.calls[]`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageCost {
    pub status: String,
    #[serde(default)]
    pub amount_usd: Option<String>,
    #[serde(default)]
    pub breakdown: Vec<CostLine>,
    #[serde(default)]
    pub price_source_url: Option<String>,
    #[serde(default)]
    pub price_recorded_on: Option<String>,
    #[serde(default)]
    pub price_tier: Option<String>,
}

/// `Message.cost`: estado da mensagem, valor calculado (quando houver) e uma entrada por chamada.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct MessageCostSummary {
    pub status: String,
    #[serde(default)]
    pub amount_usd: Option<String>,
    #[serde(default)]
    pub calls: Vec<MessageCost>,
}

/// Trecho recuperado citado (`Annotations.citations[].passage`); `text` é conteúdo não confiável.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Passage {
    #[serde(rename = "ref")]
    pub ref_: i64,
    pub project_id: i64,
    pub project_name: String,
    pub document_id: i64,
    pub document_name: String,
    pub page_kind: String,
    #[serde(default)]
    pub page_start: Option<i64>,
    #[serde(default)]
    pub page_end: Option<i64>,
    pub text: String,
    pub outdated: bool,
    pub document_absent: bool,
    pub document_state: String,
}

/// Citação: `start` e `end` são posições em code points no `content` da mensagem.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Citation {
    #[serde(rename = "ref")]
    pub ref_: i64,
    pub start: i64,
    pub end: i64,
    pub status: String,
    #[serde(default)]
    pub passage: Option<Passage>,
}

/// Numeral não conferido (`unverified` ou `passage_text_only`); nunca "conferido".
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct NumberMark {
    pub start: i64,
    pub end: i64,
    pub text: String,
    pub status: String,
}

/// `Annotations`: resultado da conferência no servidor.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Annotations {
    #[serde(default)]
    pub citations: Vec<Citation>,
    #[serde(default)]
    pub numbers: Vec<NumberMark>,
    #[serde(default)]
    pub rejected_citations: i64,
    #[serde(default)]
    pub unverified_numbers: i64,
}

/// `ActionProposal.failure` (só em `status = failed`).
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ProposalFailure {
    pub code: Option<String>,
    pub message: Option<String>,
}

/// `ActionProposal`: `reason` é texto do modelo (conteúdo não confiável); `job` é o `Job` lido na hora.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ActionProposal {
    pub id: i64,
    pub conversation_id: i64,
    pub message_id: i64,
    pub kind: String,
    pub document_id: i64,
    pub document_name: String,
    pub project_id: i64,
    pub engine: String,
    pub reason: String,
    pub status: String,
    #[serde(default)]
    pub failure: Option<ProposalFailure>,
    #[serde(default)]
    pub job: Option<Job>,
    pub created_at: String,
    #[serde(default)]
    pub decided_at: Option<String>,
}

/// `Message` (`chat-http.md`). Pergunta (`role = user`): `provider`, `model`, `usage`, `cost` e `annotations`
/// nulos e `proposals` vazio.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct Message {
    pub id: i64,
    pub conversation_id: i64,
    pub role: String,
    pub content: String,
    pub status: String,
    #[serde(default)]
    pub status_reason: Option<String>,
    #[serde(default)]
    pub error: Option<ChatError>,
    #[serde(default)]
    pub provider: Option<String>,
    #[serde(default)]
    pub model: Option<String>,
    #[serde(default)]
    pub usage: Option<Vec<TokenUsage>>,
    #[serde(default)]
    pub cost: Option<MessageCostSummary>,
    #[serde(default)]
    pub annotations: Option<Annotations>,
    #[serde(default)]
    pub notices: Vec<MessageNotice>,
    #[serde(default)]
    pub proposals: Vec<ActionProposal>,
    pub created_at: String,
    #[serde(default)]
    pub finished_at: Option<String>,
}

#[cfg(test)]
mod tests {
    #[test]
    fn default_chat_title_matches_the_python_constant() {
        let models = std::fs::read_to_string(concat!(
            env!("CARGO_MANIFEST_DIR"),
            "/../../src/artigo2md/store/models.py"
        ))
        .unwrap();
        let value = models
            .lines()
            .find_map(|l| l.strip_prefix("DEFAULT_CHAT_TITLE = "))
            .expect("DEFAULT_CHAT_TITLE em store/models.py")
            .trim()
            .trim_matches('"');
        assert_eq!(DEFAULT_CHAT_TITLE, value);
    }

    use super::*;
    use serde_json::json;

    fn conversation_json() -> serde_json::Value {
        json!({
            "id": 1, "project_id": null, "project_name": null, "title": "Nova conversa", "mode": "full",
            "created_at": "2026-12-08T10:00:00+00:00", "updated_at": "2026-12-08T10:05:00+00:00",
            "generating": false,
            "cost": {"computed_usd": "0", "computed_messages": 0, "local_zero_messages": 0,
                     "unknown_messages": 0, "unavailable_messages": 0},
            "campo_futuro": {"x": 1}
        })
    }

    #[test]
    fn conversation_from_the_contract_ignores_unknown_fields() {
        let parsed: Conversation = serde_json::from_value(conversation_json()).unwrap();
        assert_eq!(parsed.id, 1);
        assert_eq!(parsed.project_id, None);
        assert_eq!(parsed.title, "Nova conversa");
        assert_eq!(parsed.cost.computed_usd, "0");
        let list: ConversationList =
            serde_json::from_value(json!({"conversations": [conversation_json()], "extra": 1}))
                .unwrap();
        assert_eq!(list.conversations.len(), 1);
    }

    #[test]
    fn gateway_token_id_is_an_integer_or_null_and_its_absence_does_not_break_reading() {
        // Presente (conversa externa), nulo (conversa do app) e ausente (API anterior à emenda): nunca erro.
        let mut external = conversation_json();
        external["gateway_token_id"] = json!(5);
        let parsed: Conversation = serde_json::from_value(external).unwrap();
        assert_eq!(parsed.gateway_token_id, Some(5));

        let mut app = conversation_json();
        app["gateway_token_id"] = serde_json::Value::Null;
        let parsed: Conversation = serde_json::from_value(app).unwrap();
        assert_eq!(parsed.gateway_token_id, None);

        let absent: Conversation = serde_json::from_value(conversation_json()).unwrap();
        assert_eq!(absent.gateway_token_id, None);

        // Passa adiante sem transformação: o IPC leva o inteiro ou `null`.
        let out = serde_json::to_value(&parsed).unwrap();
        assert_eq!(out["gateway_token_id"], serde_json::Value::Null);
        let mut with_id = conversation_json();
        with_id["gateway_token_id"] = json!(9007199254740991_i64);
        let kept: Conversation = serde_json::from_value(with_id).unwrap();
        assert_eq!(
            serde_json::to_value(&kept).unwrap()["gateway_token_id"],
            json!(9007199254740991_i64)
        );
    }

    #[test]
    fn a_user_message_has_null_assistant_fields() {
        let msg: Message = serde_json::from_value(json!({
            "id": 9, "conversation_id": 1, "role": "user", "content": "Quantos documentos?",
            "status": "completed", "status_reason": null, "error": null, "provider": null, "model": null,
            "usage": null, "cost": null, "annotations": null, "notices": [], "proposals": [],
            "created_at": "2026-12-08T10:00:00+00:00", "finished_at": "2026-12-08T10:00:00+00:00"
        }))
        .unwrap();
        assert_eq!(msg.role, "user");
        assert!(msg.usage.is_none() && msg.cost.is_none() && msg.annotations.is_none());
        assert!(msg.proposals.is_empty());
    }

    #[test]
    fn an_assistant_message_with_citations_costs_and_proposals_parses() {
        let msg: Message = serde_json::from_value(json!({
            "id": 10, "conversation_id": 1, "role": "assistant", "content": "Veja [3] e o número 42.",
            "status": "completed", "status_reason": null, "error": null,
            "provider": "anthropic", "model": "claude-haiku",
            "usage": [{"completeness": "complete", "input_tokens": 10, "output_tokens": 5,
                       "cache_read_input_tokens": null, "service_tier": "standard", "novo": 1}],
            "cost": {"status": "computed", "amount_usd": "0.0001", "calls": [{
                "status": "computed", "amount_usd": "0.0001",
                "breakdown": [{"category": "input", "tokens": 10, "usd_per_mtok": "1", "amount_usd": "0.00001"}],
                "price_source_url": "https://exemplo.test/preco", "price_recorded_on": "2026-12-02",
                "price_tier": "prompt_up_to_100000"}]},
            "annotations": {
                "citations": [{"ref": 3, "start": 6, "end": 9, "status": "verified", "passage": {
                    "ref": 3, "project_id": 1, "project_name": "P", "document_id": 7, "document_name": "a.pdf",
                    "page_kind": "page", "page_start": 4, "page_end": 4, "text": "trecho",
                    "outdated": false, "document_absent": false, "document_state": "current"}},
                    {"ref": 8, "start": 0, "end": 1, "status": "unverified", "passage": null}],
                "numbers": [{"start": 20, "end": 22, "text": "42", "status": "unverified"}],
                "rejected_citations": 1, "unverified_numbers": 1},
            "notices": [{"code": "partial_coverage", "message": "Parte do acervo não foi indexada."}],
            "proposals": [{
                "id": 5, "conversation_id": 1, "message_id": 10, "kind": "convert", "document_id": 7,
                "document_name": "a.pdf", "project_id": 1, "engine": "auto", "reason": "porque sim",
                "status": "pending", "failure": null, "job": null,
                "created_at": "2026-12-08T10:00:00+00:00", "decided_at": null}],
            "created_at": "2026-12-08T10:00:00+00:00", "finished_at": "2026-12-08T10:00:05+00:00"
        }))
        .unwrap();
        let annotations = msg.annotations.unwrap();
        assert_eq!(annotations.citations[0].ref_, 3);
        assert_eq!(
            annotations.citations[0]
                .passage
                .as_ref()
                .unwrap()
                .page_start,
            Some(4)
        );
        assert!(annotations.citations[1].passage.is_none());
        assert_eq!(annotations.numbers[0].status, "unverified");
        assert_eq!(msg.cost.unwrap().calls[0].breakdown[0].category, "input");
        assert_eq!(msg.proposals[0].status, "pending");
        assert_eq!(msg.notices[0].code, "partial_coverage");
    }

    #[test]
    fn an_unknown_page_has_no_page_numbers_and_an_error_message_keeps_its_code() {
        let passage: Passage = serde_json::from_value(json!({
            "ref": 1, "project_id": 1, "project_name": "P", "document_id": 7, "document_name": "a.pdf",
            "page_kind": "unknown", "page_start": null, "page_end": null, "text": "t",
            "outdated": false, "document_absent": false, "document_state": "current"
        }))
        .unwrap();
        assert_eq!((passage.page_start, passage.page_end), (None, None));
        let err: ChatError =
            serde_json::from_value(json!({"code": "max_tokens", "message": "Cortada."})).unwrap();
        assert_eq!(err.code.as_deref(), Some("max_tokens"));
    }

    #[test]
    fn serialization_keeps_snake_case_and_the_ref_name() {
        let citation: Citation = serde_json::from_value(
            json!({"ref": 2, "start": 0, "end": 3, "status": "unverified", "passage": null}),
        )
        .unwrap();
        let out = serde_json::to_value(&citation).unwrap();
        assert_eq!(out["ref"], 2);
        assert!(out.get("ref_").is_none());
    }

    #[test]
    fn availability_and_notice_come_from_the_assistant_contract() {
        let availability: Availability = serde_json::from_value(json!({
            "provider": "anthropic", "state": "unavailable", "missing": ["credential_not_delivered"],
            "message": "Falta entregar a chave.",
            "remote": {"credential_present": true, "notice_accepted": false},
            "local": {"reachable": null, "model_present": null}, "novo": true
        }))
        .unwrap();
        assert_eq!(availability.missing, ["credential_not_delivered"]);
        let notice: Notice = serde_json::from_value(json!({
            "version": 1, "leaves_machine": ["a"], "stays_local": ["b"], "accepted": false, "accepted_at": null
        }))
        .unwrap();
        assert!(!notice.accepted);
        assert_eq!(serde_json::to_value(&notice).unwrap()["version"], 1);
    }
}
