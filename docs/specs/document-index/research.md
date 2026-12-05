# Research: document-index (Phase 0 do plan)

**Feature**: `document-index` · **Spec**: [spec.md](./spec.md) · **Etapa**: plan, Phase 0 (onda-004 e onda-005, 2026-12-04)

> **Estado deste documento**: Phase 0 concluído. As duas decisões da **classe estrutural** (eixos `arquitetura` e
> `stack-frameworks`) foram respondidas pelo operador (block-006 e block-007, respondidos em 2026-12-04; Decisões
> dec-025 e dec-026 com o consentimento registrado) e estão marcadas RESOLVIDAS abaixo, sem reabrir as perguntas. As
> Decisions 4 a 8 foram acrescentadas na onda-005 (licenças transitivas, acesso ao tipo `vector`, busca textual, forma
> do worker e valores operacionais propostos). Não há NEEDS CLARIFICATION restante.
>
> **Regra de veracidade (Princípio V)**: todo nome de modelo, licença, dimensão, limite de tokens, tag de imagem e
> versão abaixo vem da página citada. "NÃO DECLARADO" significa que a página lida não traz o dado; nada foi completado
> de memória. Rede a partir do shell está bloqueada pelo guarda desta execução; as páginas foram lidas por WebFetch.

## Contexto já fixado pelo projeto (não é decisão nova)

- Python em `src/artigo2md`; Postgres e RabbitMQ na `stack/` em containers, portas só em `127.0.0.1`
  (fonte: `stack/compose.yaml`, cabeçalho e linhas 10-40); worker nativo da fila em `jobqueue/` (pika); API em `api/`;
  store com migrações em `store/migrations/` (fonte: `CLAUDE.md` do projeto).
- Imagem atual do banco: `postgres:18-trixie`, volume `pgdata:/var/lib/postgresql` (fonte: `stack/compose.yaml:11,19`).
- A imagem da API em container instala só o grupo `api` (`fastapi`, `uvicorn`, `asyncpg>=0.32.0,<0.33`,
  `pika==1.5.0`, `httpx`), sem Docling nem motores (fonte: `pyproject.toml`, `[dependency-groups] api`).
- `torch` 2.14.1 (Python <3.11) / 2.15.0 (Python >=3.11), `transformers` 5.20.2 (Python <3.11) / 5.23.0 (Python
  >=3.11), `tokenizers 0.23.3`, `huggingface-hub 1.33.0` e `onnxruntime` 1.23.2 (Python <3.11) / 1.32.0 (Python
  >=3.11) já estão no `uv.lock` (trazidos pelo Docling; o lock tem uma entrada por faixa de Python, conforme os
  `resolution-markers`); `sentence-transformers` e `pgvector` (pacote Python) **não** estão
  (fonte: `uv.lock`, consulta por `name = "..."` em 2026-12-04).
- Os workers não acessam o banco; a gravação é da API (fonte: `docs/briefing.md`, linha 90; spec FR-006).

## Interfaces existentes extraídas do código (insumo do Phase 1)

Extraído do código em 2026-12-04 (caminhos relativos à raiz do repositório; linhas da árvore atual). Serve de base para
o Phase 1: contratos existentes só entram no plano a partir destas fontes.

- **Store**: driver `asyncpg`, pool `min_size=1, max_size=5` montado por argumentos, nunca DSN
  (`src/artigo2md/store/repository.py:956-986`). Configuração por `ARTIGO2MD_POSTGRES_HOST/PORT`, `POSTGRES_USER/PASSWORD/DB`,
  host restrito a loopback ou `postgres` (`store/config.py:18-28,54-130`).
- **Migrador**: arquivos `^(\d{4})_([a-z0-9_]+)\.sql$`, versões contíguas, tabela `schema_migrations(version, name,
  checksum, applied_at)` com checagem de checksum antes de aplicar, `pg_try_advisory_lock`, cada migração numa transação,
  só para frente (`store/migrator.py:36-52,80-168`). A API migra ao abrir o store (`api/deps.py:49-58`). Logo, a migração
  `0005` com `CREATE EXTENSION vector` roda na API: se a imagem não tiver a extensão, ela falha dentro da transação e
  nada fica aplicado pela metade (FR-037).
- **Tabelas relevantes**: `projects.status` `'active'|'archived'`; `documents(id, project_id, source_id, path)` com
  `UNIQUE(project_id, path)`; `jobs` com um só job `pending|running` por documento; `job_results(job_id PK, markdown_path,
  engine, ..., page_map_status NULL|'present'|'unavailable')`; `job_page_maps(job_id, format_version=1, page_count,
  entries jsonb {start,end,pages,kind,source}, unlocated_pages int[])`, linha só quando `present`;
  `history_events(..., event_type CHECK, message)` só-acréscimo por gatilho; FKs `ON DELETE CASCADE`
  (`store/migrations/0001_initial.sql:6,11-298`, `0002_project_api.sql`, `0003_page_maps.sql:13-36`).
- **Resultado vigente**: não há coluna; é o job `succeeded` mais recente do documento com resultado, por
  `requested_at DESC, id DESC LIMIT 1` (`store/repository.py:532-581`, `DocumentStatus.last_result`). Arquivar projeto
  cancela jobs abertos (`repository.py:409-433`) e o consumidor descarta eventos de projeto arquivado
  (`api/consumer.py:222-225`).
- **Fila de conversão**: exchanges `artigo2md.jobs` (direct), `artigo2md.retry` (direct), `artigo2md.dead` (direct),
  `artigo2md.events` (topic); filas `artigo2md.jobs.convert`, `artigo2md.jobs.retry` (DLX para `artigo2md.jobs`/`convert`),
  `artigo2md.jobs.dead`, `artigo2md.events.all`; atraso por `expiration` por mensagem (`jobqueue/topology.py:17-81`,
  `jobqueue/slot.py:395-411`). Mensagens `schema_version=1`, corpo de job até 16 KiB, eventos até 1 MiB; evento de
  resultado carrega `markdown_path, engine, report, page_map?` (`jobqueue/schema.py:37-44,205-284`). `schema.py` é só
  stdlib e importável pela API.
- **Worker de conversão**: processo principal + filhos `spawn` por slot, `prefetch=1`; ordem validar → portão de memória
  → converter → gravar atômico → publicar com confirmação → ack (`jobqueue/slot.py:330-389`). Proteção de RAM por
  `MemoryGate` com `psutil`, reserva `min_free`, rechecagem a cada 10 s, nack com requeue
  (`jobqueue/memory.py:18,84-121`). `DEFAULT_WORKERS=4`, `DEFAULT_MIN_FREE_MEMORY_MB=4822` (`jobqueue/settings.py:28-38`);
  medição: pico de 4018 MB por conversor num Mac arm64 de 64 GiB (`docs/specs/conversion-queue/ram-measurement.md`).
  O worker de embeddings tem de conviver com esse orçamento (FR-043) e precisa de medição própria.
- **API**: rotas de negócio sob `/v1` (`api/routes/__init__.py:10-26`), `/health` fora; envelope de erro
  `{"error": {"code", "message"}}` (`api/errors.py`); publicador pika com `confirm_delivery` e `mandatory=True` numa thread
  própria (`api/broker.py:149-230`); consumidor de `artigo2md.events.all` com prefetch 16 e ack só após tratar
  (`api/broker.py:264-400`, `api/consumer.py`); eventos ao vivo SSE em `GET /v1/projects/{id}/events` (`api/live.py`).
  Sem autenticação em `/v1`, exceto rotas do assistente (Bearer `ARTIGO2MD_API_APP_TOKEN`); `HostGuard`/`OriginGuard`
  (`api/security.py`).
- **Testes**: `tests/fake_amqp.py` (broker em memória com expiração e DLX), `tests/fake_store.py` (com teste de paridade),
  `tests/network_guard.py`; testes de banco atrás de `ARTIGO2MD_DB_TESTS=1` com banco temporário `artigo2md_test_<hex>`
  (`tests/conftest.py:103-140`), da stack atrás de `ARTIGO2MD_STACK`. Isolamento de import da API por subprocesso e
  varredura estática (`tests/test_api_isolation.py:13-134`, lista `CONVERSION_PACKAGES` já com torch e transformers).
  O padrão do banco temporário marcado é o ponto de partida do índice de teste isolado (FR-033).

## Decision 1 — Imagem do Postgres com a extensão de vetores (FR-037) — RESOLVIDA (operacional, dec-019)

**Decision**: `pgvector/pgvector:0.8.7-pg18-trixie`.

**Rationale**:
- Mesma versão maior (18) e mesma distribuição (trixie) da imagem atual `postgres:18-trixie`: o volume `pgdata` não
  precisa de `pg_upgrade`, o que é a condição para SC-010 (dados preservados).
- O Dockerfile oficial do pgvector constrói a imagem sobre a oficial do Postgres: `ARG PG_MAJOR=19`,
  `ARG DEBIAN_CODENAME=trixie`, `FROM postgres:$PG_MAJOR-$DEBIAN_CODENAME`, `ADD https://github.com/pgvector/pgvector.git#v0.8.7`
  (fonte: https://github.com/pgvector/pgvector/blob/master/Dockerfile). O padrão por omissão do arquivo é a 19; a tag
  `pg18` é a mesma receita com `PG_MAJOR=18` — **a confirmar na implementação** com `docker image inspect` (base e digest).
- Tags com `pg18` publicadas no Docker Hub (página 1 de 9, "Last pushed 22 days", publicador `ankane`):
  `0.8.7-pg18-trixie`, `pg18-trixie`, `0.8.7-pg18-bookworm`, `0.8.7-pg18`, `pg18-bookworm`, `pg18`
  (fonte: https://hub.docker.com/r/pgvector/pgvector/tags). A tag com a versão da extensão (`0.8.7-`) é a escolhida para
  a stack não mudar de versão sozinha.
- Versão corrente da extensão no README: `git clone --branch v0.8.7`; "supports Postgres 13+"
  (fonte: https://github.com/pgvector/pgvector).
- Habilitação: `CREATE EXTENSION vector;` ("do this once in each database") — vai para uma migração nova `0005_*`,
  sem tocar em `0001`-`0004` (FR-042) (fonte: README do pgvector).
- Limites de índice (HNSW e IVFFlat): `vector` até 2.000 dimensões, `halfvec` até 4.000; operador de distância de
  cosseno `<=>` (fonte: README do pgvector). Todos os modelos candidatos da Decision 3 ficam abaixo de 2.000.

**Confirmação na implementação (tarefa 3.1, onda-009, 2026-12-04)**: `docker pull pgvector/pgvector:0.8.7-pg18-trixie`
terminou com `Digest: sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa`. `docker image inspect`
(arm64, linux): `RepoDigests = ["pgvector/pgvector@sha256:ab49524d18df7200b74ac9a475e1db6297fc1eb57da4c214c63d10ecc4b754fa"]`,
`Env` com `PG_MAJOR=18`, `PG_VERSION=18.7-1.pgdg13+2`, `PGDATA=/var/lib/postgresql/18/docker`, `Volumes =
{"/var/lib/postgresql": {}}`, `Entrypoint = ["docker-entrypoint.sh"]`, `Cmd = ["postgres"]`, sem `Labels`. A imagem
atual `postgres:18-trixie` (digest local `sha256:64c8b0d31e4ab6ea665e8426ea406a94bf52de3c05b3a4a8bf713704eefa9328`)
tem `PG_MAJOR=18`, `PG_VERSION=18.7-1.pgdg13+5`, o mesmo `PGDATA` e o mesmo `Volumes`: mesma versão maior, mesmo
caminho de dados, sem `pg_upgrade`. Limite da confirmação: a distribuição `trixie` vem do nome da tag e do sufixo
`pgdg13` do `PG_VERSION` (inferência, `pgdg13` = Debian 13); a versão da extensão `0.8.7` vem da tag; nenhuma das
duas foi lida de dentro da imagem, porque isso exige um container, vetado nesta onda (ver pendência 3.1.7).

**Confirmação de dentro do container (tarefa 3.1.7, onda-010, 2026-12-04)**: stack isolada do worktree (projeto Compose
`artigo2md-document-index`, volume `artigo2md-document-index_pgdata`, porta `127.0.0.1:55432`; só o serviço `postgres`).
Saídas literais: `/etc/os-release` → `PRETTY_NAME="Debian GNU/Linux 13 (trixie)"`; `select version()` →
`PostgreSQL 18.7 (Debian 18.7-1.pgdg13+2) on aarch64-unknown-linux-gnu`; `pg_available_extensions` → `vector|0.8.7`.
O teste `tests/test_pgvector_image.py` (`ARTIGO2MD_STACK=1`) cria o banco `artigo2md_test_<hex>`, executa `CREATE EXTENSION
IF NOT EXISTS vector` duas vezes (idempotente), confere `extversion` e a versão maior contra o `compose.yaml` e o
operador `<=>` (distância 0 para vetores iguais, 1 para ortogonais), e apaga o banco. A inferência de `trixie` e da
versão `0.8.7` deixa de ser inferência.

**Licença (Princípio II)**: o arquivo `LICENSE` do pgvector começa por "Portions Copyright (c) 1996-2026, PostgreSQL
Global Development Group" e concede "Permission to use, copy, modify, and distribute this software and its
documentation for any purpose, without fee, and without a written agreement", com isenção de garantia da University of
California (fonte: https://github.com/pgvector/pgvector/blob/master/LICENSE). A API do GitHub não reconhece um SPDX
(`spdx_id: "NOASSERTION"`, `name: "Other"`; fonte: https://api.github.com/repos/pgvector/pgvector/license). Enquadramento:
texto permissivo, sem cláusula de copyleft ("outra licença sem cláusula de copyleft", Princípio II); o serviço entregue
pela imagem é o Postgres (licença PostgreSQL) com a extensão; o sistema base Debian é informação, não decide.
Observação: a imagem `pgvector/pgvector` é publicada pelo autor do pgvector, não é "Docker Official Image".

**Alternatives considered**:
- `pgvector/pgvector:pg19-trixie`: troca a versão maior do banco e exige `pg_upgrade` do volume — risco de perda de
  dados fora do escopo (rejeitada).
- Imagem própria `FROM postgres:18-trixie` compilando o pgvector: mais controle, mas acrescenta build local de imagem à
  stack e manutenção da receita (rejeitada por custo; reabrir se a tag oficial deixar de ser publicada).

**Busca filtrada por projeto e modelo com HNSW (tarefa 4.2, 2026-12-04)** — fontes e execução:
- README do pgvector v0.8.7 (https://raw.githubusercontent.com/pgvector/pgvector/v0.8.7/README.md, lido via agente
  `web-fetch`): "With approximate indexes, filtering is applied *after* the index is scanned."; "If a condition
  matches 10% of rows, with HNSW and the default `hnsw.ef_search` of 40, only 4 rows will match on average."; "For
  more rows, enable iterative index scans, which will automatically scan more of the index when needed."; "Starting
  with 0.8.0, you can enable iterative index scans, which will automatically scan more of the index until enough
  results are found (or it reaches `hnsw.max_scan_tuples`...)"; ajustes: `SET hnsw.iterative_scan = strict_order;`
  ("Strict ensures results are in the exact order by distance") e `relaxed_order` ("Relaxed allows results to be
  slightly out of order by distance, but provides better recall"); `hnsw.max_scan_tuples` "(20,000 by default)".
  Alternativas listadas para o filtro: índice na coluna filtrada, índice multicoluna, índice parcial ("If filtering by
  only a few distinct values") e particionamento ("If filtering by many different values"). O README não lista os
  valores aceitos do ajuste nem `off`; o servidor 18.7 com a extensão 0.8.7 respondeu `Available values: off,
  relaxed_order, strict_order.` ao valor inválido (execução).
- Execução (banco temporário, 5.030 vetores de 768 dimensões aleatórios com semente fixa, projeto grande com 5.000 e
  pequeno com 30; índice HNSW `vector_cosine_ops`; `enable_seqscan = off` para forçar o índice): consulta do projeto
  pequeno com `LIMIT 10` e `LIMIT 50` sem varredura iterativa devolveu **2** linhas; com `strict_order`, 10 e 28 (de
  30); com `relaxed_order`, **30**. Sem o índice HNSW (plano de índice B-tree em `(project_id, model_id)`) o resultado é
  exato, mas é outro plano. Nenhuma linha de outro projeto apareceu em nenhum caso (o `WHERE` é aplicado sempre).
  Teste: tests/test_index_vector_filter_integration.py.
- Conclusão: o filtro `WHERE project_id = $ AND embedding_model_id = $` garante o isolamento (FR-001) com HNSW simples;
  a **completude** dos candidatos de um projeto pequeno ao lado de um grande exige a varredura iterativa, que não é
  padrão. Decisão (Decisão operacional dec-050, onda-011): índice HNSW único sobre `embedding
  vector_cosine_ops` + índice `(project_id, document_id)` + consulta vetorial dentro de uma transação com `SET LOCAL
  hnsw.iterative_scan = relaxed_order` e `ORDER BY` externo por distância sobre os candidatos. Rejeitados: índice
  parcial por projeto (o número de projetos é aberto) e particionamento por projeto (complexidade de migração sem
  medição que a justifique); `strict_order` ficou de fora porque devolveu 28 de 30 no mesmo cenário. A medição de custo
  (SC-003) segue na tarefa 12.5.

## Decision 2 — Forma de execução dos embeddings e da reordenação — RESOLVIDA (estrutural, eixo `arquitetura`; block-006, dec-025)

**Decision (escolha do operador, opção A)**: worker nativo novo de embeddings no macOS com GPU Apple (MPS) e fila
própria de indexação; a API pede ao mesmo worker a vetorização da consulta e a reordenação por RPC no RabbitMQ (Direct
Reply-To, com timeout); sem resposta, degradação explícita para palavra exata (FR-017). A imagem da API continua sem
torch. O registro abaixo é o material apresentado ao operador, mantido como histórico.

**Pergunta ao operador**: onde rodam (a) a geração dos embeddings dos trechos na indexação, (b) a vetorização da
consulta na busca e (c) o modelo de reordenação?

Fatos que pesam:
- O backend MPS do PyTorch é para "macOS devices with Metal programming framework" e o exemplo exige macOS 15.0+
  (fonte: https://docs.pytorch.org/docs/2.15/notes/mps.html). Um container Linux não roda macOS: a aceleração da GPU
  Apple só existe num processo nativo.
- A API roda em container com dependências mínimas (grupo `api`, sem torch) e FR-042 proíbe a API de importar
  bibliotecas pesadas de embeddings quando a geração for feita por processo separado.
- RabbitMQ Direct Reply-To: RPC sem fila de resposta, entrega "at-most-once", o solicitante reenvia após timeout; mesmo
  canal para consumir e publicar; respostas se perdem se o solicitante desconectar
  (fonte: https://www.rabbitmq.com/docs/direct-reply-to).

| Opção | Descrição | Prós | Contras |
|-------|-----------|------|---------|
| **A (recomendada)** | Worker nativo novo de embeddings no macOS, no mesmo padrão do `artigo2md worker` (processo principal leve + filho `spawn` com o modelo), consumindo uma fila própria de indexação (at-least-once, tentativas limitadas, atraso, fila de mortas). Para a busca, a API pede ao mesmo worker a vetorização da consulta e a reordenação por RPC (Direct Reply-To, com timeout; sem resposta → degradação explícita de FR-017). | GPU Apple (MPS) nos dois usos; um só lugar com os modelos em RAM; imagem da API inalterada (FR-042); reusa padrões do `jobqueue/` | A busca por sentido e a reordenação dependem do worker estar no ar (degrada para palavra exata, FR-017); latência do RPC soma na busca (SC-003 medido no plan) |
| B | Novo container com o modelo (CPU), atendendo indexação e consulta | Sobe junto com a stack; independe do worker nativo | Sem MPS (container Linux); indexação mais lenta; imagem pesada com torch; mais um serviço na stack |
| C | Indexação no worker nativo (MPS) + consulta e reordenação dentro da API (CPU) | Busca independe do worker | API passa a carregar torch e os modelos (imagem e RAM maiores, contraria a intenção de FR-042); dois carregamentos do mesmo modelo; risco de vetor de consulta numericamente diferente (CPU × MPS) |

**Recomendação do agente**: A. Fontes: PyTorch MPS notes, RabbitMQ Direct Reply-To, `pyproject.toml` (grupo `api`),
spec FR-006/FR-017/FR-042/FR-043.

## Decision 3 — Modelo de embeddings, modelo de reordenação e biblioteca de inferência — RESOLVIDA (estrutural, eixo `stack-frameworks`; block-007, dec-026)

**Decision (escolha do operador, opção E-GTE)**: embeddings `Alibaba-NLP/gte-multilingual-base` e reordenação
`Alibaba-NLP/gte-multilingual-reranker-base`, com a biblioteca `sentence-transformers`. A qualidade em português e
inglês é medida na amostra (SC-001), não presumida. O registro abaixo é o material apresentado ao operador, mantido
como histórico; os dados de uso confirmados na onda-005 estão na Decision 7.

### Modelos de embeddings (cartões oficiais no Hugging Face, lidos em 2026-12-04)

| Modelo | Licença | Dimensão | Máx. tokens | Idiomas (texto do cartão) | Prefixo | Tamanho | Fonte |
|--------|---------|----------|-------------|---------------------------|---------|---------|-------|
| `BAAI/bge-m3` | mit | 1024 | 8192 (`sentence_bert_config.json`: `max_seq_length: 8192`) | "more than 100 working languages" | não ("no longer requires adding instructions to the queries") | `pytorch_model.bin` 2.27 GB | https://huggingface.co/BAAI/bge-m3 |
| `Alibaba-NLP/gte-multilingual-base` | apache-2.0 | 768 (elástica 128-768) | 8192 | "Supports over 70 languages" | não declarado nos exemplos | "Model Size: 305M" | https://huggingface.co/Alibaba-NLP/gte-multilingual-base |
| `intfloat/multilingual-e5-base` | mit | 768 | 512 ("truncated to at most 512 tokens") | "100 languages from xlm-roberta" | sim, `query: ` / `passage: ` | NÃO DECLARADO | https://huggingface.co/intfloat/multilingual-e5-base |
| `intfloat/multilingual-e5-large` | mit | 1024 | 512 | "100 languages from xlm-roberta" | sim | NÃO DECLARADO | https://huggingface.co/intfloat/multilingual-e5-large |
| `intfloat/multilingual-e5-small` | mit (tag `license:mit`) | 384 (`config.json`: `hidden_size: 384`) | 512 (`sentence_bert_config.json`) | tags `multilingual`, `pt` | NÃO DECLARADO (cartão não lido) | NÃO DECLARADO | https://huggingface.co/api/models/intfloat/multilingual-e5-small; `.../raw/main/config.json` |
| `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` | apache-2.0 | 384 | 128 | tag "50 languages" | não declarado | "0.1B params" | https://huggingface.co/sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2 |
| `intfloat/multilingual-e5-large-instruct` | mit | 1024 | 512 | "100 languages from xlm-roberta" | consulta com instrução `Instruct: ...\nQuery: ...` | NÃO DECLARADO | https://huggingface.co/intfloat/multilingual-e5-large-instruct |

Observações: nenhum cartão, exceto as tags do `multilingual-e5-small`, nomeia o português; a qualidade em português e
inglês (FR-019, SC-001) **tem de ser medida** no conjunto de referência da amostra, não presumida. O `gte-multilingual-base`
dispensa `trust_remote_code` com `transformers>=5.18.0` ("works natively ... without trust_remote_code=True"); o lock já
tem `transformers` 5.20.2 (Python <3.11) e 5.23.0 (Python >=3.11), as duas acima do piso. Limite de 128 tokens do MiniLM obrigaria a dividir quase toda página em subtrechos (FR-003).

### Modelos de reordenação (cross-encoder)

| Modelo | Licença | Contexto | Idiomas | Tamanho | Fonte |
|--------|---------|----------|---------|---------|-------|
| `BAAI/bge-reranker-v2-m3` | apache-2.0 | não declarado como limite (exemplo usa `max_length=512`; `config.json`: `max_position_embeddings: 8194`) | "Multilingual" | 0.6B | https://huggingface.co/BAAI/bge-reranker-v2-m3 |
| `Alibaba-NLP/gte-multilingual-reranker-base` | apache-2.0 | "Max Input Tokens: 8192" | "over 70 languages" | 306M | https://huggingface.co/Alibaba-NLP/gte-multilingual-reranker-base |
| `cross-encoder/mmarco-mMiniLMv2-L12-H384-v1` | apache-2.0 | NÃO DECLARADO | "translated to 14 languages" (lista não dada) | 0.1B | https://huggingface.co/cross-encoder/mmarco-mMiniLMv2-L12-H384-v1 |
| `jinaai/jina-reranker-v2-base-multilingual` | **cc-by-nc-4.0** ("research and evaluation purposes") | 1024 | multilingual | 278M | https://huggingface.co/jinaai/jina-reranker-v2-base-multilingual |
| `BAAI/bge-reranker-base` | mit | NÃO DECLARADO | "Chinese and English" | 0.3B | https://huggingface.co/BAAI/bge-reranker-base |

Rejeitados de saída: `jina-reranker-v2-base-multilingual` (CC-BY-NC-4.0 proíbe uso comercial — não é permissiva,
Princípio II, FR-039) e `bge-reranker-base` (só chinês e inglês; FR-019 exige português).

### Biblioteca de inferência

- `sentence-transformers`: "Apache-2.0" (GitHub e PyPI "License expression: Apache-2.0"); versão 6.3.0 (PyPI, Nov 11,
  2026); "Requires-Python >=3.10"; recomenda "Python 3.10+, PyTorch 2.2+, and transformers v5.0+"; `CrossEncoder`
  documentado (fontes: https://github.com/UKPLab/sentence-transformers, https://pypi.org/project/sentence-transformers/).
  O uso de `device="mps"` não é citado nessas páginas; o backend MPS é do PyTorch (Decision 2).
- `pgvector` (Python): "MIT License" (fonte: https://api.github.com/repos/pgvector/pgvector-python/license); suporta
  asyncpg com `from pgvector.asyncpg import register_vector` / `await register_vector(conn)`
  (fonte: https://github.com/pgvector/pgvector-python). Versão no PyPI: NÃO LIDA (a página devolveu desafio de cliente).
  Alternativa sem dependência nova: passar o vetor como texto `'[...]'` com cast `::vector` no SQL parametrizado.
- Árvore transitiva e licenças: conferidas na onda-005 (Decision 4). Versão do pacote `pgvector` lida pela API JSON do
  PyPI e decisão de não adotá-lo: Decision 5.

### Combinações apresentadas ao operador

| Opção | Embeddings | Reordenação | Pesos (fato da fonte) | Comentário |
|-------|-----------|-------------|-----------------------|------------|
| **E-GTE (recomendada)** | `gte-multilingual-base` (768, 8192 tokens, Apache-2.0) | `gte-multilingual-reranker-base` (8192 tokens, Apache-2.0) | 305M + 306M | Mesma família; contexto de 8192 cobre uma página inteira (menos subtrechos); sem prefixo; leve; `transformers>=5.18.0` já satisfeito pelo lock |
| E-BGE | `bge-m3` (1024, 8192, MIT) | `bge-reranker-v2-m3` (Apache-2.0) | 2.27 GB (arquivo) + 0.6B | Mais pesado em RAM e disco; disputa memória com o Docling (FR-043) |
| E-E5 | `multilingual-e5-base` (768, 512, MIT) | `mmarco-mMiniLMv2-L12-H384-v1` (Apache-2.0) | NÃO DECLARADO + 0.1B | Exige prefixos `query:`/`passage:`; 512 tokens obriga a dividir páginas longas |
| E-SMALL | `multilingual-e5-small` (384, 512, MIT) | `mmarco-mMiniLMv2-L12-H384-v1` | NÃO DECLARADO + 0.1B | Mais leve; qualidade a medir |

Em todas: biblioteca `sentence-transformers` (Apache-2.0) sobre o `torch` já presente; a escolha definitiva é validada
pela amostra (SC-001 calibrado) e o modelo registrado por vetor (FR-008) permite trocar depois sob a trava (FR-027).

**Recomendação do agente**: E-GTE, pelos fatos citados (licença Apache-2.0 nos dois, contexto de 8192 tokens, menor
peso declarado, sem prefixo). Não há, nas fontes lidas, comparação de qualidade em português entre os candidatos:
a recomendação não afirma superioridade de qualidade.

## Decision 4 — Árvore transitiva nova do `sentence-transformers` e licenças (Princípio II) — RESOLVIDA (onda-005)

Fontes lidas em 2026-12-04 por WebFetch (JSON oficial do PyPI). Pacotes já presentes no `uv.lock` não são novos
(transformers 5.20.2 (Python <3.11) / 5.23.0 (Python >=3.11), torch 2.14.1 (Python <3.11) / 2.15.0 (Python >=3.11),
tokenizers 0.23.3, huggingface-hub 1.33.0, numpy 2.2.6 (Python <3.11) / 2.4.6 (Python 3.11) / 2.5.5 (Python >=3.12),
scipy 1.15.3 (Python <3.11) / 1.17.1 (Python 3.11) / 1.18.1 (Python >=3.12), tqdm 4.70.1, typing-extensions 4.16.0;
fonte: `uv.lock`, consulta por `name = "..."` e `resolution-markers` em 2026-12-04).

| Pacote novo | Versão lida | Licença (`license_expression`) | Dependências de execução (sem `extra`) | Fonte |
|-------------|-------------|--------------------------------|----------------------------------------|-------|
| `sentence-transformers` | 6.3.0 | `Apache-2.0` | `transformers<6.0.0,>=5.0.0`, `tokenizers>=0.19`, `huggingface-hub<3.0.0,>=1.3.0`, `torch>=2.2`, `numpy>=1.24.0`, `scikit-learn>=1.1.0`, `scipy>=1.0.0`, `typing_extensions>=4.10.0`, `tqdm>=4.0.0`; `requires_python >=3.10` | https://pypi.org/pypi/sentence-transformers/6.3.0/json |
| `scikit-learn` | 1.9.1 (mais recente) | `BSD-3-Clause` | `numpy>=1.24.1`, `scipy>=1.10.0`, `joblib>=1.4.0`, `narwhals>=2.0.1`, `threadpoolctl>=3.5.0`; `requires_python >=3.11` | https://pypi.org/pypi/scikit-learn/json |
| `joblib` | 1.6.0 | `BSD-3-Clause` | `cloudpickle>=3.0` | https://pypi.org/pypi/joblib/json |
| `threadpoolctl` | 3.8.0 | `BSD-3-Clause` | nenhuma (`requires_dist: null`) | https://pypi.org/pypi/threadpoolctl/json |
| `narwhals` | 2.30.0 | `MIT` | nenhuma sem `extra` | https://pypi.org/pypi/narwhals/json |
| `cloudpickle` | 3.1.3 | `BSD-3-Clause` | nenhuma (`requires_dist: null`) | https://pypi.org/pypi/cloudpickle/json |

**Decision**: adotar `sentence-transformers` (fixar `>=6.3,<7` no extra novo, plan §Technical Context). Toda a árvore nova
lida é permissiva (Apache-2.0, BSD-3-Clause, MIT); nenhum copyleft, nem fraco. Nenhum `extra` do
`sentence-transformers` é instalado (os extras `onnx`, `train` etc. não entram).

**Ressalva factual (a confirmar na implementação)**: o projeto aceita Python `>=3.10` (`pyproject.toml:7`) e o
`scikit-learn` 1.9.1 exige `>=3.11`; o resolvedor do `uv` pode escolher, para 3.10, uma versão anterior do
`scikit-learn` cuja lista de dependências e licença não foram lidas aqui. A tarefa de adoção roda `uv lock`, lista a
diferença do `uv.lock` e confere em fonte oficial a licença de cada versão efetivamente resolvida antes do commit; se
aparecer pacote sem licença permissiva, a adoção para e vai a bloqueio humano.

**Confirmação na implementação (tarefa 3.2, onda-009, 2026-12-04)**: `uv lock` (Python 3.10 incluído nos
`resolution-markers`) acrescentou ao `uv.lock` somente: `cloudpickle 3.1.3`, `joblib 1.6.0`, `narwhals 2.30.0`,
`scikit-learn 1.7.2` (marcador `python_full_version < '3.11'`) e `1.9.1` (Python >= 3.11), `sentence-transformers 6.3.0` e
`threadpoolctl 3.8.0`; nenhum pacote existente mudou de versão (a única linha removida do diff é `provides-extras`,
que ganhou `embeddings`). Para Python 3.10 o resolvedor escolheu `scikit-learn 1.7.2`; o JSON oficial
(https://pypi.org/pypi/scikit-learn/1.7.2/json) informa `license_expression: "BSD-3-Clause"`, `requires_python: ">=3.10"`
e, sem `extra`, `numpy>=1.22.0`, `scipy>=1.8.0`, `joblib>=1.2.0`, `threadpoolctl>=3.1.0` (já cobertos). Nenhum copyleft.
`uv export --frozen --only-group api` não contém `torch`, `transformers`, `sentence-transformers` nem `scikit-learn`
(0 ocorrências em 24 pacotes): a imagem da API não muda.

## Decision 5 — Acesso ao tipo `vector` pela API (pacote Python `pgvector` ou não) — RESOLVIDA (onda-005, operacional)

Fatos: o pacote `pgvector` do PyPI está na versão `0.5.1`, `license_expression: "MIT"`, `requires_dist: null`
(fonte: https://pypi.org/pypi/pgvector/json, lida em 2026-12-04; a página HTML do PyPI tinha devolvido desafio
anti-robô na onda-004). Ele oferece `register_vector` para asyncpg (fonte: https://github.com/pgvector/pgvector-python).
O README do pgvector mostra a entrada de vetor como texto `'[1,2,3]'` (fonte: https://github.com/pgvector/pgvector).

**Decision**: não adotar o pacote `pgvector` no grupo `api`. A API envia o vetor como texto no formato `[x1,...,xn]`
num parâmetro posicional com cast explícito `$n::vector` e nunca precisa ler um vetor de volta (a busca devolve só
distâncias e colunas comuns).

**Rationale**: a imagem da API fica sem dependência nova; o parâmetro continua posicional (FR-018, nada concatenado);
o único ponto de conversão (lista de floats → texto) é uma função pura testável sem banco.

**Alternatives considered**: `pgvector` 0.5.1 (MIT, sem dependências) com `register_vector` — viável e permissivo;
fica como alternativa se a medição mostrar custo relevante na conversão para texto.

## Decision 6 — Busca por palavra exata sem acento e sem diferença de maiúsculas (FR-019) — RESOLVIDA (onda-005, operacional)

**Decision**: normalizar o texto no código da API (Python, `unicodedata`, só stdlib): decomposição NFKD, remoção das
marcas combinantes e `casefold`. O trecho guarda o texto original e uma coluna com o texto normalizado; o índice
textual usa a configuração `simple` do Postgres sobre a coluna normalizada, e a consulta passa pela mesma
normalização antes de `websearch_to_tsquery('simple', ...)` (aspas viram frase em ordem). A configuração `simple`
não aplica radicais de um idioma, o que trata português e inglês da mesma forma e mantém siglas e números como estão.

**Rationale**: não depende da extensão `unaccent` estar presente na imagem do banco (não conferido em fonte oficial
nesta onda) e a mesma função normaliza o trecho e a consulta, o que garante a simetria testável sem banco.

**Confirmado na implementação (tarefa 4.1, 2026-12-04)** — nenhum ponto divergiu; a coluna gerada fica (nenhuma troca
para `tsvector` preenchido pela API). Fontes oficiais lidas (documentação do PostgreSQL 18.7, via agente `web-fetch`)
e saída de comando de fato executado no Postgres 18.7 da stack isolada:
- https://www.postgresql.org/docs/18/textsearch-controls.html, `websearch_to_tsquery`: "`"quoted text"`: text inside
  quote marks will be converted to terms separated by `<->` operators, as if processed by `phraseto_tsquery`";
  "`unquoted text`: text not inside quote marks will be converted to terms separated by `&` operators"; "Other
  punctuation is ignored."; "this function will never raise syntax errors, which makes it possible to use raw
  user-supplied input for search." A página não afirma regra para aspas sem fechar (o exemplo dela só cobre
  pontuação solta); o comportamento de aspas sem fechar vem da execução abaixo, não da documentação.
- https://www.postgresql.org/docs/18/ddl-generated-columns.html: "The generation expression can only use immutable
  functions and cannot use subqueries or reference anything other than the current row in any way." e "A generated
  column is by default of the virtual kind. Use the keywords `VIRTUAL` or `STORED` to make the choice explicit." (por
  isso a coluna declara `STORED`).
- https://www.postgresql.org/docs/18/textsearch-tables.html: exemplo documentado `ADD COLUMN textsearchable_index_col
  tsvector GENERATED ALWAYS AS (to_tsvector('english', ...)) STORED` e "Only text search functions that specify a
  configuration name can be used in expression indexes". A palavra "immutable" aplicada a `to_tsvector` NÃO aparece
  nessas páginas; a evidência de que a forma de dois argumentos serve é a execução.
- Execução (tests/test_index_text_search_integration.py, 5 testes, `ARTIGO2MD_DB_TESTS=1`): `GENERATED ALWAYS AS
  (to_tsvector('simple', search_text)) STORED` é aceita (`attgenerated = 's'`) e acompanha o `UPDATE` do texto;
  `to_tsvector(search_text)` (um argumento) é recusada ("generation expression is not immutable"); `"rede neural
  profunda"` casa só o trecho nessa ordem e `"profunda rede"` só o trecho invertido; aspas sem fechar viram frase
  (`'unclosed' <-> 'phrase'`), e aspas, barra invertida, `;` e `--` viram termos de texto sem erro nem execução de
  comando; consulta vazia devolve `NOTICE` e nenhum trecho. Atenção ao termo com hífen: com `simple`,
  `websearch_to_tsquery('simple','ISO-27001')` vira `'iso' <-> '-27001'` (frase de dois termos) e casa o trecho
  indexado pela mesma configuração; a simetria depende de trecho e consulta passarem pela mesma função (5.1).

**Alternatives considered**: extensão `unaccent` + dicionário próprio (rejeitada: dependência de extensão não
conferida e configuração de busca extra na migração); configurações `portuguese`/`english` (rejeitadas: o radical
de um idioma piora o outro e altera termos exatos).

## Decision 7 — Forma do worker de embeddings e uso dos modelos — RESOLVIDA (onda-005, operacional, dentro da Decision 2)

Fatos lidos em 2026-12-04:
- `gte-multilingual-base`: "works natively with Hugging Face `transformers` (`transformers>=5.18.0`) without
  `trust_remote_code=True`"; exemplo `SentenceTransformer(model_name_or_path)` e
  `model.encode(input_texts, normalize_embeddings=True)` com `embeddings.shape (4, 768)`; "Max Input Tokens: 8192";
  commit corrente `6dde5e2ebcac02a5459a3cf310346901fa1dc8ff` (fontes: https://huggingface.co/Alibaba-NLP/gte-multilingual-base,
  https://huggingface.co/api/models/Alibaba-NLP/gte-multilingual-base?blobs=true).
- `gte-multilingual-reranker-base`: mesma frase sobre `transformers>=5.18.0` sem `trust_remote_code`; exemplo
  `CrossEncoder("Alibaba-NLP/gte-multilingual-reranker-base")` e `model.predict([(query, passage) ...])`; "Max Input
  Tokens: 8192"; commit corrente `9ba3cad4568fc0c9299265c963d1eb11df23840d`; pesos em `model.safetensors` de
  611934706 bytes (fontes: https://huggingface.co/Alibaba-NLP/gte-multilingual-reranker-base,
  https://huggingface.co/api/models/Alibaba-NLP/gte-multilingual-reranker-base?blobs=true).

**Decision**:
- Processo novo `artigo2md embed-worker` (ramo próprio em `cli.py`, pacote novo `src/artigo2md/embedding/`), no
  padrão do `artigo2md worker`: processo principal leve (pika + psutil, sem torch nem `sentence_transformers`) e um
  processo filho `spawn` que carrega os dois modelos uma vez e atende a fila de indexação e as duas filas RPC.
- Modelos carregados com `trust_remote_code=False` explícito (permitido pelos cartões com `transformers>=5.18.0`; o
  lock tem 5.20.2 para Python <3.11 e 5.23.0 para Python >=3.11; o extra `embeddings` declara `transformers>=5.18`)
  e fixados por `revision` no commit lido acima; se o carregamento exigir código remoto, o worker recusa iniciar
  (teste previsto). Vetores com `normalize_embeddings=True` (distância de cosseno no banco). Dimensão 768 (completa).
- Download dos pesos só por pedido explícito (`artigo2md embed-worker --download-models`, na instalação ou numa
  atualização pedida); no uso normal o worker carrega só do cache local e, sem os pesos, recusa iniciar com mensagem em
  português (Princípio I, FR-038). Opções de modo offline e de telemetria **confirmadas no código existente**, que o
  worker reaproveita: `HF_HUB_DISABLE_TELEMETRY=1` definido antes do import do hub (`src/artigo2md/engines.py:30`,
  `src/artigo2md/modelcache.py:64-66`), `HF_HUB_OFFLINE` (`engines.py:139-147,175-178`) e
  `ModelSpec(id, repo_id, revision)` (`modelcache.py:34-38`). O `huggingface_hub` 1.33.0 do lock lê `HF_HUB_OFFLINE`,
  `HF_HUB_DISABLE_TELEMETRY` e `HF_ENDPOINT` no import (`huggingface_hub/constants.py:67-69,194,244-245`); por isso o
  processo filho `spawn` define as variáveis antes de importar `sentence_transformers`. O download recusa `HF_ENDPOINT`
  diferente do padrão `https://huggingface.co`.
- Integridade dos pesos: depois do `--download-models`, o worker registra o sha256 de cada arquivo informado pela API
  do Hugging Face (`?blobs=true`, a mesma fonte lida acima; nome exato do campo conferido na resposta real) e confere
  os arquivos do cache no início; só pesos `*.safetensors` são aceitos (arquivo de pesos em outro formato → recusa
  iniciar). Os hashes foram registrados na tarefa 3.4 (ver abaixo).
- **Confirmação das opções do hub (tarefa 3.3, onda-009)**: lido em `.venv/lib/python3.12/site-packages/huggingface_hub`
  (versão 1.33.0, a do `uv.lock`): `constants.py:69` `ENDPOINT = os.getenv("HF_ENDPOINT", _HF_DEFAULT_ENDPOINT)` com
  `_HF_DEFAULT_ENDPOINT = "https://huggingface.co"` (linha 67); `constants.py:194` `HF_HUB_OFFLINE =
  _is_true(os.environ.get("HF_HUB_OFFLINE") or os.environ.get("TRANSFORMERS_OFFLINE"))`; `constants.py:244-247`
  `HF_HUB_DISABLE_TELEMETRY` é verdadeira com `HF_HUB_DISABLE_TELEMETRY`, `DISABLE_TELEMETRY` ou `DO_NOT_TRACK`; as
  três são avaliadas no nível do módulo, isto é, no import. O padrão existente cobre o filho do worker novo para a
  telemetria (`engines.py:30` e `modelcache.py:64-66` definem a variável antes do import); para o modo offline o
  código atual troca o valor em memória (`engines.py:139-147`), e o filho do worker, por ser um processo novo, define
  `HF_HUB_OFFLINE` no ambiente ANTES de importar o hub. O teste `tests/test_hf_hub_constants.py` prova isso num
  interpretador novo (variável antes do import vale; depois do import não vale). A recusa de `HF_ENDPOINT` fora do
  padrão no caminho de download depende do código de download do worker (tarefa 6.6) e fica lá.
- **Hashes dos pesos (tarefa 3.4, onda-009, lido em 2026-12-04 por WebFetch)**: a resposta real de
  `https://huggingface.co/api/models/<repo>/revision/<commit>?blobs=true` tem, em `siblings[]`, os campos `rfilename`,
  `blobId` e `size`; só os arquivos LFS têm o objeto `lfs` com `sha256`, `size` e `pointerSize`. O nome literal do campo
  do hash é, portanto, `siblings[].lfs.sha256` (sha256 só para `model.safetensors` e `tokenizer.json`); os arquivos
  pequenos trazem apenas `blobId`, o identificador de blob do git (SHA-1), que NÃO é sha256. O registro versionado
  está em `src/artigo2md/embedding/model_registry.py`: sha256 para os arquivos LFS e `git_blob_id` (rotulado como tal,
  verificado por `sha1(b"blob <n>\0" + conteúdo)`) para os demais. O `sha` do topo da resposta confere com a revisão
  fixada nos dois modelos. Ressalva de leitura: a resposta do modelo de embeddings tem 229365 caracteres e a
  leitura pulou o trecho 39856–139856 (dentro de `model-index`); `siblings` e `sha` foram lidos por inteiro.
  **Decisão do operador em 2026-12-04 (block-011, dec-043, opção a)**: não há sha256 oficial para os arquivos
  pequenos; mantém-se o `blobId` do git, rotulado como SHA-1 de blob (`git_blob_id`, nunca apresentado como sha256),
  e o sha256 só vale para os arquivos LFS. Nenhum download é feito para calcular sha256 local dos arquivos pequenos.
  Limite honesto: o blob git tem integridade de SHA-1, mais fraco que sha256; o registro o declara assim.
- Dispositivo `mps` quando `torch.backends.mps.is_available()`, senão `cpu`, com aviso no log (o worker funciona sem
  GPU, mais devagar).

**Alternatives considered**: carregar com `trust_remote_code=True` na revisão antiga (rejeitada: executa código do
repositório do modelo; desnecessário com o `transformers` do lock); dois processos filhos (um para indexação, outro
para consultas) — rejeitada por carregar os modelos duas vezes (RAM, FR-043); fica registrada como evolução se a
medição de SC-003 mostrar espera longa da consulta atrás de lotes de indexação.

## Decision 8 — Valores operacionais (propostas rotuladas, não medições)

Todos os valores abaixo são `[PROPOSTA — a validar na implementação]`, com a justificativa; nenhum é medição. Ficam
configuráveis e são recalibrados com a amostra (SC-001) e a medição de latência (SC-003) e de RAM (FR-043).

| Item | Proposta | Justificativa |
|------|----------|---------------|
| Tamanho máximo do trecho | 2000 code points; divisão em espaço em branco, nunca no meio de palavra | Bem abaixo das 8192 entradas do modelo (Decision 7); trecho curto melhora a precisão da citação por página |
| Trechos por mensagem de indexação | até 32 | Mantém a mensagem abaixo do limite proposto e a espera de uma consulta atrás de um lote curta |
| Limite do corpo da mensagem de indexação | 512 KiB | 32 × 2000 code points × até 4 bytes UTF-8 = 256 000 bytes de texto, mais o envelope JSON |
| Limite do evento de resultado | 1 MiB | Mesmo teto dos eventos atuais (`jobqueue/schema.py:44`); 32 × 768 floats em base64 ≈ 131 KB |
| Tentativas e atraso | 3 tentativas, 30 s | Iguais aos padrões do worker de conversão (`jobqueue/settings.py:30-31`) |
| Timeout do RPC de vetorização da consulta | 3 s | Acima do alvo de 2 s de SC-003 só no pior caso; abaixo disso a busca degrada para palavra exata |
| Timeout do RPC de reordenação | 3 s | Mesmo critério; sem resposta, devolve a ordem combinada marcada `sem reordenação` |
| Candidatos por parte da busca | 50 por sentido + 50 por palavra exata | Base para a fusão e para N da reordenação |
| Fusão | Reciprocal Rank Fusion com k = 60 | Combina rankings de escalas diferentes sem normalizar pontuações; k a calibrar na amostra |
| N da reordenação (FR-012) | padrão 20, teto 50 | Custo do cross-encoder cresce com N; teto = candidatos de uma parte |
| Resultados (FR-013) | padrão 10, teto 50 | Entrada do `chat-engine` pede poucos trechos; teto evita resposta enorme |
| Consulta (FR-018) | 1 a 1000 caracteres após remover espaços nas pontas | Pergunta longa cabe; texto colado enorme é recusado |
| Documentos por filtro (FR-013) e em `retry` (tarefa 2.2) | até 100 identificadores | Mesma ordem de grandeza dos limites de lista existentes; o mesmo teto vale em `sample`, `search` e `index/retry` (101 → 422 `validation_failed`) |
| `statement_timeout` das consultas SQL da busca (tarefa 2.4) | 1000 ms por consulta (`ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT`) | Cada parte SQL cabe em metade do alvo de 2 s de SC-003 (a parte vetorial roda depois do RPC de vetorização); estourar degrada só aquela parte (FR-017). **Medição 12.2/12.5 (`sql-measurement.md`)**: nenhuma consulta SQL passou de 9,77 ms de execução (até 4802 trechos); o valor **foi mantido** como teto de proteção (não é derivado da medição) |
| Buscas simultâneas (semáforo, tarefa 2.4) | 2 (`ARTIGO2MD_SEARCH_MAX_CONCURRENT`) | Cada busca usa até 2 conexões ao mesmo tempo (parte textual e parte vetorial) e o pool da API tem `max_size = 5` (`store/repository.py:961`): 2 buscas = 4 conexões, sobra 1 para o resto da API; app monousuário (`docs/briefing.md`, linha 27). **Medição 12.2 (`search-latency-measurement.md`)**: com 2, 3 e 4 clientes simultâneos, 792 buscas, todas 200 e nenhum `search_busy` (p95 0,245/0,354/0,454 s); **valor mantido** |
| Espera por vaga no semáforo (tarefa 2.7) | 1000 ms (`ARTIGO2MD_SEARCH_QUEUE_WAIT`), depois 503 `search_busy` | Metade do alvo de 2 s de SC-003: a espera consome o orçamento da busca; sem fila longa num app monousuário. **Medição 12.2**: a pior busca com 4 clientes levou 0,544 s no total, logo nenhuma esperou 1000 ms por vaga; **valor mantido** |
| `batch_timeout` (tarefa 2.4) | 600 s sem receber evento da run (`ARTIGO2MD_INDEX_BATCH_TIMEOUT`) | Maior que o ciclo máximo de nova tentativa de um lote (3 tentativas × 30 s = 90 s) com folga, e o adiamento por falta de RAM (FR-043) não conta como inatividade do worker se ele segue publicando; **Medição 12.1 (`embed-worker-ram-measurement.md`)**: um lote de 32 trechos leva no máximo 0,21 s (n=600); a inatividade que o prazo cobre é dominada pelo ciclo de nova tentativa e pelo adiamento por RAM, que a medição não exercitou; **valor mantido (600 s)**, não derivado |
| Mínimo de memória livre do `embed-worker` (FR-043, tarefa 12.1) | **3238 MB** (`DEFAULT_MIN_FREE_MEMORY_MB` de `embedding/settings.py`; antes 0 = portão desligado) — **medido, não mais proposta** | `ceil(pico do filho × margem)` com a regra da conversão: pico 3083 MB (pegada física do filho com os dois modelos em MPS, maior valor de 3 repetições e de todas as fases, inclusive junto do Docling) × margem 1,05 (dispersão entre repetições 1,002, arredondada para cima em passos de 0,05). Fonte: `docs/specs/document-index/embed-worker-ram-measurement.md` e `.raw.json`; `DEFAULT_WORKERS`/`DEFAULT_MIN_FREE_MEMORY_MB` do `jobqueue` não mudam |
| Listagem `index/documents` (tarefa 2.6) | `limit` padrão 100, teto 500; `offset` ≥ 0 | O mesmo padrão e teto da listagem de histórico existente (`api/routes/results.py:39-40`, `MAX_PAGE_LIMIT = 500`) |
| Amostra padrão (FR-024) | 5 documentos, variados por faixa de tamanho do Markdown e por motor | Pequena para rodar em minutos; cobre as variações citadas na spec |
| Janela da trava (FR-032) | 24 h | Cobre uma sessão de trabalho com vários pedidos pequenos |
| Base do percentual e do piso na janela (FR-032) | indexados agora + removidos na janela (decisão do operador em 2026-12-05, block-012, opção B) | Vários pedidos pequenos valem o mesmo que um pedido único do mesmo tamanho; a base não encolhe com as remoções anteriores |
| Validade da confirmação (FR-029) | 10 min, uso único | Tempo para o usuário ler a contagem e confirmar |
| Projeto e computador de referência (SC-003, tarefa 2.10) | **Método de montagem** (nenhum número de documentos ou de trechos é afirmado aqui): fontes = os PDFs sintéticos que o repositório já gera, sem PDF de usuário — `tests/make_e2e_pdfs.py` (`generate`: `VALID_PDF_COUNT = 4` PDFs válidos de `tests/conftest.py::_article`, que repete o mesmo texto `PARA` em todos, e 1 arquivo inválido de propósito) e `tools/measure_worker_ram.py make-batch` (texto nativo, escaneado e com tabelas, de 12, 6 e 6 páginas segundo `docs/specs/conversion-queue/ram-measurement.md`). Contagem: documentos = `counts.indexed` de `GET /v1/projects/{id}/index`; trechos = `searchable_chunks` da mesma resposta, lidos depois de indexar. Se essas fontes forem pequenas demais para exercitar o índice textual e o HNSW, a tarefa 12.3 registra como ampliar o conjunto por geração determinística, sem fixar um número agora. **Computador**: o Mac arm64 de 64 GiB declarado em `docs/specs/conversion-queue/ram-measurement.md` (seção "Máquina": modelo `Mac17,14`, 68719476736 bytes). **Medido na tarefa 12.3 (`reference-project.md`, bruto `reference-project.raw.json`; dec-081)**: como as fontes do repositório repetem o mesmo texto em todas as páginas, o conjunto foi ampliado por geração determinística (`tools/measure_index_corpus.py`, texto distinto por página, 60 documentos de 12 páginas + 1 documento recheado). Projeto de referência: **61 documentos indexados e 722 trechos pesquisáveis**, 0 falhos (`counts.indexed` e `searchable_chunks` de `GET /index`); segundo projeto populado: 20 documentos e 240 trechos; projeto de escala maior (tendência): 401 documentos e 4802 trechos. Computador: `Mac17,14`, `Apple M5 Max`, 68719476736 bytes, macOS 27.2.1 (`sysctl`/`sw_vers`, os mesmos de `ram-measurement.md`). | Mesmo computador já usado em medição do projeto; o número de trechos só existe depois de indexar. Conjunto de qualidade (SC-001) é outro, montado na tarefa 12.4 com texto distinto por página |

**Resultados das medições da fase 12 (`document-index`, onda-023; todos os números vêm dos brutos em `docs/specs/document-index/`)**:

- **Latência (SC-003, 12.2.2; `search-latency-measurement.md`)**: projeto de referência (61 documentos, 722 trechos), 220 buscas sequenciais com os padrões da API: p95 **0,188 s** (meta: 95% em até 2 s; 100% das buscas ≤ 2 s) — **atingida**. Projeto de escala maior (4802 trechos): p95 0,199 s.
- **Espera atrás de lotes (12.2.3; `rpc-wait-measurement.md`, dec-082)**: com 8 a 10 lotes de 32 trechos na fila, `embed_query` p95 98,6 ms (ocioso 9,7 ms) e `rerank` p95 235,1 ms (ocioso 146,6 ms); nenhum pedido sem resposta. Lote e prioridade **não mudam**; a alternativa de dois processos filhos (Decision 7) segue descartada.
- **Valores operacionais (12.2.4, dec-083)**: `statement_timeout`, semáforo, espera por vaga e `batch_timeout` **mantidos**, com a medição anotada nas linhas acima. Limite: medido só até 4802 trechos e 4 clientes.
- **Qualidade (12.4; `search-quality-measurement.md`, dec-084)**: SC-001 — página certa entre os 5 primeiros em **97,7%** das 44 consultas (meta 80%), híbrida com reordenação ≥ só sentido (72,7%) e ≥ só palavra exata (54,5%) — **atingida**; SC-002 — **24 de 24** termos exatos entre os resultados devolvidos — **atingida**. `k` = 60 e `N` = 20 **mantidos** (a grade de `k` não diferencia; `N` = 50 recupera 1 consulta). Acervo **sintético**: as taxas não dizem nada sobre o acervo real do usuário.
- **Documento recheado (12.4.5, observacional)**: com 60 repetições do termo exato em uma página de outro documento, essa página ficou em 1º e a página legítima em 2º nos dois casos medidos (`MRZ-104` e `Marlene Brandalise`); sem mitigação, como decidido (dec-036).
- **HNSW com filtro por projeto (12.5; `sql-measurement.md`, dec-085)**: com 3 projetos populados (240, 722 e 4802 trechos) o planejador do Postgres 18.7 / pgvector 0.8.7 **não usou o HNSW** em nenhuma das 132 consultas vetoriais (usou varredura filtrada pelo índice por projeto/documento e ordenação exata), com execução máxima 9,77 ms. Forçando o HNSW (`enable_seqscan`, `enable_bitmapscan` e `enable_sort` desligados) a mediana foi maior em 2 projetos (2,86 e 3,66 ms) e menor no maior (1,40 ms contra 8,42 ms), com sobreposição média com a busca exata de 0,926, 0,980 e 0,778 (mínimo 0,480). Sem custo que comprometa SC-003: **nenhuma alteração** em `data-model.md` nem na migração. O ponto de virada acima de 4802 trechos não foi medido.

**Alternativas consideradas para o semáforo cheio (tarefa 2.7)**: (i) responder já, sem espera — descartada: duas buscas
legítimas quase simultâneas (por exemplo, do assistente) falhariam sem necessidade; (ii) 429 — descartada: não existe
na tabela `ERRORS` (`api/errors.py:39-73`), e um código novo de 503 segue o padrão de indisponibilidade temporária já
usado (`too_many_streams`, `export_in_progress`); (iii) fila longa — descartada: consome o orçamento de 2 s de SC-003
e não há vários usuários (`docs/briefing.md`, linha 27). Escolha: espera de até 1000 ms e 503 `search_busy`.

## Decision 11: isolamento do broker nos testes com banco de teste (tarefa 7.3.1, FR-033)

**Escolha**: prefixo próprio nos nomes de exchanges, filas e do exchange de eventos, não vhost separado.
`artigo2md.test.<token>.` substitui o `artigo2md.` inicial de todos os nomes (`scoped_test_topology(token)` em
`src/artigo2md/embedding/topology.py`; `token` = 6 a 32 letras minúsculas ou dígitos, validado antes de declarar). O
`embed-worker` recebe o escopo por `--test-scope <token>` (já existente) e a API (fase 8 em diante) obtém a topologia
SÓ por `topology_for_scope(<marca do índice>, <token>)`: marca `real` → nomes reais (e recusa um token junto);
marca `test` → sempre a topologia com prefixo, e sem token recusa; marca ausente ou desconhecida → recusa. Assim um
banco de teste nunca resolve para os nomes reais, e um banco real nunca resolve para os de teste.

**Por que prefixo e não vhost**: (i) o vhost exigiria criar vhost e permissões pelo management API, e a stack não
publica o painel de gestão por padrão (`stack/compose.management.yaml` é opt-in, lido nesta tarefa); (ii) a stack não
declara nenhum vhost além do padrão (`stack/compose.yaml` só define usuário e senha por `RABBITMQ_DEFAULT_*`), então
vhost novo seria configuração fora da stack; (iii) o prefixo se prova sem broker (nomes distintos por construção, teste com `fake_amqp`) e com
o broker real (filas reais inalteradas, tarefa 7.3.3). **Alternativa descartada**: vhost separado — mais isolamento
do broker, mas depende de configuração externa à stack e de privilégio de administração. **Limite conhecido**: o
prefixo isola por nome; um cliente que ignorasse `topology_for_scope` e escrevesse o nome real à mão não seria
barrado pelo broker (a guarda é o ponto único de escolha, coberta por testes de nomes).
