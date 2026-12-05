# Quickstart: document-index

**Feature**: `document-index` · **Plan**: [plan.md](./plan.md) · **Contratos**: [contracts/](./contracts/)

> Cenários de verificação. Rotas e campos são os da proposta em `contracts/http-index.md`
> (`[PROPOSTA — a validar na implementação]`). Sem Docker: `uv run pytest` com o gerador de embeddings falso e
> determinístico, `tests/fake_amqp.py` e `tests/fake_store.py`. Com a stack: `ARTIGO2MD_STACK=1` (banco com pgvector
> e broker reais; banco de teste `artigo2md_test_<hex>` marcado `scope='test'`).

## Scenario 1: Indexar um documento página a página (US1, happy path)

1. Converter o PDF de teste de 5 páginas (texto único por página) → resultado com mapa `present`.
2. `POST /v1/projects/{id}/index/sample` sem corpo (projeto com 1 apto → `is_full_load = true`).
3. O worker falso consome `artigo2md.index.embed` e publica o evento `batch_embedded` (routing key
   `index.batch_embedded`).
4. `GET /v1/projects/{id}/index/documents`.
5. **Expected**: o documento está `indexed`; cada trecho tem `page_kind = page` e a página do mapa, `char_start <
   char_end` dentro de uma única entrada do mapa, vetor de 768 floats; nenhum trecho atravessa fronteira de página.

## Scenario 2: Busca híbrida com sigla e com paráfrase (US2)

1. Projeto indexado com a sigla rara só na página 3 e uma paráfrase na página 4.
2. `POST /v1/projects/{id}/search` com `{"query": "<sigla>"}` e depois com a pergunta parafraseada.
3. **Expected**: página 3 entre os primeiros com `match` `keyword` ou `both`; página 4 entre os primeiros com
   `match` `semantic` ou `both`; `coverage = {"indexed": 1, "eligible": 1}`; `reranked = true` nos N primeiros.

## Scenario 3: Worker de embeddings parado (US2 cenário 6, FR-017, SC-011)

1. Projeto indexado; RPC `embed_query` sem consumidor (timeout).
2. `POST /v1/projects/{id}/search`.
3. **Expected**: 200 com `semantic = "unavailable"`, aviso em português em `warnings`, só resultados `match =
   keyword`; nenhum resultado com pontuação `semantic`.

## Scenario 4: Documento sem mapa de páginas (US1 cenário 5, FR-002)

1. Documento com `page_map_status` NULL (convertido antes da `page-provenance`).
2. `POST /v1/projects/{id}/index/sample` incluindo esse documento.
3. **Expected**: 422 `validation_failed` (não é apto); `GET .../index/documents` mostra `not_eligible`, `reason =
   no_page_map` e mensagem "precisa ser reprocessado".

## Scenario 5: Queda no meio da indexação (US3, SC-004)

1. Run com 3 lotes; o evento do lote 2 é entregue duas vezes e o worker morre antes do lote 3.
2. `GET /v1/projects/{id}/index`; reentrega do lote 3; novo `GET`.
3. **Expected**: antes do lote 3, documento `in_progress`, não `indexed`, busca não vê os trechos da run; depois,
   `indexed` com `chunk_count` igual ao previsto e nenhum `ordinal` duplicado.

## Scenario 6: Amostra obrigatória e confirmação (US4, SC-008)

1. Projeto com 20 aptos. `POST .../index/full-load` antes de qualquer amostra.
2. `POST .../index/sample` (5 documentos) e espera concluir; `GET .../index/sample`.
3. `POST .../index/full-load` com `{"confirm": false, ...}` e depois com `true`.
4. **Expected**: passo 1 → 409 `index_sample_required`; passo 2 → medições e `full_load_estimate.label =
   "estimativa derivada do medido"`; passo 3 → 422 e depois 202 com `document_count = 15`; nenhum documento fora da
   amostra indexado antes do 202.

## Scenario 7: Trava contra remoção em massa (US5, SC-006)

1. Projeto com 20 indexados. `DELETE /v1/projects/{id}/index` sem cabeçalhos.
2. Repetir com o token e as contagens devolvidas; repetir uma terceira vez com o mesmo token.
3. **Expected**: passo 1 → 409 com `confirmation.documents = 20`, índice intacto, `index_removal_refused` no
   histórico; passo 2 → 204, `index_removed` no histórico; passo 3 → 409 `index_removal_confirmation_invalid`.
4. Variante da janela (FR-032, base B, decisão do operador em 2026-12-05): projeto com 20 indexados, remover 1
   documento, depois 3 documentos em pedidos separados dentro de 24 h (a base segue 20 = indexados agora + removidos
   na janela), e então mais 1.
5. **Expected** (passo 4): os pedidos de 1 e de 3 documentos passam sem confirmação (acumulado 1 e 4, ou 20% e não
   mais que 20%); o pedido que leva o acumulado a 5 de 20 (25%) exige confirmação, igual a um pedido único de 5 sobre
   20 indexados.

## Scenario 8: Índice de teste isolado (US6, SC-007)

1. Banco "real" de verificação populado e com impressão digital (hash das linhas de `chunks` ordenadas).
2. Rodar a suíte de integração; tentar apontar `ARTIGO2MD_POSTGRES_DB` dos testes para o banco real.
3. **Expected**: impressão digital e contagens iguais; a suíte recusa iniciar contra o banco real com mensagem em
   português; a limpeza chamada contra banco `scope='real'` recusa.

## Scenario 9: Troca da imagem do banco preservando dados (US7 cenário 3, SC-010)

1. Stack com `postgres:18-trixie` e dados (projetos, fontes, documentos, resultados, mapas) — contar linhas.
2. Trocar para `pgvector/pgvector:0.8.7-pg18-trixie`, subir a stack, deixar a API aplicar `0005`.
3. **Expected**: contagens iguais; `schema_migrations` com a versão 5; `SELECT extversion FROM pg_extension WHERE
   extname = 'vector'` devolve uma linha.

## Scenario 10: Roundtrip End-to-End (obrigatório; `ARTIGO2MD_STACK=1`)

1. Stack real + `artigo2md worker` + `artigo2md embed-worker` (modelos já baixados) + PDF de teste.
2. Converter, pedir a amostra, esperar `indexed`, chamar `POST /v1/projects/{id}/search` contra a API real.
3. Validar o corpo **real** da resposta contra o shape de `contracts/http-index.md` (chaves `snake_case`, tipos,
   `coverage`, `semantic = "ok"`, `rerank = "ok"`).
4. **Expected**: shape idêntico ao contrato; zero conexões fora de `127.0.0.1` durante indexação e busca (guarda de
   rede, SC-005); o mesmo teste passa sem Ollama instalado.

## Scenario 11: Auditoria da exclusão de projeto, fora da cascata (US5 cenário 9, FR-028; decisão do operador em 2026-12-04, block-008)

1. Projeto com índice (por exemplo 20 indexados). `DELETE /v1/projects/{id}` sem cabeçalhos; repetir com o token e as
   contagens devolvidos.
2. Consultar `project_deletion_audit` e `history_events` do projeto depois do 204.
3. **Expected**: passo 1 → 409 e depois 204; `project_deletion_audit` tem uma linha com `project_id`,
   `documents_count = 20`, `chunks_count`, `origin` e `removed_at`, e nenhuma coluna com nome, caminho ou conteúdo; o
   `history_events` do projeto já não existe (cascata); `UPDATE`/`DELETE` na linha de auditoria é recusado.

## Scenario 12: Repetição de pedidos que criam trabalho (US3 cenário 7, US4 cenários 7 a 9, US5 cenário 10; block-009)

1. Amostra concluída, sem confirmação: `POST .../index/sample` de novo. Com amostra em curso: `POST .../index/sample`.
2. Depois da confirmação: `POST .../index/full-load` duas vezes com o mesmo corpo.
3. `POST .../index/retry` duas vezes com os mesmos `document_ids` enquanto o primeiro está em curso.
4. `POST .../index/rebuild` com confirmação e, com o pedido ainda em curso, o mesmo `POST` de novo.
5. **Expected**: passo 1 → 202 com amostra nova que substitui a corrente e documentos já indexados intactos (contagem de
   `chunks` igual antes e depois); com amostra em curso → 409 `invalid_transition`; passo 2 → o mesmo `request_id` nas
   duas respostas e nenhuma run nova na segunda; passo 3 → o mesmo `request_id`, sem tentativa a mais; passo 4 → o
   mesmo `request_id`, sem token novo e sem consumo de token.

## Scenario 13: Projeto arquivado × limpar e excluir (US5 cenários 11 e 12, FR-035; block-010)

1. Projeto arquivado com índice (20 indexados). `DELETE /v1/projects/{id}/index` sem cabeçalhos; repetir com o token.
2. Outro projeto arquivado com índice: `DELETE /v1/projects/{id}` sem cabeçalhos; repetir com o token.
3. Em projeto arquivado: `POST .../index/sample`, `POST .../index/retry`, `POST .../index/rebuild` e
   `PATCH .../index/settings`.
4. **Expected**: passos 1 e 2 → 409 `index_removal_confirmation_required` com a contagem e, com o token, 204 (a trava
   vale igual ao projeto ativo); passo 3 → 409 `project_archived` em todas.

## Scenario 14: O token de remoção não aparece em nenhum log (FR-040, tarefa 2.1)

1. Capturar o log de acesso do servidor ASGI e o log da API; repetir o Scenario 7 (recusa, confirmação, reuso).
2. Procurar nos logs capturados, no `history_events` e na tabela de auditoria o valor do token devolvido na recusa.
3. **Expected**: zero ocorrências do valor do token (nem do cabeçalho `X-Index-Removal-Token` com valor); o banco guarda só
   o SHA-256 em `index_removal_confirmations.token_sha256`.

## Scenario 15: Teto de `document_ids` em `retry` (tarefa 2.2)

1. `POST .../index/retry` com 101 identificadores; depois com 100 (todos de documentos `failed` do projeto).
2. **Expected**: 101 → 422 `validation_failed` citando `document_ids`, sem os valores na mensagem; 100 → 202.

## Scenario 16: `text` devolvido literalmente (tarefa 2.3)

1. Indexar um trecho de teste contendo `<script>alert(1)</script>` e `<img src="http://exemplo.invalido/x">`.
2. `POST .../search` pelo termo do trecho.
3. **Expected**: `text` traz o HTML exatamente como gravado (a API não o altera nem o interpreta); o contrato
   documenta o dever do consumidor de interface (renderizar sem executar nem carregar recurso remoto).

## Scenario 17: Limites de recurso (tarefa 2.4; FR-017, FR-023)

1. `batch_timeout`: run com 3 lotes, só 2 chegam; avançar o relógio falso além de `ARTIGO2MD_INDEX_BATCH_TIMEOUT`.
2. `statement_timeout`: banco falso que excede `ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT` na consulta vetorial (e, em outro
   caso, na textual).
3. **Expected**: passo 1 → run `failed` com `error_code = batch_timeout`, documento `failed` com motivo em português e
   nova tentativa liberada; passo 2 → 200 degradando só aquela parte (`semantic`/`keyword = "unavailable"`, aviso em
   português); 503 `search_unavailable` só se as duas falharem.

## Scenario 18: Matriz rota × erro (tarefa 2.5)

Cada linha é um caso de teste de contrato (relógio, banco e fila falsos); todo código citado existe em `ERRORS` ou na
tabela "Erros novos".

| Rota | 404 | 409 | 422 | 503 |
|------|-----|-----|-----|-----|
| `GET .../index/documents` | projeto | — | `limit`/`offset`/`state` | `database_unavailable`, `index_test_scope` |
| `GET .../index/sample-proposal` | projeto | — | — | `database_unavailable`, `index_test_scope` |
| `GET .../index/sample` | projeto ou sem amostra | — | — | `database_unavailable`, `index_test_scope` |
| `POST /v1/documents/{id}/index` | documento | `project_archived`, `index_full_load_not_confirmed`, `invalid_transition` (não apto) | — | `index_queue_unavailable`, `database_unavailable`, `index_test_scope` |
| `POST .../index/retry` | projeto | `project_archived`, `invalid_transition` (sem falhos) | `document_ids` | `index_queue_unavailable`, `database_unavailable`, `index_test_scope` |
| `PATCH .../index/settings` | projeto | `project_archived` | campo desconhecido ou tipo errado | `database_unavailable`, `index_test_scope` |
| `POST .../index/rebuild` | projeto | `project_archived`, `index_removal_confirmation_required`, `index_removal_confirmation_invalid`, `invalid_transition` | — | `index_queue_unavailable`, `database_unavailable`, `index_test_scope` |

## Scenario 19: Paginação de `GET .../index/documents` (tarefa 2.6)

1. Projeto com mais documentos que `limit` (por exemplo `limit=2` com 5 documentos); percorrer com `offset` 0, 2, 4;
   pedir `offset` além do total; filtrar por `state=failed`.
2. **Expected**: páginas disjuntas, em `document_id` crescente, cuja união é o conjunto inteiro; a última página traz
   menos que `limit`; além do total → lista vazia com `total` correto; `total` reflete o filtro; `limit=501` → 422.

## Scenario 20: Semáforo de buscas cheio (tarefa 2.7)

1. Com `ARTIGO2MD_SEARCH_MAX_CONCURRENT = 2`, segurar 2 buscas (RPC falso sem resposta) e disparar uma terceira.
2. **Expected**: a terceira espera até `ARTIGO2MD_SEARCH_QUEUE_WAIT` e responde 503 `search_busy` (não
   `search_unavailable`), sem consultar banco nem worker; liberada uma vaga, a busca seguinte roda normal.

## Scenario 21: `DELETE /v1/projects/{id}` com e sem índice (tarefa 2.8)

1. Projeto sem índice: `DELETE` → 204 sem cabeçalhos (comportamento atual).
2. Projeto com índice: `DELETE` sem cabeçalhos → 409 `index_removal_confirmation_required` com `confirmation.operation =
   "delete_project"`; com o token e as contagens → 204; reuso do token → 409 `index_removal_confirmation_invalid`; token
   emitido por `DELETE /index` usado aqui → 409 `index_removal_confirmation_invalid`.

## Scenario 22: Consumidores só usam campos documentados (tarefa 2.9)

1. Varrer o código de `chat-engine` e `desktop-chat` quando existirem (e os clientes de teste desta feature) em busca de
   campos de resposta e de erro lidos.
2. **Expected**: todo campo, código de erro e valor de enum lido consta em `contracts/http-index.md`; enum extensível
   com valor desconhecido não quebra o consumidor; enum fechado é tratado por ramificação completa.
