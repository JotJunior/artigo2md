-- 0005_document_index.sql — índice de busca dos documentos convertidos (feature document-index).
--
-- Fonte de verdade: docs/specs/document-index/data-model.md. Identificadores em inglês; comentários em português.
-- Arquivo imutável depois de aplicado (o runner confere o checksum). As migrações 0001 a 0004 não são alteradas:
-- tudo o que muda está aqui, de forma aditiva (nenhuma tabela nem linha existente é modificada, exceto a troca da
-- CHECK `history_events_event_type_check`, que só ACRESCENTA tipos).
--
-- A extensão `vector` (pgvector) vem da imagem `pgvector/pgvector:0.8.7-pg18-trixie` da stack. Se a imagem não a
-- tiver, o `CREATE EXTENSION` abaixo falha e, como o runner aplica cada migração numa transação, nada desta
-- migração fica aplicado (FR-037). O runner devolve a mensagem em português sem o texto bruto do servidor.
CREATE EXTENSION IF NOT EXISTS vector;

-- ---------------------------------------------------------------------------------------------------
-- index_scope: marca única do banco, índice real ou de teste (FR-033). A migração grava 'real'; só o preparo do
-- banco de teste troca para 'test'.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_scope (
    singleton  boolean PRIMARY KEY DEFAULT true,
    scope      text NOT NULL,
    marked_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT index_scope_singleton_check CHECK (singleton),
    CONSTRAINT index_scope_scope_check CHECK (scope IN ('real', 'test'))
);
INSERT INTO index_scope (singleton, scope) VALUES (true, 'real');

-- ---------------------------------------------------------------------------------------------------
-- embedding_models: modelos que geraram vetores (FR-008). A dimensão da coluna `chunks.embedding` é fixa em 768.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE embedding_models (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        text NOT NULL,
    revision    text NOT NULL,
    dimension   integer NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT embedding_models_name_check CHECK (btrim(name) <> ''),
    CONSTRAINT embedding_models_revision_check CHECK (btrim(revision) <> ''),
    CONSTRAINT embedding_models_dimension_check CHECK (dimension > 0),
    CONSTRAINT embedding_models_name_revision_key UNIQUE (name, revision)
);

-- ---------------------------------------------------------------------------------------------------
-- index_requests: um pedido de indexar (amostra, carga completa, documento, nova tentativa, automático ou
-- reindexação em massa `rebuild`, acrescentado em 2026-12-04 por decisão do operador, block-009).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_requests (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id      bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    kind            text NOT NULL,
    document_count  integer NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    finished_at     timestamptz,
    CONSTRAINT index_requests_kind_check
        CHECK (kind IN ('sample', 'full_load', 'document', 'retry', 'auto', 'rebuild')),
    CONSTRAINT index_requests_document_count_check CHECK (document_count >= 0),
    -- Alvo das chaves estrangeiras compostas (o pedido é do mesmo projeto da run e das configurações).
    CONSTRAINT index_requests_id_project_key UNIQUE (id, project_id)
);
CREATE INDEX index_requests_project_idx ON index_requests (project_id, created_at, id);
-- Pedidos em curso (`finished_at IS NULL`) por projeto e tipo: regras de repetição (data-model.md).
CREATE INDEX index_requests_open_idx ON index_requests (project_id, kind) WHERE finished_at IS NULL;

-- ---------------------------------------------------------------------------------------------------
-- project_index_settings: configuração do índice por projeto (FR-026, FR-036).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE project_index_settings (
    project_id              bigint PRIMARY KEY REFERENCES projects (id) ON DELETE CASCADE,
    auto_index              boolean NOT NULL DEFAULT true,
    sample_request_id       bigint,
    full_load_confirmed_at  timestamptz,
    updated_at              timestamptz NOT NULL DEFAULT now(),
    -- A amostra corrente é um pedido do mesmo projeto.
    CONSTRAINT project_index_settings_sample_fkey FOREIGN KEY (sample_request_id, project_id)
        REFERENCES index_requests (id, project_id)
);

-- ---------------------------------------------------------------------------------------------------
-- index_runs: uma execução de indexação de um documento para um resultado vigente (FR-009, FR-010, FR-021).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_runs (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id          bigint NOT NULL,
    document_id         bigint NOT NULL,
    request_id          bigint NOT NULL,
    job_id              bigint NOT NULL,
    embedding_model_id  bigint NOT NULL REFERENCES embedding_models (id),
    -- Valor aleatório da run, enviado em `index_batch` e conferido em cada evento (contracts/queue-index.md).
    run_nonce           text NOT NULL,
    status              text NOT NULL DEFAULT 'pending',
    batch_count         integer NOT NULL DEFAULT 0,
    chunk_count         integer NOT NULL DEFAULT 0,
    attempts            integer NOT NULL DEFAULT 0,
    error_code          text,
    error_message       text,
    requested_at        timestamptz NOT NULL DEFAULT now(),
    started_at          timestamptz,
    finished_at         timestamptz,
    CONSTRAINT index_runs_document_fkey FOREIGN KEY (document_id, project_id)
        REFERENCES documents (id, project_id) ON DELETE CASCADE,
    CONSTRAINT index_runs_request_fkey FOREIGN KEY (request_id, project_id)
        REFERENCES index_requests (id, project_id) ON DELETE CASCADE,
    -- O resultado indexado é de um job do mesmo documento.
    CONSTRAINT index_runs_job_fkey FOREIGN KEY (job_id, document_id)
        REFERENCES jobs (id, document_id) ON DELETE CASCADE,
    CONSTRAINT index_runs_status_check
        CHECK (status IN ('pending', 'running', 'succeeded', 'failed', 'cancelled')),
    CONSTRAINT index_runs_run_nonce_check CHECK (btrim(run_nonce) <> ''),
    CONSTRAINT index_runs_counts_check CHECK (batch_count >= 0 AND chunk_count >= 0 AND attempts >= 0),
    -- Coerência entre estado e instantes (mesmo padrão de jobs_timestamps_check).
    CONSTRAINT index_runs_timestamps_check CHECK (
        (status = 'pending' AND started_at IS NULL AND finished_at IS NULL)
        OR (status = 'running' AND started_at IS NOT NULL AND finished_at IS NULL)
        OR (status IN ('succeeded', 'failed', 'cancelled') AND finished_at IS NOT NULL)
    ),
    -- Run falha sempre carrega o código estável do erro (FR-022).
    CONSTRAINT index_runs_failed_error_check CHECK (status <> 'failed' OR error_code IS NOT NULL),
    -- Alvos das chaves estrangeiras compostas de chunks e index_documents.
    CONSTRAINT index_runs_id_document_key UNIQUE (id, document_id),
    CONSTRAINT index_runs_scope_key UNIQUE (id, project_id, document_id, embedding_model_id)
);

-- Uma execução ativa por documento (FR-010), mesmo padrão de `jobs_one_active_per_document`.
CREATE UNIQUE INDEX index_runs_one_active_per_document ON index_runs (document_id)
    WHERE status IN ('pending', 'running');
CREATE INDEX index_runs_project_status_idx ON index_runs (project_id, status);
CREATE INDEX index_runs_request_idx ON index_runs (request_id);

-- Estado final é imutável e as transições seguem o diagrama de data-model.md §IndexRun, no padrão de
-- `jobs_guard_transition` (0002_project_api.sql). `pending -> failed` também é aceita: uma run que nunca chegou a
-- um worker (publicação não confirmada, lote que não chega no prazo) falha sem ter sido iniciada, como o job
-- (0002). A run só vira `succeeded` sem nenhum trecho com `embedding IS NULL` (FR-009, FR-021).
CREATE FUNCTION index_runs_guard_transition() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id <> OLD.id
        OR NEW.project_id <> OLD.project_id
        OR NEW.document_id <> OLD.document_id
        OR NEW.request_id <> OLD.request_id
        OR NEW.job_id <> OLD.job_id
        OR NEW.embedding_model_id <> OLD.embedding_model_id
        OR NEW.run_nonce <> OLD.run_nonce
        OR NEW.requested_at <> OLD.requested_at THEN
        RAISE EXCEPTION 'Os dados de origem de uma execução de indexação não podem ser alterados.'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status IN ('succeeded', 'failed', 'cancelled') THEN
        RAISE EXCEPTION 'Uma execução de indexação em estado final não pode ser alterada.'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status <> OLD.status AND NOT (
        (OLD.status = 'pending' AND NEW.status IN ('running', 'cancelled', 'failed'))
        OR (OLD.status = 'running' AND NEW.status IN ('succeeded', 'failed', 'cancelled'))
    ) THEN
        RAISE EXCEPTION 'Transição de estado de execução de indexação não permitida.'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'succeeded' AND EXISTS (
        SELECT 1 FROM chunks WHERE run_id = NEW.id AND embedding IS NULL
    ) THEN
        RAISE EXCEPTION 'Uma execução de indexação só conclui com todos os trechos vetorizados.'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

-- ---------------------------------------------------------------------------------------------------
-- chunks: trechos indexados (FR-003, FR-004, FR-008). O vínculo composto com a run garante que projeto, documento
-- e modelo do trecho são os da run, e a run já amarra o documento ao projeto (cascata do documento).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE chunks (
    id                  bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id              bigint NOT NULL,
    project_id          bigint NOT NULL,
    document_id         bigint NOT NULL,
    embedding_model_id  bigint NOT NULL,
    ordinal             integer NOT NULL,
    page_kind           text NOT NULL,
    page_start          integer,
    page_end            integer,
    char_start          integer NOT NULL,
    char_end            integer NOT NULL,
    text                text NOT NULL,
    search_text         text NOT NULL,
    search_vector       tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED,
    embedding           vector(768),
    CONSTRAINT chunks_run_fkey FOREIGN KEY (run_id, project_id, document_id, embedding_model_id)
        REFERENCES index_runs (id, project_id, document_id, embedding_model_id) ON DELETE CASCADE,
    CONSTRAINT chunks_ordinal_check CHECK (ordinal >= 0),
    CONSTRAINT chunks_page_kind_check CHECK (page_kind IN ('page', 'range', 'unknown')),
    -- Página só é gravada como veio da entrada do mapa, nunca interpolada (FR-004); páginas começam em 1.
    CONSTRAINT chunks_pages_check CHECK (
        (page_kind = 'page' AND page_start IS NOT NULL AND page_end IS NOT NULL AND page_start >= 1
            AND page_end = page_start)
        OR (page_kind = 'range' AND page_start IS NOT NULL AND page_end IS NOT NULL AND page_start >= 1
            AND page_end > page_start)
        OR (page_kind = 'unknown' AND page_start IS NULL AND page_end IS NULL)
    ),
    CONSTRAINT chunks_offsets_check CHECK (char_start >= 0 AND char_start < char_end),
    -- Idempotência da gravação por lote (FR-009).
    CONSTRAINT chunks_run_ordinal_key UNIQUE (run_id, ordinal)
);

-- Busca textual (GIN), vetorial (HNSW com cosseno, operador `<=>`) e junção por projeto/documento.
-- A consulta vetorial filtra por projeto e modelo e roda com `hnsw.iterative_scan = relaxed_order` (research.md
-- Decision 1, tarefa 4.2, dec-050).
CREATE INDEX chunks_search_vector_idx ON chunks USING gin (search_vector);
CREATE INDEX chunks_embedding_hnsw_idx ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX chunks_project_document_idx ON chunks (project_id, document_id);

-- ---------------------------------------------------------------------------------------------------
-- index_documents: estado do documento no índice, com o ponteiro que torna a troca atômica (FR-009, FR-021).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_documents (
    document_id    bigint PRIMARY KEY,
    project_id     bigint NOT NULL,
    active_run_id  bigint,
    absent_at      timestamptz,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT index_documents_document_fkey FOREIGN KEY (document_id, project_id)
        REFERENCES documents (id, project_id) ON DELETE CASCADE,
    -- A run apontada é do mesmo documento.
    CONSTRAINT index_documents_active_run_fkey FOREIGN KEY (active_run_id, document_id)
        REFERENCES index_runs (id, document_id)
);
CREATE INDEX index_documents_project_idx ON index_documents (project_id);

-- ---------------------------------------------------------------------------------------------------
-- index_removal_confirmations: confirmação de uso único da trava de remoção (FR-028, FR-029). Só o hash do token.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_removal_confirmations (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id       bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    operation        text NOT NULL,
    token_sha256     bytea NOT NULL,
    documents_count  integer NOT NULL,
    chunks_count     integer NOT NULL,
    created_at       timestamptz NOT NULL DEFAULT now(),
    expires_at       timestamptz NOT NULL,
    used_at          timestamptz,
    CONSTRAINT index_removal_confirmations_operation_check
        CHECK (operation IN ('delete_index', 'rebuild_index', 'delete_project', 'delete_documents')),
    CONSTRAINT index_removal_confirmations_counts_check CHECK (documents_count >= 0 AND chunks_count >= 0),
    CONSTRAINT index_removal_confirmations_expiry_check CHECK (expires_at > created_at),
    CONSTRAINT index_removal_confirmations_token_key UNIQUE (token_sha256)
);
-- Um token vivo por (projeto, operação).
CREATE UNIQUE INDEX index_removal_confirmations_one_live ON index_removal_confirmations (project_id, operation)
    WHERE used_at IS NULL;

-- ---------------------------------------------------------------------------------------------------
-- index_removals: remoções efetivadas, para a soma na janela (FR-032) e a auditoria (FR-028). Cai junto com o
-- projeto; a auditoria da exclusão de um projeto inteiro vive em `project_deletion_audit`.
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE index_removals (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id       bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    operation        text NOT NULL,
    documents_count  integer NOT NULL,
    chunks_count     integer NOT NULL,
    origin           text NOT NULL,
    removed_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT index_removals_operation_check CHECK (operation IN (
        'delete_index', 'rebuild_index', 'delete_project', 'delete_documents', 'document_reprocess'
    )),
    CONSTRAINT index_removals_counts_check CHECK (documents_count >= 0 AND chunks_count >= 0),
    CONSTRAINT index_removals_origin_check CHECK (origin IN ('api', 'auto'))
);
CREATE INDEX index_removals_window_idx ON index_removals (project_id, removed_at);

-- ---------------------------------------------------------------------------------------------------
-- project_deletion_audit: auditoria da exclusão confirmada de um projeto com índice, FORA da cascata (FR-028;
-- decisão do operador em 2026-12-04, block-008). SEM chave estrangeira para `projects`: a linha sobrevive à
-- exclusão. Só guarda o identificador numérico do projeto, as contagens, o instante e a origem: nunca nome do
-- projeto, caminho, nome de documento, texto de trecho nem o token (FR-040).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE project_deletion_audit (
    id               bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id       bigint NOT NULL,
    documents_count  integer NOT NULL,
    chunks_count     integer NOT NULL,
    origin           text NOT NULL,
    removed_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT project_deletion_audit_counts_check CHECK (documents_count >= 0 AND chunks_count >= 0),
    CONSTRAINT project_deletion_audit_origin_check CHECK (origin IN ('api', 'auto'))
);

-- Só acréscimo: alteração e remoção são recusadas (estilo de `history_events_append_only`, 0001_initial.sql).
CREATE FUNCTION project_deletion_audit_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'A auditoria de exclusão de projeto não pode ser alterada nem removida.'
        USING ERRCODE = 'check_violation';
END;
$$;

CREATE TRIGGER project_deletion_audit_append_only
    BEFORE UPDATE OR DELETE ON project_deletion_audit
    FOR EACH ROW EXECUTE FUNCTION project_deletion_audit_append_only();

-- O gatilho de run referencia `chunks`, criada acima; o gatilho só é ligado agora, com as duas tabelas prontas.
CREATE TRIGGER index_runs_guard_transition
    BEFORE UPDATE ON index_runs
    FOR EACH ROW EXECUTE FUNCTION index_runs_guard_transition();

-- ---------------------------------------------------------------------------------------------------
-- history_events: aceita os sete eventos `index_*` (FR-030). Conjunto da 0002_project_api.sql mais os novos.
-- ---------------------------------------------------------------------------------------------------
ALTER TABLE history_events DROP CONSTRAINT history_events_event_type_check;
ALTER TABLE history_events ADD CONSTRAINT history_events_event_type_check CHECK (event_type IN (
    'project_created', 'project_archived', 'project_unarchived', 'source_added', 'document_added',
    'job_created', 'job_started', 'attempt_started', 'attempt_recorded', 'job_succeeded', 'job_failed',
    'job_cancelled', 'project_renamed',
    'index_requested', 'index_started', 'index_succeeded', 'index_failed',
    'index_full_load_confirmed', 'index_removal_refused', 'index_removed'
));
