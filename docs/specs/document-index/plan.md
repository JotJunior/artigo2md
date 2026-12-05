# Implementation Plan: Índice local do acervo, por projeto

**Feature**: `document-index` | **Date**: 2026-12-04 | **Spec**: [spec.md](./spec.md)

## Summary

Cada projeto ganha um índice local dos documentos convertidos. A API corta o Markdown do resultado vigente em trechos
dentro das entradas do mapa de páginas (página, intervalo ou "página desconhecida", nunca interpolada), grava os
trechos numa run de indexação e publica lotes de texto numa fila própria do RabbitMQ. Um worker nativo novo
(`artigo2md embed-worker`, GPU Apple via MPS) gera os embeddings com `Alibaba-NLP/gte-multilingual-base` e devolve
os vetores por evento; a API grava e, quando nenhum trecho da run fica sem vetor, troca de uma vez o ponteiro do
documento para a run nova. A
busca roda na API: palavra exata pela busca textual do Postgres sobre texto normalizado e sentido pelo pgvector
(cosseno), com o vetor da consulta pedido ao mesmo worker por RPC (Direct Reply-To); os rankings são fundidos (RRF)
e os melhores N reordenados por `Alibaba-NLP/gte-multilingual-reranker-base`, também por RPC. Sem resposta do
worker, a busca degrada explicitamente para palavra exata. Status honesto calculado do estado gravado, amostra
obrigatória antes da carga completa, trava de uso único contra remoção em massa e banco de teste marcado. A imagem
do banco passa a `pgvector/pgvector:0.8.7-pg18-trixie`. Decisões estruturais do operador: block-006 (forma de
execução, opção A) e block-007 (modelos, opção E-GTE). Pesquisa e fontes em [research.md](./research.md).

## Technical Context

**Language/Version**: Python `>=3.10` (`pyproject.toml:7`); sem mudança no app desktop (Rust/Svelte).
**Primary Dependencies**: existentes — FastAPI, uvicorn, asyncpg 0.32.0, pika 1.5.0, psutil 7.2.2; torch 2.14.1
(Python <3.11) / 2.15.0 (Python >=3.11) e transformers 5.20.2 (Python <3.11) / 5.23.0 (Python >=3.11) — o `uv.lock`
tem uma resolução por faixa de Python (`resolution-markers`); as duas satisfazem `transformers>=5.18`. **Nova**:
`sentence-transformers>=6.3,<7` (Apache-2.0) num extra novo
`embeddings = ["sentence-transformers>=6.3,<7", "transformers>=5.18", "pika==1.5.0", "psutil"]` (o piso do
`transformers` é o que permite carregar os modelos sem código remoto, research.md Decision 7), que traz
`scikit-learn`, `joblib`, `threadpoolctl`, `narwhals`, `cloudpickle` (todos BSD-3-Clause ou MIT; research.md
Decision 4). Os modelos são carregados com `trust_remote_code=False` explícito; se o carregamento exigir código
remoto, o worker recusa iniciar com mensagem em português (teste previsto com modelo falso que exige código remoto).
**Sem** pacote Python `pgvector` (Decision 5). Grupo `api` sem mudança: a imagem da API continua sem torch.
**Storage**: Postgres 18 da `stack/` com a extensão pgvector 0.8.7 (imagem `pgvector/pgvector:0.8.7-pg18-trixie`;
base e digest **a confirmar na implementação** com `docker image inspect`); migração nova `0005_document_index.sql`.
**Testing**: `uv run pytest` sem Docker (gerador de embeddings falso e determinístico, `tests/fake_amqp.py`,
`tests/fake_store.py`, `tests/network_guard.py`); `ARTIGO2MD_DB_TESTS=1` para banco temporário; `ARTIGO2MD_STACK=1`
para stack real; teste real dos modelos atrás de `ARTIGO2MD_SLOW=1` (padrão existente do Docling).
**Target Platform**: macOS Apple Silicon (worker nativo com MPS; cai para CPU com aviso); API, banco e broker em
containers locais (fonte: `docs/briefing.md`, linhas 89, 100 e 111; block-006/dec-025).
**Project Type**: app desktop + API local + workers nativos + CLI (estrutura existente).
**Performance Goals**: SC-003 — 95% das buscas em até 2 s no projeto e no computador de referência (Mac arm64 de
64 GiB de `docs/specs/conversion-queue/ram-measurement.md`); alvo de partida, **medido na tarefa 12.2: p95 0,188 s no projeto de
referência — atingido** (`search-latency-measurement.md`). Projeto e computador de referência: método e contagens
registrados em research.md Decision 8 ("Projeto e computador de referência") e `reference-project.md` (tarefa 12.3: 61
documentos indexados e 722 trechos pesquisáveis, como contados por `GET /index`; computador medido por `sysctl` e
`sw_vers`). SC-003 não tem mais dado pendente; o limite é o acervo sintético e a escala medida (até 4802 trechos).
**Qualidade (SC-001, SC-002; tarefa 12.4, `search-quality-measurement.md`)**: página certa entre os 5 primeiros em
97,7% das 44 consultas (meta 80%; só sentido 72,7%, só palavra exata 54,5%) e 24 de 24 termos exatos presentes
(SC-002) — atingidas; `k` = 60 e `N` = 20 mantidos (dec-084); só acervo sintético.
**Constraints**: 100% local e loopback (FR-038); worker sem acesso ao banco nem ao acervo (recebe só texto);
convivência de RAM com o Docling (FR-043) medida em `embed-worker-ram-measurement.md` (mínimo padrão do worker novo: 3238 MB); `DEFAULT_WORKERS`/`DEFAULT_MIN_FREE_MEMORY_MB` do
`jobqueue` inalterados.
**Scale/Scope**: monousuário local (`docs/briefing.md`, linha 27); um índice por projeto; dimensão 768.

## Constitution Check

*GATE: passou antes do Phase 0 e foi re-checado depois do Phase 1 (abaixo, mesma tabela).*

| Princípio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local | PASS | Embeddings, reordenação, índice e busca no computador; worker e serviços em `127.0.0.1`; o worker só recebe texto pelo broker local. Pesos baixados do Hugging Face só com `--download-models` (instalação/atualização pedida), fixados por revisão; uso normal só do cache local. Reusa o padrão existente: `HF_HUB_DISABLE_TELEMETRY=1` antes do import do hub (`engines.py:30`, `modelcache.py:64-66`), modo offline `HF_HUB_OFFLINE` (`engines.py:139-147,175-178`) e `ModelSpec(id, repo_id, revision)` (`modelcache.py:34-38`); as variáveis são definidas no processo filho `spawn` antes de importar `sentence_transformers`/`huggingface_hub` (o hub as lê no import: `huggingface_hub/constants.py:194,244-245`, versão 1.33.0 do lock). O download recusa endpoint diferente do padrão (`HF_ENDPOINT` ≠ `https://huggingface.co`, `huggingface_hub/constants.py:67-69`). Integridade dos pesos: depois do `--download-models`, sha256 de cada arquivo registrado a partir da API do Hugging Face (`?blobs=true`, research.md Decision 7) e conferido no início do worker; só pesos `*.safetensors` são aceitos (registrados na tarefa 3.4, em `src/artigo2md/embedding/model_registry.py`: sha256 para os arquivos LFS e blob git, rotulado como tal, para os pequenos — decisão do operador em 2026-12-04, block-011). Ollama não é usado |
| II. Licença permissiva | PASS | `sentence-transformers` Apache-2.0; transitivas novas BSD-3-Clause/MIT (Decision 4), sem copyleft; modelos Apache-2.0 (cartões oficiais). pgvector: texto permissivo estilo PostgreSQL ("Permission to use, copy, modify, and distribute ... without fee"), mas a API do GitHub devolve `spdx_id: "NOASSERTION"` (`name: "Other"`) — enquadrado como "outra licença sem cláusula de copyleft"; serviço entregue = Postgres (licença PostgreSQL) com a extensão. Ressalva: versão do `scikit-learn` resolvida para Python 3.10 conferida na adoção (tarefa) |
| III. Mensagens em português | PASS | Erros novos, avisos de degradação, motivos de falha e recusas da trava em português (contratos) |
| IV. Testes antes do commit | PASS | Suíte sem Docker com fakes; integração atrás de `ARTIGO2MD_STACK=1` antes do merge; teste de isolamento de import novo |
| V. Zero fabricação | PASS | Contratos novos rotulados `[PROPOSTA]`; existentes com arquivo:linha; valores numéricos são propostas justificadas (Decision 8); página nunca interpolada; itens não lidos marcados "a confirmar na implementação" |

## Project Structure

### Documentation (this feature)

```text
docs/specs/document-index/
├── spec.md
├── plan.md              # este arquivo
├── research.md          # Phase 0 (Decisions 1-8)
├── data-model.md        # Phase 1
├── quickstart.md        # Phase 1
└── contracts/
    ├── http-index.md    # rotas novas + alteração do DELETE de projeto
    └── queue-index.md   # fila de indexação, eventos e RPC
```

### Source Code (repository root)

```text
src/artigo2md/
├── cli.py                     # novo ramo `embed-worker` (import tardio, como `worker`)
├── embedding/                 # NOVO — worker de embeddings (extra `embeddings`)
│   ├── model_registry.py      # NOVO (3.4) — tamanhos, sha256 (LFS) e blob git dos arquivos dos dois modelos; verify_snapshot
│   ├── settings.py            # opções, limites, credenciais do broker (padrão de jobqueue/settings.py)
│   ├── contract.py            # mensagens index_batch / eventos / RPC (só stdlib; importável pela API)
│   ├── topology.py            # exchanges e filas novas
│   ├── service.py             # processo principal: pika + psutil, sem torch
│   └── model_process.py       # filho spawn: sentence_transformers, MPS/CPU, lotes e RPC
├── indexing/                  # NOVO — lógica pura da API (só stdlib)
│   ├── chunker.py             # Markdown + mapa → trechos (FR-003/FR-004)
│   ├── normalize.py           # normalização sem acento/caixa (Decision 6)
│   ├── fusion.py              # RRF e montagem do resultado
│   ├── vectors.py             # base64 ↔ floats ↔ texto `[...]` para `::vector`
│   └── guard.py               # regra da trava (limite, piso, janela) e tokens
├── api/
│   ├── routes/index.py        # NOVO — status, amostra, carga completa, retry, settings, rebuild, delete
│   ├── routes/search.py       # NOVO — busca
│   ├── routes/projects.py     # DELETE passa pela trava quando há índice
│   ├── index_consumer.py      # NOVO — consome artigo2md.index.events
│   ├── rpc.py                 # NOVO — cliente Direct Reply-To com timeout (thread própria, pika); valida cada
│   │                          #   resposta (contracts/queue-index.md §Validação das respostas RPC); inválida = unavailable
│   ├── consumer.py            # resultado de conversão → indexação automática (FR-036)
│   └── errors.py              # códigos novos
└── store/
    ├── migrations/0005_document_index.sql   # NOVO
    ├── models.py / repository.py            # consultas do índice (parâmetros posicionais)
tests/
├── fake_embedder.py           # NOVO — gerador falso determinístico
├── test_embedding_isolation.py # NOVO — principal do embed-worker e API sem torch/sentence_transformers
└── test_index_*.py, test_search_*.py
tools/measure_embed_worker_ram.py   # NOVO — medição de RAM (FR-043), padrão de tools/measure_worker_ram.py
stack/compose.yaml             # imagem do postgres → pgvector/pgvector:0.8.7-pg18-trixie
```

**Structure Decision**: dois pacotes novos separados por quem importa: `embedding/` (worker, com o extra pesado) e
`indexing/` (lógica pura usada pela API e testável sem banco). A API nunca importa `embedding/model_process.py`
nem `sentence_transformers`; `embedding/contract.py` é só stdlib, como `jobqueue/schema.py`.

## Convenções de Borda

| Camada | Case style | Validação | Fonte da verdade |
|--------|------------|-----------|------------------|
| Colunas do Postgres | snake_case | CHECK + migração | `store/migrations/0005_document_index.sql` |
| Modelos Python do store | snake_case (dataclasses) | tipos + testes de paridade do fake | `store/models.py` |
| Payload HTTP (request/response) | snake_case (padrão existente, `api/routes/documents.py:70-102`) | Pydantic com `extra="forbid"` nas entradas | `contracts/http-index.md` |
| Path params | `{project_id}`, `{document_id}` inteiros; segmentos kebab-case (`sample-proposal`, `full-load`) | router FastAPI | `contracts/http-index.md` |
| Mensagens AMQP | snake_case, `schema_version` 1, `type` sem ponto (`batch_embedded`), separado da routing key (`index.batch_embedded`), como `type="result"` / `job.result` (`jobqueue/schema.py:53-63`) | validador só stdlib | `contracts/queue-index.md` / `embedding/contract.py` |
| Vetores | base64 float32 little-endian no broker; texto `[x,...]` com `::vector` no SQL | tamanho = dimensão × 4 | `indexing/vectors.py` |

**Mapper layer**: `api/routes/*.py` (`*_to_json`, padrão existente) ↔ `store/models.py`; sem ORM. **Validação**:
nas entradas HTTP (Pydantic) e nas duas pontas do broker (contrato stdlib). Desktop: N/A nesta feature (sem tela).

## Fluxos principais

1. **Indexar** (FR-005/006/009/010/021): API abre `index_run` (`pending`; índice único por documento ativo), lê
   o Markdown pelo mount de dados, gera trechos (`chunker.py`), grava os trechos sem vetor, publica os lotes com
   confirmação. O consumidor de `artigo2md.index.events` grava os vetores do lote (`UPDATE ... WHERE run_id AND
   ordinal`; duplicata = todos os `ordinal` do lote já têm `embedding`, no-op); quando nenhum trecho da run fica com
   `embedding IS NULL`, na mesma transação: run `succeeded`, ponteiro
   `index_documents.active_run_id` trocado, trechos da run anterior apagados, histórico `index_succeeded`.
2. **Buscar** (FR-011–FR-019): validação → em paralelo, palavra exata (SQL, 50 candidatos) e RPC `embed_query` (3 s)
   seguido de vetorial (SQL, 50 candidatos, só modelo vigente) → RRF (k = 60) → RPC `rerank` nos N primeiros (3 s)
   → resposta com cobertura e avisos. As duas consultas SQL rodam com `SET LOCAL statement_timeout` (valor medido na
   tarefa de SC-003; proposta de 1000 ms em research.md Decision 8); um semáforo limita as buscas simultâneas (proposta de 2,
mesma Decision; semáforo cheio → 503 `search_busy` depois de 1000 ms de espera). Falha ou
   timeout de uma parte só (textual ou por sentido) degrada essa parte com aviso em português e devolve a outra
   (FR-017); 503 `search_unavailable` só quando as duas falham.
3. **Automático** (FR-036): ao gravar um resultado de conversão, se o projeto tem carga completa confirmada e
   `auto_index`, a API cria um pedido `auto`; antes da confirmação, nada (o documento só fica apto).
4. **Trava** (FR-027–FR-032): `guard.py` calcula a remoção (documentos e trechos) e a soma da janela de 24 h em
   `index_removals`; acima do limite (20% da base, ou índice inteiro; piso de 5 documentos) → 409 com token; a base é `indexados agora +
   removidos na janela` (decisão do operador em 2026-12-05, block-012, opção B: o serviço passa `window_base="window_start"`);
   confirmação válida → remoção + `index_removals` + histórico, numa transação; reprocesso de um documento não conta.

## Riscos, limitações e itens a confirmar na implementação

| Item | Tratamento |
|------|------------|
| Base e digest da imagem `pgvector/pgvector:0.8.7-pg18-trixie` | **A confirmar na implementação** com `docker image inspect` (base `postgres:18-trixie` esperada pela receita do Dockerfile oficial, research.md Decision 1); vira tarefa, com registro do digest no `compose.yaml` se a base conferir |
| Licença do pgvector sem SPDX (`NOASSERTION`) | Texto lido é permissivo estilo PostgreSQL; o fato fica explícito no Constitution Check; reabrir se o texto do `LICENSE` mudar |
| `scikit-learn` 1.9.1 exige Python >=3.11 | `uv lock` na adoção; diferença do lock e licença de cada versão resolvida conferidas antes do commit (Decision 4) |
| Opções offline e de telemetria do `huggingface_hub` | Nomes confirmados no código existente (`HF_HUB_DISABLE_TELEMETRY`, `HF_HUB_OFFLINE`; Constitution Check I); teste com guarda de rede |
| `websearch_to_tsquery` e coluna gerada `to_tsvector('simple', ...)` | Conferir na doc oficial do Postgres 18 (Decision 6) |
| Filtro por projeto + HNSW | Conferir no README do pgvector o comportamento de varredura filtrada; medir SC-003. **Medido (12.5, dec-085)**: até 4802 trechos o planejador não usa o HNSW (plano exato filtrado, máx 9,77 ms); sem alteração do modelo |
| RAM do worker de embeddings (FR-043) | **Medido (tarefa 12.1, onda-023)** com `tools/measure_embed_worker_ram.py`: pico do filho com os dois modelos em MPS = 3083 MB (pegada física), 3 repetições; junto de conversões do Docling o pico do filho ficou 2 a 3 MB acima do da fase só com carga (3081 → 3083 MB na repetição 1; ocioso ≈ 1898 MB) e a soma do Docling chegou a 3925 MB na mesma amostra, com 27019 MB de `available` no pior ponto; padrão do mínimo de memória do worker novo = **3238 MB** (3083 × 1,05) em `embedding/settings.py`; padrões do `jobqueue` não mudam. Registro: `embed-worker-ram-measurement.md` e `.raw.json` |
| Consulta espera um lote de indexação | Lote de 32 trechos e prioridade às filas RPC; medir; evolução registrada (Decision 7). **Medido (12.2.3, dec-082)**: espera extra de no máximo ~100 ms atrás de 8 a 10 lotes; nada muda |
| Mudança de dimensão do modelo | Coluna `vector(768)`; outro modelo com outra dimensão exige migração nova |
| DELETE de projeto com índice passa a pedir confirmação | O app desktop recebe 409 com mensagem em português; a tela de confirmação é de feature futura (fora do escopo, sem tela) |
| Projeto arquivado × limpar e excluir | Decisão do operador em 2026-12-04 (block-010, opção a): `DELETE /index` e `DELETE /projects/{id}` são permitidos em projeto arquivado, sempre sob a trava; as demais escritas do índice seguem recusadas com 409 `project_archived` (contracts/http-index.md §Regras transversais) |
| Repetição de pedidos que criam trabalho | Decisão do operador em 2026-12-04 (block-009, opção d): `full-load`, `retry` e `rebuild` idempotentes (devolvem o pedido existente); amostra nova depois de amostra concluída substitui a corrente sem descartar o indexado; amostra em curso → 409 `invalid_transition` (data-model.md §Regras de repetição) |
| "Lista que encolhe" (FR-031) | Hoje não há rota que remova documentos ou sincronize fontes (`api/routes/documents.py`: só acrescenta); o plan cria o estado `absent` e a regra na camada `indexing/guard.py`, testados no nível do store; a operação que os usa chega com a feature que remover documentos. **Implementado na tarefa 10.6 (onda-021)**: `StoreSession.mark_absent_documents` (marca `absent`, desmarca quem volta, nunca apaga), `list_absent_indexed_documents`, `delete_documents_index` e `api/removal_guard.py::remove_absent_documents` (remoção definitiva sempre pela trava, operação `delete_documents`); NENHUMA rota atual os dispara e nenhuma rota nova foi criada nesta feature. **Tarefa 11.3.1 (onda-022)**: conferido em `api/routes/documents.py` e `store/repository.py` que NÃO existe rota nem operação do store que exclua um documento (só `delete_project` e o índice por `delete_documents_index`); a exclusão é, portanto, testada no nível do store (`tests/index_lifecycle_scenarios.py::deleted_document_disappears_from_search_and_neighbors_stay`, FakeStore e Postgres) e, acima do limite, passa pela trava via `remove_absent_documents` (operação `delete_documents`, 10.6) |
| Auditoria da exclusão de projeto inteiro | `history_events` cai em cascata com o projeto (`0001_initial.sql:181`). **Resolvido por decisão do operador em 2026-12-04 (block-008, opção a)**: tabela `project_deletion_audit` sem FK para `projects`, fora da cascata, com identificador do projeto, contagens, instante e origem, sem nome, caminho nem conteúdo (data-model.md). Custo aceito: a tabela retém, depois da exclusão, o identificador numérico e as contagens. O log da API deixa de ser o único registro |
| Qualidade em português e inglês | Não presumida: SC-001 medido no conjunto de referência da amostra; meta de 80% calibrada e registrada. **Medido (12.4, dec-084)**: 97,7% no top-5 do conjunto sintético; limite: acervo sintético |
| Documento recheado de palavras-chave domina a busca | Um PDF com termos repetidos de propósito pode ocupar os primeiros lugares da parte textual e da fusão; o `text` devolvido é conteúdo não confiável (contracts/http-index.md §Busca); mitigação de ranking fica para calibração na amostra (SC-001). **Observado (12.4.5)**: com 60 repetições do termo, a página recheada ficou em 1º e a legítima em 2º nos 2 casos; sem mitigação, decisão do operador (dec-036) |
| Um só usuário do RabbitMQ para API, worker de conversão e `embed-worker` | Risco residual: todos usam `RABBITMQ_DEFAULT_USER`/`RABBITMQ_DEFAULT_PASS` (`jobqueue/settings.py:18-19`, `stack/compose.yaml:33-34,92-93`) e podem publicar em qualquer exchange; usuários por componente com regex de permissão ficam fora do escopo desta feature (mudariam a stack) |

## Complexity Tracking

Sem violação de princípio. Complexidade nova justificada: um processo nativo novo (`embed-worker`) em vez de
reaproveitar o worker de conversão — modelos e ciclo de vida diferentes, e o operador escolheu a opção A (block-006);
RPC na busca — único jeito de a API (sem torch) obter o vetor da consulta com GPU Apple.

## Artefatos

| Arquivo | Status |
|---------|--------|
| docs/specs/document-index/plan.md | Criado |
| docs/specs/document-index/research.md | Atualizado (Decisions 2 e 3 resolvidas; 4 a 8 novas) |
| docs/specs/document-index/data-model.md | Criado |
| docs/specs/document-index/contracts/http-index.md | Criado |
| docs/specs/document-index/contracts/queue-index.md | Criado |
| docs/specs/document-index/quickstart.md | Criado |
