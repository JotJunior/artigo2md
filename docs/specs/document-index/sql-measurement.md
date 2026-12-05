# Tempo das consultas SQL e custo do HNSW com filtro por projeto (tarefas 12.2.4 e 12.5)

Gerado por `tools/measure_index_internals.py report-sql` a partir de `sql-measurement.raw.json`; cada número vem do bruto. `EXPLAIN (ANALYZE, BUFFERS, FORMAT JSON)` de cópia das consultas do repositório, com os vetores reais das consultas de referência (worker por RPC), 50 candidatos, `hnsw.iterative_scan = relaxed_order` na vetorial.

- Postgres `18.7 (Debian 18.7-1.pgdg13+2)`, pgvector `0.8.7`; índice: `CREATE INDEX chunks_embedding_hnsw_idx ON public.chunks USING hnsw (embedding vector_cosine_ops)`
- Trechos no banco: 5764 no total; por projeto: projeto 2: 722 trechos em 61 documentos; projeto 3: 240 trechos em 20 documentos; projeto 4: 4802 trechos em 401 documentos.
- Consultas explicadas (projeto 2): 44.

| Consulta | n | mín (ms) | mediana (ms) | p95 (ms) | máx (ms) | usa o índice |
|---|---:|---:|---:|---:|---:|---|
| vector | 44 | 1.1 | 1.3 | 1.4 | 2.0 | HNSW em 0 de 44 |
| text | 44 | 0.0 | 0.0 | 0.1 | 0.1 | GIN em 44 de 44 |

## Consulta vetorial por projeto populado (mesmo vetor, filtro `project_id`)

| Projeto | Trechos | Execução (ms) | Usa HNSW | Nós do plano |
|---:|---:|---:|---|---|
| 2 | 722 | 1.3 | não | Limit; Sort; Nested Loop; Hash Join; Index Scan (chunks_project_document_idx); Hash; Seq Scan; Index Only Scan (index_runs_pkey) |
| 3 | 240 | 1.4 | não | Limit; Sort; Nested Loop; Hash Join; Index Scan (chunks_project_document_idx); Hash; Seq Scan; Index Only Scan (index_runs_pkey) |
| 4 | 4802 | 12.4 | não | Limit; Sort; Nested Loop; Nested Loop; Seq Scan; Bitmap Heap Scan; BitmapAnd; Bitmap Index Scan (chunks_project_document_idx); Bitmap Index Scan (chunks_run_ordinal_key); Index Only Scan (index_runs_pkey) |

## HNSW forçado × plano escolhido pelo Postgres (50 candidatos, filtro `project_id`)

Forçado = `enable_seqscan`, `enable_bitmapscan` e `enable_sort` desligados na transação. Sobreposição = fração dos ids da consulta exata (plano escolhido) que a forçada também devolve.

| Projeto | Consultas | HNSW usado (escolhido) | HNSW usado (forçado) | Devolvidos exata (mín) | Devolvidos HNSW (mín) | Sobreposição média | Sobreposição mín | Exata mediana (ms) | Exata máx (ms) | HNSW mediana (ms) | HNSW máx (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 2 | 44 | 0 | 44 | 50 | 50 | 0.926 | 0.720 | 1.90 | 2.54 | 2.86 | 3.95 |
| 3 | 44 | 0 | 44 | 50 | 50 | 0.980 | 0.940 | 0.84 | 1.00 | 3.66 | 4.76 |
| 4 | 44 | 0 | 44 | 50 | 50 | 0.778 | 0.480 | 8.42 | 9.77 | 1.40 | 1.67 |

## Planos observados nas consultas de referência

| Consulta | Ocorrências | Plano (nós) |
|---|---:|---|
| text | 44 | Limit > Sort > Nested Loop > Nested Loop > Bitmap Heap Scan > Bitmap Index Scan (chunks_search_vector_idx) > Index Scan (index_documents_pkey) > Index Only Scan (index_runs_pkey) |
| vector | 44 | Limit > Sort > Nested Loop > Hash Join > Index Scan (chunks_project_document_idx) > Hash > Seq Scan > Index Only Scan (index_runs_pkey) |
