-- 0004_assistant.sql — configurações e aceite do aviso do assistente (feature llm-providers).
--
-- Fonte de verdade: docs/specs/llm-providers/data-model.md. Identificadores em inglês; comentários em português.
-- Arquivo imutável depois de aplicado (o runner confere o checksum). Nenhuma tabela anterior é alterada.
-- A chave da API do provedor remoto NUNCA é gravada aqui: ela vive só na memória da API (FR-028).

-- ---------------------------------------------------------------------------------------------------
-- assistant_settings: linha única com o provedor escolhido e os modelos (FR-025).
-- Sem linha, a camada devolve o padrão (provedor `anthropic`, modelo `claude-haiku-5-5`).
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE assistant_settings (
    id            smallint PRIMARY KEY,
    provider      text NOT NULL,
    remote_model  text NOT NULL,
    local_model   text,
    updated_at    timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_settings_single_row_check CHECK (id = 1),
    CONSTRAINT assistant_settings_provider_check CHECK (provider IN ('anthropic', 'ollama')),
    CONSTRAINT assistant_settings_remote_model_check CHECK (btrim(remote_model) <> ''),
    CONSTRAINT assistant_settings_local_model_check CHECK (local_model IS NULL OR btrim(local_model) <> '')
);

-- ---------------------------------------------------------------------------------------------------
-- assistant_notice_acceptances: aceite do aviso da Exceção A (LLM remoto), por versão do aviso (FR-006).
-- Aceito <=> existe linha com a versão corrente; a camada trata erro de leitura como "não aceito".
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE assistant_notice_acceptances (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    notice_version  integer NOT NULL,
    accepted_at     timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT assistant_notice_acceptances_version_check CHECK (notice_version > 0)
);

-- Um aceite por versão: aceitar de novo a mesma versão é idempotente (a camada usa ON CONFLICT DO NOTHING).
CREATE UNIQUE INDEX assistant_notice_acceptances_version_key ON assistant_notice_acceptances (notice_version);
