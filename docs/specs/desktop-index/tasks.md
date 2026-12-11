# Tarefas artigo2md - desktop-index

Escopo: entregar o índice do acervo no app desktop macOS (item 17 do roadmap): linha do worker de embeddings (`artigo2md embed-worker`) no painel de infraestrutura, com iniciar, parar, reiniciar, órfão e fechamento; etapa "modelos de indexação" na lista da primeira execução (`embed-worker --download-models`, com registro do último download concluído); aba "Índice" no detalhe do projeto com status honesto, amostra, confirmação da carga completa, nova tentativa dos falhos e indexação automática, consumindo só as oito rotas implementadas de `document-index`. Fecha os itens `{auto}` abertos dos checklists (ux CHK008, ux CHK024, api CHK016) e a correção textual do FR-027 (a troca de amostra na confirmação é 422 `validation_failed`, não 409). Origem: [spec.md](spec.md), [plan.md](plan.md), [research.md](research.md), [data-model.md](data-model.md), [quickstart.md](quickstart.md), [contracts/](contracts/), [checklists/](checklists/).

Gate de testes de cada tarefa de código: `uv run pytest` (Python), `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e `npm test` em `desktop/`, todos sem Docker, sem broker e sem baixar modelos; testes que usam o compose ou modelos reais ficam atrás de `ARTIGO2MD_STACK=1`, `ARTIGO2MD_DB_TESTS=1` e `ARTIGO2MD_SLOW=1` (Princípio IV). Valores marcados `[PROPOSTA]` no plan/research/contracts são confirmados por teste ou medição; nenhum dado factual novo (rota, campo, código de saída, linha de saída, valor) entra sem fonte rastreável: rotas e campos só de `docs/specs/document-index/contracts/http-index.md` e `src/artigo2md/api/`, comportamento do worker só de `src/artigo2md/cli.py` e `src/artigo2md/embedding/`; fonte ausente vira bloqueio humano. Sintaxe (código, campos, arquivos) em inglês; textos visíveis em português. Nenhum arquivo sob `src/artigo2md/` é alterado (FR-034). Arquivos marcados "(novo)" nos artefatos ainda não existem no repositório. Cada tarefa traz `Requer:` (tarefas que devem estar concluídas antes) e, nas de FASE 1, `Requerida por:`. Os itens `{humano}` dos checklists não são decididos por este backlog: ficam em "Pendencias do Dono do Produto". Tier de entrega usado na geracao deste backlog: nao informado nos `args` (app local e monousuario; backlog completo, sem omissao de fases).

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto ou bloqueante (aqui: seguranca, sinais a processos, credenciais, confirmacao antes de indexar o acervo todo)
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

---

## FASE 1 - Requisitos em aberto dos checklists e correções textuais da spec

Os itens `{auto}` abertos dos checklists (ux CHK008, ux CHK024, api CHK016) e a correção textual do FR-027 viram tarefas de resolução de requisito, antes das tarefas de código que dependem deles. Cada tarefa edita o artefato de origem em `docs/specs/desktop-index/` e fecha o item no checklist com a citação nova (`[x]` + referência). Resolução que mude comportamento visível ao usuário além do já decidido no plano vira bloqueio humano ou `/clarify`, nunca decisão silenciosa.

### 1.1 Quantificar "quantidade finita de linhas" do FR-005 (ux CHK008) `[M]`

Ref: checklists/ux.md CHK008; spec.md FR-005, US2-9; research.md Decision 1 (`MAX_LINES = 200`, `pool.rs:32`); data-model.md EmbedWorker.lines. Requer: nenhuma. Requerida por: 3.1

- [x] 1.1.1 Reconferir na fonte o valor herdado: `MAX_LINES = 200` em `desktop/src-tauri/src/stack/pool.rs` e que o buffer guarda só `stderr` mascarado (citar arquivo e linha encontrados, sem copiar de memória)
- [x] 1.1.2 Reescrever FR-005 em `spec.md` com o número ("as últimas 200 linhas, descartando as mais antigas"), citando a fonte do valor herdado do pool de conversão e marcando-o como parâmetro de desenho, não como requisito do worker
- [x] 1.1.3 Alinhar US2-9 (cenário de detalhes do worker) e a entidade "Worker de embeddings" da spec com o mesmo número, e conferir que `data-model.md` (`lines`, ≤ 200) e `plan.md` dizem o mesmo
- [x] 1.1.4 Definir o critério de teste do FR-005 (a 201ª linha descarta a mais antiga; nenhuma linha traz credencial) para uso em 3.1
- [x] 1.1.5 Marcar ux CHK008 como resolvido com a citação nova

### 1.2 Especificar o anúncio de mudanças dinâmicas a leitor de tela no FR-035 (ux CHK024) `[A]`

Ref: checklists/ux.md CHK024; spec.md FR-035, US8-6, SC-011, FR-018; research.md Decisions 10 e 11. Requer: nenhuma. Requerida por: 7.1, 7.2, 8.1, 8.2, 8.4, 9.3

- [x] 1.2.1 Enumerar em `spec.md` FR-035 as mudanças dinâmicas desta feature que o leitor de tela MUST anunciar: estado do worker de embeddings, andamento e conclusão do pedido de indexação (`done` de `total`, atualizado por consulta periódica), "sem resposta" e retomada, passos do download dos modelos (modelo em download, modelo conferido, concluído, falhou) e resultado de cada ação (sucesso ou erro)
- [x] 1.2.2 Definir a política de anúncio como `[PROPOSTA]` de desenho: região ao vivo educada para estado e progresso, região de alerta para erros, e progresso anunciado só em mudança de estado do pedido, em marcos e na conclusão, nunca a cada consulta de 2 s; o intervalo mínimo entre anúncios de progresso fica registrado como parâmetro `[PROPOSTA]` a validar na verificação manual
- [x] 1.2.3 Acrescentar o critério verificável a US8-6 e a SC-011 (a verificação com VoiceOver inclui ouvir o anúncio das mudanças dinâmicas em português) e refletir a política em research.md Decision 10 e na linha FR-033/FR-035 do mapa de requisitos de `plan.md`
- [x] 1.2.4 Definir os testes vitest que comprovam a política (região ao vivo presente com `aria-live` e `role` esperados, texto em português, progresso não reanunciado a cada consulta) para uso em 7.1, 7.2, 8.1, 8.2 e 8.4
- [x] 1.2.5 Marcar ux CHK024 como resolvido com a citação nova

### 1.3 Reconciliar o texto residual do FR-034 com o FR-013 e a Clarificação (api CHK016) `[M]`

Ref: checklists/api.md CHK016; spec.md FR-034, FR-013, Clarifications 2026-12-10 (opção A, dec-009). Requer: nenhuma. Requerida por: 9.1

- [x] 1.3.1 Remover de FR-034 a ressalva "(exceto o que FR-013 decidir, se a opção B for escolhida)", deixando a regra categórica: nenhuma alteração de rota, mensagem de erro, contrato de fila nem comportamento de `convert`, `serve`, `doctor`, `worker` e `embed-worker`
- [x] 1.3.2 Conferir FR-013, a Clarificação e a seção "Lacunas conhecidas" da spec, além de plan.md, research.md Decision 5 e contracts/, em busca de qualquer outra menção residual à opção B ou a um verbo novo de consulta na CLI; corrigir as que existirem
- [x] 1.3.3 Definir o critério de teste do FR-034 usado em 9.1 (nenhum arquivo sob `src/artigo2md/` alterado pela feature; testes existentes da CLI e da API passam sem mudança)
- [x] 1.3.4 Marcar api CHK016 como resolvido com a citação nova

### 1.4 Corrigir o FR-027 e os trechos da spec que falam em 409 para a troca de amostra (api CHK015, research Decision 9) `[A]`

Ref: spec.md FR-027, FR-026, FR-031, US5-6, tabela "Contratos consumidos" (linhas full-load e "Erros relevantes"); research.md Decision 9; contracts/index-api-usage.md (full-load); `docs/specs/document-index/contracts/http-index.md` (linhas 298 e 312-313); `src/artigo2md/api/routes/index.py` (linhas 330-331). Requer: nenhuma. Requerida por: 6.3, 8.2, 8.3

- [x] 1.4.1 Reconferir na fonte que a confirmação da carga completa com `sample_request_id` diferente da amostra corrente responde 422 `validation_failed` (e não 409), citando a linha lida em `http-index.md` e em `api/routes/index.py`
- [x] 1.4.2 Reescrever FR-027 em `spec.md`: o 409 vale para os recusos de estado (`invalid_transition`, `index_sample_required`, `project_archived`); acrescentar que a troca de amostra na confirmação é 422 `validation_failed` e segue o tratamento de US5-6 (recarregar a amostra e pedir nova confirmação), sem inventar mensagem
- [x] 1.4.3 Completar a linha full-load e a linha "Erros relevantes" da tabela "Contratos consumidos" com o 422 `validation_failed` já presente em `http-index.md`, e conferir que US5-6 e FR-026 não prometem 409 para esse caso
- [x] 1.4.4 Conferir que research.md Decision 9, contracts/index-api-usage.md e quickstart.md (cenário 6) já dizem 422 e não repetem a divergência
- [x] 1.4.5 Atualizar a nota de divergência na tabela Constitution Check (princípio V) de `plan.md` para "corrigida em spec.md" e marcar api CHK015 com a citação nova

---

## FASE 2 - Fundação do núcleo Rust (refatoração do pool e erros)

### 2.1 Extrair `managed_process.rs` do `pool.rs` sem mudar comportamento `[C]`

Ref: research.md Decision 1; plan.md Riscos ("Regressão no pool"); `desktop/src-tauri/src/stack/pool.rs`. Requer: nenhuma

- [x] 2.1.1 Antes de mexer no código, rodar `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e registrar a linha-base verde dos testes de `pool.rs`
- [x] 2.1.2 Criar `desktop/src-tauri/src/stack/managed_process.rs` movendo, parametrizadas pelo nome do arquivo de registro e pelo trecho de argv esperado, as funções genéricas de registro atômico (`write_record`/`read_record`), conferência de grupo (`check_group`, `group_gone`, `wait_until`), `kill_leftovers` e `verify_orphan`
- [x] 2.1.3 Fazer `pool.rs` chamar o módulo novo sem alterar nenhum comportamento observável (nomes de arquivo, mensagens, prazos e ordem dos sinais idênticos)
- [x] 2.1.4 Garantir que o registro continue gravado de forma atômica, `0600`, com `O_NOFOLLOW` e dono conferido, e que nenhum sinal seja enviado sem conferir os membros do grupo (invariante preservada, com teste existente apontado)
- [x] 2.1.5 Rodar a suíte completa de Rust de novo e confirmar que os testes existentes de `pool.rs` (por exemplo `unexpected_exits_are_translated_and_never_restarted`) continuam passando sem edição
- [x] 2.1.6 Escrever testes unitários do `managed_process.rs` para registro (round-trip, arquivo adulterado, dono errado) e conferência de órfão (argv diferente, hora de início diferente, pgid diferente → nenhum sinal)

### 2.2 Acrescentar `ErrorCode::IndexModelsMissing` e tipos de erro do índice `[A]`

Ref: contracts/tauri-commands.md (código novo `indexModelsMissing`); `desktop/src-tauri/src/error.rs`. Requer: nenhuma

- [x] 2.2.1 Acrescentar a variante `IndexModelsMissing` ao `ErrorCode` serializada como `indexModelsMissing`, sem alterar as variantes existentes
- [x] 2.2.2 Conferir que o `Serialize` de `AppError` continua devolvendo `{code, detail: null}` com o detalhe só no registro do app (FR-036)
- [x] 2.2.3 Espelhar o código no tipo de erro da interface (`desktop/src/lib/types.ts`) e na tabela de erros de `api-errors.ts` com o texto genérico em português
- [x] 2.2.4 Escrever teste que serializa o código novo e confere o literal `indexModelsMissing` e a ausência de `detail`

---

## FASE 3 - Worker de embeddings no núcleo Rust

### 3.1 Criar `EmbedWorkerManager` com estados e leitura de saída `[A]`

Ref: spec.md FR-001, FR-002, FR-005, FR-009, US2-1, US2-2, US2-6, US2-9; research.md Decisions 2 e 3; contracts/external-processes.md §1; data-model.md EmbedWorker. Requer: 1.1, 2.1

- [x] 3.1.1 Criar `desktop/src-tauri/src/stack/embed_worker.rs` com `EmbedWorkerState` (`stopped`, `starting`, `running`, `stopping`, `crashed`, `orphanFound`, `adopted`) e o DTO `EmbedWorker` em camelCase conforme data-model.md
- [x] 3.1.2 Montar o comando `<uv> run --no-sync --project <repo> artigo2md embed-worker` com `ExecSpec::for_uv()`, `current_dir` = pasta do repositório, argumentos isolados sem shell e `HF_HUB_OFFLINE=1`
- [x] 3.1.3 Passar `RABBITMQ_DEFAULT_USER` e `RABBITMQ_DEFAULT_PASS` só como `secret_env` (registrados no `Masker`) e `ARTIGO2MD_RABBITMQ_PORT`, lendo as credenciais de `<repo>/stack/.env` pelo mesmo caminho do pool; nada de credencial em argumento, tela ou registro
- [x] 3.1.4 Reconhecer as linhas fixas de `stderr`: o trecho ` — worker de embeddings em ` leva `starting` a `running` e extrai `device` (`mps` ou `cpu`); o prefixo `Memória livre insuficiente para o modelo de embeddings` acende `memoryWarning` sem mudar o estado (FR-009)
- [x] 3.1.5 Guardar só `stderr` mascarado no buffer de até 200 linhas e expor a hora da última verificação (`checkedAt`) pelo relógio de `stack/clock`
- [x] 3.1.6 Testes com `FAKE_UV`: `starting` até a linha de modelos e `running` depois; aviso de memória acende a flag e não vira falha; a 201ª linha descarta a mais antiga; nenhuma linha traz a senha injetada no ambiente do fake
- [x] 3.1.7 Teste de que um segundo "iniciar" com o worker ativo não cria processo e devolve `alreadyInState = true` (FR-002, US2-6)

### 3.2 Implementar `translate_embed_exit` e a regra de saída 1 por fase `[A]`

Ref: spec.md FR-004, FR-008, US2-8; research.md Decision 4; contracts/external-processes.md §1. Requer: 3.1

- [x] 3.2.1 Implementar `translate_embed_exit` com o mapa: 0 `stopped`, sinal `killed`, 2 `usage`, 3 `embeddingsExtraMissing`, 4 `credentials`, 5 `topology`, demais `failure`
- [x] 3.2.2 Implementar a regra da saída 1: antes da linha de modelos carregados e sem as duas mensagens fixas de falha inesperada (`"O processo de inferência não iniciou ("` e `"O processo de inferência devolveu um resultado fora do esperado."`) vira `modelsUnavailable`; nos demais casos vira `failure`
- [x] 3.2.3 Garantir que `crashed` nunca reinicia sozinho em laço: só uma ação explícita "Reiniciar" leva a `starting`
- [x] 3.2.4 Testes com `FAKE_UV`, um por saída (1 antes e 1 depois da linha de modelos, 2, 3, 4, 5, sinal), conferindo motivo e ausência de reinício automático (o descarte do registro de modelos é ligado e testado em 4.5)

### 3.3 Parada, registro do processo e órfão do worker de embeddings `[C]`

Ref: spec.md FR-003, FR-006, FR-007, US2-7, US2-10; research.md Decisions 1 e 13; data-model.md EmbedWorkerRecord; contracts/tauri-commands.md (`stop_embed_worker`, `resolve_previous_embed_worker`). Requer: 2.1, 3.1

- [x] 3.3.1 Gravar `embed-worker.json` em `app_data_dir` ao iniciar (`on_spawn`) com `pid`, `pgid`, `startedAt` e `repoPath`, no formato `schemaVersion = 1`, `deny_unknown_fields`, atômico, `0600`, `O_NOFOLLOW`; apagá-lo ao terminar
- [x] 3.3.2 Implementar a parada: `SIGTERM` ao `uv`, espera de até 30 s `[PROPOSTA]`, depois `SIGKILL` ao grupo conferido e espera de até 5 s `[PROPOSTA]`, com fim confirmado por `killpg(pgid, 0)` = `ESRCH` (nenhum processo do worker nem filho de inferência resta)
- [x] 3.3.3 Implementar a detecção de órfão na abertura (conferir hora de início, pgid, `proc_pidpath` igual ao `uv` resolvido e argv com `artigo2md embed-worker` sem `--download-models`); qualquer falha de conferência não envia sinal e descarta o registro
- [x] 3.3.4 Implementar `resolve_previous_embed_worker` (`stop` | `keep`; texto desconhecido → `invalidParams`; fora de `orphanFound` → `operationInProgress`), reconferindo o registro imediatamente antes de qualquer sinal; `keep` leva a `adopted`
- [x] 3.3.5 Garantir que um worker iniciado fora do app nunca é visto nem encerrado e que o app nunca inicia um segundo com um ativo (FR-007)
- [x] 3.3.6 Testes: parada com calma; parada que precisa de `SIGKILL` (fake que ignora `SIGTERM`); grupo com filho vivo é encerrado; órfão válido oferece parar e continuar; órfão com argv/PID reaproveitado não recebe sinal

### 3.4 Pré-condições e comandos Tauri `start_embed_worker`, `stop_embed_worker`, `resolve_previous_embed_worker` `[A]`

Ref: spec.md FR-002, FR-004, FR-008, US2-2 a US2-6; research.md Decision 2; contracts/tauri-commands.md. Requer: 3.1, 3.2, 3.3

- [x] 3.4.1 Implementar as pré-condições de `start_embed_worker`, nesta ordem e todas antes de qualquer processo: pasta do repositório válida (`repo::check`), stack com RabbitMQ no ar e sonda AMQP passando e nenhuma operação de stack/download em curso (`operationInProgress`); a pré-condição de modelos preparados (`indexModelsMissing`) é ligada nesta sequência em 4.5
- [x] 3.4.2 Aceitar `start` em `stopped` e `crashed` ("Reiniciar") e `stop` em `starting`, `running` e `adopted`; devolver `{ alreadyInState }`
- [x] 3.4.3 Restringir a execução à instância que detém o `lifecycle.lock` (`anotherInstance` na outra) e registrar os comandos em `desktop/src-tauri/src/lib.rs` e `commands.rs`
- [x] 3.4.4 Detectar o worker órfão no `setup` de `lib.rs` e refleti-lo em `InfraSnapshot.embedWorker` (`orphanFound`)
- [x] 3.4.5 Testes (com fakes de repositório e RabbitMQ): cada recusa produz o código esperado e nenhum processo; stack parada orienta iniciar a infraestrutura; saída 3 expõe `embeddingsExtraMissing` com o comando `uv sync --extra embeddings` e nada é instalado

### 3.5 Integrar o worker ao retrato da infraestrutura e ao fechamento do app `[A]`

Ref: spec.md FR-001, FR-006, US2-11, US2-12; research.md Decision 13; `desktop/src-tauri/src/stack/ops.rs`, `stack/mod.rs`. Requer: 3.1, 3.3

- [x] 3.5.1 Acrescentar `embedWorker: EmbedWorker` ao `InfraSnapshot` (`stack/mod.rs`) sem alterar os campos existentes
- [x] 3.5.2 Fazer `shutdown_for_close` parar o worker de embeddings numa terceira thread paralela dentro do mesmo `CLOSE_CEILING` de 60 s, sem derrubar a stack, e `close_work_pending` considerar o worker ativo
- [x] 3.5.3 Manter `compute_summary` inalterado (olha só runtime, três serviços e o pool) e acrescentar teste que prova que o worker de embeddings parado não rebaixa o indicador a "parcial" (FR-001, US2-12)
- [x] 3.5.4 Testes de fechamento: com pool e worker ativos, ambos terminam em paralelo dentro do teto e a stack continua no ar; nenhum processo sobra

---

## FASE 4 - Modelos de indexação (etapa da primeira execução)

### 4.1 Programa fixo de leitura do registro de integridade `[A]`

Ref: spec.md FR-010; research.md Decision 5; contracts/external-processes.md §3; `src/artigo2md/embedding/model_registry.py` (`MODELS`, `RegisteredFile`). Requer: nenhuma

- [x] 4.1.1 Conferir em `model_registry.py` os nomes reais de `MODELS`, `repo_id`, `revision`, `files` e `size` antes de escrever o programa (nada de supor atributo)
- [x] 4.1.2 Criar `desktop/src-tauri/src/stack/embed_registry_probe.py` que importa só `artigo2md.embedding.model_registry` e imprime uma linha JSON `{"models": [{"repo_id", "revision", "bytes"}], "total_bytes"}`, sem rede e sem valor vindo da pessoa
- [x] 4.1.3 Criar `tests/test_desktop_embed_registry_probe.py` que executa o mesmo arquivo (com `python -I`) e compara a saída com `MODELS` (soma de `size` por modelo e total)
- [x] 4.1.4 Conferir que o teste quebra se um atributo do registro for renomeado (a suíte falha e não o app) e rodar `uv run pytest` no arquivo

### 4.2 Registro de download e validade da etapa em `index_models.rs` `[A]`

Ref: spec.md FR-010, FR-013; Clarifications (opção A, dec-009); research.md Decision 5; data-model.md IndexModelsRecord, EmbedRegistryInfo. Requer: 4.1

- [x] 4.2.1 Criar `desktop/src-tauri/src/stack/index_models.rs` que executa o programa fixo (`<uv> run --no-sync --project <repo> python -I -c <programa embutido por include_str!>`, prazo 30 s `[PROPOSTA]`) e desserializa a saída com `deny_unknown_fields`
- [x] 4.2.2 Tratar saída ≠ 0, JSON inválido ou prazo estourado como `registryUnavailable`, sem tamanho inventado e sem oferecer o download
- [x] 4.2.3 Implementar `embedding-models.json` (`schemaVersion`, `completedAt`, `repoPath`, `models [{repoId, revision}]`) com as mesmas garantias de arquivo do pool; a etapa é "preparados" só se o registro existe, é válido e caminho e revisões batem com a leitura atual
- [x] 4.2.4 Nunca conferir o cache nem afirmar integridade dos arquivos; apagar o registro ao iniciar um download e quando o worker sair com `modelsUnavailable`
- [x] 4.2.5 Testes: registro válido → `done`; revisão diferente → `pending`; repositório diferente → `pending`; arquivo adulterado → descartado; `registryUnavailable` não oferece download

### 4.3 Etapa `indexModels` em `first_run.rs` e reconhecimento das linhas do download `[A]`

Ref: spec.md FR-010, FR-011, FR-012, US3-1, US3-3, US3-5, US3-6; research.md Decision 6; data-model.md IndexModelsStep; `desktop/src-tauri/src/stack/first_run.rs`. Requer: 4.2

- [x] 4.3.1 Acrescentar `StepKind::IndexModels` e ampliar `DownloadFailure` com `integrity`, `endpointRefused`, `offlineRefused`, `embeddingsExtraMissing` e `registryUnavailable`, preservando as variantes existentes
- [x] 4.3.2 Acrescentar os campos opcionais desta etapa (`currentModel`, `verifiedModels`, `approxSize`, `location`) mantendo `downloadedBytes`/`totalBytes` sempre `null` (nenhum percentual, FR-012)
- [x] 4.3.3 Reconhecer as três linhas de `stdout` (`Baixando {repo} (revisão …)`, `{repo}: {n} arquivos conferidos…`, `Os modelos de embeddings estão no cache local e conferidos.`) e atualizar modelo corrente, `itemsDone`/`itemsTotal` e `updatedAt` só a partir delas
- [x] 4.3.4 Mapear saída e mensagem fixa de `stderr` para a falha (1 + `Sem acesso à internet:` → `noNetwork`; 1 + `Espaço em disco insuficiente…` → `diskFull`; 1 + `Os arquivos baixados de ` → `integrity`; 1 outra → `other`; 130 ou sinal → `interrupted`; 2 + `HF_ENDPOINT aponta…` → `endpointRefused`; 2 + `O modo offline do Hugging Face` → `offlineRefused`; 3 → `embeddingsExtraMissing`)
- [x] 4.3.5 Testes de tabela para cada linha e cada mapeamento, mais um teste de que nenhuma linha desconhecida gera progresso

### 4.4 Comando `prepare_index_models` com espaço livre, diálogo nativo e registro `[C]`

Ref: spec.md FR-011, FR-013, FR-014, FR-015, US3-2, US3-4, US3-8; research.md Decisions 6 e 7; contracts/tauri-commands.md (`prepare_index_models`); Constitution I. Requer: 2.2, 4.2, 4.3

- [x] 4.4.1 Implementar `prepare_index_models` desserializando `confirmed` como `serde_json::Value` e conferindo à mão (ausente, não booleano ou `false` → `confirmationRequired`)
- [x] 4.4.2 Implementar a ordem: ler registro de integridade (falha → `registryUnavailable`) → medir espaço livre com `free_bytes` no ancestral existente do cache `~/.cache/huggingface/hub` (faltando → `diskFull` com `required` e `free`, sem processo, FR-015) → diálogo nativo (`NativeConfirmer`) com o texto de internet só nesta etapa, tamanho do registro, local e "preparados é o último download concluído pelo app" → apagar `embedding-models.json` → lançar o download
- [x] 4.4.3 Lançar `<uv> run --no-sync --project <repo> artigo2md embed-worker --download-models` com `for_uv()` sem `HF_HUB_OFFLINE` e sem credenciais, num grupo registrado em `groups` (entra em `terminate_all` do fechamento), prazo de 4 h
- [x] 4.4.4 Gravar `embedding-models.json` só com saída 0 e a linha de conclusão lida; falha, interrupção ou fechamento do app nunca gravam registro
- [x] 4.4.5 Garantir que nada é baixado ao abrir o app, ao iniciar o worker nem ao pedir indexação (FR-014) e que o download não é recusado por haver worker de embeddings ativo
- [x] 4.4.6 Testes: sem confirmação nada executa; espaço insuficiente (`index_models_refuses_when_free_space_is_short`) não lança processo; interrupção (`FAKE_UV` em modo `interrupt`, saída 130) deixa `failed`/`interrupted` sem registro; sucesso grava registro com as duas revisões; reabertura não pede novo download

### 4.5 Ligar o registro de modelos ao worker de embeddings `[A]`

Ref: spec.md FR-002, FR-004, FR-013, US2-4; research.md Decisions 4 e 5; contracts/tauri-commands.md (`start_embed_worker`). Requer: 2.2, 3.2, 3.4, 4.2

- [x] 4.5.1 Acrescentar a `start_embed_worker` a pré-condição de modelos preparados: registro ausente ou diferente do registro de integridade atual devolve `indexModelsMissing` sem processo e sem baixar nada, depois da conferência de repositório e stack e antes da de operação em curso
- [x] 4.5.2 Quando `translate_embed_exit` devolver `modelsUnavailable`, apagar `embedding-models.json` e devolver a etapa de modelos a "pendente" (a interface leva a "Preparar modelos de indexação" e exige nova confirmação)
- [x] 4.5.3 Teste: com modelos pendentes, "iniciar worker" recusa com `indexModelsMissing`, nenhum processo é lançado e nenhum download ocorre (US2-4)
- [x] 4.5.4 Teste com `FAKE_UV`: saída 1 antes da linha de modelos carregados apaga o registro; saída 1 depois dela mantém o registro

---

## FASE 5 - API do índice no núcleo Rust

### 5.1 DTOs do índice em `index_types.rs` `[A]`

Ref: spec.md "Contratos consumidos"; data-model.md IndexStatus, IndexDocument, SampleProposal e SampleResult; `docs/specs/document-index/contracts/http-index.md`; research.md Decision 8. Requer: nenhuma

- [x] 5.1.1 Reler `http-index.md` e `src/artigo2md/api/routes/index.py` e listar os campos reais de cada resposta antes de escrever qualquer struct (status, documentos, proposta, pedido de amostra, resultado da amostra, full-load, retry, settings)
- [x] 5.1.2 Criar `desktop/src-tauri/src/index_types.rs` com DTOs `Deserialize` em snake_case iguais ao JSON da API, sem `deny_unknown_fields`, com `kind`, `state` e `reason` como `String`, e `Serialize` camelCase para o IPC
- [x] 5.1.3 Modelar `current_request`, `full_load_confirmed_at`, `failed_at`, `reason` e `message` como opcionais exatamente como a fonte os marca como anuláveis
- [x] 5.1.4 Testes de desserialização com exemplos literais copiados de `http-index.md` (nenhum campo suposto), incluindo `current_request = null`, `kind` desconhecido e `finished = false`

### 5.2 Métodos do `ApiClient` em `api_client/index.rs` `[A]`

Ref: spec.md FR-016, FR-019, FR-023, FR-026, FR-029, FR-030, FR-031, FR-032; contracts/index-api-usage.md; research.md Decision 8. Requer: 5.1

- [x] 5.2.1 Criar `desktop/src-tauri/src/api_client/index.rs` com um método por rota consumida: `GET /index`, `GET /index/documents`, `GET /index/sample-proposal`, `POST /index/sample`, `GET /index/sample`, `POST /index/full-load`, `POST /index/retry` e `PATCH /index/settings`, e nenhuma outra
- [x] 5.2.2 Montar as rotas só de ids inteiros > 0 (padrão de `mod route`) e enviar os corpos exatos do contrato: sem corpo na amostra, `{"confirm": true, "sample_request_id": n}` na carga completa, `{"document_ids": [...]}` ou sem corpo no retry, `{"auto_index": bool}` nas configurações
- [x] 5.2.3 Reaproveitar `classify_error` e os limites existentes (conexão 2 s, leitura 60 s) e conferir que o cliente só fala com `127.0.0.1`, sem proxy e sem redirecionamento
- [x] 5.2.4 Testes com servidor falso (`test_http.rs`): cada método chama a rota, o verbo e o corpo esperados; erro 409/422/503 chega como `apiError {status, code, message}`; transporte falho vira `apiUnavailable`

### 5.3 Comandos Tauri do índice em `index_commands.rs` `[A]`

Ref: spec.md FR-016 a FR-021, FR-023, FR-026, FR-029, FR-030, FR-036; contracts/tauri-commands.md (tabela "Índice do projeto"). Requer: 2.2, 5.2

- [x] 5.3.1 Criar `desktop/src-tauri/src/index_commands.rs` com `get_index_status`, `list_index_documents`, `get_index_sample_proposal`, `request_index_sample`, `get_index_sample`, `confirm_index_full_load`, `retry_index_documents` e `set_index_auto`, registrados em `lib.rs`
- [x] 5.3.2 Validar localmente `projectId` inteiro > 0 (id 0 → `notFound` sem rede), `limit` 1–500, `offset` ≥ 0, `state` na lista do contrato e `documentIds` com no máximo 100 itens (→ `invalidParams`)
- [x] 5.3.3 Conferir `confirmed` de `confirm_index_full_load` à mão como em `prepare_index_models` (ausente ou `false` → `confirmationRequired`, sem chamada de rede, SC-006)
- [x] 5.3.4 Garantir que o registro do app grava só nome do comando, status HTTP e `code`, nunca caminho de documento nem a `message` bruta (FR-036)
- [x] 5.3.5 Testes: cada validação local recusa sem rede; `confirmed = false` nunca chama a API; o log de um erro não contém `message` nem `path`

### 5.4 Roundtrip opt-in contra a API real `[M]`

Ref: quickstart.md cenário 7; spec.md FR-037; `tests/stack_isolation.py`. Requer: 5.2, 5.3

- [x] 5.4.1 Criar `desktop/src-tauri/tests/index_roundtrip.rs` que, só com `ARTIGO2MD_STACK=1`, chama pelo `ApiClient` real as rotas de leitura e a amostra sem corpo e confere o conjunto de chaves de cada objeto contra `src/artigo2md/api/routes/index.py`
- [x] 5.4.2 Gravar os exemplos reais em `desktop/src-tauri/target/index-roundtrip-samples.json` para conferência pelos tipos da interface (evidência: `ARTIGO2MD_STACK=1 uv run pytest tests/test_index_desktop_roundtrip.py` → 1 passed em 2026-12-11; arquivo gerado, 2337 bytes, com `indexStatus`, `indexDocumentPage`, `sampleProposal`, `sampleRequested`, `sampleResult`)
- [x] 5.4.3 Criar `tests/test_index_desktop_roundtrip.py` opt-in que sobe o projeto Compose isolado `artigo2md-it-<hex>` pela guarda de `tests/stack_isolation.py` (nunca `stack/up.sh`/`down.sh`, a imagem `artigo2md-api:local` nem as portas 5432, 5672, 8778 e 15672) e roda o teste Rust
- [x] 5.4.4 Confirmar que, sem `ARTIGO2MD_STACK=1`, ambos os testes são pulados e `uv run pytest` e `cargo test --locked` passam sem Docker

---

## FASE 6 - Fundação da interface (tipos, mensagens, erros e estado)

### 6.1 Tipos, `api.ts` e teste de contrato `[A]`

Ref: contracts/tauri-commands.md; plan.md Convenções de Borda; `desktop/src/lib/api.ts`, `desktop/src/lib/types.ts`. Requer: 3.5, 4.3, 5.3

- [x] 6.1.1 Espelhar em `desktop/src/lib/types.ts` os tipos camelCase de `EmbedWorker`, `FirstRunStep` ampliado (`indexModels`), `IndexStatus`, `IndexDocument`, `SampleProposal`, `SampleResult` e `InfraSnapshot.embedWorker`
- [x] 6.1.2 Acrescentar a `desktop/src/lib/api.ts` (único ponto de `invoke()`) as funções dos comandos novos, com validação leve do formato
- [x] 6.1.3 Estender `desktop/tests/contract.test.ts` para conferir os exemplos reais do roundtrip (quando existirem) e os exemplos literais do contrato contra os tipos
- [x] 6.1.4 Rodar `npm test` em `desktop/` e `npx svelte-check` (ou o equivalente já usado no projeto) sem erros (npm test: 68 arquivos, 1377 passaram; svelte-check: os 2 erros introduzidos por esta feature em `tests/infra-components.test.ts` e `tests/sharing-view.test.ts` foram corrigidos; restam 3 erros preexistentes de outras features, fora do escopo: `ProjectDetail.svelte:486`, `chat-proposals.test.ts:344`, `infra-components.test.ts:220`)

### 6.2 Catálogo de mensagens em português `[A]`

Ref: spec.md FR-033, FR-008, FR-004; research.md Decisions 4 e 6; `desktop/src/lib/messages.ts`. Requer: nenhuma

- [x] 6.2.1 Acrescentar a `messages.ts` os rótulos de estado do worker de embeddings (parado, iniciando, em execução, parado de forma inesperada) e `embedExitReasonMessages` para cada `EmbedExitReason`, incluindo o comando `uv sync --extra embeddings` como texto copiável
- [x] 6.2.2 Acrescentar os textos da etapa de modelos (pendente, baixando, conferido, preparados "(último download concluído pelo app)", falhou) e as mensagens de cada `DownloadFailure` nova, incluindo `diskFull` com o quanto falta
- [x] 6.2.3 Acrescentar os textos da aba Índice (frases de status, fases, motivos de ação desabilitada, avisos de amostra e de carga completa, "estimativa, não garantia", "projeto arquivado", "sem resposta") sem nenhum texto em inglês visível
- [x] 6.2.4 Escrever teste que percorre o catálogo novo e falha se alguma chave estiver vazia ou contiver termo técnico em inglês na lista de proibidos já usada pelos outros testes de mensagens

### 6.3 `describeIndexError` `[A]`

Ref: spec.md FR-027, FR-031, US5-6; research.md Decision 9; contracts/index-api-usage.md; `desktop/src/lib/processing-errors.ts`, `api-errors.ts`. Requer: 1.4

- [x] 6.3.1 Criar `desktop/src/lib/index-errors.ts` no molde de `describeProcessingError`: mostra a `message` da API para os códigos do contrato (`project_archived`, `index_sample_required`, `invalid_transition`, `validation_failed`, `not_found`, `index_queue_unavailable`, `index_test_scope`, `database_unavailable`) e cai no texto genérico para os demais
- [x] 6.3.2 Fazer `index_queue_unavailable` acrescentar a orientação de iniciar a infraestrutura pelo painel, e o 404 de projeto usar `isProjectGone`
- [x] 6.3.3 Tratar 422 `validation_failed` em resposta a `full-load` como "a amostra mudou" (sinal para recarregar a amostra e reabrir a confirmação), distinto de qualquer outro 422
- [x] 6.3.4 Testes de tabela por código, incluindo o 422 da troca de amostra e `apiUnavailable`

### 6.4 Store `index.svelte.ts` com consulta periódica e fase derivada `[A]`

Ref: spec.md FR-017, FR-018, FR-020, FR-027; research.md Decision 10; data-model.md IndexSectionState; `desktop/src/lib/infra.svelte.ts`, `projects.svelte.ts`. Requer: 6.1, 6.3

- [x] 6.4.1 Criar `desktop/src/lib/index.svelte.ts` com `status`, `lastOkAt`, `noResponse`, `sample`, `phase`, `error`, `busy` e `ticket` conforme data-model.md
- [x] 6.4.2 Derivar `phase` só de campos da API (`archived`, `noEligible`, `sampleRunning`, `fullLoadRunning`, `sampleReady`, `fullLoadReady`, `complete`) sem recalcular contagens (FR-016)
- [x] 6.4.3 Implementar o laço `setTimeout` de 2 s `[PROPOSTA]` enquanto `current_request` não é nulo e a aba Índice está selecionada com o painel aberto, prazo de leitura de 5 s e guarda de geração (`ticket`) para descartar respostas atrasadas
- [x] 6.4.4 Falha de consulta marca `noResponse`, mantém o último valor sem apresentá-lo como atual e tenta de novo no ciclo seguinte; sem pedido em curso, lê ao abrir e depois de cada ação
- [x] 6.4.5 Testes com `api` simulado e relógio falso: progresso refletido em até 5 s, resposta atrasada descartada, "sem resposta" preserva o valor antigo, fases derivadas corretas para cada combinação de `counts`, `current_request`, amostra e `full_load_confirmed_at`

---

## FASE 7 - Interface do painel de infraestrutura

### 7.1 Linha "Worker de embeddings" no `InfraPanel` `[A]`

Ref: spec.md FR-001, FR-004, FR-005, FR-007, FR-008, FR-009, FR-035, US2-1 a US2-12; `desktop/src/components/InfraPanel.svelte`. Requer: 1.2, 3.4, 3.5, 6.1, 6.2

- [x] 7.1.1 Mostrar a linha "Worker de embeddings" ao lado do pool de conversão (visão geral e aba Workers) com estado em português e hora da última verificação, sem influenciar o indicador resumido da barra lateral
- [x] 7.1.2 Oferecer "Iniciar worker de embeddings", "Parar worker de embeddings" e "Reiniciar" (após `crashed`), exibindo a mensagem de cada recusa (stack parada, modelos pendentes com atalho ao passo "Preparar modelos", repositório inválido, já em execução)
- [x] 7.1.3 Mostrar nos detalhes as últimas mensagens (até 200 linhas), o aviso de pouca memória como informação e, em `embeddingsExtraMissing`, o comando `uv sync --extra embeddings` como texto copiável, sem executá-lo
- [x] 7.1.4 Mostrar a oferta "parar ou continuar usando" para `orphanFound`
- [x] 7.1.5 Aplicar a política de anúncio de 1.2: mudança de estado do worker anunciada em região ao vivo educada, falhas em região de alerta, estado nunca só por cor
- [x] 7.1.6 Testes vitest (`desktop/tests/infra-embed-worker.test.ts`) para cada estado, recusa, aviso de memória, texto copiável, órfão, anúncio ao vivo e ausência de qualquer credencial no DOM

### 7.2 Etapa "Modelos de indexação" no `FirstRunList` `[A]`

Ref: spec.md FR-010 a FR-015, FR-035, US3-1 a US3-8; `desktop/src/components/FirstRunList.svelte`. Requer: 1.2, 4.4, 6.1, 6.2

- [x] 7.2.1 Mostrar a etapa com estado, tamanho aproximado derivado do registro, local `~/.cache/huggingface/hub` e o aviso de que a internet é necessária só nesta etapa, sem barra de progresso nem percentual
- [x] 7.2.2 Oferecer "Preparar modelos de indexação" e "Tentar de novo" (após falha), chamando `prepare_index_models` só com a confirmação da pessoa
- [x] 7.2.3 Durante o download, mostrar o modelo em download, os conferidos ("1 de 2") e a hora da última mensagem, mantendo a janela responsiva
- [x] 7.2.4 Mostrar a falha traduzida (`noNetwork`, `diskFull` com quanto falta, `interrupted`, `integrity`, `endpointRefused`, `offlineRefused`, `embeddingsExtraMissing`, `registryUnavailable`, `other`) e a frase "preparados é o estado do último download concluído pelo app"
- [x] 7.2.5 Aplicar a política de anúncio de 1.2 aos passos do download (modelo em download, conferido, concluído, falhou)
- [x] 7.2.6 Testes vitest para estado pendente/baixando/falhou/preparados, ausência de percentual, texto de confirmação e anúncios ao vivo

---

## FASE 8 - Interface da aba "Índice" do projeto

### 8.1 Aba "Índice" e status honesto `[A]`

Ref: spec.md FR-016 a FR-018, FR-020, FR-021, FR-035, US1-1 a US1-5, US1-7, US1-8; research.md Decision 11; `desktop/src/components/ProcessingPanel.svelte`. Requer: 1.2, 6.2, 6.3, 6.4

- [x] 8.1.1 Acrescentar a aba "Índice" à constante `TABS` de `ProcessingPanel.svelte` mantendo o padrão ARIA (`tablist`, `tabindex` móvel, `tabKeyTarget`, `tabpanel`) e criar `desktop/src/components/IndexPanel.svelte`
- [x] 8.1.2 Exibir os números como vieram da API (aptos, indexados, falhos, pendentes, em andamento, desatualizados, não aptos, ausentes, total, trechos pesquisáveis, nome e revisão do modelo), a frase "X de Y aptos indexados", "nenhum documento indexado" e "0 trechos pesquisáveis" quando for o caso, sem porcentagem com Y = 0
- [x] 8.1.3 Mostrar o pedido em curso (tipo traduzido, `kind` desconhecido como "pedido em andamento", `done` de `total`) e o estado "sem resposta" com a hora da última leitura bem-sucedida
- [x] 8.1.4 Em projeto arquivado manter o status legível e desabilitar todas as ações com "o projeto está arquivado"; em `database_unavailable`, `index_test_scope` ou API fora do ar mostrar a `message` sem números inventados e sem travar o resto do projeto
- [x] 8.1.5 Aplicar a política de anúncio de 1.2: progresso e estado do pedido em região ao vivo educada (sem reanunciar a cada consulta), erros em região de alerta, nenhum estado só por cor
- [x] 8.1.6 Testes vitest (`desktop/tests/index-panel.test.ts`, padrão de `project-detail.test.ts`) para cada cenário de US1, incluindo índice vazio, em andamento nunca contado como indexado, arquivado, erros 503 e anúncios

### 8.2 Ação principal, amostra e aviso "Indexar mesmo assim" `[A]`

Ref: spec.md FR-022 a FR-025, FR-027, US4-1 a US4-8; research.md Decision 12; `desktop/src/components/ConfirmDialog.svelte`. Requer: 1.2, 1.4, 6.3, 6.4, 8.1

- [x] 8.2.1 Implementar a ação principal única que reflete a fase (indexar amostra, indexar o restante, tentar de novo os que falharam), desabilitando com explicação em português as que a API recusaria (sem aptos, arquivado, amostra em curso, carga completa em curso)
- [x] 8.2.2 No fluxo de amostra, consultar a proposta, mostrar "amostra de `size` documentos entre `eligible` aptos" e só então pedir a amostra sem corpo; com `is_full_load = true`, explicar que todos os aptos serão indexados e não exibir o passo de confirmação
- [x] 8.2.3 Mostrar o resultado da amostra (documentos, indexados, falhos, taxa de falha, tempo, bytes, trechos) e a estimativa com o `label` da API como "estimativa, não garantia"; amostra com `finished = false` aparece em andamento sem resultado final
- [x] 8.2.4 Antes de amostra, nova tentativa ou carga completa, ler o estado do worker em `InfraStore`: `running`/`adopted` segue sem aviso; qualquer outro estado ou retrato indisponível abre `ConfirmDialog` "Indexar mesmo assim" com a orientação de iniciar o worker pelo painel; recusar não chama a API
- [x] 8.2.5 Tratar 409 como estado a exibir (`message` + recarrega status) e `index_queue_unavailable` com a orientação de iniciar a infraestrutura
- [x] 8.2.6 Testes vitest: recusar "Indexar mesmo assim" não chama `request_index_sample`; `is_full_load` não mostra confirmação; 409 recarrega; ação desabilitada traz o motivo; anúncios conforme 1.2

### 8.3 Diálogo de confirmação da carga completa `[C]`

Ref: spec.md FR-026, FR-028, SC-006, US5-1 a US5-6; `desktop/src/lib/dialog-focus.ts`. Requer: 1.4, 5.3, 6.3, 8.2

- [x] 8.3.1 Criar `desktop/src/components/IndexFullLoadDialog.svelte` com o resumo da amostra, a estimativa rotulada e, com taxa de falha > 0, a taxa e os documentos falhos em destaque antes do botão de confirmar, sem bloquear a decisão
- [x] 8.3.2 Enviar `confirm_index_full_load` só depois da confirmação explícita, com o `request_id` da amostra corrente; cancelar ou fechar o diálogo não envia nada
- [x] 8.3.3 Tratar o 422 `validation_failed` da troca de amostra: recarregar `GET /index/sample`, informar o que mudou em português e pedir nova confirmação; tratar `index_sample_required` e a repetição idempotente (mostrar o pedido existente, sem criar outro)
- [x] 8.3.4 Gerir foco, `Esc` e retorno de foco com `dialog-focus.ts`, rótulos acessíveis e estado nunca só por cor (FR-035)
- [x] 8.3.5 Testes vitest: cancelar não chama a API (SC-006); confirmar envia o `request_id` da amostra; 422 recarrega e reabre; taxa de falha aparece antes do botão

### 8.4 Lista de documentos do índice e nova tentativa `[A]`

Ref: spec.md FR-019, FR-029, US1-4, US1-6, US5-7, US6-1 a US6-6; contracts/index-api-usage.md (documents, retry). Requer: 1.2, 6.4, 8.1, 8.2

- [x] 8.4.1 Criar `desktop/src/components/IndexDocumentList.svelte` com filtro por estado e paginação (padrão 100, máximo 500), mostrando caminho, estado e, quando houver, a `message` em português; para `failed`, tentativas e quando falhou; para `not_eligible`, o motivo
- [x] 8.4.2 Nunca carregar todos os documentos de uma vez e nunca somar não aptos ou ausentes aos aptos
- [x] 8.4.3 Implementar "Tentar de novo os que falharam" para todos (pedido sem lista) e para os selecionados, recusando mais de 100 com orientação para usar "todos"; pedido repetido mostra o existente; sem falhos a ação fica desabilitada com explicação
- [x] 8.4.4 Aplicar o aviso "Indexar mesmo assim" (8.2.4) também à nova tentativa
- [x] 8.4.5 Testes vitest: paginação e filtro, seleção > 100, repetição sem duplicar, caminho exibido na tela mas ausente de qualquer registro, anúncios conforme 1.2

### 8.5 Opção "Indexar automaticamente os documentos novos" `[M]`

Ref: spec.md FR-030, FR-020, FR-031, US7-1 a US7-4; contracts/index-api-usage.md (settings). Requer: 8.1

- [x] 8.5.1 Mostrar o valor atual de `auto_index` e, ao alternar, gravar pela API e passar a mostrar o valor devolvido por ela
- [x] 8.5.2 Antes da carga completa confirmada, explicar que a escolha só passa a valer depois dela
- [x] 8.5.3 Em caso de erro (inclusive projeto arquivado), voltar ao valor anterior e mostrar a `message`
- [x] 8.5.4 Testes vitest: alternar usa o valor devolvido; erro reverte; texto de aviso antes da carga completa; desabilitada em projeto arquivado

---

## FASE 9 - Qualidade, isolamento e fechamento

### 9.1 Garantir que CLI, API e contratos do `document-index` não mudaram (FR-034) `[A]`

Ref: spec.md FR-034, US8-3; tarefa 1.3. Requer: 1.3, 3.4, 4.4, 5.3

- [x] 9.1.1 Conferir com `git diff --stat main...HEAD` que nenhum arquivo sob `src/artigo2md/` foi alterado por esta feature
- [x] 9.1.2 Rodar `uv run pytest` e confirmar que os testes existentes de `convert`, `serve`, `doctor`, `worker`, `embed-worker` e da API do índice passam sem edição
- [x] 9.1.3 Confirmar que `tests/test_api_isolation.py`, `tests/test_embedding_isolation.py` e `tests/test_llm_isolation.py` continuam verdes e que nenhuma importação nova viola o isolamento descrito no `CLAUDE.md`

### 9.2 Verificar "tudo local e sem credencial" (FR-032, FR-036, SC-004, SC-007) `[C]`

Ref: spec.md FR-032, FR-036, US8-1, US8-4; quickstart.md cenário 8; Constitution I. Requer: 3.4, 4.4, 5.3, 8.4

- [x] 9.2.1 Escrever teste que varre as chamadas de rede do núcleo Rust desta feature e falha se algum destino for diferente de `127.0.0.1` (exceto o processo `--download-models`)
- [x] 9.2.2 Escrever teste que injeta uma senha sentinela no ambiente dos fakes e falha se ela aparecer em IPC, linhas do worker, registro do app ou argumentos de processo
- [x] 9.2.3 Escrever teste do registro do app: só códigos, estados e contagens, sem caminho de documento nem `message` bruta
- [!] 9.2.4 Executar manualmente o cenário 8 do quickstart (`nettop`/`lsof` do app, `artigo2md.log`, `ps -axo args`) e anotar o resultado no relatório da execução <!-- pendência manual do operador: exige o app real com a stack no ar (nettop/lsof, artigo2md.log, ps); equivalentes automatizados em 9.2.1-9.2.3 (quickstart.md, "Registro de validação") -->

### 9.3 Acessibilidade e português (FR-033, FR-035, SC-008, SC-011) `[A]`

Ref: spec.md FR-033, FR-035, US8-2, US8-6; tarefa 1.2. Requer: 1.2, 7.1, 7.2, 8.1, 8.2, 8.3, 8.4, 8.5

- [x] 9.3.1 Revisar todas as telas novas e confirmar rótulo acessível em português em cada controle, estado e contagem, e que nenhum estado depende só de cor
- [x] 9.3.2 Conferir por teste que os controles são operáveis só pelo teclado (ordem de foco, `Esc` e retorno de foco nos diálogos) e que as regiões ao vivo seguem a política de 1.2
- [x] 9.3.3 Revisar todo o texto visível desta feature e confirmar português do Brasil, inclusive mensagens traduzidas de códigos de saída e estados da API
- [x] 9.3.4 Preparar o roteiro de verificação manual com VoiceOver (SC-011), incluindo o anúncio das mudanças dinâmicas, e registrar a execução como pendência manual do operador <!-- roteiro em quickstart.md, cenário 9; execução com VoiceOver pendente do operador -->

### 9.4 Medições `[PROPOSTA]` e roteiro do quickstart (SC-003, SC-005) `[A]`

Ref: spec.md FR-018, SC-003, SC-005; quickstart.md cenários 1 a 7; research.md Decisions 10 e 13. Requer: 3.3, 6.4, 8.1, 8.2

- [x] 9.4.1 Medir com teste de relógio falso que o progresso aparece em até 5 s (SC-003) e registrar o resultado ao lado do valor `[PROPOSTA]` de 2 s
- [x] 9.4.2 Medir a parada do worker (SC-005): em até 60 s nenhum processo do grupo resta, incluindo parada durante o carregamento dos modelos (fake que deixa filho vivo no grupo) e parada de lote em inferência
- [x] 9.4.3 Executar os cenários 1 a 7 do quickstart (os que exigem Docker ou modelos reais, só como opt-in manual) e registrar o que foi validado e o que ficou pendente <!-- validado: ver quickstart.md, "Registro de validação"; cenários com Docker/modelos reais/VoiceOver pendentes do operador -->
- [x] 9.4.4 Atualizar as marcações `[PROPOSTA]` da spec, do plano e do research com o valor medido ou confirmar o valor proposto, sem apagar a origem

### 9.5 Documentação, gates finais e fechamento `[M]`

Ref: `desktop/README.md`; `CLAUDE.md` do projeto; Constitution IV; spec.md SC-010, FR-037. Requer: 9.1, 9.2, 9.3, 9.4

- [x] 9.5.1 Atualizar `desktop/README.md` com o worker de embeddings, a etapa de modelos de indexação e a aba Índice, sem inventar comandos nem caminhos
- [x] 9.5.2 Atualizar `CLAUDE.md` do projeto com os módulos novos (`desktop/src-tauri/src/stack/embed_worker.rs`, `index_models.rs`, `managed_process.rs`, `index_commands.rs`, `api_client/index.rs` e a aba Índice) mantendo as regras de isolamento
- [x] 9.5.3 Rodar o gate completo: `uv run pytest`, `cargo test --locked` em `desktop/src-tauri` (com `~/.cargo/bin` no `PATH`) e `npm test` em `desktop/`, todos sem Docker, sem broker e sem baixar modelos (SC-010)
- [x] 9.5.4 Rodar `cargo clippy`/`cargo fmt --check` e o linter/typecheck da interface já usados pelo projeto, e corrigir qualquer aviso introduzido por esta feature
- [x] 9.5.5 Conferir que os itens `{humano}` listados em "Pendencias do Dono do Produto" continuam pendentes e que os itens fechados nos checklists apontam para a citação nova

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Requisitos e correcoes da spec]
    F2[Fase 2 - Fundacao Rust]
    F3[Fase 3 - Worker de embeddings]
    F4[Fase 4 - Modelos de indexacao]
    F5[Fase 5 - API do indice em Rust]
    F6[Fase 6 - Fundacao da interface]
    F7[Fase 7 - Painel de infraestrutura]
    F8[Fase 8 - Aba Indice]
    F9[Fase 9 - Qualidade e fechamento]

    F1 --> F3
    F1 --> F6
    F1 --> F7
    F1 --> F8
    F2 --> F3
    F2 --> F4
    F2 --> F5
    F3 --> F4
    F3 --> F6
    F3 --> F7
    F4 --> F6
    F4 --> F7
    F5 --> F6
    F6 --> F7
    F6 --> F8
    F7 --> F9
    F8 --> F9
    F3 --> F9
    F5 --> F9
```

Ordem real de execucao dentro das fases: a coluna `Requer:` de cada tarefa e a fonte; as tarefas 3.2 e 3.4 so terminam de ser exercitadas com 4.5 (que liga o registro de modelos ao worker), por isso 4.5 fica na FASE 4. As tarefas de requisito 1.1 a 1.4 antecedem as de codigo que listam em `Requerida por:`.

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Requisitos em aberto dos checklists e correções textuais da spec | 4 | 19 | A/M |
| 2 - Fundação do núcleo Rust (refatoração do pool e erros) | 2 | 10 | C/A |
| 3 - Worker de embeddings no núcleo Rust | 5 | 26 | C/A |
| 4 - Modelos de indexação (etapa da primeira execução) | 5 | 24 | C/A |
| 5 - API do índice no núcleo Rust | 4 | 17 | A/M |
| 6 - Fundação da interface (tipos, mensagens, erros e estado) | 4 | 17 | A |
| 7 - Interface do painel de infraestrutura | 2 | 12 | A |
| 8 - Interface da aba "Índice" do projeto | 5 | 26 | C/A/M |
| 9 - Qualidade, isolamento e fechamento | 5 | 20 | C/A/M |
| **Total** | **36** | **171** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| REQ-GAPS | ux CHK008 (FR-005, numero de linhas), ux CHK024 (FR-035, anuncio de mudancas dinamicas), api CHK016 (FR-034 residual vs FR-013) e correcao textual do FR-027 (409 vs 422, api CHK015) | 1 |
| FR-001 a FR-009 | Worker de embeddings: estados, iniciar, parar, reiniciar, saidas traduzidas, mensagens, fechamento, orfao, dependencias ausentes, aviso de memoria | 3, 4 (4.5), 7 |
| FR-010 a FR-015 | Etapa "modelos de indexacao": tamanho derivado do registro, download confirmado, progresso so por linhas reais, registro do ultimo download, espaco livre | 4, 7 |
| FR-016 a FR-021 | Status honesto do indice, consulta periodica, lista de documentos, projeto arquivado, erros da API | 5, 6, 8 |
| FR-022 a FR-031 | Fluxo de indexacao: aviso "Indexar mesmo assim", amostra, `is_full_load`, confirmacao da carga completa, nova tentativa, indexacao automatica, tratamento de erros | 5, 6, 8 |
| FR-032 a FR-037 | Somente `127.0.0.1`, portugues, CLI e API intactas, acessibilidade com anuncio de mudancas dinamicas, sem credencial no registro, testes sem Docker/broker/modelos | 1, 9 |
| SC-001 a SC-011 | Conferencias numericas, medicoes `[PROPOSTA]` (SC-003, SC-005), verificacao local e de acessibilidade | 8, 9 |
| DOCS | `desktop/README.md` e `CLAUDE.md` do projeto atualizados com os modulos novos | 9 |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| Busca no acervo | `POST /v1/projects/{id}/search` e qualquer uso do resultado | Fora de escopo da spec (item proprio do roadmap) |
| Limpar e reconstruir o indice | `DELETE /index`, `POST /index/rebuild`, trava contra remocao em massa | Fora de escopo da spec |
| Indexar um unico documento | `POST /v1/documents/{id}/index` | Fora de escopo da spec |
| Escolher a amostra a mao | Selecao de documentos da amostra | A API propoe a amostra (FR-023); o app nao escolhe documentos |
| Cancelar indexacao em andamento | Cancelamento de pedido | A API nao expoe rota para isso (Lacunas conhecidas) |
| Reprocessar nao aptos | Reconversao de documentos `not_eligible` | Cabe a `desktop-processing` |
| Alterar CLI, rotas, mensagens ou fila do `document-index` | Verbo novo de consulta de modelos, novos campos, nova rota | FR-034 e Clarificacao opcao A (dec-009) |
| Instalar o extra `embeddings` | `uv sync --extra embeddings` em nome da pessoa | FR-008: o app so mostra o comando copiavel |
| Eventos ao vivo do indice | Fluxo de eventos do indice | A API nao expoe; o progresso so se obtem por consulta |
| Windows e Linux | Outras plataformas | Fora de escopo da spec (app so macOS Apple Silicon) |

## Pendencias do Dono do Produto

Itens `{humano}` dos checklists que este backlog nao decide e que continuam `[ ]` ate decisao do dono do produto: ux CHK007 (apetite do limite de 5 s de atualizacao, FR-018), ux CHK025 (profundidade da verificacao de acessibilidade so manual, SC-011), security CHK018 (caminhos de documentos na tela versus registro sem caminhos, FR-019 x FR-036), security CHK019 (rotas do indice sem autenticacao aceitas como risco local e monousuario) e api CHK024 (criterio de validacao do prazo de 60 s, SC-005). Nenhuma tarefa de codigo depende de resposta a estes itens: os valores `[PROPOSTA]` correspondentes sao medidos em 9.4.


---

## FASE 10 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).
>
> Pendências manuais do operador, fora desta fase (não são lacuna de código): 9.2.4 (cenário 8 do
> quickstart com o app real) e a execução do roteiro VoiceOver de SC-011 (9.3.4 entregou só o roteiro).


### 10.1 Usuário do RabbitMQ fora do `secret_env` e do `Masker` no worker de embeddings `[C]`

Ref: 3.1 (3.1.3); contracts/external-processes.md §1 ("Ambiente acrescentado"); spec.md FR-002, FR-036 · tipo: `contradicts` · severidade: `HIGH`

O contrato e a subtarefa 3.1.3 pedem `RABBITMQ_DEFAULT_USER` e `RABBITMQ_DEFAULT_PASS` como `secret_env`, ambos registrados no `Masker`. Em `desktop/src-tauri/src/stack/embed_worker.rs`, `embed_worker_spec` passa o usuário com `.env("RABBITMQ_DEFAULT_USER", ...)` e só a senha é registrada (`masker.register(&params.rabbitmq_pass)`). Uma linha de `stderr` que cite o usuário sai sem máscara. O pool de conversão (`pool.rs`) faz o mesmo; corrigir aqui não exige mudar o pool, mas a decisão sobre o pool fica registrada.

- [x] 10.1.1 Corrigir `desktop/src-tauri/src/stack/embed_worker.rs` conforme 3.1.3: usuário como `secret_env` e registrado no `Masker`, com teste que injeta um usuário sentinela no fake e confere que ele não aparece nas linhas nem no IPC — o pool de conversão (`pool.rs`) segue com `.env` do usuário: fora desta tarefa, ver Decisão da onda

<!-- converge-key: e33d28f37882 -->

### 10.2 Código de saída 1 presumido quando a observação do processo falha `[C]`

Ref: 3.2 (3.2.1, 3.2.2); 4.5 (4.5.2); spec.md FR-004, FR-013; constitution V · tipo: `contradicts` · severidade: `HIGH`

Em `desktop/src-tauri/src/stack/embed_worker.rs`, quando `exec::run_observed` devolve erro depois de o processo já ter sido lançado, o código chama `on_exit` com `ExecOutcome { code: Some(1), .. }`, um código que nenhum processo devolveu. Antes da linha de modelos carregados isso vira `modelsUnavailable`, apaga `embedding-models.json` e devolve a etapa de modelos a "pendente". O `exitCode` enviado à interface pelo IPC também fica 1. FR-013 só manda descartar o registro quando o worker sai de fato com 1. Uma falha de observação deveria cair num motivo que não presume o código de saída.

- [x] 10.2.1 Corrigir `desktop/src-tauri/src/stack/embed_worker.rs` conforme 3.2/4.5: a falha de observação depois do lançamento não inventa código de saída, não vira `modelsUnavailable` e não apaga o registro de modelos; teste com a falha simulada

<!-- converge-key: 74e221eaf171 -->

### 10.3 `updatedAt` da etapa de modelos marcado antes da primeira linha do download `[C]`

Ref: 4.3 (4.3.3); spec.md FR-012; research.md Decision 6; data-model.md IndexModelsStep (`updatedAt` = "hora da última linha do processo") · tipo: `contradicts` · severidade: `HIGH`

Em `desktop/src-tauri/src/stack/index_models.rs`, `prepare_index_models` faz `step.state = StepState::Downloading; step.touch();` antes de o processo escrever qualquer linha. `FirstRunList.svelte` mostra esse valor como "hora da última mensagem". FR-012 e 4.3.3 dizem que `updatedAt` só muda a partir das três linhas reconhecidas.

- [x] 10.3.1 Corrigir `desktop/src-tauri/src/stack/index_models.rs` conforme 4.3.3: `updatedAt` fica nulo até a primeira linha reconhecida, e a interface não mostra "última mensagem" sem mensagem; teste de tabela correspondente

<!-- converge-key: ddbce7f3205a -->

### 10.4 `diskFull` sem `required` e `free` no passo da etapa de modelos `[C]`

Ref: 4.4 (4.4.2); contracts/tauri-commands.md (`prepare_index_models`: "`failure = diskFull` com `required` e `free` no passo"); spec.md FR-015 · tipo: `partial` · severidade: `HIGH`

O contrato pede `required` e `free` no `FirstRunStep`. `desktop/src-tauri/src/stack/index_models.rs` só passa a falta (`total_bytes - free`) como `OperationResult.shortfallBytes`, e o `FirstRunStep` (Rust e `desktop/src/lib/types.ts`) não tem esses campos. O efeito visível do FR-015 ("avisar quanto falta") existe pela falta; o que diverge é a forma do contrato.

- [x] 10.4.1 Completar `desktop/src-tauri/src/stack/index_models.rs` conforme 4.4.2 (`required` e `free` no passo, espelhados em `types.ts`) OU, se a forma atual for a decisão, registrar a decisão e alinhar `contracts/tauri-commands.md` ao `shortfallBytes` implementado (só a documentação acompanha o código, sem inventar campo) — decisão: a forma implementada (`OperationResult.shortfallBytes`, como em `prepare_images`/`prepare_models`) fica; `contracts/tauri-commands.md` alinhado, nenhum campo novo

<!-- converge-key: ac0f3a7f320e -->

### 10.5 Leitura do `embed-worker.json` não confere `pgid = pid` e `startedAt` diverge do data-model `[C]`

Ref: 3.3 (3.3.1, 3.3.3); data-model.md EmbedWorkerRecord · tipo: `partial` · severidade: `HIGH`

data-model.md fixa `pgid = pid (grupo próprio)` e `startedAt` como string. Em `desktop/src-tauri/src/stack/managed_process.rs`, a leitura só exige `r.pid > 1 && r.pgid > 1`, e `started_at` é `u64`. O mesmo data-model diz "mesmo formato de `worker-pool.json`", que já usa `u64`, então o próprio documento se contradiz quanto ao tipo. A conferência `pgid = pid` falta.

- [x] 10.5.1 Completar `desktop/src-tauri/src/stack/managed_process.rs` conforme 3.3: registro com `pgid != pid` é descartado sem sinal (com teste), e o tipo de `startedAt` em data-model.md é alinhado ao formato do pool já implementado — `pgid = pid` conferido na leitura (vale também para `worker-pool.json`); `startedAt` do data-model alinhado a inteiro em segundos Unix

<!-- converge-key: 4c07ade91f9e -->

### 10.6 Teste de registro "de outro dono" ausente em `managed_process.rs` `[A]`

Ref: 2.1 (2.1.4, 2.1.6) · tipo: `partial` · severidade: `MEDIUM`

A subtarefa 2.1.6 pede testes do registro para "dono errado". `desktop/src-tauri/src/stack/managed_process.rs` tem a guarda `meta.uid() != uid`, mas o teste não existe: o comentário no módulo de testes diz que exigiria `chown` como root. A guarda pode ser testada sem privilégio se a conferência do dono for extraída para uma função pura que recebe o uid esperado.

- [x] 10.6.1 Completar `desktop/src-tauri/src/stack/managed_process.rs` conforme 2.1.6: teste sem privilégio que prova que um registro de outro dono é descartado sem sinal

<!-- converge-key: 7ef5c4ecf034 -->

### 10.7 Senha sentinela não conferida no registro do app `[A]`

Ref: 9.2 (9.2.2); spec.md FR-036, US8-4 · tipo: `partial` · severidade: `MEDIUM`

9.2.2 pede um teste que falha se a senha sentinela aparecer em IPC, linhas do worker, registro do app ou argumentos de processo. Os testes de `desktop/src-tauri/src/stack/embed_worker.rs` (por exemplo `the_injected_password_never_reaches_the_lines_or_the_wire`) conferem linhas, IPC e argumentos, mas nenhum lê `logs/artigo2md.log` depois de os fakes rodarem com a sentinela.

- [x] 10.7.1 Completar os testes de `desktop/src-tauri/src/stack/embed_worker.rs` conforme 9.2.2: rodar o fluxo com a sentinela (inclusive uma recusa registrada pelo comando) e conferir que `artigo2md.log` não a contém

<!-- converge-key: d9300ea72487 -->

### 10.8 "Todos os documentos aptos já foram indexados" exibido com pendentes ou desatualizados `[C]`

Ref: 8.2 (8.2.1); spec.md FR-017, FR-027 · tipo: `contradicts` · severidade: `HIGH`

Em `desktop/src/lib/index-actions.ts`, na fase `complete` sem falhos, o motivo da ação desabilitada é sempre `indexMessages.disabledComplete` ("Todos os documentos aptos já foram indexados."), mesmo com `counts.pending` ou `counts.outdated` > 0 (documentos novos ou desatualizados depois da carga completa). A frase afirma um estado que os números da API não confirmam (FR-017, status honesto). O catálogo já tem `disabledNoFailed` ("Nenhum documento falhou.").

- [x] 10.8.1 Corrigir `desktop/src/lib/index-actions.ts` conforme 8.2.1/FR-017: a frase de índice completo só aparece quando os números da API a sustentam; nos demais casos, o motivo diz que nenhum documento falhou; teste para pendentes e desatualizados

<!-- converge-key: a67da75265e2 -->

### 10.9 Etapa de modelos concluída aparece como "concluída", não como "preparados" `[C]`

Ref: 7.2 (7.2.4); 6.2 (6.2.2); spec.md FR-013 · tipo: `partial` · severidade: `HIGH`

FR-013 manda a interface dizer que o estado "preparados" é o do último download concluído pelo app. Em `desktop/src/components/FirstRunList.svelte`, o rótulo do estado vem de `stepStateLabels` (`done: "concluída"`) e o texto `indexModelsMessages.done` ("Modelos de indexação preparados (último download concluído pelo app).") não é mostrado em lugar nenhum (só aparece no teste do catálogo). A nota mostrada fala de "preparados", um rótulo que a tela não exibe.

- [x] 10.9.1 Completar `desktop/src/components/FirstRunList.svelte` conforme 7.2.4/FR-013: a etapa `indexModels` concluída mostra o rótulo "preparados" do catálogo, com teste vitest

<!-- converge-key: f309ac683916 -->

### 10.10 Lista "Documentos que falharam na amostra" traz os falhos do projeto inteiro `[A]`

Ref: 8.3 (8.3.1); spec.md FR-028, US5 · tipo: `contradicts` · severidade: `MEDIUM`

Em `desktop/src/components/IndexFullLoadDialog.svelte`, a lista vem de `listIndexDocuments(projectId, { state: "failed", ... })`, sem filtro pela amostra, mas o título é `sampleFailuresHeading` ("Documentos que falharam na amostra"). Falhos de uma amostra anterior ou de outro pedido entram na lista com esse título. Se a API não oferece como filtrar pela amostra (conferir em `http-index.md`, sem supor campo), o título deve dizer o que a lista de fato contém.

- [x] 10.10.1 Corrigir `desktop/src/components/IndexFullLoadDialog.svelte` conforme 8.3.1/FR-028: título e conteúdo da lista coerentes, usando só filtros que existam no contrato da API; teste vitest

<!-- converge-key: fa2d80cecbe7 -->

### 10.11 [Revisar] Motivo de saída `unknown` fora do contrato `[M]`

Ref: 3.2 (3.2.1); contracts/external-processes.md §1; data-model.md EmbedExitReason · tipo: `unrequested` · severidade: `LOW`

`EmbedExitReason` em `desktop/src-tauri/src/stack/embed_worker.rs` tem a variante `Unknown`, usada quando um worker adotado some ou o grupo não esvazia depois do `SIGKILL`. O contrato e o data-model não listam esse valor.

- [x] 10.11.1 Revisar `desktop/src-tauri/src/stack/embed_worker.rs`: decidir manter (e documentar `unknown` no contrato e no data-model) ou remover — decisão: manter `unknown`; documentado em `contracts/external-processes.md` e `data-model.md`

<!-- converge-key: c14b1559da9d -->

### 10.12 [Revisar] Botão de atualização manual na aba Índice `[M]`

Ref: 8.1; spec.md FR-018 · tipo: `unrequested` · severidade: `LOW`

`desktop/src/components/IndexPanel.svelte` tem um botão que chama `store.refresh()` (`indexMessages.refresh`). FR-018 só prevê leitura ao abrir, depois de cada ação e por consulta periódica.

- [x] 10.12.1 Revisar `desktop/src/components/IndexPanel.svelte`: decidir manter (e documentar em FR-018) ou remover — decisão: manter o botão "Atualizar" (repete a leitura de status; é o caminho de tentar de novo sem consulta periódica); documentado em FR-018

<!-- converge-key: 842ef3cc0bd0 -->
