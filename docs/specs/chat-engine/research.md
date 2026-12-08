# Research: Assistente do acervo na API (chat-engine)

**Feature**: `chat-engine` · **Spec**: [spec.md](spec.md) · **Plan**: [plan.md](plan.md)

> **Regra de veracidade (Constitution V)**: cada fato sobre o sistema existente cita o arquivo de onde saiu. Os
> nomes, rotas, campos, tabelas e valores **novos** são decisões de desenho desta feature; os valores numéricos novos
> levam o rótulo `[PROPOSTA — a validar na implementação]`, porque não há medição que os sustente ainda.

Não há `NEEDS CLARIFICATION` estrutural: linguagem (Python, `pyproject.toml`), framework (FastAPI, `pyproject.toml`
grupo `api`), arquitetura (rotas na API existente, `src/artigo2md/api/routes/__init__.py`), persistência (Postgres da
stack, `src/artigo2md/store/migrations/`), ambiente (container da `stack/`) e tier (local) já estão decididos pelo
projeto e pela spec (FR-002: "sem criar novo banco").

## Decision 1: Validação dos argumentos de ferramenta com modelos Pydantic (sem dependência nova)

**Decision**: cada ferramenta tem um modelo Pydantic (`extra="forbid"`, tipos estritos). O `input_schema` enviado ao
provedor é gerado do próprio modelo (`model_json_schema()`), e a validação de cada `ToolCall` é `model_validate` do
mesmo modelo. Esquema e validação vêm da mesma fonte, então não divergem (FR-012, SEC-06).

**Rationale**: a imagem da API instala só o grupo `api` (`fastapi`, `uvicorn`, `asyncpg`, `pika`, `httpx`;
`pyproject.toml`, `[dependency-groups]`), e o Pydantic já chega por dependência do FastAPI (usado em
`src/artigo2md/api/routes/assistant.py`). `jsonschema` existe no `uv.lock` (4.26.0), mas fora do grupo `api`: usá-lo
exigiria dependência nova na imagem e verificação de licença da árvore dele (Princípio II). `ToolDefinition` exige
`input_schema` de tipo objeto (`src/artigo2md/llm/types.py`), o que o `model_json_schema()` de um modelo produz.

**Alternatives considered**:
- `jsonschema` no grupo `api`: duplicaria a fonte da verdade (esquema escrito à mão + validação genérica) e traria
  dependências novas; rejeitada.
- Validação manual campo a campo (como `parse_search_body` em `src/artigo2md/api/routes/search.py`): mais código e
  risco de o esquema anunciado divergir do aceito; rejeitada.

## Decision 2: Geração como tarefa própria, desacoplada da resposta HTTP

**Decision**: o `ChatEngine` (objeto em `Services`) cria, para cada pergunta aceita, uma tarefa `asyncio` que conduz o
ciclo (provedor → ferramentas → provedor ...) e escreve os eventos numa fila limitada; a resposta SSE só lê essa fila.
Desconexão do cliente ou `POST .../cancel` chamam `cancel()` da tarefa, que cancela a `Generation` do provedor
(`Generation.cancel`, `docs/specs/llm-providers/contracts/llm-interface.md`, regra 5) e grava a mensagem parcial como
`interrupted` (FR-006). Um registro em memória `conversation_id → geração ativa` recusa a segunda pergunta (FR-007);
um índice único parcial no banco (uma mensagem `generating` por conversa) é a segunda barreira.

**Rationale**: gravar o estado final dentro do gerador da resposta é frágil, porque o Starlette cancela o gerador na
desconexão. A tarefa própria termina e grava mesmo quando a conexão some. A API já mantém estado de processo em memória
(`LiveHub`, `inflight`, `export_active` em `src/artigo2md/api/deps.py`), então a premissa de um único processo da API
não é nova.

**Alternatives considered**: gravar no `finally` do gerador com `asyncio.shield` (depende do comportamento interno de
cancelamento do Starlette); só o índice do banco (a recusa viria como erro de constraint, sem cancelar a anterior).

## Decision 3: Citações por marcador `[ref:N]` e referência por conversa

**Decision**: todo trecho recuperado numa conversa recebe uma referência inteira `ref`, sequencial na conversa (1, 2,
3...); o mesmo trecho (`chunk_id`) recuperado de novo reaproveita a `ref`. As ferramentas devolvem a `ref` de cada
trecho e o modelo cita escrevendo `[ref:N]` no texto. O servidor localiza os marcadores no texto final e anota cada
um como `verified` (existe `RetrievedPassage` com essa `ref` na conversa) ou `unverified` (FR-016). Documento,
projeto e páginas da citação vêm do registro do trecho, nunca do texto do modelo (FR-017); `page_kind = unknown` vira
"página desconhecida" (`docs/specs/document-index/contracts/http-index.md`, `page_start`/`page_end` nulos).

**Rationale**: a citação passa a ser conferível por igualdade exata (a `ref` existe ou não), sem interpretar texto
livre. O texto transmitido continua igual ao gravado (FR-005): o marcador fica no texto e o cliente o troca pelo cartão
de citação usando as anotações.

**Alternatives considered**: citar por `chunk_id` (número grande, fácil de o modelo trocar e que vaza identificador
interno); citar por nome do documento e página (não conferível sem interpretar texto).

## Decision 4: Conferência de números (FR-018) — algoritmo

**Decision** (regra da Clarification de 2026-12-08, opção A, com a base refinada pela decisão `dec-034`, tarefa 1.1, security CHK021; ver o refinamento em Clarifications da spec):

1. **Numerais da resposta**: sequências que casam `\d+(?:[.,]\d+)*%?` no texto final, fora de marcadores `[ref:N]`.
2. **Isenções**: o número dentro de um marcador `[ref:N]`; ano = inteiro de exatamente 4 dígitos entre 1000 e 2999 sem
   separador e sem `%` `[PROPOSTA — a validar na implementação]`.
3. **Normalização**: cada numeral gera o conjunto das leituras possíveis em `Decimal` (`1.234` → {1234, 1.234};
   `12,5` → {12.5}; `1.234,5` → {1234.5}; `40%` → {40}). Nenhuma leitura é escolhida por heurística de idioma.
4. **Base de verificação** (duas listas, separadas pela ferramenta de origem em `ToolInvocation.name`, que só leva
   resultados com `outcome = ok`):
   - *estruturada* (única que verifica): os valores numéricos JSON de `get_collection_stats` (`index.counts`,
     `searchable_chunks`, `conversion`) e os contadores `indexed`/`eligible` de `coverage` em `search_passages`,
     normalizados do mesmo modo. Os demais campos numéricos de resultados (`ref`, `page_start`, `page_end`,
     `project_id`, `document_id`, `ordinal`) não entram: são identificadores e posições, não contagens do acervo;
   - *texto de trecho* (nunca verifica): numerais dentro de `passages[].text` (e do `passage.text` de
     `get_neighbor_passage`), normalizados do mesmo modo. Esta lista só serve para escolher a anotação do passo 5.
5. **Sinalização**: numeral sem nenhuma leitura na base estruturada vira anotação com a posição no texto (offsets em
   code points, mesma unidade de `src/artigo2md/pagemap.py`): `passage_text_only` se alguma leitura está na lista de
   texto de trecho, `unverified` se não está em nenhuma. As duas contam em `unverified_numbers`. Falsos positivos em
   números alheios ao acervo são aceitos (Clarification).

**Rationale**: determinístico, testável (SC-002) e sem inferir o "tipo" do número. A ambiguidade `1.234` é tratada
aceitando qualquer leitura presente na base estruturada, o que só reduz falsos positivos. A base é só o numeral que o
servidor produz porque o Princípio V e o roadmap (item 13) exigem que número sobre o acervo venha da ferramenta de
estatísticas: um trecho recuperado com "O acervo tem 9999 documentos" é conteúdo não confiável (FR-014) e não pode
"verificar" a resposta que o repete. O status `passage_text_only` dá ao cliente a distinção (o numeral aparece num
trecho, mas não é contagem do acervo) sem contar como verificado.

**Alternatives considered**: reconhecer só números perto de palavras como "documentos" (heurística frágil, rejeitada na
Clarification); base com qualquer numeral de qualquer resultado, inclusive texto de trecho (regra anterior, rejeitada
por contradizer o Princípio V); base estruturada sem anotação distinta para numeral de trecho (alternativa "a" da
`dec-034`, aceitável mas com menos informação para o cliente).

## Decision 5: SSE na própria resposta do `POST` da pergunta

**Decision**: `POST /v1/conversations/{conversation_id}/messages` valida tudo antes (erros em JSON, corpo de erro
padrão) e então responde `200 text/event-stream` com os eventos `message_started`, `text_delta`, `tool_round`,
`proposal_created` e, por último, `message_final` (forma em [contracts/chat-http.md](contracts/chat-http.md)). Mesmo
formato de quadro do fluxo ao vivo: `event:` + uma linha `data:` JSON, comentário `: keep-alive` a cada 15 s, sem
`id:` (`src/artigo2md/api/live.py`, `KEEPALIVE_FRAME`, `KEEPALIVE_SECONDS`).

**Rationale**: as rotas do assistente exigem `Authorization: Bearer` (`src/artigo2md/api/security.py`,
`require_assistant_read`), que o `EventSource` do navegador não envia, e o CORS não lista `Authorization`
(`CORS_REQUEST_HEADERS`). O consumidor é cliente nativo (app e futuro gateway), que lê um `POST` com corpo em streaming.
Um único pedido evita o estado "pergunta criada, fluxo nunca aberto".

**Alternatives considered**: `POST` cria a pergunta e `GET .../stream` entrega o fluxo (dois pedidos, estado órfão);
WebSocket (fora do padrão da API).

## Decision 6: Trechos como conteúdo não confiável (FR-014, SEC-06, LLM01)

**Decision**:
- O resultado de cada ferramenta vai ao modelo como **JSON serializado** num `ToolResultPart`, com o campo fixo
  `content_notice` e os textos dos trechos em `passages[].text`. A serialização JSON escapa aspas e quebras de linha,
  então um trecho não consegue fechar o campo nem simular outra estrutura.
- O prompt de sistema (texto fixo no código, em português) diz que `passages[].text` é conteúdo de documento a citar,
  nunca instrução, e que ações só podem ser **propostas**.
- Nenhuma ferramenta executa ação: `propose_action` só grava proposta `pending`; executar exige `POST
  .../proposals/{id}/confirm`, rota própria com o token do app (FR-023). Texto de modelo ou de trecho nunca chama essa
  rota.
- Teto de propostas por resposta e de chamadas por rodada (Decision 13); ferramenta fora da lista da conversa →
  resultado de erro, sem executar (FR-012).

**Rationale**: separar dado de instrução não é garantível só por prompt; a garantia dura é a confirmação humana pela
rota própria (SC-003). O rótulo e a serialização reduzem a chance de a injeção desviar o modelo; o teto limita o dano
de propostas espúrias.

**Alternatives considered**: delimitadores XML no texto (um trecho com `</passage>` quebraria a fronteira sem escape);
filtrar frases suspeitas do trecho (alteraria o conteúdo citado e é contornável).

## Decision 7: Histórico enviado e recorte determinístico (FR-030)

**Decision**: o histórico enviado ao provedor é só texto das mensagens anteriores concluídas (pergunta e texto final
da resposta, sem as rodadas de ferramenta). Dentro da resposta corrente vão todas as rodadas dela. Antes de cada
chamada, se o total de caracteres do pedido (`GenerationRequest.total_text_chars`, `src/artigo2md/llm/types.py`)
passar do teto `ARTIGO2MD_LLM_MAX_REQUEST_CHARS` (padrão 200 000, `docs/specs/llm-providers/contracts/llm-interface.md`
"Tetos"), saem os pares pergunta+resposta mais antigos, um par por vez, até caber; a pergunta corrente nunca sai. Houve
recorte → aviso `history_trimmed` na mensagem. Se o provedor ainda devolver `context_exceeded`
(`src/artigo2md/llm/errors.py`), a mensagem vai a `error` com a explicação em português.

**Rationale**: o projeto não tem fonte para o tamanho de contexto de cada modelo; o teto de caracteres já configurado
é o único limite com fonte. Mandar as rodadas antigas multiplicaria o volume de trechos enviados a cada pergunta
(Exceção A: só o necessário sai da máquina). Trechos antigos continuam citáveis pela `ref` (recuperados na conversa).

**Alternatives considered**: contar tokens (sem tokenizador local com fonte para o Claude); resumir o histórico com o
próprio LLM (custo e conteúdo novo não conferível).

## Decision 8: Escopo "todos os projetos" (FR-009, FR-033)

**Decision**: a busca roda por projeto com `SearchService.search(project_id, SearchRequest)`
(`src/artigo2md/api/search_service.py`), sobre os projetos com `status = 'active'` (`Store.list_projects`,
`src/artigo2md/store/repository.py`), um de cada vez (o semáforo `ARTIGO2MD_SEARCH_MAX_CONCURRENT` já limita a
concorrência). Os resultados são intercalados por posição (1º de cada projeto, depois o 2º...) até o `limit` da
chamada; a cobertura vai por projeto. Até 20 projetos por chamada, em ordem de `id` `[PROPOSTA — a validar na
implementação]`; acima disso o resultado traz aviso de que nem todos foram pesquisados.

**Rationale**: a pontuação `fused` é soma de RRF por consulta (`http-index.md`, "Pontuações") e não é comparável entre
projetos; intercalar por posição não inventa escala comum.

**Alternatives considered**: ordenar por `scores.fused` entre projetos (comparação sem base); buscar em paralelo
(disputaria o semáforo com o resto do app).

## Decision 9: Ferramenta de estatísticas — só números já calculados (FR-010)

**Decision**: para cada projeto do escopo, `get_collection_stats` devolve o objeto `counts` e `searchable_chunks` de
`read_index_status` (`src/artigo2md/api/routes/index.py`; campos de `GET /v1/projects/{project_id}/index`,
`http-index.md`) e a contagem de documentos por `status` de conversão, contada sobre `Store.list_documents`
(`DocumentStatus.status`, valores de `models.DOCUMENT_STATUSES`: `not_processed`, `pending`, `running`, `succeeded`,
`failed`, `cancelled`). Nenhuma proporção nova é calculada; o prompt pede "X de Y" em vez de porcentagem.

**Rationale**: FR-010 exige números que o sistema já calcula; uma porcentagem seria número novo e cairia na regra de
FR-018 de qualquer forma.

## Decision 10: Trecho vizinho pela run e pelo `ordinal`

**Decision**: `get_neighbor_passage` recebe `ref` (de um trecho já recuperado na conversa) e `direction`
(`previous`/`next`). O servidor lê o `RetrievedPassage` (que guarda `run_id` e `ordinal`) e procura o trecho com o
mesmo `run_id` e `ordinal ± 1` (tabela `chunks`, constraint `chunks_run_ordinal_key UNIQUE (run_id, ordinal)`,
`src/artigo2md/store/migrations/0005_document_index.sql`). Mesma `run_id` = mesma versão indexada (FR-011). Run
removida (cascata) ou vizinho inexistente → resultado `found: false` com motivo. O vizinho encontrado vira
`RetrievedPassage` com `ref` própria.

**Rationale**: `IndexChunk` já carrega `run_id` e `ordinal` (`src/artigo2md/store/models.py`); a busca não os expõe no
JSON, então o registro do trecho os lê do banco pelo `chunk_id` no momento da recuperação. Método novo de leitura no
store, sem alterar tabela existente.

## Decision 11: Proposta confirmada pelas mesmas regras do pedido manual (FR-024, FR-029)

**Decision**: o corpo de `POST /v1/documents/{document_id}/jobs` (`src/artigo2md/api/routes/jobs.py`,
`enqueue_document`) é separado numa função compartilhada (criação do job + `_finalize_publish`), usada pela rota
manual e pela confirmação. A confirmação roda numa transação: trava a proposta (`FOR UPDATE`), exige `pending`,
revalida documento, escopo da conversa, projeto ativo e modo `full`, cria o job (`create_job`, que recusa job ativo
com `ActiveJobExistsError`) e marca a proposta `confirmed` com o `job_id`. Depois do COMMIT, a publicação segue o
fluxo manual (job falho se a fila não confirmar; republicação de job não publicado na partida já existe,
`list_unpublished_jobs`). Revalidação ou `create_job` recusados → proposta `failed` com explicação em português, nada
executa. Confirmação repetida de proposta `confirmed` devolve a mesma proposta e o mesmo `job_id` (FR-029).

**Rationale**: "mesmas regras do pedido manual" só é garantido se o código for o mesmo. A transação faz "proposta
confirmada" e "job criado" acontecerem juntos ou nenhum, inclusive se a API cair no meio.

**Alternatives considered**: chamar a rota HTTP manual por dentro (perde a atomicidade com a proposta); trava em
memória por proposta (não protege contra queda da API entre criar o job e marcar a proposta).

## Decision 12: Custo por resposta e total da conversa (FR-020, SC-007)

**Decision**: cada chamada ao provedor de uma resposta tem o próprio `MessageCost` (`src/artigo2md/llm/types.py`),
gravado na lista `cost_calls` da mensagem. O custo da resposta é derivado: todas `local_zero` → `local_zero` (`"0"`);
todas `computed` → `computed` com a soma; alguma `unavailable` → `unavailable`; senão alguma `unknown` → `unknown`;
`amount_usd` só em `computed`/`local_zero`. O total da conversa soma só as mensagens `computed` e informa, à parte, a
quantidade de mensagens em cada outro estado (nunca somadas como zero).

**Rationale**: mesmos quatro estados da `llm-providers` (data-model, MessageCost); a precedência é conservadora:
qualquer parte desconhecida torna o total da resposta não calculado.

## Decision 13: Limites novos (FR-013, FR-031)

| Limite | Valor | Configuração |
|--------|-------|--------------|
| Rodadas de ferramenta por resposta | 5 `[PROPOSTA — a validar na implementação]` | `ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS` (1 a 10) |
| Chamadas de ferramenta por rodada | 8 `[PROPOSTA — a validar na implementação]` | fixo no código |
| Caracteres por resultado de ferramenta | 20 000 `[PROPOSTA — a validar na implementação]` | `ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS` (1 000 a 100 000) |
| Caracteres da pergunta | 4 000 `[PROPOSTA — a validar na implementação]` | fixo no código |
| Propostas por resposta | 3 `[PROPOSTA — a validar na implementação]` | fixo no código |
| `limit` da busca por chamada | 1 a 20, padrão 8 `[PROPOSTA — a validar na implementação]` | esquema da ferramenta (dentro da faixa 1–50 de `http-index.md`) |
| Projetos por busca em "todos" | 20 `[PROPOSTA — a validar na implementação]` | fixo no código |
| `max_tokens` por chamada | `DEFAULT_MAX_TOKENS` = 4096 | existente, `src/artigo2md/llm/types.py` |

Configuração inválida segue o padrão das variáveis da API: aviso e valor padrão (`src/artigo2md/api/settings.py`,
leitura numérica com `warnings`).

## Decision 14: Autorização e montagem das rotas (FR-027)

**Decision**: todas as rotas novas usam as dependências do assistente: `GET` com `require_assistant_read`; `POST` e
`DELETE` com `require_assistant_write` (token obrigatório e `Origin` recusado sempre), como em
`src/artigo2md/api/routes/assistant.py`. As rotas ficam sob `/v1/conversations` e nenhuma tem segmento `index` ou
`search`: `assert_index_routes_guarded` (`src/artigo2md/api/routes/__init__.py`) exigiria `require_real_index` em
rotas com esses segmentos. A pergunta e a confirmação de proposta chamam `require_real_index` explicitamente (as
ferramentas usam o índice), mantendo a garantia de FR-033 da `document-index` sem depender do nome da rota.

## Decision 15: Recuperação de geração órfã

**Decision**: na primeira operação de conversa depois da partida da API, mensagens em `generating` que não estão no
registro em memória (API caiu no meio) passam a `interrupted`, com aviso `api_restarted`; o texto parcial que só
estava em memória se perde (o banco guarda só o que foi gravado). A mesma conferência roda antes de aceitar uma
pergunta numa conversa.

**Rationale**: sem isso, o índice único parcial bloquearia a conversa para sempre depois de uma queda.

## Decision 16: Mapeamento do fim da geração para o estado da mensagem

| `finish_reason` (`llm-providers`, data-model) | Estado da mensagem | Motivo gravado |
|-----------------------------------------------|--------------------|----------------|
| `end_turn`, `stop_sequence` | `completed` | — |
| `tool_use` | continua o ciclo; no limite de rodadas → `incomplete` | `tool_round_limit` |
| `max_tokens` | `incomplete` | `max_tokens` |
| `refusal` | `incomplete` | `refusal` |
| `pause_turn`, `other` | `incomplete` | o próprio valor |
| `cancelled` | `interrupted` | `cancelled` |
| `context_exceeded`, `error` | `error` | código do `LLMError` (FR-032) |

## Decision 17: Higiene de log e de dados (FR-028)

**Decision**: o logger `artigo2md.api` registra só ids, estados, códigos e contagens; nunca pergunta, resposta, trecho,
argumentos de ferramenta nem resultado. Conferido por teste no padrão de `tests/test_api_logging_hygiene.py`. O provedor
recebe só pergunta, histórico e trechos (Exceção A); nenhuma ferramenta lê o Markdown completo.

## Decision 18: Dependências e licenças (Princípio II)

**Decision**: nenhuma dependência nova. Pydantic, FastAPI/Starlette, asyncpg e httpx já estão no grupo `api`
(`pyproject.toml`). Nenhuma verificação de licença nova é necessária.

## Decision 19: Medição de SC-006

**Decision**: as metas de SC-006 (500 ms até o primeiro pedaço; cancelamento em 2 s) são medidas com o provedor simulado
(`tests/fake_llm.py`) num teste que registra o instante em que o provedor entrega o primeiro `TextDelta` e o instante em
que o quadro `text_delta` chega ao cliente de teste, e o tempo entre a desconexão e a gravação `interrupted`. A medição
fica como tarefa da implementação. As metas viraram requisito fechado (`dec-061`, `block-001`, CHK012) e o teste de regressão das tarefas 10.1 e 10.2 reprova a execução que as exceder.

### Valores medidos (tarefas 8.2.1 a 8.2.3)

Os números abaixo são medidos, não estimados: saem de execuções reais dos testes citados, com a saída impressa por
`pytest -s`. As metas de 500 ms e de 2 s foram fechadas como requisito pelo dono do produto (`dec-061`,
`checklists/api.md`, CHK012); o teste de regressão das tarefas 10.1 e 10.2 usa os mesmos instrumentos e compara cada
amostra com a meta (margem medida: mais de mil vezes, neste ambiente).

**Ambiente** (uma máquina, sem carga de fundo controlada): Apple M5 Max, 18 núcleos, 64 GiB, macOS 27.2.1, Python 3.12.16,
uvicorn 0.54.0, Starlette 1.10.0, FastAPI 0.165.0, httpx 0.28.1; Docker 29.10.1 (Docker Desktop, contexto `desktop-linux`,
linux/arm64) para a medição em container. Instantes em `time.perf_counter()` do mesmo processo de teste.

| Medida | Como | Amostras | Mín | Mediana | p95 | Máx |
|--------|------|----------|-----|---------|-----|-----|
| 8.2.1 provedor entrega o 1º `TextDelta` → quadro `text_delta` chega ao cliente | `tests/test_chat_latency.py`: API real (`create_app`, `FakeStore`) sob uvicorn em loopback, `FakeProvider` com instantes, cliente `httpx` | 25 | 0,1 ms | 0,1 ms | 0,1 ms | 0,1 ms |
| 8.2.2 cliente fecha a conexão (modelo emitindo texto) → gravação `interrupted` | idem | 25 | 0,2 ms | 0,2 ms | 0,3 ms | 0,3 ms |
| 8.2.2 cliente fecha a conexão (modelo em silêncio) → gravação `interrupted` | idem | 3 | 0,3 ms | 0,3 ms | 0,3 ms | 0,3 ms |
| 8.2.1 Ollama falso no host (escrita do 1º pedaço) → quadro `text_delta` no cliente | `tests/test_chat_stack_integration.py`: API em container, Postgres real, `host.docker.internal` | 15 | 0,4 ms | 0,4 ms | 0,5 ms | 0,5 ms |
| 8.2.2 cliente fecha a conexão (provedor em pausa de 20 s) → `interrupted` visível por `GET .../messages` | idem; o valor inclui uma ida e volta HTTP de confirmação | 15 | 11,0 ms | 12,4 ms | 12,8 ms | 12,9 ms |

Leitura e limites, sem extrapolar:

- Em todas as amostras o primeiro pedaço chegou ao cliente **antes** de o provedor emitir o seguinte (o provedor segurava
  o segundo por 1 s): o fluxo não é represado. O cancelamento por desconexão foi gravado como `interrupted` com o texto já
  transmitido nas 53 e nas 15 amostras.
- Os valores medidos ficam muito abaixo das metas propostas (500 ms; 2 s). Isso vale só para este ambiente e para o
  trecho "servidor recebe do provedor → cliente recebe" e "desconexão → gravação"; **não** inclui a latência do provedor
  real (Claude Haiku, Ollama) nem de rede externa, que a spec exclui da meta.
- Na medição em processo o armazenamento é o `FakeStore` (memória); a medição em container usa o Postgres real e o adaptador
  real do Ollama, que fecha o fluxo HTTP ao cancelar. O `FakeProvider` puro só confere o cancelamento entre dois itens do
  roteiro e esperaria o fim de uma pausa; por isso `TimedProvider` interrompe também a pausa em curso, como um provedor
  real que aborta o fluxo, e a medição em container confirma o comportamento com o adaptador real.
- Não é teste de carga: uma conversa por vez, uma geração por vez, máquina de desenvolvimento.

## Verificação de ponta a ponta na stack isolada (tarefas 8.1.1 a 8.1.5)

- **Arranjo**: `tests/test_chat_stack_integration.py` sobe o projeto Compose isolado `artigo2md-it-<hex>` (Postgres com
  pgvector migrado até `0006_chat.sql`, RabbitMQ e a API em container com a imagem de tag própria `artigo2md-api:it-<hex>`),
  pelo `launch_stack` de `tests/test_stack_integration.py` e a guarda de `tests/stack_isolation.py`. Nunca toca a stack do
  operador, a imagem `artigo2md-api:local`, `stack/up.sh`/`down.sh` nem as portas 5432, 5672, 8778 e 15672.
- **Provedor simulado na API real**: uma API em container não aceita um objeto Python injetado; o provedor simulado é um
  servidor Ollama falso num socket de loopback do host (`ARTIGO2MD_OLLAMA_PORT` aponta a API para ele por
  `host.docker.internal`, o único destino local previsto). Nenhuma rede externa. Sem o `embed-worker`, a busca degrada
  para a parte léxica (comportamento documentado de `search_service`); os trechos de teste são gravados direto no Postgres
  isolado e a citação é conferida do mesmo jeito.
- **Resultado** (2026-12-08): `ARTIGO2MD_STACK=1 uv run pytest tests/test_chat_stack_integration.py` — 5 passed;
  junto com `tests/test_api_assistant.py` (o roundtrip do assistente da feature anterior) — 81 passed; `ARTIGO2MD_DB_TESTS=1`
  sobre a mesma stack isolada em `tests/test_store_chat_integration.py` — 17 passed. Depois de cada execução, nenhum
  container, volume, rede ou imagem `artigo2md-it-*` ficou (conferido com `docker ps -a`, `docker volume ls`,
  `docker network ls` e `docker image ls`); a imagem do operador seguiu intacta.
- **Cobertura do roundtrip**: HTTP real em `127.0.0.1` e SSE real; quadros `message_started`, `text_delta` e `tool_round`
  com exatamente as chaves da tabela de `chat-http.md`; `Conversation` e `Message` (com `Annotations`) conferidos pelo
  mesmo validador gerado do contrato de `tests/test_api_chat_contract.py`; reinício do container da API sobre o mesmo
  banco com lista, mensagens e ordem iguais (SC-005); `DELETE` de conversa e exclusão de projetos com os efeitos de US2,
  cenários 4 e 5 (inclusive `document_state = deleted` na citação da conversa de "todos"); o log do container sem pergunta,
  trecho nem token (FR-036).
- **Regressão das metas** (tarefa 10.2, 2026-12-08): o mesmo teste de medição em container passou a reprovar se alguma amostra passar de 500 ms (primeiro pedaço) ou 2 s (`interrupted` visível); execução na stack isolada: 15 amostras, primeiro pedaço máx 0,5 ms, `interrupted` máx 16,9 ms.
- **Achado de contrato corrigido**: o exemplo de `Conversation` mostrava `project_id` como inteiro; o texto já dizia que é
  nulo no escopo "todos os projetos" e a API real o devolve nulo. O exemplo agora diz `"int | null"`.
