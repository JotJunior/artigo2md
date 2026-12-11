# Contracts: uso da API do índice pelo app (desktop-index)

**Fonte única**: `docs/specs/document-index/contracts/http-index.md` (todas as rotas abaixo têm a linha
`> **Implementada**` nesse arquivo) e o código em `src/artigo2md/api/routes/index.py`. Esta feature **não muda** nenhuma
rota, campo, código nem mensagem (FR-034); este arquivo só registra o que o app chama e como reage. Nenhuma outra rota
do índice ou da busca é chamada (fora de escopo: `search`, `DELETE /index`, `rebuild`, `POST /v1/documents/{id}/index`).

Regras comuns (citadas da fonte): JSON `snake_case`; envelope de erro `{"error": {"code", "message"}}`
(`api/errors.py:171`); sem autenticação nas rotas do índice (`http-index.md`, linhas 9-11); escrita em projeto arquivado
→ 409 `project_archived`, leitura de status continua permitida ("Regras transversais").

## GET /v1/projects/{project_id}/index → `get_index_status`

**Response (200)**: `project_id`, `embedding_model {name, revision, dimension}`, `counts {total, eligible, indexed,
failed, pending, in_progress, outdated, not_eligible, absent}`, `searchable_chunks`, `auto_index`,
`full_load_confirmed_at` (ISO ou `null`), `current_request {id, kind, done, total}` ou `null`; `kind` ∈ `sample,
full_load, document, retry, auto, rebuild`.

**Uso**: números exibidos como vieram (FR-016); frase "X de Y aptos indexados" com X = `counts.indexed` e Y =
`counts.eligible`, sem porcentagem quando Y = 0 (FR-017); `kind` desconhecido aparece pelo texto genérico "pedido em
andamento" (tolerância a valor novo).

**Erros**: 404 `not_found` → `onGone` ("O projeto não existe mais.") · 503 `database_unavailable` / `index_test_scope`
→ `message` da API, sem números (FR-021).

## GET /v1/projects/{project_id}/index/documents → `list_index_documents`

**Query**: `limit` 1–500 (padrão 100), `offset` ≥ 0, `state` opcional ∈ `indexed, failed, pending, in_progress,
outdated, not_eligible, absent`. **Response (200)**: `{documents: [Item], total, limit, offset}`; Item = `{document_id,
path, state, reason, message, attempts, failed_at, indexed_job_id, chunk_count}`.

**Uso**: página de 100 por padrão, navegação por `offset` (FR-019); `failed` mostra `message`, `attempts`, `failed_at`;
`not_eligible` mostra `message` (o motivo em português fixo da API). `path` é mostrado na tela e nunca vai ao registro
do app (FR-036).

**Erros**: 404 · 422 `validation_failed` (não deve ocorrer: o Rust confere antes) · 503 `database_unavailable` ·
503 `index_test_scope`.

## GET /v1/projects/{project_id}/index/sample-proposal → `get_index_sample_proposal`

**Response (200)**: `{document_ids, size, eligible, is_full_load}`. **Uso**: texto "amostra de `size` documentos entre
`eligible` aptos" (FR-023) ou, com `is_full_load = true`, "todos os aptos serão indexados porque o projeto é pequeno"
(FR-024). `document_ids` não é exibido nem reenviado.

## POST /v1/projects/{project_id}/index/sample → `request_index_sample`

**Request**: sem corpo (= a proposta, FR-023). **Response (202)**: `{request_id, kind, document_count, is_full_load}`.

**Erros**: 409 `invalid_transition` (amostra em curso, ou "O projeto não tem documentos aptos para indexar.") →
`message` + recarrega status (FR-027) · 409 `project_archived` · 503 `index_queue_unavailable` → `message` + orientação
de iniciar a infraestrutura (FR-031).

## GET /v1/projects/{project_id}/index/sample → `get_index_sample`

**Response (200)**: `{request_id, finished, documents, indexed, failed, failure_rate, measured {seconds, bytes,
chunks}, full_load_estimate {label, documents, seconds, bytes}}`. **Uso**: `finished = false` → "amostra em andamento",
sem resultado final (FR-025); `full_load_estimate` mostrado com o `label` da API e o texto "estimativa, não garantia".

**404 `not_found`**: a rota usa o mesmo código para projeto inexistente e para "nenhuma amostra pedida"
(`http-index.md`, "Error Responses" desta rota). O app só chama esta rota depois de `get_index_status` do mesmo projeto
ter respondido 200 no mesmo ciclo e trata o 404 como "sem amostra"; se o projeto deixou de existir, a próxima leitura
de status recebe 404 e leva a `onGone`.

## POST /v1/projects/{project_id}/index/full-load → `confirm_index_full_load`

**Request**: `{"confirm": true, "sample_request_id": <request_id do resultado da amostra corrente>}`. **Response
(202)**: `{request_id, kind, document_count}`; repetida depois de confirmada, devolve o pedido existente (pode vir
`kind = "sample"` quando a amostra já foi a carga completa).

**Erros**: 409 `index_sample_required` → `message` e recarrega · **422 `validation_failed` com `sample_request_id` que
não é a amostra corrente** (fonte: `api/routes/index.py:330-331`; `http-index.md`, linhas 298 e 312-313) → recarrega
`GET /index/sample`, explica que a amostra mudou e reabre a confirmação (US5-6) · 409 `project_archived` · 503
`index_queue_unavailable`.

## POST /v1/projects/{project_id}/index/retry → `retry_index_documents`

**Request**: sem corpo (todos os `failed`) ou `{"document_ids": [int]}` (até 100). **Response (202)**: `{request_id,
document_count}`; pedido equivalente em curso devolve o existente.

**Erros**: 409 `invalid_transition` (sem `failed` e sem ids) · 409 `project_archived` · 422 `validation_failed`
("O campo document_ids aceita no máximo 100 identificadores.", `api/routes/index.py:194-195`; o app recusa antes) ·
503 `index_queue_unavailable` · 503 `database_unavailable` · 503 `index_test_scope`.

## PATCH /v1/projects/{project_id}/index/settings → `set_index_auto`

**Request**: `{"auto_index": true|false}`. **Response (200)**: o mesmo objeto de `GET /index`, que substitui o status
exibido (FR-030). **Erros**: 409 `project_archived` · 422 · 503 → volta ao valor anterior e mostra a `message`.
