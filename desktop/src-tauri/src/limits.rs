//! Limites de leitura (MB decimal; ver plan.md, "Limites rígidos de leitura", e research Decision 3).

/// Acima disso o documento é marcado como grande (aviso do FR-034). Valor de projeto (block-005).
pub const LARGE_FILE_THRESHOLD_BYTES: u64 = 5_000_000;

/// Teto rígido de leitura de um `.md`; acima disso o erro é `tooLarge` (block-006).
pub const MAX_MARKDOWN_BYTES: u64 = 50_000_000;

/// Teto rígido de leitura de uma imagem; acima disso o erro é `tooLarge` (block-006).
pub const MAX_IMAGE_BYTES: u64 = 20_000_000;

/// Tamanho do arquivo de log do lado Rust antes da rotação (plan.md, "Log do lado Rust").
pub const MAX_LOG_BYTES: u64 = 1_000_000;

// ---- Limites da feature desktop-projects (plan.md, "Limites"; [PROPOSTA] salvo onde a fonte é citada) ----

/// Timeout de conexão com a API em loopback: falha rápida para "API indisponível".
pub const API_CONNECT_TIMEOUT_MS: u64 = 2_000;

/// Timeout de um pedido à API (lote de até 10 000 caminhos numa transação).
pub const API_REQUEST_TIMEOUT_MS: u64 = 60_000;

/// Teto de leitura de uma resposta JSON da API (listas de milhares de documentos).
pub const MAX_API_JSON_BYTES: u64 = 64_000_000;

/// `MAX_PATHS_PER_REQUEST` da API (`src/artigo2md/api/paths.py:31`).
pub const MAX_PATHS_PER_BATCH: usize = 10_000;

/// Limite de corpo da API: 16 MiB (`http-api.md`, "Corpo").
pub const MAX_BATCH_BODY_BYTES: u64 = 16_777_216;

/// Seleções pendentes guardadas no Rust (uso único); a mais antiga sai.
pub const MAX_PENDING_SELECTIONS: usize = 16;

// ---- Limites da feature desktop-chat (research Decision 18; [PROPOSTA] — metas de projeto, não dado externo) ----

/// Maior quadro SSE do chat: o maior legítimo é um `message_final` com anotações e propostas; quadro sem fim é erro.
/// É também o teto do que o leitor retém entre pedaços (não há segundo limite de buffer; Decision 18).
pub const CHAT_SSE_MAX_FRAME_BYTES: usize = 1_048_576;

/// Silêncio máximo do fluxo do chat: 3 vezes o `: keep-alive` de 15 s do servidor (`chat-http.md`).
pub const CHAT_SSE_READ_TIMEOUT: std::time::Duration = std::time::Duration::from_secs(45);

/// Prazo absoluto por geração (15 min): teto contra um fluxo que só envia `: keep-alive`.
pub const CHAT_GENERATION_DEADLINE: std::time::Duration = std::time::Duration::from_secs(900);

/// Gerações simultâneas no núcleo (várias conversas podem gerar ao mesmo tempo). Protege memória e conexões do app;
/// **não** é teto de custo (FR-022).
pub const CHAT_MAX_CONCURRENT_GENERATIONS: usize = 4;

/// Maior PDF que o núcleo entrega ao visualizador (research Decision 18; alinhado a `MAX_MARKDOWN_BYTES`). Acima disso a
/// leitura recusa com `too_large`. Ponto de partida: a confirmação com PDF real do acervo é pendência do operador (Decision 1).
pub const MAX_PDF_BYTES: u64 = 50_000_000;

#[cfg(test)]
mod chat_limits_tests {
    use super::*;
    use std::time::Duration;

    #[test]
    fn chat_sse_limits_match_research_decision_18() {
        assert_eq!(CHAT_SSE_MAX_FRAME_BYTES, 1_048_576);
        assert_eq!(CHAT_SSE_READ_TIMEOUT, Duration::from_secs(3 * 15));
        assert_eq!(CHAT_GENERATION_DEADLINE, Duration::from_secs(900));
        assert_eq!(CHAT_MAX_CONCURRENT_GENERATIONS, 4);
        assert_eq!(MAX_PDF_BYTES, 50_000_000);
        // O silêncio tolerado cobre pelo menos três `: keep-alive` perdidos e cabe no prazo da geração.
        assert!(CHAT_SSE_READ_TIMEOUT < CHAT_GENERATION_DEADLINE);
    }
}
