# Data Model: Índice do acervo no app desktop (desktop-index)

**Feature**: `desktop-index` · **Plan**: [plan.md](./plan.md) · **Research**: [research.md](./research.md)

> Nada aqui é persistido em banco. As entidades vivem na memória do núcleo Rust (`desktop/src-tauri/src/`), em dois
> arquivos JSON em `app_data_dir` (Decisions 1 e 5) ou chegam da API (`docs/specs/document-index/contracts/http-index.md`).
> IPC Rust → interface em camelCase (`#[serde(rename_all = "camelCase")]`, tipos espelhados à mão em
> `desktop/src/lib/types.ts`, como o resto do app). Nomes de campos novos desta feature são `[PROPOSTA]` de desenho;
> campos vindos da API são citados do contrato.

## Entity: EmbedWorker (memória, núcleo Rust)

Estado do worker de embeddings gerido pelo app; exposto em `InfraSnapshot.embedWorker` (campo novo do retrato existente,
`stack/mod.rs:155`).

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| state | enum `EmbedWorkerState` | yes | `stopped`, `starting`, `running`, `stopping`, `crashed`, `orphanFound`, `adopted` |
| checkedAt | string ISO-8601 | yes | hora da última verificação (FR-001), pelo relógio de `stack/clock` |
| startedAt | string ISO-8601 | no | início do processo atual |
| device | string | no | `mps` ou `cpu`, lido da linha de modelos carregados (`cli.py:280-281`) |
| exitReason | enum `EmbedExitReason` | no | só em `crashed` (research Decision 4): `stopped`, `killed`, `usage`, `embeddingsExtraMissing`, `credentials`, `topology`, `modelsUnavailable`, `failure` e `unknown` (worker adotado que sumiu ou grupo que não esvaziou: sem código de saída) |
| exitCode | int | no | só em `crashed` com código |
| memoryWarning | bool | yes | aviso de memória visto desde o início (FR-009) |
| lines | string[] (≤ 200) | yes | últimas linhas de `stderr`, mascaradas (FR-005) |

**State transitions**:

```
stopped ──start──▶ starting ──linha "worker de embeddings em"──▶ running ──stop──▶ stopping ──▶ stopped
starting/running ──saída inesperada──▶ crashed ──"Reiniciar"──▶ starting
(abertura do app) registro válido ──▶ orphanFound ──"continuar usando"──▶ adopted ──stop──▶ stopping ──▶ stopped
                                       └─"parar"──▶ stopping ──▶ stopped
starting ──saída 1 (modelsUnavailable)──▶ crashed + IndexModelsRecord apagado
```

## Entity: EmbedWorkerRecord (arquivo `embed-worker.json`, `app_data_dir`)

Mesmo formato e mesmas garantias de `worker-pool.json` (`pool.rs:124-133,147-181`): JSON camelCase,
`deny_unknown_fields`, gravação atômica, `0600`, `O_NOFOLLOW`, dono conferido.

| Field | Type | Required | Validation |
|-------|------|----------|------------|
| schemaVersion | int | yes | = 1 |
| pid | int | yes | > 0 |
| pgid | int | yes | = pid (grupo próprio) |
| startedAt | int | yes | início do processo líder em segundos Unix (`proc_pidinfo`), conferido com o processo vivo; mesmo tipo de `worker-pool.json` |
| repoPath | string | yes | pasta do repositório no momento do início |

Gravado ao iniciar (`on_spawn`) e apagado ao terminar. Na abertura, conferido como em `verify_orphan`
(`pool.rs:316-347`): hora de início, pgid, `proc_pidpath` = `uv` resolvido e argv contendo `artigo2md embed-worker`
sem `--download-models`; qualquer falha → nenhum sinal, registro descartado (FR-007).

## Entity: IndexModelsRecord (arquivo `embedding-models.json`, `app_data_dir`)

Registro do último download concluído pelo app (FR-013, clarify opção A). Mesmas garantias de arquivo acima.

| Field | Type | Required | Validation |
|-------|------|----------|------------|
| schemaVersion | int | yes | = 1 |
| completedAt | string ISO-8601 | yes | instante da saída 0 do download |
| repoPath | string | yes | pasta do repositório usada no download |
| models | `[{repoId: string, revision: string}]` | yes | exatamente os pares lidos do registro de integridade antes do download |

Gravado só com saída 0 **e** linha de conclusão vista; apagado ao iniciar um download e quando o worker sai com
`modelsUnavailable`. Nunca contém tamanhos nem hashes de arquivos (o app não confere o cache).

## Entity: EmbedRegistryInfo (memória, lido a cada abertura e antes de baixar)

Saída do programa fixo `embed_registry_probe.py` (research Decision 5). JSON de uma linha, `snake_case` por vir de
Python.

| Field | Type | Description |
|-------|------|-------------|
| models | `[{repo_id, revision, bytes}]` | um por item de `MODELS` (`model_registry.py:85`); `bytes` = soma de `size` dos `files` |
| total_bytes | int | soma de `bytes` |

Falha do programa (saída ≠ 0, JSON inválido, prazo de 30 s `[PROPOSTA]`) → etapa `failed` com `registryUnavailable`
e a orientação de conferir a pasta do repositório, sem tamanho inventado e sem oferecer o download.

## Entity: IndexModelsStep (item novo de `FirstRunStep`)

Reaproveita `FirstRunStep` (`first_run.rs:45-58`) com `step = indexModels` (variante nova de `StepKind`, `:19-22`).

| Field | Uso nesta etapa |
|-------|-----------------|
| state | os quatro valores existentes de `StepState` (`first_run.rs:26-31`): `pending`, `downloading`, `done` (registro válido), `failed` |
| downloadedBytes / totalBytes | sempre `null` (sem progresso por bytes, FR-012) |
| itemsDone / itemsTotal | modelos conferidos pelas linhas do processo / número de modelos do registro |
| updatedAt | hora da última linha do processo |
| failure | `DownloadFailure` (`first_run.rs:36-41`: `noNetwork`, `diskFull`, `interrupted`, `other`) acrescido das variantes novas `integrity`, `endpointRefused`, `offlineRefused`, `embeddingsExtraMissing` e `registryUnavailable` (research Decisions 5 e 6), traduzida pela interface |
| approxSize | texto formatado a partir de `EmbedRegistryInfo.total_bytes` |
| location | `~/.cache/huggingface/hub` |

Campos novos só desta etapa (no mesmo objeto, opcionais para as outras): `currentModel` (repo em download) e
`verifiedModels` (repos conferidos). Não é persistida: recalculada a cada abertura (`first_run.rs:4-6`).

## Entity: IndexStatus (da API, `GET /v1/projects/{project_id}/index`)

Campos citados de `http-index.md` ("GET /v1/projects/{project_id}/index"): `project_id`, `embedding_model {name,
revision, dimension}`, `counts {total, eligible, indexed, failed, pending, in_progress, outdated, not_eligible,
absent}`, `searchable_chunks`, `auto_index`, `full_load_confirmed_at` (ou `null`), `current_request {id, kind, done,
total}` (ou `null`). O app exibe os números como vieram (FR-016); não recalcula invariantes.

## Entity: IndexDocument (da API, `GET .../index/documents`)

Página `{documents, total, limit, offset}`; item `{document_id, path, state, reason, message, attempts, failed_at,
indexed_job_id, chunk_count}` (`http-index.md`). `state` e `reason` ficam como texto.

## Entity: SampleProposal e SampleResult (da API)

- Proposta (`GET .../index/sample-proposal`): `{document_ids, size, eligible, is_full_load}`.
- Resultado (`GET .../index/sample`): `{request_id, finished, documents, indexed, failed, failure_rate, measured {seconds,
  bytes, chunks}, full_load_estimate {label, documents, seconds, bytes}}`; 404 = nenhuma amostra pedida.

## Entity: IndexSectionState (memória, interface — `desktop/src/lib/index.svelte.ts`)

| Field | Type | Description |
|-------|------|-------------|
| status | IndexStatus \| null | último valor lido com sucesso |
| lastOkAt | Date \| null | hora da última leitura bem-sucedida |
| noResponse | bool | última consulta falhou (FR-018: "sem resposta", valor antigo não é atual) |
| sample | SampleResult \| null \| "none" | `"none"` = 404 (sem amostra) |
| phase | enum derivada | `noEligible`, `sampleReady`, `sampleRunning`, `fullLoadReady`, `fullLoadRunning`, `complete`, `archived` |
| error | texto pt \| null | `describeIndexError` |
| busy | bool | ação em envio |
| ticket | int | guarda de geração (descarta respostas atrasadas) |

`phase` é derivada só de campos da API: `archived` se o projeto não é gravável; `noEligible` se `counts.eligible = 0`;
`sampleRunning`/`fullLoadRunning` por `current_request.kind`; `sampleReady` sem amostra concluída;
`fullLoadReady` com amostra concluída (`finished = true`) e `full_load_confirmed_at = null`; `complete` com
`full_load_confirmed_at` preenchido e sem pedido em curso. A ação principal (FR-027) e "Tentar de novo" (habilitada
com `counts.failed > 0`) saem de `phase`.
