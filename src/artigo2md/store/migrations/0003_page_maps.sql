-- 0003_page_maps.sql — mapa de páginas do resultado (feature page-provenance).
--
-- Fonte de verdade: docs/specs/page-provenance/data-model.md. Identificadores em inglês; comentários em
-- português. Arquivo imutável depois de aplicado (o runner confere o checksum). As migrações 0001 e 0002 não
-- são alteradas.
--
-- Resultados anteriores a esta migração (e resultados de worker anterior) ficam com `page_map_status` nulo,
-- que significa "sem mapa de páginas" e nunca "mapa vazio" (FR-010, FR-011). Nenhuma linha é reescrita.

-- ---------------------------------------------------------------------------------------------------
-- job_results: estado e avisos do mapa
-- ---------------------------------------------------------------------------------------------------
ALTER TABLE job_results
    ADD COLUMN page_map_status text,
    -- Avisos do mapa, separados de `issues` (avisos de qualidade, que não mudam — FR-007).
    ADD COLUMN page_map_warnings text[] NOT NULL DEFAULT '{}',
    ADD CONSTRAINT job_results_page_map_status_check
        CHECK (page_map_status IS NULL OR page_map_status IN ('present', 'unavailable'));

-- ---------------------------------------------------------------------------------------------------
-- job_page_maps: o mapa, um por resultado (existe só quando `page_map_status = 'present'`)
-- ---------------------------------------------------------------------------------------------------
CREATE TABLE job_page_maps (
    job_id           bigint PRIMARY KEY REFERENCES job_results (job_id) ON DELETE CASCADE,
    format_version   integer NOT NULL,
    page_count       integer NOT NULL,
    -- Array de entradas `{start, end, pages, kind, source}`; a ordem do array é a ordem do documento.
    entries          jsonb NOT NULL,
    unlocated_pages  integer[] NOT NULL DEFAULT '{}',
    created_at       timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT job_page_maps_format_version_check CHECK (format_version = 1),
    CONSTRAINT job_page_maps_page_count_check CHECK (page_count > 0),
    CONSTRAINT job_page_maps_entries_check CHECK (jsonb_typeof(entries) = 'array'),
    -- Rede de segurança no banco: só números de página positivos.
    CONSTRAINT job_page_maps_unlocated_pages_check CHECK (0 < ALL (unlocated_pages))
);
