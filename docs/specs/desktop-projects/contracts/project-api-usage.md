# Contract: uso da project-api pelo app desktop (cliente HTTP do núcleo Rust)

Todas as entradas marcadas **[EXISTENTE]** descrevem a API como ela está publicada e implementada; nada aqui muda a
API. Fonte principal: `docs/specs/project-api/contracts/http-api.md` (contrato marcado "implementado e verificado",
conferido por `tests/test_api_contract_coverage.py`), com o código citado em cada linha. O que está marcado
**[PROPOSTA — a validar na implementação]** é comportamento do **cliente** desta feature.

## Conexão [PROPOSTA — a validar na implementação]

| Regra | Valor |
|-------|-------|
| Base | `http://127.0.0.1:<porta>`; endereço fixo no código; a porta é a da configuração da infraestrutura (`ARTIGO2MD_API_PORT` do `stack/.env`, padrão `8778` quando ainda não há `.env`), lida por `project_config.rs` (dec-052; sem `apiPort` próprio do app). Base da API: `http-api.md`, "Regras gerais", linha "Base" **[EXISTENTE]** |
| Quem chama | só o núcleo Rust (`desktop/src-tauri/src/api_client.rs`, novo); o webview não tem `connect-src` para a API |
| Cabeçalhos | sem `Origin` (cliente nativo é aceito: `http-api.md`, linha "Origem" **[EXISTENTE]**); `Host: 127.0.0.1:<porta>` (aceito: `src/artigo2md/api/security.py:41` **[EXISTENTE]**); `Content-Type: application/json` só quando há corpo (`security.py`, `BodyGuard`: corpo vazio não exige tipo **[EXISTENTE]**) |
| Redirecionamento | nunca seguido (`redirect::Policy::none()`); 3xx tratado como `apiUnavailable` |
| Proxy | nenhum (`default-features = false` + `no_proxy()`) |
| Campos desconhecidos | ignorados (DTOs sem `deny_unknown_fields`), conforme `http-api.md`, "Versionamento" **[EXISTENTE]** |
| Resposta de erro | corpo `{"error": {"code", "message"}}` (`http-api.md`, "Corpo de erro" **[EXISTENTE]**); corpo que não siga esse formato → `apiError` com `code = ""` e mensagem genérica na interface |
| Falha de conexão / timeout | `apiUnavailable` |

## GET /health [EXISTENTE]

Fonte: `docs/specs/container-stack/contracts/api-health.md`; `src/artigo2md/api/app.py:75-78`.

| | |
|-|-|
| Request | sem corpo, sem querystring |
| 200 | `{"status": "ok", "service": "artigo2md-api", "version": str}` |
| Uso | `check_api` (FR-003): acessível = 200 e `status == "ok"`; qualquer outra coisa → indisponível |

## Projetos [EXISTENTE]

Fonte: `http-api.md`, "Projetos"; `src/artigo2md/api/routes/projects.py`.

| Operação | Request | Sucesso | Erros documentados | Comando do app |
|----------|---------|---------|--------------------|----------------|
| `GET /v1/projects?include_archived=<bool>` | — | 200 `{"projects": [Project]}` por `(created_at, id)` | 503 | `list_projects` |
| `POST /v1/projects` | `{"name": str}` (`ProjectBody`, `extra="forbid"`) | 201 `Project` | 400, 409 `project_name_taken`, 422 | `create_project` |
| `GET /v1/projects/{project_id}` | — | 200 `Project` | 404 | `add_selection` (confere `status = active` antes de copiar/registrar) |
| `PATCH /v1/projects/{project_id}` | `{"name": str}` | 200 `Project` | 404, 409, 422 | `rename_project` |
| `POST /v1/projects/{project_id}/archive` | sem corpo | 200 `{"project": Project, "cancelled_job_ids": [int]}` | 404, 409 | `archive_project` |
| `POST /v1/projects/{project_id}/unarchive` | sem corpo | 200 `Project` | 404, 409 | `unarchive_project` |

Não usado: `DELETE /v1/projects/{project_id}` (FR-020).

Regras citadas da fonte: unicidade do nome entre ativos por NFC + `casefold` (`http-api.md`, "Unicidade do nome");
o app não reimplementa (FR-005) e só recusa, antes de chamar, nome vazio ou só com espaços (FR-004). Ids de caminho
são inteiros positivos até `2**63 - 1` (`projects.py`, `MAX_ID`, `ProjectId = Path(gt=0, le=MAX_ID)`); o app
trata ids como `u64`/`number` e só os recebe da própria API.

## Fontes e documentos [EXISTENTE]

Fonte: `http-api.md`, "Fontes e documentos"; `src/artigo2md/api/routes/documents.py`; `src/artigo2md/api/paths.py`.

| Operação | Request | Sucesso | Erros documentados | Comando do app |
|----------|---------|---------|--------------------|----------------|
| `GET /v1/projects/{project_id}/sources` | — | 200 `{"sources": [Source]}` | 404 | `get_project_tree` |
| `POST /v1/projects/{project_id}/sources` | `{"kind": "folder"\|"file", "mode": "in_place"\|"copied", "path": str, "documents": [str]}` | 201 `{"source": Source, "documents": DocumentOutcomes}` | 400, 404, 413, 422, 503 `data_dir_unavailable` | `add_selection` (1º lote) |
| `POST /v1/projects/{project_id}/sources/{source_id}/documents` | `{"documents": [str]}` | 200 `DocumentOutcomes` | 400, 404, 413, 422, 503 `data_dir_unavailable` | `add_selection` (lotes seguintes), `refresh_source` |
| `GET /v1/projects/{project_id}/documents` | — | 200 `{"documents": [DocumentStatus]}` por `document_id` | 404 | `get_project_tree`, `refresh_source` |

Regras citadas da fonte que o cliente respeita:

- caminho de documento: não vazio, absoluto, sem `\0`, termina em `.pdf` sem diferenciar maiúsculas, até 1024 bytes
  UTF-8 (`paths.py`, `check_document_path`, `MAX_PATH_BYTES = 1024`); inválido vai para `rejected` com mensagem em
  português que cita o caminho; o app **não** filtra por tamanho antes (edge case "caminho acima de 1024 bytes":
  mostra o `rejected` da API);
- `kind = "file"`: `documents` exatamente `[path]`, senão 400 (`documents.py`, `_require_single_document`);
- `mode = "copied"`: `path` e cada documento sob `<ARTIGO2MD_DATA_DIR_HOST>/sources/<project_id>/`, senão 422 para a
  fonte e `rejected` para o documento (`paths.py`, `check_copied_path`); 503 `data_dir_unavailable` sem pasta de
  dados na API (`paths.py`, `copied_sources_root`);
- no máximo 10 000 caminhos por pedido, senão 413 (`paths.py:31`, `MAX_PATHS_PER_REQUEST`); corpo até 16 MiB
  (`http-api.md`, linha "Corpo") — o cliente divide em lotes (research Decision 9);
- idempotência por (projeto, caminho): repetidos vão para `existing` (`http-api.md`; `documents.py`,
  `_register_documents`).

## Jobs [EXISTENTE] — só os dois pedidos de "Processar" (FR-030, FR-035)

Fonte: `http-api.md`, "Jobs"; `src/artigo2md/api/routes/jobs.py`.

| Operação | Request enviado pelo app | Sucesso | Erros documentados | Comando do app |
|----------|--------------------------|---------|--------------------|----------------|
| `POST /v1/projects/{project_id}/jobs` | `{"engine": "auto", "not_processed": true}` (`ProjectJobsBody`) | 202 `{"enqueued": [Job], "skipped": [{"document_id": int, "message": str}], "failed": [Job]}` | 400, 404, 413, 422 | `enqueue_project` |
| `POST /v1/documents/{document_id}/jobs` | **sem corpo** (`body: JobBody \| None = None`; motor padrão `"auto"`, `jobs.py:172-175`) | 202 `Job` | 404, 409 `active_job_exists`, 422, 503 `broker_unavailable` com o `Job` falho em `job` (`jobs.py:181-184`) | `enqueue_document` |

Comportamento citado da fonte: com `not_processed: true`, os alvos são os documentos `not_processed` e os `pending`/
`running` entram em `skipped` com a mensagem "O documento já tem um job pendente ou em andamento."
(`jobs.py`, `ACTIVE_JOB_SKIPPED` e laço em `enqueue_project`); `failed` = job criado e falho por publicação não
confirmada, com `error_summary` em português (`http-api.md`, "Publicação"). O app nunca envia `engine` diferente de
`"auto"` nem `document_ids` (FR-035). Não usados: `GET /v1/jobs/{id}`, `cancel`, `attempts`, `result`.

## Markdown do resultado vigente [EXISTENTE]

Fonte: `http-api.md`, "Resultado, Markdown, histórico e exportação"; `src/artigo2md/api/routes/results.py:129-141`.

| Operação | Sucesso | Erros documentados | Comando do app |
|----------|---------|--------------------|----------------|
| `GET /v1/documents/{document_id}/markdown` | 200 `text/markdown; charset=utf-8`, bytes exatos do arquivo do `last_result` | 404 `no_result`; 404 `not_found` (arquivo sumiu); 403 `path_not_allowed`; 503 `data_dir_unavailable` | `read_project_markdown` |

O cliente lê no máximo `MAX_MARKDOWN_BYTES` (50 000 000, `desktop/src-tauri/src/limits.rs`) e, acima disso, devolve
`tooLarge` sem decodificar; o app só pede quando `last_result` não é nulo (FR-028).

Não usados nesta feature (pertencem à `desktop-processing` ou não foram pedidos): `GET /v1/projects/{id}/events`
(SSE, L-4), `GET /v1/status`, histórico, exportação, `GET /v1/documents/{id}` e `GET /v1/documents/{id}/result`.

## Códigos de erro e como a interface os apresenta [EXISTENTE + PROPOSTA]

Códigos e mensagens padrão **[EXISTENTE]**: tabela "Corpo de erro" de `http-api.md` e `ERRORS` em
`src/artigo2md/api/errors.py:38-65`. Apresentação **[PROPOSTA]**: código conhecido → a `message` recebida; desconhecido
ou corpo fora do formato → mensagem genérica em português; acréscimos contextuais da interface abaixo.

| Status | `code` | Acréscimo da interface |
|--------|--------|------------------------|
| 400 | `invalid_request` | — |
| 403 | `origin_not_allowed` | "O aplicativo não foi aceito pela API." (não deveria ocorrer: o cliente não envia `Origin`) |
| 403 | `path_not_allowed` | no Markdown: tratado como "Arquivo não encontrado" + mensagem; no registro de cópia: a mesma orientação do 422, seguida da mensagem |
| 404 | `not_found` | projeto aberto: "O projeto não existe mais" e volta à lista |
| 404 | `no_result` | "Ainda não há resultado" (FR-028) |
| 409 | `project_name_taken`, `active_job_exists`, `invalid_transition` | — |
| 413 | `payload_too_large` | não deveria ocorrer (lotes); mensagem recebida |
| 422 | `validation_failed` | no registro de cópia: "As cópias ficaram na pasta de dados sem registro; confira a pasta em Configurações" |
| 503 | `database_unavailable`, `broker_unavailable`, `data_dir_unavailable`, `data_dir_permission_denied` | `broker_unavailable` ao processar documento: "O job ficou registrado como falho e pode ser enfileirado de novo"; `data_dir_unavailable` no Markdown: mensagem + "Confira a pasta de dados na configuração da infraestrutura, em Configurações." |
| 500 | `internal_error` | — |
| outro | qualquer | mensagem genérica |
| — | (sem resposta) | `apiUnavailable`: "Os serviços locais não estão acessíveis em 127.0.0.1:<porta>. Confira se a stack está no ar e a porta em Configurações." (a `<porta>` é a devolvida por `check_api`, `ApiStatus.port`) + "Tentar de novo" |
