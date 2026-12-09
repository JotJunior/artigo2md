-- 0007_gateway.sql — tokens de acesso externo, escopo por projeto, conversas externas e registros de acesso do
-- gateway externo do chat (feature chat-gateway).
--
-- Fonte de verdade: docs/specs/chat-gateway/data-model.md. Identificadores em inglês; comentários em português.
-- Arquivo imutável depois de aplicado (o runner confere o checksum). As migrações 0001 a 0006 não são alteradas:
-- tudo o que muda está aqui, de forma aditiva (só tabelas novas, um índice parcial e um gatilho; nenhuma tabela
-- nem linha existente é modificada). O valor do token NUNCA é gravado: só o SHA-256 de 32 bytes (FR-008).
-- Totais derivados (custo acumulado, respostas sem custo calculado, estado do token) NÃO são colunas: são
-- calculados na leitura a partir das mensagens (precedente: chat-engine, Decision 12).

-- ---------------------------------------------------------------------------------------------------
-- gateway_tokens: um token por emissão. O máximo do teto de custo (ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD) e da
-- validade (ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS) é política configurável conferida no domínio (422), não por CHECK.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE gateway_tokens (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    label         text NOT NULL,
    token_hash    bytea NOT NULL,
    cost_cap_usd  numeric NOT NULL,
    expires_at    timestamptz NOT NULL,
    revoked_at    timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    last_used_at  timestamptz,
    CONSTRAINT gateway_tokens_label_check CHECK (char_length(btrim(label)) BETWEEN 1 AND 200),
    CONSTRAINT gateway_tokens_hash_key UNIQUE (token_hash),
    CONSTRAINT gateway_tokens_hash_check CHECK (octet_length(token_hash) = 32),
    CONSTRAINT gateway_tokens_cost_cap_check CHECK (cost_cap_usd > 0),
    CONSTRAINT gateway_tokens_expires_check CHECK (expires_at > created_at)
);

-- ---------------------------------------------------------------------------------------------------
-- gateway_token_projects: escopo do token, fixado na emissão (não há operação de edição). Projeto excluído sai
-- do escopo por cascata; projeto arquivado continua na tabela (a pergunta nele é recusada pela chat-engine).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE gateway_token_projects (
    token_id    bigint NOT NULL REFERENCES gateway_tokens (id),
    project_id  bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    PRIMARY KEY (token_id, project_id)
);
CREATE INDEX gateway_token_projects_project_idx ON gateway_token_projects (project_id);

-- ---------------------------------------------------------------------------------------------------
-- gateway_conversations: marca a conversa da chat-engine como criada por um token externo (isolamento, FR-011;
-- custo, FR-015). Apagar a conversa pelo app (cascata) a remove daqui e tira o custo dela do acumulado.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE gateway_conversations (
    conversation_id  bigint PRIMARY KEY REFERENCES chat_conversations (id) ON DELETE CASCADE,
    token_id         bigint NOT NULL REFERENCES gateway_tokens (id),
    created_at       timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX gateway_conversations_token_idx ON gateway_conversations (token_id, conversation_id);

-- Toda conversa externa é `read_only` e de UM projeto (SC-004, P1). Mesmo padrão de `chat_proposals_require_job`
-- (0006): um gatilho, porque um CHECK não enxerga outra tabela. Conversa inexistente fica para a chave estrangeira
-- recusar. O `mode` da conversa já é imutável por contrato da chat-engine.
CREATE FUNCTION gateway_conversations_require_read_only() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    conversation_mode text;
    conversation_project bigint;
BEGIN
    SELECT mode, project_id INTO conversation_mode, conversation_project
        FROM chat_conversations WHERE id = NEW.conversation_id;
    IF FOUND THEN
        IF conversation_mode <> 'read_only' THEN
            RAISE EXCEPTION 'Uma conversa externa é sempre somente leitura.'
                USING ERRCODE = 'check_violation';
        END IF;
        IF conversation_project IS NULL THEN
            RAISE EXCEPTION 'Uma conversa externa pertence a um único projeto.'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER gateway_conversations_require_read_only
    BEFORE INSERT ON gateway_conversations
    FOR EACH ROW EXECUTE FUNCTION gateway_conversations_require_read_only();

-- ---------------------------------------------------------------------------------------------------
-- gateway_access_records: registro de acesso (FR-020). NUNCA grava valor nem prefixo de token, cabeçalhos, corpo,
-- texto de pergunta/resposta/trecho nem título de conversa. `route` é o MODELO da rota (ou `unmatched`), nunca o
-- caminho cru; `method` vem de conjunto fixo (qualquer outro vira `OTHER`); `origin` é dado pessoal de terceiros (IP).
-- Linhas sem token ficam limitadas pelo teto R, aplicado pelo repositório na mesma transação da gravação.
-- A lista de `outcome` (22 valores) é a mesma do contrato do relato e de gateway-local-http.md.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE gateway_access_records (
    id           bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    occurred_at  timestamptz NOT NULL DEFAULT now(),
    token_id     bigint REFERENCES gateway_tokens (id),
    method       text NOT NULL,
    route        text NOT NULL,
    status       integer NOT NULL,
    outcome      text NOT NULL,
    origin       inet,
    occurrences  integer NOT NULL DEFAULT 1,
    source       text NOT NULL,
    CONSTRAINT gateway_access_records_method_check
        CHECK (method IN ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS', 'OTHER')),
    CONSTRAINT gateway_access_records_outcome_check CHECK (outcome IN (
        'accepted', 'token_invalid', 'token_expired', 'token_revoked', 'project_not_allowed', 'not_found',
        'route_not_found', 'rate_limited', 'origin_blocked', 'cost_cap_reached', 'unpriced_limit_reached',
        'generation_limit', 'origin_not_allowed', 'invalid_request', 'validation_failed', 'payload_too_large',
        'unsupported_media_type', 'conversation_busy', 'project_archived', 'assistant_unavailable', 'unavailable',
        'internal_error'
    )),
    CONSTRAINT gateway_access_records_source_check CHECK (source IN ('api', 'gateway')),
    CONSTRAINT gateway_access_records_occurrences_check CHECK (occurrences >= 1)
);

-- Listagem do app por token, mais recentes primeiro.
CREATE INDEX gateway_access_records_token_idx ON gateway_access_records (token_id, id DESC);
-- Teto R e coalescência dos registros sem token (só as linhas com `token_id IS NULL`).
CREATE INDEX gateway_access_records_unattributed_idx ON gateway_access_records (id DESC) WHERE token_id IS NULL;
