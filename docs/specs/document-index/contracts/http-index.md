# Contracts: API HTTP do índice e da busca (document-index)

**Feature**: `document-index` · **Plan**: [../plan.md](../plan.md) · **Modelo**: [../data-model.md](../data-model.md)

> **Estado do contrato (tarefa 14.1.1)**: todas as rotas e os códigos de erro deste arquivo estão **implementados** (cada
> seção de rota traz a linha `> **Implementada**` com a tarefa e o teste que a conferem). O rótulo
> `[PROPOSTA — a validar na implementação]` só permanece onde é um VALOR ou uma regra de interface que o código adotou sem
> confirmação externa (por exemplo, a validade do token de remoção, a janela de 24 h, os tetos de identificadores e a
> regra de tela do `text`); esses itens não foram promovidos. Fatos citados como existentes vêm do código: rotas de
> negócio sob `/v1` (`api/routes/__init__.py`), JSON em `snake_case`, envelope de erro `{"error": {"code", "message"}}` com a
> tabela `ERRORS` (`api/errors.py`), `HostGuard`/`OriginGuard` (`api/security.py`), sem autenticação em `/v1`
> fora das rotas do assistente. Valores numéricos: research.md, Decision 8, mantidos após as medições da fase 12.
>
> **Rotas implementadas**: uma rota deixa de ser proposta quando a sua seção traz a linha `> **Implementada**` (a
> tarefa e o teste que a conferem). `tests/test_api_contract_coverage.py` compara as rotas registradas com as seções
> marcadas: rota registrada sem marca (ou marcada sem registro) falha o teste. Uma rota sem a marca seria ainda proposta (hoje não há nenhuma).
>
> **Idiomas**: a busca por palavra exata e a busca por sentido têm qualidade garantida para **português e inglês**;
> outros idiomas funcionam com qualidade não garantida (FR-019).

## Política de evolução do contrato (HTTP e fila) — `[PROPOSTA]`, Decisão operacional (tarefa 2.9)

Vale para `chat-engine` e `desktop-chat`, que só podem usar o que este contrato expõe (FR-041). Convenção que já
existe e é reaproveitada: rotas de negócio sob `/v1`, "mudança incompatível = prefixo `/v2` convivendo com `/v1`; campo
novo opcional em resposta é compatível (o cliente MUST ignorar campos desconhecidos)"
(`docs/specs/project-api/contracts/http-api.md`, linha "Versionamento"); fila com `schema_version` e "mudança
incompatível → `schema_version` 2" (`docs/specs/conversion-queue/contracts/queue-messages.md:158`;
`jobqueue/schema.py:37`, `SCHEMA_VERSION = 1`).

| Muda **sem** nova versão (compatível) | Exige `/v2` ou `schema_version` 2 (incompatível) |
|---------------------------------------|---------------------------------------------------|
| Campo **opcional** novo na resposta | Remover ou renomear campo |
| Campo opcional novo no pedido (com padrão que preserva o comportamento) | Mudar o tipo ou a unidade de um campo |
| Valor novo num enum marcado como extensível abaixo | Mudar o significado de campo, de código de erro ou de status HTTP |
| Código de erro novo (o cliente trata código desconhecido pelo status HTTP) | Tornar obrigatório um campo opcional ou estreitar o domínio aceito |
| Rota nova | Valor novo num enum **fechado** |

Enums **extensíveis** (o consumidor MUST tratar valor desconhecido sem quebrar): `state` e `reason` de
`index/documents`, `current_request.kind`, `warnings`. Enums **fechados** (o consumidor ramifica sobre eles): `page_kind`,
`match`, `keyword`/`semantic`/`rerank` da busca. A mesma tabela vale para `contracts/queue-index.md` (campo novo opcional
no envelope ou na mensagem = compatível; o resto = `schema_version` 2, com recusa de versão desconhecida).

## Configuração (variáveis de ambiente novas da API)

| Variável | Padrão proposto | Descrição |
|----------|-----------------|-----------|
| `ARTIGO2MD_EMBEDDING_MODEL` | `Alibaba-NLP/gte-multilingual-base` | Modelo vigente (FR-008) |
| `ARTIGO2MD_EMBEDDING_REVISION` | `6dde5e2ebcac02a5459a3cf310346901fa1dc8ff` | Commit fixado (research.md Decision 7) |
| `ARTIGO2MD_RERANKER_MODEL` | `Alibaba-NLP/gte-multilingual-reranker-base` | Reordenador vigente; a API confere `rerank_result.model` contra ele (contracts/queue-index.md §Limites e validação do RPC) |
| `ARTIGO2MD_RERANKER_REVISION` | `9ba3cad4568fc0c9299265c963d1eb11df23840d` | Commit fixado (research.md Decision 7) |
| `ARTIGO2MD_SEARCH_RPC_TIMEOUT` | `3` (segundos) | Timeout de cada RPC |
| `ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT` | `1000` (milissegundos), mantido após a medição 12.2 (dec-083; teto de proteção, SQL máximo medido 9,77 ms) | `statement_timeout` de cada consulta SQL da busca (research.md Decision 8) |
| `ARTIGO2MD_SEARCH_MAX_CONCURRENT` | `2`, mantido após a medição 12.2 (dec-083; 0 respostas `search_busy` com 4 clientes) | Buscas simultâneas na API (semáforo) |
| `ARTIGO2MD_SEARCH_QUEUE_WAIT` | `1000` (milissegundos), mantido após a medição 12.2 (dec-083) | Espera máxima por vaga no semáforo antes de responder `search_busy` |
| `ARTIGO2MD_INDEX_BATCH_TIMEOUT` | `600` (segundos), mantido após a medição 12.1 (dec-083; não derivado: o ciclo de nova tentativa não foi medido) | Prazo sem receber evento de uma run antes de marcá-la `failed` com `batch_timeout` (contracts/queue-index.md) |

Integridade dos pesos (os dois modelos): depois de `artigo2md embed-worker --download-models`, o sha256 de cada
arquivo é registrado a partir da API do Hugging Face (`?blobs=true`, research.md Decision 7) e conferido no início do
worker; só pesos `*.safetensors` são aceitos. A API só informa sha256 dos arquivos LFS (`siblings[].lfs.sha256`); os
arquivos pequenos são conferidos pelo `blobId` do git, rotulado como SHA-1 de blob e nunca como sha256 (decisão do
operador em 2026-12-04, block-011). O registro está em `src/artigo2md/embedding/model_registry.py`.

## Erros novos (acrescentados à tabela `ERRORS`)

| `code` | HTTP | Mensagem padrão (pt) |
|--------|------|----------------------|
| `index_removal_confirmation_required` | 409 | "A operação removeria {documents} documentos e {chunks} trechos do índice. Confirme com a contagem informada." |
| `index_removal_confirmation_invalid` | 409 | "A confirmação não vale mais (usada, vencida ou com contagem diferente). Peça uma nova." |
| `index_sample_required` | 409 | "Indexe e confira uma amostra antes da carga completa." |
| `index_full_load_not_confirmed` | 409 | "A carga completa ainda não foi confirmada; só os documentos da amostra podem ser indexados." |
| `project_archived` | 409 | "O projeto está arquivado; desarquive para indexar ou buscar." |
| `index_test_scope` | 503 | "Este banco está marcado como índice de teste e não pode ser usado pelo app." |
| `search_unavailable` | 503 | "A busca não pôde rodar agora (nem por sentido nem por palavra exata). Tente de novo em instantes." |
| `index_queue_unavailable` | 503 | "A fila de indexação não está disponível. Suba a stack com: sh stack/up.sh" |
| `search_busy` | 503 | "Há buscas demais em andamento. Tente de novo em instantes." (implementado na tarefa 9.3; só o prazo de espera é `[PROPOSTA]`) |

Template exato da recusa de remoção (`INDEX_REMOVAL_REQUIRED_TEMPLATE` em `api/errors.py`; a rota monta a mensagem
com `format(documents=<int>, chunks=<int>)`, sempre inteiros e nunca texto do cliente): "A operação removeria
{documents} documentos e {chunks} trechos do índice. Confirme com a contagem informada." O padrão de `ERRORS` para esse
código não leva as chaves; a tabela acima traz o template.

Erros existentes reaproveitados: `not_found` (404), `validation_failed` (422), `invalid_request` (400),
`invalid_transition` (409, `api/errors.py:47`), `database_unavailable` (`api/errors.py:39-73`). Erros genéricos de borda
(`invalid_request` 400, `payload_too_large` 413, `unsupported_media_type` 415, `origin_not_allowed` 403) valem para
toda rota `/v1` com corpo e não são repetidos nas listas abaixo (`api/errors.py:39-73`). O
`broker_unavailable` existente não é reaproveitado: a mensagem dele fala da fila de conversão (`api/errors.py:59-61`);
a falha ao publicar na fila de indexação usa `index_queue_unavailable`.

## GET /v1/projects/{project_id}/index

Status do índice (FR-016, FR-020, FR-022).

### Response (200)

```json
{
  "project_id": 1,
  "embedding_model": {"name": "string", "revision": "string", "dimension": 768},
  "counts": {"total": 0, "eligible": 0, "indexed": 0, "failed": 0, "pending": 0, "in_progress": 0,
             "outdated": 0, "not_eligible": 0, "absent": 0},
  "searchable_chunks": 0,
  "auto_index": true,
  "full_load_confirmed_at": "ISO-8601 | null",
  "current_request": {"id": 0, "kind": "sample|full_load|document|retry|auto|rebuild", "done": 0, "total": 0}
}
```

`current_request` é `null` sem pedido em curso. Invariante: `eligible = indexed + failed + pending + in_progress +
outdated` e `total = eligible + not_eligible + absent`; contagens calculadas do estado gravado (FR-021).

Como o código calcula (conferido por `tests/test_api_index_status.py`): cada documento do projeto cai em exatamente uma
categoria, pela precedência `absent`, `not_eligible`, `in_progress`, `failed`, `outdated`, `indexed`, `pending`
(`Store.list_index_documents`); um documento com run aberta (inclusive interrompida no meio) é `in_progress`, nunca
`indexed`, e documento `absent` é contado em `absent` e aparece (não é filtrado; FR-031, dec-058). `searchable_chunks`
soma os trechos das runs ativas de todos os documentos do projeto (um `indexed` sem conteúdo pesquisável soma 0).
`current_request` é o pedido mais recente com `finished_at` nulo; `done` = runs desse pedido em estado final
(`succeeded`, `failed` ou `cancelled`) e `total` = `document_count` do pedido. O pedido fecha (`finished_at`) quando
nenhuma run dele está aberta e todas as previstas existem. `auto_index` é `true` para projeto sem configuração gravada
(padrão de FR-036); `embedding_model` é o modelo vigente da configuração da API.

> **Implementada** (document-index, tarefa 8.5; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_status.py`).

### Error Responses

- 404 `not_found` · 503 `database_unavailable` · 503 `index_test_scope`

## GET /v1/projects/{project_id}/index/documents

Parâmetros (tarefa 2.6; implementados em 8.5): `limit` 1–500 (padrão 100), `offset` ≥ 0 (padrão 0) e `state` opcional (um dos
valores de `state` abaixo). Mesmo padrão da listagem de histórico existente (`api/routes/results.py:39-40,134-141`,
`MAX_PAGE_LIMIT = 500`); a listagem `GET /projects/{id}/documents` existente **não** pagina
(`api/routes/documents.py:209-212`), e esta rota não herda isso. Ordenação estável por `document_id` crescente (cada
documento aparece uma vez; `offset` + `limit` percorrem o conjunto sem repetir nem pular enquanto ele não muda).

Response (200): `{"documents": [Item], "total": int, "limit": int, "offset": int}`, em que `total` é a contagem depois
de aplicar `state`. Um item por documento: `{"document_id", "path", "state", "reason": string|null, "message":
string|null, "attempts": int, "failed_at": ISO|null, "indexed_job_id": int|null, "chunk_count": int}`. `state` ∈
`indexed, failed, pending, in_progress, outdated, not_eligible, absent`; `reason` ∈ `no_result, no_page_map,
page_map_unavailable` (só em `not_eligible`; `message` em português diz "precisa ser reprocessado", FR-002); para
`failed`, `message` é o motivo em português (FR-022).

Como o código monta cada item (conferido por `tests/test_api_index_status.py`):

- `path` = `documents.path` do projeto; `indexed_job_id` = job (resultado de conversão) da run ativa, ou `null`;
  `chunk_count` = trechos da run ativa (0 sem indexação ou sem conteúdo pesquisável).
- `attempts` = tentativas da **última** run do documento (0 sem run); `failed_at` = instante em que a última run
  terminou, só em `failed` (nos demais `null`).
- `message`: em `failed`, o motivo em português gravado na run (texto fixo, ver "Motivos de falha de uma run" abaixo;
  nunca o erro bruto do worker nem do driver); em `not_eligible`, um destes textos fixos conforme `reason`:
  `no_result` = "O documento ainda não tem uma conversão concluída; converta-o para poder indexá-lo.", `no_page_map` =
  "O documento foi convertido sem o mapa de páginas e precisa ser reprocessado para ser indexado.",
  `page_map_unavailable` = "O mapa de páginas do documento não está disponível; ele precisa ser reprocessado para ser
  indexado."; nos demais estados `null`. Documento `absent` aparece com `state = "absent"` e `reason = null`.
- `limit`, `offset` e `state` fora do domínio (inclusive texto que não é inteiro) → 422 `validation_failed` com
  mensagem em português que cita só o nome do campo; o valor enviado nunca volta na resposta. A resposta devolve
  `limit` e `offset` efetivos (os padrões quando omitidos).

> **Implementada** (document-index, tarefa 8.5; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_status.py`).

### Error Responses

- 404 `not_found` · 422 `validation_failed` (`limit`, `offset` ou `state` fora do domínio, citando o campo) ·
  503 `database_unavailable` · 503 `index_test_scope`

## Motivos de falha de uma run (`error_code` gravado; `message` fixo em português)

Não é código de erro HTTP: o `error_code` fica em `index_runs.error_code` e só o `message` chega ao cliente (campo
`message` de `GET /index/documents`, estado `failed`). Nenhuma mensagem leva trecho, caminho, erro do driver ou texto
livre do worker (FR-040). Os textos abaixo são os do código (`api/index_service.py`, `api/index_consumer.py`):

| `error_code` | Quando | `message` |
|--------------|--------|-----------|
| `markdown_unreadable` | Markdown ausente, ilegível, com NUL ou fora de UTF-8 | "O Markdown do documento não pôde ser lido. Converta o documento de novo." |
| `page_map_mismatch` | o mapa de páginas não confere com o Markdown (entradas puladas, texto fora do mapa, intervalo inválido; dec-071) | "O mapa de páginas não confere com o texto do documento. Converta o documento de novo para indexá-lo." |
| `index_queue_unavailable` | a publicação dos lotes falhou | "A fila de indexação não estava disponível. Tente indexar de novo." |
| `index_write_failed` | a gravação dos trechos falhou | "Não foi possível gravar os trechos do documento. Tente indexar de novo." |
| `batch_refused` | o conteúdo de um lote do worker foi recusado | "O lote de vetores recebido não confere com a indexação pedida. Tente indexar de novo." |
| `batch_timeout` | a run passou do prazo sem receber eventos | "A indexação demorou mais que o prazo sem receber resultados. Tente indexar de novo." |
| `batch_failed` (código do worker: `invalid_message`, `unsupported_schema_version`, `model_mismatch`, `model_unavailable`, `inference_failed`, `worker_crashed`) | o worker devolveu `batch_failed` | uma mensagem fixa por código do worker (`BATCH_FAILED_MESSAGES`; código desconhecido: "O serviço de indexação não conseguiu processar o documento. Tente indexar de novo.") |

`page_map_mismatch` **não cruza a fila**: nasce na API, ao cortar o Markdown antes de publicar, e por isso não consta
de `contracts/queue-index.md` (a fila só carrega `batch_failed.code` do worker).

## GET /v1/projects/{project_id}/index/sample-proposal

Amostra proposta (FR-024): `{"document_ids": [int], "size": 5, "eligible": int, "is_full_load": bool}`. Variedade por
faixa de tamanho do Markdown e por motor do resultado. `is_full_load = true` quando `eligible <= size`.

Como o código monta (conferido por `tests/test_api_index_sample.py`): `size` é 5 (`SAMPLE_SIZE`; tamanho padrão do
`plan`, decisão operacional da onda-019: os "20% e piso de 5" do projeto são da trava de remoção, FR-027, e não da
amostra). `eligible` = documentos aptos (categorias `pending`, `failed`, `outdated`, `indexed` e `in_progress`; fora
`not_eligible` e `absent`). A escolha é determinística: ordena os aptos pelo tamanho do Markdown (fim da última entrada
do mapa de páginas, em code points; nunca lê o disco), divide em 5 faixas contíguas e escolhe um por faixa, preferindo
um motor do resultado ainda não escolhido; com 5 aptos ou menos, todos. `document_ids` vem em ordem crescente.

> **Implementada** (document-index, tarefa 8.6; `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/index_actions.py`, `tests/test_api_index_sample.py`).

### Error Responses

- 404 `not_found` · 503 `database_unavailable` · 503 `index_test_scope`

## POST /v1/projects/{project_id}/index/sample

### Request

```json
{"document_ids": [1, 2, 3]}
```

Opcional; ausente = a proposta. Todos têm de ser aptos do projeto (422 `validation_failed` citando o campo, nunca o
valor). Até 100 identificadores.

### Response (202)

`{"request_id": int, "kind": "sample", "document_count": int, "is_full_load": bool}`. Com `is_full_load = true`, a
carga completa fica confirmada pelo próprio pedido (FR-024, cenário 5).

### Repetição (decisão do operador em 2026-12-04, block-009, opção d)

- Amostra em curso → 409 `invalid_transition`; a amostra em curso segue.
- Amostra já concluída → o pedido é aceito (202) e a amostra nova **substitui a corrente** (`sample_request_id`); os
  documentos já indexados continuam indexados, nada é descartado nem reindexado sem necessidade (FR-009, FR-026). Vale
  igual antes e depois da carga completa (confirmado pelo operador em 2026-12-05, dec-058).

Como o código atende (conferido por `tests/test_api_index_sample.py`):

- Corpo opcional (ausente ou `{}` = a proposta); campo desconhecido, `document_ids` que não é lista de inteiros
  positivos distintos, mais de 100 ou documento que não é apto do projeto → 422 `validation_failed` citando só o campo.
- `is_full_load` = `aptos <= 5`; nesse caso **todos** os aptos entram (a amostra é a própria carga completa, FR-024) e
  `full_load_confirmed_at` é gravado pelo próprio pedido; `document_ids` enviados são validados e depois ignorados.
- `document_count` = documentos que o pedido de fato indexa: os da amostra que estão `pending`, `failed` ou `outdated`;
  os já `indexed` (resultado e modelo vigentes) ou `in_progress` não ganham run nova (FR-009, FR-010) e não contam. O
  pedido é `kind = "sample"`, vira `sample_request_id` do projeto na mesma transação e fecha (`finished_at`) quando as
  runs terminam.
- Sem nenhum documento apto → 409 `invalid_transition` com a mensagem "O projeto não tem documentos aptos para
  indexar." (decisão operacional da onda-019: o contrato não previa o caso); sem publicadora da fila de indexação → 503
  `index_queue_unavailable` antes de abrir qualquer pedido; fila que cai no meio → as runs seguintes ficam `failed` e,
  se nenhuma foi publicada, 503 `index_queue_unavailable`.
- Nenhum documento fora da amostra recebe run (SC-008), inclusive em pedido direto pela API.

> **Implementada** (document-index, tarefa 8.6; `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/index_actions.py`, `tests/test_api_index_sample.py`).

### Error Responses

- 404 · 409 `project_archived` · 409 `invalid_transition` (já existe amostra em curso; ou nenhum documento apto) · 422
  `validation_failed` (`document_ids`) · 503 `index_queue_unavailable`

## GET /v1/projects/{project_id}/index/sample

Resultado da amostra (FR-025):

```json
{
  "request_id": 0, "finished": true,
  "documents": 0, "indexed": 0, "failed": 0, "failure_rate": 0.0,
  "measured": {"seconds": 0.0, "bytes": 0, "chunks": 0},
  "full_load_estimate": {"label": "estimativa derivada do medido", "documents": 0, "seconds": 0.0, "bytes": 0}
}
```

`full_load_estimate` = medido × (aptos restantes ÷ documentos da amostra); o campo `label` é sempre devolvido.

Como o código calcula (conferido por `tests/test_api_index_sample.py` e, contra o Postgres, por
`tests/test_index_requests_integration.py`): `request_id` = a amostra corrente (`sample_request_id`); `finished` =
`finished_at` do pedido; `documents` = `document_count` do pedido (os documentos que ele indexa; ver POST sample);
`indexed` e `failed` = runs `succeeded` e `failed` do pedido; `failure_rate` = `failed ÷ documents` (0.0 sem documentos);
`measured.seconds` = soma de `finished_at - started_at` das runs do pedido; `measured.chunks` e `measured.bytes` = trechos
e soma de `pg_column_size` da linha de cada trecho, só das runs `succeeded`; `full_load_estimate.documents` = aptos
menos `documents` (mínimo 0), e `seconds`/`bytes` = medido × (esse número ÷ `documents`), `bytes` truncado para inteiro
(0 sem documentos).

> **Implementada** (document-index, tarefa 8.6; `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/index_actions.py`, `tests/test_api_index_sample.py`).

### Error Responses

- 404 `not_found` (projeto inexistente ou sem nenhuma amostra pedida; `[PROPOSTA]`: amostra ainda em curso devolve 200
  com `finished = false`) · 503 `database_unavailable` · 503 `index_test_scope`

## POST /v1/projects/{project_id}/index/full-load

### Request

`{"confirm": true, "sample_request_id": int}` — `confirm` precisa ser literalmente `true`.

### Response (202)

`{"request_id": int, "kind": "full_load", "document_count": int}` — só documentos aptos fora da amostra (FR-026).

**Repetição (idempotente, decisão do operador em 2026-12-04, block-009)**: com a carga completa já confirmada
(`full_load_confirmed_at` preenchido), o mesmo pedido válido devolve 202 com o `request_id` e o corpo do pedido
`full_load` existente, sem criar pedido nem run novos. As validações de `confirm` e de `sample_request_id` valem igual
antes de devolver o pedido existente.

Como o código atende (conferido por `tests/test_api_index_sample.py`):

- Ordem: projeto (404, 409 `project_archived`) → forma do corpo (`confirm` literalmente `true`, `sample_request_id`
  inteiro; campo desconhecido; 422 citando o campo) → sem amostra concluída e carga completa ainda não confirmada: 409
  `index_sample_required` → `sample_request_id` diferente da amostra corrente: 422 → carga já confirmada: devolve o
  pedido existente.
- Primeira confirmação: cria o pedido `full_load` com `document_count` = aptos (`pending`, `failed`, `outdated`) que não
  têm run na amostra, grava `full_load_confirmed_at` na mesma transação e abre as runs; documentos da amostra e os já
  indexados não são reindexados (FR-026). Antes disso, nenhum documento fora da amostra é indexado (SC-008).
- Repetição (idempotente, block-009): 202 com `request_id`, `kind` e `document_count` do pedido `full_load` mais recente,
  sem pedido nem run novos. Se a carga completa foi confirmada pela própria amostra (`is_full_load`), não existe pedido
  `full_load`: a resposta devolve o pedido da amostra, com `kind = "sample"`.
- Fila fora do ar → 503 `index_queue_unavailable`.

> **Implementada** (document-index, tarefa 8.6; `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/index_actions.py`, `tests/test_api_index_sample.py`).

### Error Responses

- 409 `index_sample_required` (sem amostra concluída) · 422 `validation_failed` (`confirm` ausente ou falso,
  `sample_request_id` que não é a amostra corrente) · 409 `project_archived` · 503 `index_queue_unavailable`

## POST /v1/documents/{document_id}/index

Indexa (ou reindexa, se `outdated`) um documento. Antes da carga completa confirmada, só aceita documento da
amostra (409 `index_full_load_not_confirmed`). Com run ativa, devolve a run existente (idempotente, FR-010).
Response (202): `{"request_id": int, "run_id": int, "status": "pending|running"}`. Não aciona a trava (FR-032).
Documento já `indexed` com o resultado vigente (job) e o modelo vigente → 200 com
`{"run_id": int, "status": "succeeded"}`, em que `run_id` é o `active_run_id`, sem abrir run nova (idempotência por
documento e resultado vigente, FR-009).

Como o código atende (conferido por `tests/test_api_index_actions.py`), na ordem: documento (404) → projeto arquivado
(409 `project_archived`) → fila de indexação ausente (503 `index_queue_unavailable`) → antes da carga completa
confirmada, só entra o documento da amostra corrente (o que tem run no pedido de amostra) **ou o que já está indexado**
(tem `active_run_id`; reindexar um `outdated` já indexado não precisa da carga completa); outro → 409
`index_full_load_not_confirmed` → documento não apto (sem resultado, sem mapa de páginas ou mapa indisponível) → 409
`invalid_transition` com a mensagem "O documento não está apto para indexar: ele precisa ser reprocessado." → já
`indexed` com o job e o modelo vigentes → **200** `{"run_id": <active_run_id>, "status": "succeeded"}`, sem pedido nem
run novos → run aberta → 202 com a run existente `{"request_id", "run_id", "status"}` (FR-010), sem pedido novo → senão
cria o pedido `kind = "document"` (`document_count = 1`) e abre a run (202). `status` da resposta 202 é o da run: `pending`
ou `running`; documento sem conteúdo pesquisável conclui na hora (200 `succeeded`, como o já indexado); falha ao cortar o
Markdown (`markdown_unreadable`, `page_map_mismatch`) devolve 202 com `status = "failed"` e o motivo fica em `message`
de `GET /index/documents`. Fila fora do ar → 503 e a run fica `failed` (`index_queue_unavailable`).

> **Implementada** (document-index, tarefa 8.7; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_actions.py`).

### Error Responses

- 404 `not_found` (documento inexistente) · 409 `project_archived` · 409 `index_full_load_not_confirmed` · 409
  `invalid_transition` (documento não apto, FR-002: o motivo em português diz "precisa ser reprocessado")
  · 503 `index_queue_unavailable` · 503 `database_unavailable` · 503 `index_test_scope`

## POST /v1/projects/{project_id}/index/retry

Request: `{"document_ids": [int]}` opcional; ausente = todos os `failed` do projeto (FR-023). Response (202):
`{"request_id": int, "document_count": int}`.

**Repetição (idempotente, decisão do operador em 2026-12-04, block-009)**: com um pedido `retry` equivalente em curso
(mesmo conjunto de documentos, `[PROPOSTA]` de implementação), devolve 202 com o `request_id` existente, sem run nova
e sem contar tentativa a mais. Documento com run ativa devolve a run existente (FR-010).

**Teto `[PROPOSTA]` (tarefa 2.2)**: até 100 identificadores em `document_ids`, o mesmo de `sample` e de `search`
(research.md Decision 8, "Documentos por filtro"); 101 ou mais → 422 `validation_failed` citando o campo
`document_ids`, nunca os valores. Com exatamente 100, aceito. Documentos fora do projeto ou que não estão `failed` →
422 `validation_failed` (citando o campo).

Como o código atende (conferido por `tests/test_api_index_actions.py`): `document_ids` ausente = todos os `failed` do
projeto; com `document_ids`, todos precisam ser documentos `failed` do projeto (senão 422 `validation_failed` citando
`document_ids`), sem repetição e no máximo 100. "Pedido `retry` equivalente em curso": existe um pedido `retry` com
`finished_at` nulo e (a) `document_ids` iguais aos documentos das runs dele, ou (b) `document_ids` ausente e o projeto não
tem outro documento `failed`; nesses casos 202 com o `request_id` e o `document_count` do pedido existente, sem pedido nem
run novos. Senão cria o pedido `kind = "retry"` com `document_count` = documentos pedidos e abre uma run por documento: a
falha de um (por exemplo Markdown ilegível) deixa só a run dele `failed` e os demais seguem (SC-009); documento com run
ativa devolve a run existente (FR-010).

> **Implementada** (document-index, tarefa 8.7; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_actions.py`).

### Error Responses

- 404 `not_found` · 409 `project_archived` · 409 `invalid_transition` (`document_ids` ausente e o projeto não tem
  documento `failed`) · 422 `validation_failed` · 503 `index_queue_unavailable` · 503
  `database_unavailable` · 503 `index_test_scope`

## PATCH /v1/projects/{project_id}/index/settings

Request: `{"auto_index": bool}` (FR-036). Response (200): o mesmo objeto de GET `/index`.

Como o código atende (conferido por `tests/test_api_index_actions.py`): `auto_index` precisa ser literalmente verdadeiro ou
falso (`"false"`, `1` e `null` são 422); campo ausente ou desconhecido → 422 citando o campo; grava a configuração do
projeto (cria a linha de `project_index_settings` se não existia) e devolve o mesmo objeto de `GET /index`, lido do estado
gravado depois da escrita. `auto_index` só tem efeito depois da carga completa confirmada (FR-036).

> **Implementada** (document-index, tarefa 8.7; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_actions.py`).

### Error Responses

- 404 `not_found` · 409 `project_archived` · 422 `validation_failed` (campo desconhecido ou tipo errado, citando o
  campo) · 503 `database_unavailable` · 503 `index_test_scope`

## POST /v1/projects/{project_id}/search

> **Implementada** (document-index, tarefas 9.2 e 9.3; `src/artigo2md/api/routes/search.py`, `src/artigo2md/api/search_service.py`, `src/artigo2md/api/rpc.py`, `tests/test_api_search.py`, `tests/test_api_search_degradation.py`, `tests/test_api_rpc.py`).

### Request

```json
{"query": "string", "document_ids": [1], "limit": 10, "rerank_top_n": 20}
```

`query`: 1 a 1000 caracteres após remover espaços das pontas; texto sempre tratado como dado (parâmetro posicional,
FR-018); NUL e caractere inválido em UTF-8 (substituto isolado) são recusados. `document_ids` opcional (de 1 a 100
inteiros positivos distintos, todos do projeto; um que não seja do projeto → 422 sem repetir o valor). `limit` 1–50
(padrão 10). `rerank_top_n` 0–50 (padrão 20; 0 = sem reordenação pedida). Corpo com campo desconhecido, tipo errado ou
fora da faixa → 422 `validation_failed` citando só o NOME do campo. Qualquer idioma é aceito na consulta; a qualidade só
é garantida em português e inglês (FR-019).

### Response (200)

```json
{
  "results": [{
    "chunk_id": 0, "document_id": 0, "document_name": "string",
    "page_kind": "page|range|unknown", "page_start": 0, "page_end": 0,
    "char_start": 0, "char_end": 0, "text": "string",
    "match": "semantic|keyword|both",
    "scores": {"semantic": 0.0, "keyword": 0.0, "fused": 0.0, "rerank": 0.0},
    "reranked": true, "outdated": false, "document_absent": false
  }],
  "coverage": {"indexed": 0, "eligible": 0},
  "keyword": "ok|unavailable",
  "semantic": "ok|unavailable",
  "rerank": "ok|unavailable|not_requested",
  "warnings": ["string"]
}
```

- `document_absent`: `true` quando o documento do trecho está `absent` (`index_documents.absent_at IS NOT NULL`,
  FR-031). Decisão do operador em 2026-12-05 (dec-058): documento `absent` NÃO é filtrado da busca; os trechos continuam
  aparecendo e este indicador diz que o documento está ausente. Nome confirmado na tarefa 9.2. `outdated` e
  `document_absent` saem da categoria do documento (precedência de data-model.md §Categoria): um documento `absent`
  nunca sai também como `outdated`.
- **Pontuações**: `scores.semantic` = `1 − distância de cosseno` (similaridade; maior é melhor, como `scores.keyword` =
  `ts_rank_cd`); a fusão RRF (k = 60, 50 candidatos por parte) usa só a POSIÇÃO e as pontuações de origem são devolvidas
  como vieram (`null` quando o trecho não veio daquela parte ou fora dos N reordenados — nunca zero inventado).
  `scores.fused` é a soma de RRF; `scores.rerank` só nos N reordenados (`reranked = true`), que vêm antes dos demais.
- `document_name` = último componente de `documents.path`; `page_start`/`page_end` são `null` quando
  `page_kind = unknown` (nunca interpolados, FR-004). Pontuação ausente é `null`.
- `semantic = unavailable` → só resultados de palavra exata, com aviso em português em `warnings` (FR-017, SC-011).
- `keyword = unavailable` (falha ou timeout do SQL textual) → só resultados por sentido, com aviso em português em
  `warnings`, da mesma forma que a parte por sentido degrada (FR-017).
- `rerank = unavailable` → ordem combinada, `reranked = false` em todos (FR-012), com aviso em `warnings`. Se a
  vetorização da consulta falhou por falta do worker (fila fora ou prazo), a reordenação nem é tentada (o mesmo processo
  atende as duas filas): `rerank = unavailable` sem esperar outro prazo. `rerank = not_requested` também quando não há
  resultado algum a reordenar. A resposta do worker só é usada depois de conferida (`correlation_id`, `type`, modelo,
  vetor de 768 dimensões e floats finitos, conjunto de `id` e pontuações finitas); resposta ruim, ausente ou fora do
  prazo é parte `unavailable`, nunca 500, e o texto livre do worker nunca chega ao cliente nem ao log.
- `coverage` sempre presente, inclusive `0 de Y` (FR-016): `indexed` = documentos na categoria `indexed`; `eligible` =
  todos os aptos (`indexed`, `outdated`, `pending`, `failed`, `in_progress`), isto é, tudo menos `not_eligible` e
  `absent`.
- Texto vazio depois de normalizar (só marcas combinantes) não tem o que procurar por palavra exata: `keyword = ok` com
  zero resultados dessa parte.
- As duas consultas SQL (textual e vetorial) rodam com `SET LOCAL statement_timeout` de `ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT`
  (proposta de 1000 ms); timeout conta como falha daquela parte e degrada só ela (FR-017). Um semáforo de
  `ARTIGO2MD_SEARCH_MAX_CONCURRENT` buscas simultâneas (proposta de 2) protege o pool de conexões; valores
  de research.md Decision 8, mantidos após a medição da tarefa 12.2 (dec-083).
- **Semáforo cheio** (tarefa 2.7, implementado na 9.3 em `api/search_service.py`; os valores foram mantidos após a medição 12.2, dec-083): a busca espera até `ARTIGO2MD_SEARCH_QUEUE_WAIT` (proposta de 1000 ms)
  por uma vaga; sem vaga, responde 503 `search_busy`, sem consultar o banco nem o worker (teste: `tests/test_api_search_degradation.py`); a vaga é devolvida mesmo quando a busca falha. `search_busy` é distinto de
  `search_unavailable` (as duas partes da busca falharam): o primeiro diz "tente de novo", o segundo diz que a busca não
  pôde rodar.
- **`text` é conteúdo não confiável do documento**: vem do PDF convertido e pode conter instruções plantadas (injeção
  indireta de prompt, OWASP LLM01/LLM08). É dado, nunca instrução; o assistente futuro (`chat-engine`) MUST delimitar
  ou citar o trecho como conteúdo e nunca derivar dele autoridade para chamar ferramentas.
- **`text` também é não confiável para telas** (tarefa 2.3, `[PROPOSTA]`): é Markdown convertido de PDF e pode trazer HTML,
  `<script>`, imagens e links remotos. O consumidor de interface (`desktop-chat` e qualquer tela futura) MUST renderizar
  sem executar HTML embutido nem script e sem carregar recurso remoto, e MUST escapar ou sanitizar antes de inserir no
  DOM. A API devolve o texto literalmente (não o altera nem o interpreta); o dever é do consumidor.

### Error Responses

- 404 · 409 `project_archived` (FR-035) · 422 `validation_failed` · 503 `search_unavailable` (só quando a parte por
  palavra exata e a parte por sentido falham as duas, FR-017) · 503 `search_busy` (semáforo cheio) · 503
  `index_test_scope`

## DELETE /v1/projects/{project_id}/index

Apaga o índice inteiro do projeto (sempre sujeito à trava quando há algo indexado, FR-027). Permitido em projeto
arquivado, sempre sob a trava (block-010). Não tem corpo. Apaga trechos, runs, pedidos e o ponteiro de cada documento;
projeto, fontes, documentos, configuração do índice (`auto_index`, carga completa confirmada) e a marca `absent`
ficam; a amostra corrente (`sample_request_id`) é zerada junto com os pedidos.

- Sem confirmação → 409 `index_removal_confirmation_required` com `{"error": {"code", "message"}, "confirmation":
  {"token": "string", "operation": "delete_index|rebuild_index|delete_project|delete_documents", "documents": int,
  "chunks": int, "expires_at": ISO}}` (a mensagem usa o template de "Erros novos" com as contagens inteiras;
  `operation` é a operação em que o token foi emitido: ele só vale para ela). Nada é apagado; a recusa vai ao
  histórico como `index_removal_refused` (FR-030).
- Com confirmação: cabeçalhos `X-Index-Removal-Token`, `X-Index-Removal-Documents`, `X-Index-Removal-Chunks`. Token
  de uso único, ligado ao projeto, à operação e à contagem apresentada. Sucesso → 204 e evento `index_removed` no
  histórico (mais uma linha em `index_removals`) com contagem, instante e origem (`api`) (FR-028). Token ausente do
  banco, usado, vencido, de outra operação ou de outro projeto, contagem apresentada diferente da atual, ou cabeçalho
  malformado (contagem não numérica, token vazio ou com mais de 256 caracteres) → 409
  `index_removal_confirmation_invalid` com uma confirmação nova (FR-029). Sem o cabeçalho do token o pedido é tratado
  como pedido inicial (409 `index_removal_confirmation_required`).
- Qualquer tentativa que falha emite uma confirmação NOVA para a (projeto, operação), o que invalida a anterior ainda
  não usada: a confirmação que falhou nunca mais vale. Um token vivo por (projeto, operação); tokens vencidos são
  apagados na emissão (data-model.md, IndexRemovalConfirmation). O token novo vem só no corpo da recusa (única
  aparição).
- Consumo atômico, na MESMA transação da remoção (que também trava o projeto, `SELECT ... FOR UPDATE`): o serviço lê a
  confirmação viva da (projeto, operação), confere o token com o hash guardado em tempo constante (`hmac.compare_digest`)
  e a validade com o relógio do banco, e então consome com `UPDATE index_removal_confirmations SET used_at = now() WHERE
  token_sha256 = $1 AND used_at IS NULL AND expires_at > now() AND project_id = $2 AND operation = $3 AND
  documents_count = $4 AND chunks_count = $5 RETURNING id` (as contagens entram no `WHERE`); nenhuma linha devolvida
  → recusa. Falha antes do COMMIT desfaz o consumo e a remoção juntos. Dois pedidos simultâneos com o mesmo token: só
  um consome.
- Índice sem nenhum documento indexado → 204 sem confirmação (nada a proteger; idempotente).
- Valores: token de 32 bytes de `secrets` (43 caracteres, 256 bits), validade de 10 minutos `[PROPOSTA]`, janela de 24 h
  `[PROPOSTA]`, limite de 20% e piso de 5 documentos (confirmados na spec, FR-027).
- CORS: `X-Index-Removal-Token`, `X-Index-Removal-Documents` e `X-Index-Removal-Chunks` entram na lista
  `CORS_REQUEST_HEADERS` (`api/security.py`), com `allow_credentials=False` mantido; nenhum outro cabeçalho novo e
  nenhum é exposto à página.
- **Base da soma da janela** (decisão do operador em 2026-12-05, block-012, opção B, dec-058): o limite de 20% e o piso
  de 5 documentos incidem sobre `indexados agora + removidos na janela de 24 h`; a remoção acumulada é `removidos na
  janela + removidos agora`, e `document_reprocess` não entra. `confirmation.documents` continua sendo o que ESTE pedido
  removeria. Esta rota e as outras duas desta seção removem sempre o índice inteiro (exigem confirmação sempre que há
  algo indexado); a soma da janela vale para a remoção de alguns documentos (`delete_documents`, FASE 10.6 e a feature
  que a chamar), já implementada em `api/removal_guard.py`.
- **Limite honesto da trava**: ela protege contra acidente (clique errado, pasta vazia, pedido sem intenção), não
  contra um cliente que repete o pedido com os cabeçalhos devolvidos no próprio 409 — esse cliente passa. `/v1` não tem
  autenticação por decisão existente (fora as rotas do assistente); a trava não substitui autenticação (dec-036).

> **Implementada** (document-index, tarefas 10.1, 10.2 e 10.5; `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/removal_guard.py`, `src/artigo2md/indexing/guard.py`, `tests/test_api_index_delete.py`, `tests/test_api_index_token_hygiene.py`, `tests/test_index_guard_store.py`).

### Error Responses

- 404 `not_found` · 409 `index_removal_confirmation_required` · 409 `index_removal_confirmation_invalid` · 503
  `database_unavailable` · 503 `index_test_scope`

## POST /v1/projects/{project_id}/index/rebuild

Reindexação em massa (pedido do usuário; a troca de modelo é a tarefa 11.2): mesma trava e mesmos cabeçalhos de
confirmação do DELETE, com `operation = "rebuild_index"`. Response (202): `{"request_id": int, "document_count": int}`.
Reindexa os documentos `indexed` e `outdated` (os `in_progress` já têm run aberta, FR-010); abre um pedido
`kind = "rebuild"`. Os trechos antigos seguem pesquisáveis (ponteiro ativo) até a troca atômica de cada documento,
quando os da run anterior saem juntos (FR-009); um documento nunca aparece com metade dos trechos. O pedido aceito é
registrado em `index_removals` (`rebuild_index`) e conta na soma da janela (FR-031/FR-032: todo o índice é substituído).

**Repetição (idempotente, decisão do operador em 2026-12-04, block-009)**: com um pedido `rebuild` em curso, devolve
202 com o `request_id` e o `document_count` existentes **antes** de conferir a trava: não emite confirmação nova nem
consome token (o token do primeiro pedido já foi usado).

> **Implementada** (document-index, tarefa 10.3; `src/artigo2md/api/routes/index.py`, `tests/test_api_index_rebuild.py`).

### Error Responses

- 404 `not_found` · 409 `project_archived` · 409 `index_removal_confirmation_required` · 409
  `index_removal_confirmation_invalid` · 409 `invalid_transition` (nada indexado, ou nenhum documento livre para
  reindexar) · 503 `index_queue_unavailable` · 503 `database_unavailable` · 503 `index_test_scope`

## Alteração em DELETE /v1/projects/{project_id} (existente, `api/routes/projects.py`)

> Implementado (document-index, tarefa 10.4; `src/artigo2md/api/routes/projects.py`, `tests/test_api_index_delete_project.py`).

Antes devolvia 204 sem confirmação. Passa a exigir os mesmos cabeçalhos de confirmação quando o projeto tem algum
documento com `active_run_id` (a exclusão leva o índice inteiro, FR-031); sem índice, o comportamento anterior é
mantido (204, nenhuma auditoria).

- **Recusa**: é o mesmo 409 `index_removal_confirmation_required` do `DELETE /index`, com o mesmo objeto
  `confirmation` e `operation = "delete_project"` ligada ao token; a confirmação usa os mesmos três cabeçalhos
  (`X-Index-Removal-Token`, `X-Index-Removal-Documents`, `X-Index-Removal-Chunks`). Sucesso → 204; sem índice → 204
  sem confirmação. Token com contagem diferente, usado ou vencido → 409 `index_removal_confirmation_invalid` com
  confirmação nova. Um token de `delete_index` não vale para `delete_project` e vice-versa. Uma falha antes do COMMIT
  (por exemplo 503 de permissão da pasta de dados) desfaz o consumo: o token segue valendo.
- **Projeto arquivado** (decisão do operador em 2026-12-04, block-010, opção a): a exclusão é **permitida** em projeto
  arquivado e, havendo índice, passa pela mesma trava.
- **Auditoria** (decisão do operador em 2026-12-04, block-008, opção a): a exclusão confirmada de projeto com índice
  grava, na mesma transação, uma linha em `project_deletion_audit` (data-model.md), sem FK para `projects`, com
  identificador do projeto, contagens, instante e origem (`api`); sem nome, caminho nem conteúdo. Recusa nunca grava
  auditoria. O `history_events` do projeto continua caindo em cascata.

## Regras transversais

- Escrita (`POST`, `PATCH`, `DELETE`) em projeto arquivado → 409 `project_archived`; leitura de status continua
  permitida (FR-035). **Exceções, decisão do operador em 2026-12-04 (block-010, opção a)**: `DELETE
  /v1/projects/{id}/index` e `DELETE /v1/projects/{id}` são permitidos em projeto arquivado, sempre sob a trava
  (FR-027); limpar e excluir são saídas do usuário. Indexar, tentar de novo, reindexar (`rebuild`), amostra, carga
  completa e `PATCH settings` continuam recusados com 409 `project_archived`.
- **Arquivar suspende a indexação (FR-035)**: `POST /v1/projects/{id}/archive` cancela, na mesma transação, as runs
  `pending`/`running` do projeto (`cancelled`; só os trechos parciais delas somem); o ponteiro e os trechos ativos ficam
  como estavam, então `unarchive` devolve o índice intacto. Os lotes que ainda chegarem são ignorados pelo consumidor.
  Implementado e testado na onda-022 (tests/test_api_index_lifecycle.py).
- Mensagens de erro nunca contêm texto de trecho, caminho interno, erro bruto do driver nem o token depois de emitido
  (FR-040).
- Token de confirmação: 32 bytes aleatórios (`secrets`), devolvido só na resposta de recusa; banco guarda o SHA-256.
- **O valor do token nunca é registrado** (tarefa 2.1): `X-Index-Removal-Token` (e o campo `confirmation.token` da
  resposta de recusa) MUST NOT aparecer em log de acesso do servidor ASGI, log da API, `history_events`, linha de
  auditoria nem mensagem de erro; só o SHA-256 é gravado, e só no banco. Requisito de implementação: o log de acesso do
  servidor não pode escrever o cabeçalho, e os logs existentes de `src/artigo2md/api/` são conferidos (tarefa 10.5;
  conferido por `tests/test_api_index_token_hygiene.py`: `caplog`, saída padrão, e o log de acesso do uvicorn real).
