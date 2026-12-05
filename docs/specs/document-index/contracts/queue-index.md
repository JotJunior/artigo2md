# Contracts: fila de indexação e RPC de consulta (document-index)

**Feature**: `document-index` · **Plan**: [../plan.md](../plan.md)

> **Estado do contrato (tarefa 14.1.1)**: a topologia, as mensagens e o RPC deste arquivo estão **implementados**
> (`src/artigo2md/embedding/topology.py`, `src/artigo2md/embedding/contract.py`, `src/artigo2md/embedding/service.py` e
> `src/artigo2md/api/rpc.py`; conferidos por `tests/test_embedding_contract.py`, `tests/test_embedding_service.py` e
> `tests/test_api_rpc.py`). O rótulo `[PROPOSTA]` só permanece nos domínios e valores que o código adotou sem confirmação
> externa (seção "Notas da implementação"). Toda chave JSON, nome de exchange, fila e routing key em inglês; mensagens ao
> usuário em português. Política de evolução (o que muda sem `schema_version` novo e o que exige `schema_version` 2):
> contracts/http-index.md §Política de evolução do contrato.

## Topologia nova

Declarada pelo worker de embeddings e pela API, no padrão de `jobqueue/topology.py` (classic queues, verificação de
divergência com `TopologyMismatch`). Nada da topologia existente muda.

| Objeto | Tipo | Nome | Observação |
|--------|------|------|------------|
| Exchange | direct | `artigo2md.index` | Pedidos de indexação |
| Exchange | direct | `artigo2md.index.retry` | Atraso entre tentativas, como `artigo2md.retry` |
| Exchange | direct | `artigo2md.index.dead` | Mensagens mortas |
| Exchange existente | topic | `artigo2md.events` (`jobqueue/topology.py:21`) | Eventos com routing key `index.*` |
| Fila | classic | `artigo2md.index.embed` | binding `embed` em `artigo2md.index` |
| Fila | classic | `artigo2md.index.embed.retry` | binding `embed` em `artigo2md.index.retry`; DLX `artigo2md.index` / `embed`; atraso por `expiration` por mensagem (padrão de `jobqueue/slot.py:395-411`) |
| Fila | classic | `artigo2md.index.embed.dead` | binding `dead` em `artigo2md.index.dead` |
| Fila | classic | `artigo2md.index.events` | binding `index.#` em `artigo2md.events`; consumida pela API |
| Fila | classic | `artigo2md.rpc.embed_query` | RPC de vetorização da consulta |
| Fila | classic | `artigo2md.rpc.rerank` | RPC de reordenação |

A fila existente `artigo2md.events.all` tem binding `job.#` (`jobqueue/topology.py:32`): os eventos `index.*` não
chegam ao consumidor de conversão.

**Isolamento de teste no broker** (regra de projeto que implementa FR-033): os testes com banco de teste não usam a
topologia acima no broker real; usam um vhost separado ou um prefixo próprio nos nomes de exchanges e filas, para
nenhuma mensagem de teste chegar ao `embed-worker` nem ao consumidor de eventos do índice real.

## Envelope comum

Todo corpo é JSON UTF-8 com `schema_version` (inteiro, `1`) e `type`. Profundidade máxima 8 (como
`MAX_JSON_DEPTH`, `jobqueue/schema.py:42`). Chave desconhecida, versão não suportada ou valor fora do domínio
→ mensagem recusada com código estável (ver §Códigos); o texto nunca é ecoado no log.

## Mensagem `index_batch` (API → `artigo2md.index` / `embed`)

Limite do corpo: 512 KiB. Persistente (`delivery_mode=2`), publicada com confirmação e `mandatory=True` (padrão de
`api/broker.py:149-230`).

| Campo | Tipo | Regra |
|-------|------|-------|
| `schema_version` | int | `1` |
| `type` | string | `"index_batch"` |
| `run_id` | int | `index_runs.id` |
| `run_nonce` | string | Valor aleatório por run, de pelo menos 128 bits (`secrets`), gerado pela API ao abrir a run e gravado em `index_runs.run_nonce`; o worker o devolve sem alterar nos eventos |
| `batch_index` | int | `0 <= batch_index < batch_count` |
| `batch_count` | int | `>= 1` |
| `model` | object | `{"name": string, "revision": string, "dimension": int}` — o modelo que a API espera |
| `chunks` | array | 1 a 32 itens `{"ordinal": int, "text": string}`; `text` com 1 a 2000 code points |
| `attempt` | int | `>= 1`; incrementado pelo worker ao reenviar para `retry` |

O worker não abre conexão com o banco nem lê arquivos do acervo: recebe só o texto (FR-006).

## Evento `batch_embedded` (worker → `artigo2md.events`, routing key `index.batch_embedded`)

Limite: 1 MiB. Publicado com confirmação **antes** do ack da mensagem de origem (ordem de `jobqueue/slot.py:330-389`).
O `type` não tem ponto e é separado da routing key, como no contrato existente (`type="result"`, routing key
`job.result`, `jobqueue/schema.py:53-63`).

| Campo | Tipo | Regra |
|-------|------|-------|
| `schema_version` / `type` | int / string | `1` / `"batch_embedded"` |
| `run_id`, `batch_index`, `batch_count`, `attempt` | int | Iguais aos da mensagem |
| `run_nonce` | string | Igual ao da mensagem |
| `model` | object | Modelo que de fato gerou (nome, revisão, dimensão) |
| `vectors` | array | Um item por trecho: `{"ordinal": int, "embedding": string}`; `embedding` = base64 de `dimension` floats IEEE-754 de 32 bits little-endian, normalizados |
| `seconds` | number | Tempo de inferência do lote (medição da amostra, FR-025) |

A API recusa o evento se `model` diferir do vigente, se `run_nonce` não for o gravado na run, se a run não estiver
`pending` ou `running`, se faltar ou sobrar `ordinal`, se o tamanho decodificado não for `dimension × 4` bytes ou se
algum float não for finito (NaN ou infinito). Duplicata (todos os `ordinal` do lote já têm `embedding` gravado na
run) é descartada sem erro (FR-009).

**Política do consumidor** (a mesma de `api/consumer.py:1-13`): evento recusado recebe `ack` e é descartado, com
registro em português sem o corpo; só "banco indisponível" não descarta e repete a mesma mensagem depois de um recuo.
Evento com `run_nonce` diferente do gravado ou de run que não está `pending`/`running` só é descartado; um lote
recusado por conteúdo (modelo, `ordinal`, tamanho ou float inválido) marca a run `failed` com
`error_code = batch_refused`; lotes que não chegam até um prazo (`ARTIGO2MD_INDEX_BATCH_TIMEOUT`, 600 s sem receber evento da run,
mantido após a medição 12.1 (dec-083; não derivado), research.md Decision 8)
marcam a run `failed` com `error_code = batch_timeout`. Assim o índice único de run ativa não bloqueia a nova
tentativa (FR-023).

## Evento `batch_failed` (worker → `artigo2md.events`, routing key `index.batch_failed`)

Publicado quando a última tentativa falha, junto do envio para `artigo2md.index.embed.dead`.

| Campo | Tipo | Regra |
|-------|------|-------|
| `schema_version` / `type` | int / string | `1` / `"batch_failed"` |
| `run_id`, `batch_index`, `attempt` | int | |
| `run_nonce` | string | Igual ao da mensagem |
| `code` | string | Ver §Códigos |
| `message` | string | Português, até 500 caracteres, sem texto de trecho, caminho ou erro bruto (FR-040). A API **não** repassa este texto ao cliente nem a `error_message`: grava a mensagem fixa em português que ela mesma associa ao `code` |

## RPC `embed_query` (API → `artigo2md.rpc.embed_query`)

Direct Reply-To: `reply_to = "amq.rabbitmq.reply-to"`, `correlation_id` aleatório, `expiration` = timeout (3 s), não
persistente. Entrega at-most-once; sem resposta no prazo, a API não reenvia e degrada (FR-017)
(fonte do mecanismo: https://www.rabbitmq.com/docs/direct-reply-to, research.md Decision 2).

- Pedido: `{"schema_version": 1, "type": "embed_query", "model": {...}, "query": string}` (1 a 1000 caracteres).
- Resposta: `{"schema_version": 1, "type": "embed_query_result", "model": {...}, "embedding": string}` (mesmo formato
  base64) ou `{"schema_version": 1, "type": "rpc_error", "code": string, "message": string}`.

## RPC `rerank` (API → `artigo2md.rpc.rerank`)

Mesmo mecanismo, timeout 3 s.

- Pedido: `{"schema_version": 1, "type": "rerank", "model": {"name", "revision"}, "query": string, "passages":
  [{"id": int, "text": string}]}` com 1 a 50 passagens de até 2000 code points; `id` = `chunks.id`; `model` = o
  reordenador que a API espera (`ARTIGO2MD_RERANKER_MODEL`/`ARTIGO2MD_RERANKER_REVISION`, contracts/http-index.md
  §Configuração). Reordenador carregado diferente → `rpc_error` com `model_mismatch`, como no `embed_query`.
- Resposta: `{"schema_version": 1, "type": "rerank_result", "model": {"name", "revision"}, "scores": [{"id": int,
  "score": number}]}` com exatamente os `id` pedidos, ou `rpc_error`.

## Limites e validação do RPC

- **Tamanho do corpo**: pedido até 512 KiB (mesmo limite de `index_batch`; o pior caso do `rerank` é 50 × 2000 code
  points × até 4 bytes UTF-8 = 400 000 bytes, mais a consulta de até 1000 caracteres e o envelope); resposta até
  1 MiB (mesmo teto dos eventos, `jobqueue/schema.py:44`). Corpo acima do limite → recusado sem ler o JSON.
- **O worker revalida** antes de qualquer inferência os limites deste contrato (consulta de 1 a 1000 caracteres; 1 a
  50 passagens; até 2000 code points por passagem; profundidade 8); fora deles → `rpc_error` com `invalid_message`.
- **A API valida cada resposta** (`api/rpc.py`):
  1. `correlation_id` igual ao do pedido em espera; resposta tardia (depois do timeout) ou sem pedido em espera é
     descartada;
  2. `type` igual ao esperado (`embed_query_result`, `rerank_result` ou `rpc_error`);
  3. `model` (nome e revisão) igual ao vigente;
  4. `embed_query_result`: vetor decodificado com exatamente `dimension × 4` bytes e todos os floats finitos (a mesma
     checagem de finitude vale para os vetores de `batch_embedded`);
  5. `rerank_result`: conjunto de `id` igual ao enviado e todas as pontuações finitas.
- Resposta inválida em qualquer ponto = parte `unavailable` (degradação de FR-017), nunca 500. O texto livre do
  worker (`rpc_error.message`, `batch_failed.message`) nunca chega ao cliente nem a `error_message`: a API traduz o
  `code` para mensagens fixas em português dela.

## Códigos (`code`)

| Código | Quando | Tentar de novo? |
|--------|--------|-----------------|
| `invalid_message` | Corpo fora do contrato | não (vai direto para `dead`) |
| `unsupported_schema_version` | `schema_version` desconhecida | não |
| `model_mismatch` | Modelo pedido não é o carregado | não |
| `model_unavailable` | Pesos ausentes no cache local | não |
| `low_memory` | Portão de memória abaixo do mínimo (FR-043) | nack com requeue, sem contar tentativa (padrão de `jobqueue/memory.py:84-121`) |
| `inference_failed` | Erro do modelo | sim, até 3 tentativas com 30 s |
| `batch_refused` | Gravado pela API em `index_runs.error_code`: lote recusado por conteúdo (§Evento `batch_embedded`) | não; nova tentativa só por pedido (FR-023) |
| `batch_timeout` | Gravado pela API: lotes que não chegaram no prazo (`ARTIGO2MD_INDEX_BATCH_TIMEOUT`, proposta de 600 s, configurável) | não; nova tentativa só por pedido (FR-023) |
| `worker_crashed` | O processo filho morreu com a entrega em andamento (falta de memória no MPS, falha de segmentação); código existente no contrato da conversão (`jobqueue/schema.py:73`, passageiro) | sim, conta como tentativa falha; vai à fila `retry` e, no mesmo limite de 3 tentativas, a `dead` com `batch_failed` |

## Prioridade dentro do worker

Um único processo filho atende `embed`, `embed_query` e `rerank` com `prefetch=1` em cada; entre um lote e outro,
atende primeiro as filas RPC. A espera máxima de uma consulta é a duração de um lote de 32 trechos, medida na
tarefa de SC-003.

**Morte do processo filho**: a entrega de `index_batch` em andamento conta como tentativa falha com `worker_crashed`
(nova tentativa pela fila `retry`, `dead` ao fim do limite). Uma entrega que chega com a flag AMQP `redelivered`
ligada é tratada como sinal de queda anterior e também conta como tentativa. Um pedido RPC em andamento quando o filho
morre é descartado (nunca recolocado na fila): a API não recebe resposta no prazo e degrada (FR-017).

## Notas da implementação (tarefas 6.1 a 6.4, onda-014)

Divergências e propostas novas, todas rotuladas `[PROPOSTA — a validar na implementação]`; nenhum nome de exchange, fila
ou routing key divergiu do código existente (a tabela "Topologia nova" é igual a `embedding/topology.py`, conferida por
teste).

- **Validação** (`embedding/contract.py`): toda chave desconhecida é recusada; `NaN`, `Infinity` e chave repetida
  são recusados na leitura do JSON; o motivo nunca cita valor nem nome de campo desconhecido. Domínios que o contrato
  não fixava: `run_nonce` de 22 a 128 caracteres `[A-Za-z0-9_-]`; `dimension` de 1 a 4096; `ordinal` de 0 a 2^31-1,
  único dentro do lote; `id` de passagem de 0 a 2^63-1, único; texto sem substituto isolado (`\ud800`).
- **Códigos por mensagem**: `batch_failed` aceita `invalid_message`, `unsupported_schema_version`, `model_mismatch`,
  `model_unavailable`, `inference_failed` e `worker_crashed` (os dois códigos da API e `low_memory` nunca saem do worker
  assim); `rpc_error` aceita os cinco primeiros (a morte do filho não responde: o pedido é descartado).
- **`batch_failed` sem atribuição**: corpo que não valida e não traz `run_id` e `run_nonce` válidos vai só para `dead`,
  sem evento (não há a quem atribuir).
- **Resposta de RPC**: vai ao exchange padrão com a routing key igual ao `reply_to`, `correlation_id` do pedido e
  `delivery_mode = 1`; solicitante ausente (não roteável) é descartado sem erro. Pedido de RPC com `redelivered`, sem
  `reply_to` ou sem `correlation_id` é descartado com `ack`.
- **`redelivered` e `low_memory`**: a reentrega causada pelo próprio `nack` por falta de memória não conta tentativa
  (o serviço lembra do que devolveu); a de outra origem conta como `worker_crashed`.
- **Padrão de memória do worker novo**: `DEFAULT_MIN_FREE_MEMORY_MB = 3238` (MB), **medido na tarefa 12.1**: pico do
  filho com os dois modelos = 3083 MB × margem 1,05, arredondado para cima (`embed-worker-ram-measurement.md`, seção
  "Derivação"); `--min-free-memory` segue configurável (`0` desliga o portão). O portão só é consultado quando o filho
  precisa ser (re)carregado. Tentativas 3 e atraso 30 s ficam definidos em `embedding/settings.py`.
- **Escopo de teste no broker** (FR-033): `scoped_test_topology(token)` renomeia todos os objetos para
  `artigo2md.test.<token>.<resto>`, inclusive o exchange de eventos; opção `artigo2md embed-worker --test-scope` **implementada** (`tests/test_embedding_topology.py`, `tests/test_embedding_cli.py`).
