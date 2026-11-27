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

/// Porta padrão da API (`src/artigo2md/infra.py:32`, `stack/.env.example:28`).
pub const DEFAULT_API_PORT: u16 = 8778;
