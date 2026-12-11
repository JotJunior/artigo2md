# Research: Índice do acervo no app desktop (desktop-index)

**Feature**: `desktop-index` · **Spec**: [spec.md](./spec.md) · **Plan**: [plan.md](./plan.md)

> Fontes conferidas nesta etapa (2026-12-10): `src/artigo2md/cli.py` (`cmd_embed_worker`, linhas 223-282 e 343-362),
> `src/artigo2md/embedding/` (`download.py`, `model_registry.py`, `model_process.py`, `service.py`, `settings.py`),
> `src/artigo2md/jobqueue/settings.py`, `src/artigo2md/api/routes/index.py`, `src/artigo2md/api/index_actions.py`,
> `docs/specs/document-index/contracts/http-index.md` e o app em `desktop/` (núcleo Rust em `desktop/src-tauri/src/`,
> interface em `desktop/src/`). Todo valor marcado `[PROPOSTA]` é escolha de desenho desta feature, não fato de sistema.
> Nenhum eixo estrutural (linguagem, stack, arquitetura, persistência, ambiente-alvo, tier) é decidido aqui: todos são
> herdados de `desktop-shell`, `desktop-stack-control` e `desktop-projects`.

## Decision 1: Gerenciar o worker de embeddings com um gerente próprio que reaproveita o pool de conversão

**Decision**: Criar `EmbedWorkerManager` em `desktop/src-tauri/src/stack/embed_worker.rs`, irmão de `PoolManager`
(`stack/pool.rs:436`). As funções livres e genéricas de `pool.rs` (registro atômico `write_record`/`read_record`
`:147-181`, conferência de grupo `check_group` `:269-292`, `group_gone` `:217`, `wait_until` `:243`, `kill_leftovers`
`:909`, conferência de órfão `verify_orphan` `:316-347`) passam para um módulo compartilhado
`stack/managed_process.rs`, parametrizadas pelo nome do arquivo de registro e pelo trecho de argv esperado; `pool.rs`
passa a chamá-las sem mudança de comportamento, e os testes existentes de `pool.rs` (por exemplo
`unexpected_exits_are_translated_and_never_restarted`, `:1246`) são a rede contra regressão.

**Rationale**: O pool já resolve tudo o que FR-002 a FR-007 pedem para um processo nativo: comando com argumentos
isolados e `current_dir` no repositório (`worker_spec`, `pool.rs:368-388`), ambiente limpo com allowlist
(`exec.rs:49,191-195,445`), credenciais só no ambiente (`secret_env`, `pool.rs:383-387`), grupo de processos próprio
(`exec.rs:443-450`), parada com calma por `SIGTERM` ao `uv` e `SIGKILL` ao grupo só depois de conferir os membros
(`stop_live`, `pool.rs:920-989`), fim confirmado por `killpg(pgid, 0)` = `ESRCH`, buffer de linhas mascaradas
(`MAX_LINES = 200`, `pool.rs:32`; `Masker`, `exec.rs:249-258`), registro `worker-pool.json` em `app_data_dir` e a oferta
"parar ou continuar usando" (`detect_previous`, `pool.rs:671-724`). Reaproveitar evita uma segunda implementação de
sinais e conferência de PID (risco de matar processo alheio).

**Alternatives considered**: (a) Tornar `PoolManager` genérico sobre dois tipos de worker: rejeitada, mistura estados e
mensagens que divergem (o pool tem `--workers`, `--shutdown-timeout` e `--data-dir`; o `embed-worker` não tem nenhum,
`cli.py:343-362`). (b) Copiar `pool.rs`: rejeitada, duplica a parte mais sensível do app (sinais a grupos).

## Decision 2: Comando, ambiente e pré-condições do worker de embeddings

**Decision**: O app executa, com `current_dir` = pasta do repositório e o mesmo `ExecSpec::for_uv()` do pool:

```
<uv> run --no-sync --project <repo> artigo2md embed-worker
```

sem nenhuma opção adicional (padrões do próprio comando: `--min-free-memory` 3238 MB, `--retry-delay` 30 s,
`--max-attempts` 3; `embedding/settings.py:43-45`). Ambiente do processo: `RABBITMQ_DEFAULT_USER` e
`RABBITMQ_DEFAULT_PASS` como `secret_env`, `ARTIGO2MD_RABBITMQ_PORT`, `HF_HUB_OFFLINE=1`, mais o que `for_uv()` já põe
(`UV_OFFLINE=1`, `UV_PYTHON_DOWNLOADS=never`, `HF_HUB_DISABLE_TELEMETRY=1`; `exec.rs:55-57,145`). As credenciais vêm de
`<repo>/stack/.env` (`env_file.rs:37-38`, como `ops.rs:576-596`). Pré-condições, na ordem, todas antes de qualquer
processo: pasta do repositório válida (`repo::check`, `repo.rs:114`); Compose lista `rabbitmq` e a sonda AMQP passa (o
mesmo teste de `check_worker_preconditions`, `ops.rs:490`); registro de modelos de indexação válido (Decision 5);
nenhum worker de embeddings do app ativo. Falha de qualquer uma → recusa em português, sem processo (FR-002).

**Rationale**: O `embed-worker` lê as credenciais do ambiente ou de `./stack/.env` relativo ao diretório atual
(`jobqueue/settings.py:89-116`) e apaga as variáveis de `os.environ` depois de ler (`settings.py:100-105`); passá-las
por ambiente, como o pool, cumpre FR-002/FR-036. O filho de inferência força `HF_HUB_OFFLINE=1` por conta própria
(`model_process.py:61-66,95-107`); pôr a variável também no pai é defesa em profundidade e não muda nada no comando
(FR-034). Broker fora do ar não derruba o worker (ele tenta de novo, `service.py:58-67,287-290`), por isso a sonda
AMQP é pré-condição do app e não do comando.

**Alternatives considered**: Iniciar sem conferir o broker e deixar o worker tentar de novo: rejeitada, FR-002 exige
recusar com a stack parada.

## Decision 3: Estados do worker e leitura da saída (sem linha de "pronto" no comando)

**Decision**: Estados `stopped`, `starting`, `running`, `stopping`, `crashed` e `orphanFound`/`adopted` (os mesmos
nomes do pool, `poolStateLabels`, `messages.ts:1211`; `stopping` é transitório como no pool). `starting` vale do
lançamento até a linha `artigo2md <versão> — worker de embeddings em <device>; RabbitMQ em 127.0.0.1:<porta>`
(`cli.py:280-281`); a partir dela, `running`. O app reconhece essa linha pelo trecho fixo
`" — worker de embeddings em "` (sem depender da versão nem do device). Todas as linhas do worker vão para
`stderr` (`cli.py:263-281`, `service.py`); o buffer guarda só `stderr`, mascarado, até 200 linhas (FR-005), como o pool.
O aviso de memória `"Memória livre insuficiente para o modelo de embeddings; nova verificação em {delay:g} s."`
(`service.py:109,376-384`) acende `memoryWarning` sem mudar o estado (FR-009); o reconhecimento é pelo prefixo fixo
`"Memória livre insuficiente para o modelo de embeddings"` (o pool usa o prefixo `Aviso:`, que o `embed-worker` não
emite).

**Rationale**: O comando não tem linha de "conectado/consumindo" (o estado READY é interno, `service.py:96,293`); a
linha de modelos carregados é o último marco observável e é impressa antes da conexão ao broker. Mostrar "em execução"
a partir dela é honesto sobre o processo (os modelos estão carregados); a conexão ao broker continua sendo tentada pelo
próprio worker e as linhas `RabbitMQ inacessível ...` aparecem nos detalhes.

**Alternatives considered**: Considerar `running` logo após o spawn: rejeitada, os modelos levam tempo para carregar e
uma recusa por modelos ausentes viria depois de a tela já dizer "em execução".

## Decision 4: Tradução dos códigos de saída do worker de embeddings

**Decision**: Função `translate_embed_exit` (nova, em `embed_worker.rs`), no molde de `translate_exit`
(`pool.rs:391-404`):

| Saída | Motivo (`EmbedExitReason`) | Fonte |
|-------|----------------------------|-------|
| 0 | `stopped` | `service.py:224-227` |
| sinal | `killed` | igual ao pool |
| 2 | `usage` | `cli.py:161-180` |
| 3 | `embeddingsExtraMissing` (mostra `uv sync --extra embeddings` copiável, FR-008) | `cli.py:223-246` |
| 4 | `credentials` | `jobqueue/settings.py:110-114`, `service.py:70-78` |
| 5 | `topology` | `jobqueue/topology.py:84-95` |
| 1 antes da linha de modelos carregados, sem os prefixos de falha inesperada | `modelsUnavailable` (descarta o registro de modelos, FR-013) | `cli.py:267-270`; todo `StartupRefused` do filho tem código `model_unavailable` (`model_process.py:105,180,183,211,222-223`) |
| 1 com última linha começando por `"O processo de inferência não iniciou ("` ou igual a `"O processo de inferência devolveu um resultado fora do esperado."` | `failure` | `cli.py:275-279`, `model_process.py:82,447` |
| 1 depois da linha de modelos carregados, 130 ou qualquer outro | `failure` | `service.py:234-235`, `cli.py:271-274` |

As mensagens em português ficam no catálogo da interface (`embedExitReasonMessages`, novo, ao lado de
`workerExitReasonMessages`, `messages.ts:1220-1231`). Sem reinício automático: `crashed` só sai por ação da pessoa
("Reiniciar") (FR-004).

**Rationale**: O comando não expõe o código do `ChildError` na saída; a única diferença observável entre "modelos
indisponíveis" e "falha inesperada" na saída 1 é a fase (antes ou depois da linha de modelos carregados) e as duas
mensagens fixas de falha inesperada. A regra usa só textos fixos do código, nunca a `reason` livre.

**Alternatives considered**: Tratar toda saída 1 como modelos indisponíveis: rejeitada, descartaria o registro por
uma falha de runtime depois do carregamento.

## Decision 5: Registro dos modelos de indexação (FR-013, opção A do clarify) e tamanho derivado do registro (FR-010)

**Decision**: O app lê o registro de integridade do repositório configurado executando um programa Python fixo,
embutido no binário (`include_str!` de `desktop/src-tauri/src/stack/embed_registry_probe.py`), com
`<uv> run --no-sync --project <repo> python -I -c <programa>` e o mesmo `for_uv()`. O programa importa só
`artigo2md.embedding.model_registry` (que importa só `hashlib`, `dataclasses`, `pathlib` e `typing`,
`model_registry.py:12-17`) e imprime uma linha JSON com, por modelo de `MODELS` (`:85`), `repo_id`, `revision` e a soma
de `size` dos `files` (`RegisteredFile`, `:27-32`), e o total. Com o registro de hoje, o total é 1.256.860.304 bytes
(627.839.514 + 629.020.790), soma conferida nesta pesquisa e que o app nunca digita: sempre recalcula. O registro de
download concluído fica em `embedding-models.json` em `app_data_dir` (mesmo padrão de `worker-pool.json`: JSON camelCase
com `schemaVersion`, gravação atômica, `0600`, `O_NOFOLLOW`, dono conferido), gravado só quando
`embed-worker --download-models` termina com saída 0 **e** a linha de conclusão foi lida (Decision 6), com as
revisões completas e o caminho do repositório lidos pelo programa fixo antes do download. Etapa "preparados" ⇔
registro existe, é válido, e o caminho do repositório e as revisões batem com a leitura atual do registro de
integridade; senão "pendente". O app não confere o cache nem afirma integridade dos arquivos (FR-013); a interface diz
que "preparados" é o estado do último download concluído pelo app.

**Rationale**: FR-010 proíbe digitar o tamanho à mão e FR-034 proíbe mudar a CLI; um programa fixo que só lê o módulo
de registro do próprio repositório configurado deriva o valor da fonte e não muda nenhum comando. Comparar as
revisões faz a etapa voltar a "pendente" quando o repositório for atualizado com modelos novos, sem conferir o cache.
Um teste Python (`tests/test_desktop_embed_registry_probe.py`, novo) executa o mesmo arquivo do programa e compara a
saída com `MODELS`, para a mudança de nome de atributo no registro quebrar a suíte e não o app.

**Alternatives considered**: (a) Constante no Rust: rejeitada por FR-010. (b) Ler `model_registry.py` como texto no
Rust: rejeitada, frágil e acoplada à formatação. (c) Novo verbo na CLI: rejeitado por FR-034 e pelo clarify (opção A).
(d) Programa com `python` sem `-I`: rejeitada, `-I` ignora `PYTHONPATH` e o diretório atual.

## Decision 6: Preparar os modelos de indexação (`--download-models`)

**Decision**: Comando `<uv> run --no-sync --project <repo> artigo2md embed-worker --download-models`, `current_dir` =
repositório, `for_uv()` sem `HF_HUB_OFFLINE` e sem credenciais (o download não lê credenciais, `cli.py:237-243`;
`tests/test_embedding_cli.py:225`), num grupo de processos próprio registrado em `groups` (o mesmo usado por
`prepare_models`, para entrar em `terminate_all` do fechamento, `ops.rs:737-790`). Prazo máximo: o mesmo
`DOWNLOAD_TIMEOUT` de 4 h do passo de modelos de conversão (`models.rs:30-32`). Progresso só a partir das linhas de
`stdout` (`download.py:44-46,102,123-124`), reconhecidas por padrão fixo:

| Linha (`stdout`) | Efeito na etapa |
|------------------|-----------------|
| `Baixando {repo} (revisão {12 caracteres}); só os arquivos registrados serão transferidos.` | modelo corrente = `{repo}` |
| `{repo}: {n} arquivos conferidos contra o registro de integridade.` | `{repo}` conferido (`itemsDone` + 1 de 2) |
| `Os modelos de embeddings estão no cache local e conferidos.` | linha de conclusão vista |

A hora da última linha recebida vai em `updatedAt` (FR-012). `downloadedBytes`/`totalBytes` ficam `null` para esta
etapa e a interface não desenha barra nem percentual (FR-012, SC-009). Falhas, pela saída e pela mensagem fixa de
`stderr` (`download.py:36-53,64-70,90-123`; `modelcache.py:29,107-128`):

| Saída | Mensagem fixa reconhecida (prefixo) | Falha (`DownloadFailure`, `first_run.rs:36-41`, ampliado) |
|-------|-------------------------------------|------------------------------|
| 1 | `Sem acesso à internet:` | `noNetwork` |
| 1 | `Espaço em disco insuficiente para baixar os modelos de embeddings.` | `diskFull` |
| 1 | `Os arquivos baixados de ` | `integrity` |
| 1 | outra | `other` |
| 130 ou sinal | — | `interrupted` |
| 2 | `HF_ENDPOINT aponta para um endereço diferente do padrão` | `endpointRefused` |
| 2 | `O modo offline do Hugging Face` | `offlineRefused` |
| 3 | — | `embeddingsExtraMissing` |

Todas com "Tentar de novo"; o próprio comando reaproveita o que já foi baixado. Download com falha, interrompido ou
encerrado pelo fechamento do app não grava registro. O registro anterior é apagado ao iniciar o download (a etapa passa
a "baixando"), para que um download interrompido nunca deixe "preparados" (FR-013, US3-8).

**Rationale**: A linha de conclusão só é impressa depois de conferir os dois modelos; exigir saída 0 e a linha evita
gravar registro por uma saída 0 anômala. Como o app limpa o ambiente (`env_clear`, só `HOME`, `USER`, `LOGNAME`,
`TMPDIR`, `LANG`, `LC_*`; `exec.rs:49,191-195`), `HF_ENDPOINT`, `HF_HUB_OFFLINE` e `TRANSFORMERS_OFFLINE` do ambiente
da pessoa não chegam ao comando: as recusas de saída 2 ficam mapeadas por defesa, mas na prática não ocorrem pelo app
(US3-6 continua coberto: se ocorrerem, a mensagem é mostrada e nada é contornado).

**Alternatives considered**: Barra de progresso por bytes no disco do cache: rejeitada, seria percentual sem fonte do
processo (SC-009).

## Decision 7: Espaço livre e local do cache (FR-010, FR-015)

**Decision**: Local do cache = `$HOME/.cache/huggingface/hub`, mostrado como `~/.cache/huggingface/hub`. Antes de
lançar o download, o app mede o espaço livre com `first_run::free_bytes` (`libc::statvfs`, `first_run.rs:136-146`) no
ancestral existente mais próximo desse caminho e compara com o total do registro (Decision 5). Faltando, mostra
"faltam N" (total − livre) e não inicia (FR-015).

**Rationale**: Download e worker usam `cache_dir=None`, o cache padrão do `huggingface_hub` (`download.py:78,107`;
`model_process.py:137`), que segue `HF_HUB_CACHE`, `HF_HOME`, `XDG_CACHE_HOME` e, sem eles, `~/.cache`
(`modelcache.py:73-75`). Como o app só repassa `HOME` dessas variáveis (`exec.rs:49,191-195`), o caminho efetivo dos
processos lançados pelo app é o padrão. Comparar com o total inteiro é conservador (arquivos já baixados não são
descontados) e não exige conferir o cache (FR-013).

**Alternatives considered**: Descontar o que já existe no cache: rejeitada, exigiria inspecionar o cache, o que o
clarify excluiu.

## Decision 8: Chamadas à API do índice pelo núcleo Rust

**Decision**: Novo submódulo `desktop/src-tauri/src/api_client/index.rs` com um método por rota da tabela "Contratos
consumidos" da spec, rotas montadas só de ids inteiros (o padrão de `mod route`, `api_client.rs:35-81`), sem token
(`execute`, `api_client.rs:143`; as rotas do índice não exigem autenticação, `http-index.md`, linhas 9-11), base
`http://127.0.0.1:{porta}` e os limites existentes (`API_CONNECT_TIMEOUT_MS = 2_000`, `API_REQUEST_TIMEOUT_MS = 60_000`,
`limits.rs:18-21`). DTOs em `desktop/src-tauri/src/index_types.rs` (novo), com o JSON `snake_case` da API e sem
`deny_unknown_fields` (mesma política de `api_types.rs:1-4`); `kind` e `state` como texto para tolerar valores novos.
Comandos Tauri em `desktop/src-tauri/src/index_commands.rs` (novo), registrados em `lib.rs`, chamados só por
`desktop/src/lib/api.ts` (o único ponto de `invoke()`, `api.ts:1-3,84-90`). Erros pelo `classify_error` existente
(`api_client.rs:388-399`): o log recebe só status e código (`error.rs:214-226`), a `message` só a interface (FR-036).

**Rationale**: O webview não tem `connect-src` para a API (`docs/specs/desktop-projects/contracts/project-api-usage.md`,
linha 13); todo HTTP passa pelo Rust. Reaproveita o cliente que já garante loopback, sem proxy e sem redirecionamento
(`api_client.rs:103-111`), cumprindo FR-032.

**Alternatives considered**: `fetch` no webview: rejeitada, quebraria a CSP e o isolamento de `desktop-projects`.

## Decision 9: Erros da API na seção "Índice"

**Decision**: `describeIndexError` (novo, `desktop/src/lib/index-errors.ts`), no molde de `describeProcessingError`
(`processing-errors.ts`), mostra a `message` da API para os códigos do contrato da spec (`project_archived`,
`index_sample_required`, `invalid_transition`, `validation_failed`, `not_found`, `index_queue_unavailable`,
`index_test_scope`, `database_unavailable`) e cai no texto genérico existente para os demais (`api-errors.ts:39-73`).
`index_queue_unavailable` acrescenta a orientação de iniciar a infraestrutura pelo painel (FR-031). 404 `not_found` do
projeto usa `isProjectGone` (`api-errors.ts:76-78`) e o fluxo `onGone` existente (`ProjectDetail.svelte:121-129`). API
fora do ar usa `apiUnavailableAt` (`messages.ts:983-985`).

Fato conferido que a spec não nomeia: a confirmação da carga completa com `sample_request_id` que não é a amostra
corrente responde **422 `validation_failed`** com a mensagem "O campo sample_request_id não é a amostra corrente do
projeto." (`api/routes/index.py:330-331,175-177`; `http-index.md`, linhas 298 e 312-313), não 409. O app trata esse
caso (US5-6) por código 422 em resposta a `full-load`, recarrega `GET /index/sample` e pede nova confirmação.

**Rationale**: FR-031 exige a `message` em português do envelope; a lista conhecida evita mostrar texto de código não
previsto.

## Decision 10: Atualização periódica da seção "Índice" (FR-018)

**Decision** `[PROPOSTA]`: consulta de `GET /index` a cada 2 s enquanto `current_request` não é nulo **e** a aba
"Índice" está selecionada com o painel inferior aberto; laço de `setTimeout` que se reagenda (o padrão de
`infra.svelte.ts:167-171`), prazo de leitura de 5 s (o `READ_TIMEOUT_MS` de `infra.svelte.ts:25`) e a guarda de
geração/ticket de `projects.svelte.ts:76-83` para descartar respostas atrasadas. Sem pedido em curso, lê ao abrir a aba
e depois de cada ação. Falha de consulta: mantém o último valor, marca "sem resposta" com a hora da última leitura bem
sucedida e tenta de novo no próximo ciclo; o valor antigo nunca é apresentado como atual.

**Medido (tarefa 9.4.1)**: o intervalo de 2 s foi confirmado com relógio falso (`desktop/tests/index-measure.test.ts`): a mudança da API aparece em 2000 ms no pior caso, dentro dos 5 s de SC-003; "sem resposta" aparece em 7000 ms (2 s + prazo de leitura de 5 s). A origem do valor continua sendo escolha de desenho.

**Anúncio a leitor de tela** `[PROPOSTA]` (FR-035, tarefa 1.2): o progresso lido por consulta NÃO é reanunciado a cada ciclo de 2 s. Região ao vivo educada (`role="status"`, `aria-live="polite"`) recebe texto só em mudança de estado do pedido, em marcos de 25% e na conclusão, com intervalo mínimo de 10 s entre anúncios de progresso; "sem resposta" e retomada entram na mesma região; erros vão a `role="alert"`. Os valores 25% e 10 s são parâmetros de desenho a validar na verificação manual com VoiceOver (SC-011).

**Rationale**: 2 s + até 2 s de prazo de conexão (`API_CONNECT_TIMEOUT_MS`) ficam abaixo da meta de 5 s de FR-018/SC-003.
O app não usa a API de visibilidade do documento em nenhum lugar (não há `visibilitychange` em `desktop/src`); "visível"
é a aba selecionada no painel aberto, como o resto do app.

**Alternatives considered**: 1 s: carga desnecessária na API; 5 s: estoura a meta com a latência.

## Decision 11: Onde fica a seção "Índice"

**Decision**: Nova aba "Índice" no painel inferior do detalhe do projeto, acrescentada à constante `TABS` de
`ProcessingPanel.svelte` (`:36-42`, hoje fila, histórico e exportação), com o mesmo padrão de abas ARIA (`role=tablist`,
`tabindex` móvel, `tabKeyTarget` de `lib/tabs.ts`, `role=tabpanel` com `hidden`; `:46-52,110-158`). O conteúdo fica em
`IndexPanel.svelte` (novo). O estado de escrita usa `projectsState.isWritable` (`projects.svelte.ts:42-44`).

**Rationale**: Reaproveita a navegação por teclado e o leitor de tela já conferidos (FR-035) e o ponto de extensão que
o detalhe do projeto já tem.

## Decision 12: Aviso "Indexar mesmo assim" (FR-022)

**Decision**: A interface lê o estado do worker de embeddings do retrato da infraestrutura (`InfraStore`,
`infra.svelte.ts`). Antes de amostra, nova tentativa ou carga completa: estado `running` ou `adopted` → segue sem aviso;
qualquer outro estado, ou retrato indisponível → `ConfirmDialog` (`ConfirmDialog.svelte`, foco por
`dialog-focus.ts`) com o aviso de FR-022 e o botão "Indexar mesmo assim"; recusa não envia nada.

**Rationale**: Clarify opção B (dec-010). O app só conhece o worker que ele iniciou (ou adotou); quem roda o worker por
fora continua podendo indexar.

## Decision 13: Fechamento do app e indicador da barra lateral

**Decision**: `shutdown_for_close` (`ops.rs:737-790`) ganha uma terceira thread paralela, `embed.stop()`, dentro do
mesmo `CLOSE_CEILING` de 60 s (`ops.rs:40`); `close_work_pending` (`ops.rs:717`) passa a considerar o worker de
embeddings ativo. `compute_summary` (`stack/mod.rs:79-97`) **não** muda: continua olhando só runtime, os três serviços e
o pool, e um teste novo afirma que o worker de embeddings parado não rebaixa o indicador (FR-001, US2-12).
Prazos do gerente `[PROPOSTA — a validar na medição de SC-005]`: `term_wait` 30 s depois do `SIGTERM` ao `uv`,
`kill_wait` 5 s depois do `SIGKILL` ao grupo. **Confirmado (tarefa 9.4.2)**: 30 s + 5 s = 35 s cabem nos 60 s de SC-005 (teste `the_default_stop_budget_fits_inside_sixty_seconds`); com fakes, a parada deixa o grupo vazio com filho vivo durante o carregamento dos modelos e em lote em inferência. A medição com modelos reais fica pendente (cenário 3 do quickstart). O `embed-worker` não tem opção de prazo de encerramento; parado ocioso,
ele sai em até `POLL_SECONDS = 1.0` (`service.py:92,368`), mas um lote em inferência não é interrompido
(`model_process.py:402-431`), e durante o carregamento dos modelos o `SIGTERM` usa o comportamento padrão do Python
(sem tratador instalado antes de `run()`, `service.py:207-222`), o que pode deixar o filho `spawn`
(`model_process.py:344,360-366`) vivo no grupo: o `SIGKILL` ao grupo conferido cobre os dois casos (FR-003).

**Rationale**: 30 + 5 s cabem no teto de 60 s com o pool parando em paralelo; o mesmo teto vale para SC-005.

## Decision 14: Licenças e dependências

**Decision**: Nenhuma dependência nova (pip, npm ou cargo). Rust usa o que já está em `desktop/src-tauri/Cargo.toml`
(tauri, tauri-plugin-dialog, serde, serde_json, thiserror, reqwest, libc, security-framework; dev: tempfile); a
interface usa o que já está em `desktop/package.json` (vitest + jsdom nos testes).

**Rationale**: Princípio II sem item a verificar nesta feature.
