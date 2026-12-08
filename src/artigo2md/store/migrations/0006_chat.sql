-- 0006_chat.sql — conversas, mensagens, trechos recuperados, citações, chamadas de ferramenta e propostas de ação
-- do assistente do acervo (feature chat-engine).
--
-- Fonte de verdade: docs/specs/chat-engine/data-model.md. Identificadores em inglês; comentários em português.
-- Arquivo imutável depois de aplicado (o runner confere o checksum). As migrações 0001 a 0005 não são alteradas:
-- tudo o que muda está aqui, de forma aditiva (só tabelas novas; nenhuma tabela nem linha existente é modificada).
-- Nenhuma política de retenção, limite de tamanho por conversa nem criptografia em repouso é criada aqui: o que
-- ficar em `chat_*` fica até a conversa ou o projeto ser excluído (pendência humana security CHK019, tarefa 9.2).

-- ---------------------------------------------------------------------------------------------------
-- chat_conversations: uma conversa por projeto (project_id) ou de escopo "todos os projetos" (project_id NULL)
-- (FR-001, FR-034). `mode` é fixado na criação e nenhuma operação do store o altera (FR-026; tarefa 1.3).
-- Totais de custo NÃO são colunas: são calculados na leitura a partir das mensagens (Decision 12).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_conversations (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id  bigint REFERENCES projects (id) ON DELETE CASCADE,
    title       text NOT NULL,
    mode        text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    updated_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chat_conversations_title_check CHECK (char_length(btrim(title)) BETWEEN 1 AND 200),
    CONSTRAINT chat_conversations_mode_check CHECK (mode IN ('full', 'read_only'))
);

-- Lista por `updated_at` e `id` decrescentes, com filtro opcional de projeto.
CREATE INDEX chat_conversations_list_idx ON chat_conversations (project_id, updated_at DESC, id DESC);

-- ---------------------------------------------------------------------------------------------------
-- chat_messages: pergunta do usuário e resposta do assistente (FR-003). A pergunta nasce `completed` e é gravada
-- antes da primeira chamada ao provedor. Estados finais não mudam mais (aplicado pelo repositório).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_messages (
    id                      bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id         bigint NOT NULL REFERENCES chat_conversations (id) ON DELETE CASCADE,
    role                    text NOT NULL,
    content                 text NOT NULL,
    status                  text NOT NULL,
    status_reason           text,
    error_message           text,
    provider                text,
    model                   text,
    finish_reason           text,
    provider_finish_reason  text,
    usage                   jsonb,
    cost_status             text,
    cost_amount_usd         numeric,
    cost_calls              jsonb,
    annotations             jsonb,
    notices                 jsonb NOT NULL DEFAULT '[]'::jsonb,
    tool_rounds             integer NOT NULL DEFAULT 0,
    created_at              timestamptz NOT NULL DEFAULT now(),
    finished_at             timestamptz,
    CONSTRAINT chat_messages_role_check CHECK (role IN ('user', 'assistant')),
    CONSTRAINT chat_messages_status_check
        CHECK (status IN ('generating', 'completed', 'interrupted', 'error', 'incomplete')),
    -- A pergunta é sempre `completed`; só a resposta do assistente passa por `generating`.
    CONSTRAINT chat_messages_user_completed_check CHECK (role = 'assistant' OR status = 'completed'),
    -- Texto vazio só em resposta do assistente que não chegou a `completed`.
    CONSTRAINT chat_messages_content_check CHECK (content <> '' OR (role = 'assistant' AND status <> 'completed')),
    CONSTRAINT chat_messages_provider_check CHECK (provider IS NULL OR provider IN ('anthropic', 'ollama')),
    CONSTRAINT chat_messages_cost_status_check
        CHECK (cost_status IS NULL OR cost_status IN ('computed', 'unknown', 'unavailable', 'local_zero')),
    CONSTRAINT chat_messages_cost_amount_check
        CHECK (cost_amount_usd IS NULL OR (cost_status IN ('computed', 'local_zero') AND cost_amount_usd >= 0)),
    CONSTRAINT chat_messages_tool_rounds_check CHECK (tool_rounds >= 0)
);

-- Ordem estável da conversa: `(conversation_id, id)`.
CREATE INDEX chat_messages_conversation_idx ON chat_messages (conversation_id, id);

-- No máximo uma geração por conversa (FR-007): a segunda `generating` viola este índice e o repositório a
-- traduz em `GenerationActiveError`.
CREATE UNIQUE INDEX chat_messages_one_generating_per_conversation ON chat_messages (conversation_id)
    WHERE status = 'generating';

-- ---------------------------------------------------------------------------------------------------
-- chat_passages: retrato do trecho no momento da recuperação (FR-015). SEM chave estrangeira para `chunks` nem
-- `documents`: o registro sobrevive à reindexação e à remoção do documento, e a citação indica a mudança.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_passages (
    id                 bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id    bigint NOT NULL REFERENCES chat_conversations (id) ON DELETE CASCADE,
    ref                integer NOT NULL,
    chunk_id           bigint NOT NULL,
    run_id             bigint NOT NULL,
    ordinal            integer NOT NULL,
    project_id         bigint NOT NULL,
    project_name       text NOT NULL,
    document_id        bigint NOT NULL,
    document_name      text NOT NULL,
    page_kind          text NOT NULL,
    page_start         integer,
    page_end           integer,
    text               text NOT NULL,
    outdated           boolean NOT NULL,
    document_absent    boolean NOT NULL,
    source_message_id  bigint NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    retrieved_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chat_passages_ref_check CHECK (ref >= 1),
    CONSTRAINT chat_passages_ordinal_check CHECK (ordinal >= 0),
    CONSTRAINT chat_passages_page_kind_check CHECK (page_kind IN ('page', 'range', 'unknown')),
    -- Mesmo padrão de `chunks_pages_check` (0005): página só como veio do mapa, nunca deduzida (FR-017).
    CONSTRAINT chat_passages_pages_check CHECK (
        (page_kind = 'page' AND page_start IS NOT NULL AND page_end IS NOT NULL AND page_start >= 1
            AND page_end = page_start)
        OR (page_kind = 'range' AND page_start IS NOT NULL AND page_end IS NOT NULL AND page_start >= 1
            AND page_end > page_start)
        OR (page_kind = 'unknown' AND page_start IS NULL AND page_end IS NULL)
    ),
    -- `ref` sequencial por conversa; o mesmo trecho reaproveita a `ref`.
    CONSTRAINT chat_passages_ref_key UNIQUE (conversation_id, ref),
    CONSTRAINT chat_passages_chunk_key UNIQUE (conversation_id, chunk_id)
);
CREATE INDEX chat_passages_message_idx ON chat_passages (source_message_id);

-- ---------------------------------------------------------------------------------------------------
-- chat_citations: marcadores `[ref:N]` da resposta, conferidos pelo servidor (FR-005, FR-016). `verified` só
-- quando a `ref` existe entre os trechos recuperados da conversa.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_citations (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id  bigint NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    ref         integer NOT NULL,
    passage_id  bigint REFERENCES chat_passages (id) ON DELETE CASCADE,
    status      text NOT NULL,
    span_start  integer NOT NULL,
    span_end    integer NOT NULL,
    -- `ref` é o número ESCRITO no marcador `[ref:N]`: pode ser 0 (inventado pelo modelo; nunca `verified`).
    CONSTRAINT chat_citations_ref_check CHECK (ref >= 0),
    CONSTRAINT chat_citations_status_check CHECK (status IN ('verified', 'unverified')),
    CONSTRAINT chat_citations_verified_check CHECK ((status = 'verified') = (passage_id IS NOT NULL)),
    CONSTRAINT chat_citations_span_check CHECK (span_start >= 0 AND span_start < span_end)
);
CREATE INDEX chat_citations_message_idx ON chat_citations (message_id, span_start, id);

-- ---------------------------------------------------------------------------------------------------
-- chat_tool_calls: cada chamada de ferramenta pedida pelo modelo, válida ou não (FR-012). `arguments` e `result`
-- são conteúdo: ficam só neste banco local, nunca em log (FR-028).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_tool_calls (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id  bigint NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    round       integer NOT NULL,
    call_id     text NOT NULL,
    name        text NOT NULL,
    arguments   jsonb NOT NULL,
    outcome     text NOT NULL,
    result      jsonb,
    truncated   boolean NOT NULL DEFAULT false,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT chat_tool_calls_round_check CHECK (round >= 1),
    CONSTRAINT chat_tool_calls_name_check CHECK (btrim(name) <> ''),
    CONSTRAINT chat_tool_calls_arguments_check CHECK (jsonb_typeof(arguments) = 'object'),
    CONSTRAINT chat_tool_calls_outcome_check CHECK (
        outcome IN ('ok', 'invalid_arguments', 'unknown_tool', 'not_allowed', 'failed', 'skipped_limit')
    )
);
CREATE INDEX chat_tool_calls_message_idx ON chat_tool_calls (message_id, round, id);

-- ---------------------------------------------------------------------------------------------------
-- chat_proposals: propostas de ação (converter ou reprocessar) feitas pelo modelo em conversa `full` (FR-021).
-- A proposta nunca executa nada: só a confirmação pela rota própria cria o job (FR-022). Sem FK para o documento
-- (documento removido faz a confirmação falhar na revalidação, sem apagar o registro).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chat_proposals (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    conversation_id  bigint NOT NULL REFERENCES chat_conversations (id) ON DELETE CASCADE,
    message_id       bigint NOT NULL REFERENCES chat_messages (id) ON DELETE CASCADE,
    kind             text NOT NULL,
    document_id      bigint NOT NULL,
    document_name    text NOT NULL,
    project_id       bigint NOT NULL,
    engine           text NOT NULL DEFAULT 'auto',
    reason           text NOT NULL,
    status           text NOT NULL DEFAULT 'pending',
    job_id           bigint REFERENCES jobs (id) ON DELETE SET NULL,
    failure_code     text,
    failure_message  text,
    created_at       timestamptz NOT NULL DEFAULT now(),
    decided_at       timestamptz,
    CONSTRAINT chat_proposals_kind_check CHECK (kind IN ('convert', 'reprocess')),
    CONSTRAINT chat_proposals_engine_check CHECK (engine IN ('auto', 'docling', 'pymupdf', 'mineru', 'markitdown')),
    CONSTRAINT chat_proposals_reason_check CHECK (char_length(btrim(reason)) BETWEEN 1 AND 500),
    CONSTRAINT chat_proposals_status_check CHECK (status IN ('pending', 'confirmed', 'declined', 'failed'))
);
CREATE INDEX chat_proposals_conversation_idx ON chat_proposals (conversation_id, id);
CREATE INDEX chat_proposals_message_idx ON chat_proposals (message_id, id);

-- `confirmed` exige `job_id` NA GRAVAÇÃO (data-model.md). Não pode ser CHECK: a exclusão do job (cascata do
-- documento) faz `ON DELETE SET NULL` e deixaria uma proposta `confirmed` sem `job_id`, o que um CHECK recusaria,
-- bloqueando a exclusão do documento. O gatilho confere só a entrada em `confirmed` (INSERT, ou UPDATE vindo de
-- outro estado), e deixa passar o `SET NULL` da cascata, em que a proposta já era `confirmed`.
CREATE FUNCTION chat_proposals_require_job() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'confirmed' AND NEW.job_id IS NULL
        AND (TG_OP = 'INSERT' OR OLD.status IS DISTINCT FROM 'confirmed') THEN
        RAISE EXCEPTION 'Uma proposta só é confirmada com o job criado.'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER chat_proposals_require_job
    BEFORE INSERT OR UPDATE ON chat_proposals
    FOR EACH ROW EXECUTE FUNCTION chat_proposals_require_job();
