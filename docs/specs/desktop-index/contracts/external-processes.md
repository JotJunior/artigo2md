# Contracts: processos externos lançados pelo app (desktop-index)

Todos rodam pelo executor existente (`desktop/src-tauri/src/stack/exec.rs`): argumentos isolados (sem shell), `uv` por
caminho absoluto (`exec.rs:428`), `current_dir` = pasta do repositório, ambiente limpo com allowlist (`HOME`, `USER`,
`LOGNAME`, `TMPDIR`, `LANG`, `LC_*`; `exec.rs:49,191-195,445`), `PATH` mínimo (`exec.rs:37,199`), `for_uv()`
(`UV_OFFLINE=1`, `UV_PYTHON_DOWNLOADS=never`, `HF_HUB_DISABLE_TELEMETRY=1`; `exec.rs:55-57,145`), grupo de processos
próprio (`exec.rs:443-450`), linhas mascaradas antes de qualquer uso (`exec.rs:249-258`) e cortadas em 4096 bytes
(`exec.rs:27`). Nenhum dos comandos é alterado por esta feature (FR-034); os fatos abaixo são do código Python citado.

## 1. Worker de embeddings

**Comando**: `<uv> run --no-sync --project <repo> artigo2md embed-worker` (sem opções; padrões em
`src/artigo2md/embedding/settings.py:43-45`).

**Ambiente acrescentado**: `RABBITMQ_DEFAULT_USER`, `RABBITMQ_DEFAULT_PASS` (como `secret_env`, registrados no
`Masker`), `ARTIGO2MD_RABBITMQ_PORT`, `HF_HUB_OFFLINE=1`. Credenciais lidas de `<repo>/stack/.env`.

**Saída observada** (toda em `stderr`):

| Linha (trecho fixo) | Fonte | Uso no app |
|---------------------|-------|------------|
| `— carregando os modelos de embeddings (sem rede: só o cache local)` | `cli.py:263-264` | estado `starting` |
| ` — worker de embeddings em ` | `cli.py:280-281` | estado `running`; `device` |
| `Memória livre insuficiente para o modelo de embeddings` | `service.py:109,376-384` | `memoryWarning` (não é falha) |
| `RabbitMQ inacessível em ` | `service.py:58-67` | só nos detalhes (o worker tenta de novo sozinho) |
| `GPU Apple (MPS) indisponível` | `model_process.py:81` | só nos detalhes |

**Códigos de saída** → `EmbedExitReason`: 0 `stopped` · sinal `killed` · 2 `usage` · 3 `embeddingsExtraMissing` · 4
`credentials` · 5 `topology` · 1 antes da linha de modelos carregados (salvo as duas mensagens fixas de falha
inesperada, `cli.py:275-279`, `model_process.py:82`) `modelsUnavailable` · demais `failure` (research Decision 4).
Além dos códigos, `unknown` é o motivo de um worker adotado (de sessão anterior) que sumiu ou de um grupo que não
esvazia depois do `SIGKILL`: não há código de saída para traduzir e nenhum é presumido (`exitCode` fica nulo).

**Encerramento**: `SIGTERM` ao `uv`; o worker instala tratadores de `SIGINT`/`SIGTERM` em `run()` e sai com 0
(`service.py:207-227`); `SIGKILL` ao grupo conferido depois do prazo (research Decision 13).

## 2. Download dos modelos de indexação

**Comando**: `<uv> run --no-sync --project <repo> artigo2md embed-worker --download-models`. **Sem** credenciais e
**sem** `HF_HUB_OFFLINE` (o comando não lê credenciais, `cli.py:237-243`). Prazo máximo 4 h (o `DOWNLOAD_TIMEOUT`
existente, `stack/models.rs:30-32`). Único processo desta feature que acessa a rede (FR-032).

**Saída `stdout`** (`download.py:44-46,102,123-124`):

- `Baixando {repo} (revisão {12 caracteres}); só os arquivos registrados serão transferidos.`
- `{repo}: {n} arquivos conferidos contra o registro de integridade.`
- `Os modelos de embeddings estão no cache local e conferidos.` (conclusão)

**Saída `stderr` e códigos** (`download.py:36-53,64-70,90-123`; `modelcache.py:29,107-128`): 1 com `Sem acesso à
internet:` / `Espaço em disco insuficiente para baixar os modelos de embeddings.` / `Os arquivos baixados de ` / outra;
130 interrompido; 2 com `HF_ENDPOINT aponta para um endereço diferente do padrão` ou `O modo offline do Hugging Face`;
3 dependências ausentes. Mapeamento para `DownloadFailure` em research Decision 6.

**Registro**: `embedding-models.json` gravado só com saída 0 e a linha de conclusão lida.

## 3. Leitura do registro de integridade dos modelos

**Comando**: `<uv> run --no-sync --project <repo> python -I -c <programa fixo>`; o programa é o conteúdo de
`desktop/src-tauri/src/stack/embed_registry_probe.py` embutido no binário (`include_str!`), sem nenhum valor vindo da
pessoa. Sem credenciais, sem rede (importa só `artigo2md.embedding.model_registry`, que importa só biblioteca padrão,
`model_registry.py:12-17`). Prazo 30 s `[PROPOSTA]`.

**Saída `stdout`** `[PROPOSTA — formato definido por esta feature]`: uma linha JSON
`{"models": [{"repo_id": str, "revision": str, "bytes": int}], "total_bytes": int}`, construída de `MODELS`
(`model_registry.py:85`), `RegisteredModel.repo_id`/`revision` e `RegisteredFile.size` (`:27-39`). Qualquer outra saída
ou código ≠ 0 → `registryUnavailable`. Conferido por `tests/test_desktop_embed_registry_probe.py` (novo), que executa o
mesmo arquivo e compara com `MODELS`.
