# Contrato: mapa de páginas na consulta de resultado da project-api

Delta sobre `docs/specs/project-api/contracts/http-api.md`. Rotas existentes, sem rota nova (FR-012):

| Rota (existente) | Resposta (existente) |
|------------------|----------------------|
| `GET /v1/jobs/{job_id}/result` | 200 `Result` (`http-api.md`, tabela de jobs) |
| `GET /v1/documents/{document_id}/result` | 200 `{"result": Result, "attempts": [Attempt]}` (`http-api.md`, tabela de documentos) |

Campos existentes de `Result` (fonte: `src/artigo2md/api/routes/results.py`, `result_to_json`): `job_id`, `markdown_path`,
`engine`, `quality`, `warnings`, `created_at`. Nenhum muda; `warnings` continua com os avisos de qualidade.

## Campo novo em `Result`

| Campo | Tipo | Regra |
|-------|------|-------|
| `page_map.status` | `"present"` \| `"unavailable"` \| `"none"` | `none` = "sem mapa de páginas" (resultado anterior à feature ou worker antigo — FR-010) |
| `page_map.warnings` | list[str] | avisos do mapa, em português; `[]` quando `none` |
| `page_map.map` | objeto \| null | `PageMap` gravado (`format_version`, `page_count`, `entries`, `unlocated_pages`), idêntico ao produzido pelo worker (FR-012); `null` quando o status não é `present` |

- **Comparação com o evento**: `page_map.map` é igual ao `page_map` do evento `result`
  ([queue-result-event.md](./queue-result-event.md)) sem `status` e `warnings`; os campos comparados são
  exatamente `format_version`, `page_count`, `entries` e `unlocated_pages`. `status` e `warnings` do evento
  aparecem em `page_map.status` e `page_map.warnings`.
- `ResultSummary` (listas de documentos) não ganha o mapa.
- Somente leitura. O cliente Rust do desktop aceita campos desconhecidos (`desktop/src-tauri/src/api_types.rs`, sem `deny_unknown_fields`; teste `outcomes_status_and_batch_deserialize` com `page_map`).
- `start`/`end` estão em code points Unicode do arquivo Markdown; um cliente em TypeScript converte antes de
  fatiar uma string UTF-16.

## Exemplo — resultado anterior à feature

```json
{"job_id": 7, "markdown_path": "...", "engine": "docling", "quality": {"...": "inalterado"}, "warnings": [],
 "created_at": "...", "page_map": {"status": "none", "warnings": [], "map": null}}
```

## Limites numéricos do mapa

Os mesmos da fila: `page_count` <= 3000, `entries` <= 9000, `unlocated_pages` <= 3000, `warnings` <= 20 (cada aviso
<= 2000 caracteres). Valores em [data-model.md](../data-model.md), "Limites numéricos do mapa". Um mapa gravado
`present` está sempre dentro deles; acima deles o estado é `unavailable`.

## Validação

Validado em 2026-12-02 pelo agente de execução (feature-00c, `page-provenance`, onda-009), conferindo cada afirmação do contrato contra o código e os testes reais:

- `page_map` em `Result` com `status` `present`/`unavailable`/`none`, `warnings` e `map` (`null` fora de `present`; `none` nunca é mapa vazio): `src/artigo2md/api/routes/results.py::page_map_to_json`; `tests/test_api_results.py` (inclusive `status: none` para resultado anterior e para `GET /v1/documents/{id}/result`).
- `map` traz só `format_version`, `page_count`, `entries`, `unlocated_pages` (sem `status`/`warnings`), igual ao do evento: `tests/test_api_results.py` (seção page-provenance 5.3) e `tests/test_api_contract_coverage.py` (o conjunto de campos de `Result` inclui `page_map`).
- `ResultSummary` (listas) não ganhou o mapa; cliente Rust tolera o campo (`cargo test --locked` verde na execução de 2026-12-02, 556 testes passados no crate principal).
- Offsets em code points: utilitário `desktop/src/lib/pagemap.ts` e `desktop/tests/pagemap.test.ts` (emoji, combinantes, limites).
- O SQL de leitura/gravação do store contra Postgres real (dec-030) foi validado em 2026-12-04 (tarefa 8.2.4): testes de integração com `ARTIGO2MD_DB_TESTS=1` e roundtrip real do cenário 8 do [quickstart.md](../quickstart.md), seção "Resultado da verificação".
