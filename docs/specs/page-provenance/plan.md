# Implementation Plan: Página de origem de cada trecho do Markdown

**Feature**: `page-provenance` | **Date**: 2026-12-02 | **Spec**: [spec.md](./spec.md)

## Summary

A conversão passa a inserir marcadores de página (comentários HTML numa linha própria) no Markdown e a produzir um
mapa de páginas que liga cada trecho à página de origem, com a procedência (motor, reserva ou desconhecida). Um
módulo novo, `src/artigo2md/pagemap.py`, monta marcadores e mapa depois que o roteador escolhe o resultado, a partir
dos sinais de página que cada adaptador de motor passa a devolver (verificados no código instalado: `prov.page_no`
do Docling, `\f` do pdfminer no MarkItDown, `page_chunks` do pymupdf4llm) e, onde o motor não informa (MinerU, caminho
do pdfplumber no MarkItDown, sinal inconsistente), de uma reserva que procura o texto de cada bloco no texto por
página do pypdfium2. Sem evidência, a página fica desconhecida. O worker publica o mapa num campo opcional do evento
`result`; a `project-api` o valida e grava pela camada `store` na mesma transação do resultado, e o expõe na consulta
de resultado existente. O app desktop deixa de exibir as linhas de marcador. Pesquisa e fontes em
[research.md](./research.md).

## Technical Context

**Language/Version**: Python `>=3.10` (`pyproject.toml:7`); TypeScript/Svelte 5 no app desktop (só `desktop/src/lib/markdown.ts`)
**Primary Dependencies**: já existentes — docling 2.151.1, markitdown 0.1.9, pymupdf4llm 2.1 (opcional), pypdfium2 5.15.2, FastAPI, asyncpg, pika, markdown-it 15.0.3 (`uv.lock`, `desktop/package.json:20`). **Nenhuma dependência nova.**
**Storage**: Postgres da `stack/` via `artigo2md.store` (migração nova `0003_page_maps.sql`)
**Testing**: `uv run pytest` (sem Docker); `ARTIGO2MD_STACK=1` para broker/banco reais; `ARTIGO2MD_SLOW=1` para Docling real; `npm test` (vitest) em `desktop/`
**Target Platform**: macOS Apple Silicon (app desktop) + CLI; sem mudança (fonte: briefing)
**Project Type**: app desktop + API local + worker + CLI (estrutura existente)
**Performance Goals**: orçamento de `annotate` (tarefa 1.3): no máximo 3000000 sequências de 5 palavras indexadas e 30 s de tempo de parede (relógio monotônico) por conversão; estourando qualquer um, o mapa fica `unavailable` com o aviso "O mapa de páginas não foi gerado porque a anotação passou do orçamento de tempo ou de trabalho." Ancoragem medida (pypdfium2 5.15.2, texto de ~835 palavras por página, extração de texto por página + índice por hash de 5-gramas de palavras, uma execução cada, macOS Apple Silicon): 10 páginas 0,06 s (8361 sequências); 100 páginas 0,10 s (83601); 500 páginas 0,56 s (418001). Critério de medição: tempo total (extração + índice) com `time.perf_counter`, e contagem de sequências indexadas; o custo medido em 500 páginas precisa ficar abaixo de 1/5 do orçamento (0,56 s < 6 s), e o teto de 3000 páginas (3,4 s extrapolado, ~2,5 milhões de sequências) cabe no orçamento. Esses números são históricos (script temporário, não guardado, sem promessa de substituição); `tools/measure_page_provenance.py` mede a cobertura por motor, não este orçamento.
**Constraints**: FR-007 (qualidade idêntica), FR-001 (texto fora dos marcadores idêntico), worker sem banco (FR-008), evento ≤ `MAX_EVENT_BYTES` [PROPOSTA 1 MiB, research Decision 8]
**Scale/Scope**: mapa de 128–385 KB em JSON até 2000 páginas (valores históricos da sonda, research Decision 8; script não
guardado, não reproduzível, sem promessa de substituição). Medição versionada do pior caso dentro dos limites do
data-model: `tests/test_jobqueue_schema.py::test_worst_case_page_map_fits_the_event_limit`

**Eixos estruturais**: nenhum decidido nesta feature (linguagem, stack, arquitetura, persistência principal,
ambiente-alvo e tier de entrega permanecem os do briefing). Nenhum `NEEDS CLARIFICATION` restante.

## Constitution Check

*GATE: Deve passar antes do Phase 0. Re-checado após Phase 1 (abaixo).*

| Principio | Status | Notas |
|-----------|--------|-------|
| I. Processamento local | PASS | reserva usa só o PDF local com pypdfium2; nada sai da máquina; serviços continuam em loopback |
| II. Licença permissiva | PASS | nenhuma dependência nova; pymupdf4llm e MinerU (AGPL) seguem opcionais e a feature funciona sem eles (reserva) |
| III. Português | PASS | avisos do mapa em português (FR-015), textos citados nos contratos |
| IV. Testes antes do commit | PASS | testes em `uv run pytest`; mudança no desktop exige `cargo test --locked` e `npm test` |
| V. Zero fabricação | PASS | comportamento de cada motor citado do código instalado e da sonda (números da sonda são históricos, não reproduzíveis e sem promessa de substituição; a cobertura por motor tem medição versionada em `tools/measure_page_provenance.py` e o pior caso do evento em `tests/test_jobqueue_schema.py::test_worst_case_page_map_fits_the_event_limit`); MinerU marcado como não verificado; limite do RabbitMQ marcado como pendente; página sem evidência fica `unknown` |

## Abordagem técnica

### Fluxo (worker e CLI)

```
router.convert(pdf)
  ├─ analyze(pdf)                         (inalterado)
  ├─ para cada motor do plano: _run → EngineOutput(markdown, tables, extra, pages)   ← `pages` novo
  │    └─ evaluate(analysis, out)        (inalterado: avalia o Markdown SEM marcadores → FR-007)
  ├─ escolhe o melhor resultado           (inalterado)
  └─ pagemap.annotate(pdf, analysis, best)   ← novo, isolado em try/except (FR-013)
       ├─ sinais do motor validados contra 1..analysis.pages (FR-014)
       ├─ trechos sem sinal → reserva pypdfium2 (FR-005)
       ├─ insere marcadores (contracts/page-markers.md) e calcula offsets finais
       └─ valida invariantes (data-model.md) → PageMap present | unavailable
ConversionResult(markdown=<com marcadores>, page_map=<dict>, ...)
  ├─ CLI / web legada: grava o Markdown; descarta o mapa (FR-016)
  └─ worker (filho spawn): envia {"markdown", "engine", "report", "page_map"} ao pai
       └─ slot._process: grava o Markdown; build_result(..., page_map=...) com checagem de MAX_EVENT_BYTES
```

### Fluxo (API)

`consumer._result` valida o `page_map` (contracts/queue-result-event.md §Validação), e chama
`session.complete_job(..., page_map=PageMapRecord | None, page_map_status=..., page_map_warnings=...)`, que grava
`job_results` + `job_page_maps` + evento na mesma transação. A leitura (`get_result`) devolve o estado e o mapa;
`result_to_json` acrescenta `page_map` (contracts/http-result.md). Depois do COMMIT, o consumidor chama `_auto_index` (feature `document-index`, FR-036): só com carga completa confirmada e `auto_index` ligado, e qualquer falha é engolida sem afetar o resultado gravado (FR-018 da spec) [reconciled:added 2026-12-05 evidence=src/artigo2md/api/consumer.py:326].

### Mudanças por arquivo

| Arquivo | Mudança |
|---------|---------|
| `src/artigo2md/engines.py` | `EngineOutput.pages: PageSignals \| None`; Docling exporta com sentinela e devolve segmentos (research D1); MarkItDown detecta `\f` (D2); pymupdf usa `page_chunks=True` (D3); MinerU `pages=None` (D4) |
| `src/artigo2md/pagemap.py` (novo) | tipos `PageSignals`, `PageMap`; validação de sinais; reserva pypdfium2 (D5); inserção/remoção de marcadores; montagem e validação do mapa; mensagens em português |
| `src/artigo2md/router.py` | `ConversionResult.page_map`; `report()` passa a remover também `page_map`; chamada a `pagemap.annotate` depois da escolha |
| `src/artigo2md/jobqueue/contract.py` | `_report_kinds` ignora `page_map` (o teste de introspecção dos dataclasses continua valendo) |
| `src/artigo2md/jobqueue/schema.py` | `MAX_EVENT_BYTES`; `build_result(..., page_map=None)`; validação estrutural de `page_map` (função reutilizada pela API) |
| `src/artigo2md/worker.py` | o filho envia `page_map` no payload |
| `src/artigo2md/jobqueue/slot.py` | passa `page_map` ao `build_result`; troca para `unavailable` se o evento passar do limite |
| `src/artigo2md/api/consumer.py` | limite de corpo de evento = `MAX_EVENT_BYTES`; validação do mapa; passa o mapa ao `complete_job` |
| `src/artigo2md/store/migrations/0003_page_maps.sql` (novo) | colunas e tabela de data-model.md |
| `src/artigo2md/store/models.py`, `repository.py` | `PageMapRecord`; `Result.page_map_status/page_map_warnings/page_map`; `complete_job` e `get_result` estendidos |
| `tests/fake_store.py` | paridade com o repositório (há teste de paridade: `tests/test_fake_store_parity.py`) |
| `src/artigo2md/api/routes/results.py` | `result_to_json` com `page_map` |
| `desktop/src/lib/markdown.ts` | remove linhas de marcador antes de renderizar; `html: false` mantido |
| docs: `docs/specs/conversion-queue/contracts/queue-messages.md`, `docs/specs/project-api/contracts/http-api.md` | reconciliar com os deltas desta feature (etapa de documentação) |

### Testes (FR-017)

| Arquivo | Cobre |
|---------|-------|
| `tests/test_pagemap.py` (novo) | marcadores: inserção/remoção exata (propriedade), formas, linha já existente; mapa: invariantes, página fora do total, `unknown` sem número, ambiguidade de cabeçalho, bloco de várias páginas, página vazia, `unlocated_pages`; reserva com PDFs fpdf2 de página conhecida; falha isolada (FR-013) |
| `tests/test_engines.py` | sinais de cada adaptador com sonda leve: pymupdf (`join == to_markdown()`), MarkItDown (`\f`), MinerU `None`; Docling real atrás de `ARTIGO2MD_SLOW=1` |
| `tests/test_router.py` | qualidade, motor escolhido e tentativas iguais com e sem marcadores (FR-007); mapa do resultado mantido na troca de motor |
| `tests/test_cli.py` | `convert` grava marcadores e não grava mapa (FR-016) |
| `tests/test_web.py` | interface web legada: o Markdown devolvido traz os marcadores e nenhum mapa é guardado (FR-016) |
| `tests/test_jobqueue_schema.py`, `test_jobqueue_contract.py`, `test_jobqueue_slot.py` | campo opcional, limite de evento, `report` inalterado |
| `tests/test_api_consumer.py`, `test_api_results.py` | gravação, reentrega, mapa inválido, worker antigo, leitura idêntica |
| `tests/test_store_contract.py`, `test_store_integration.py` | migração 0003, coerência status ⇔ linha, ordem preservada (Postgres de teste) |
| `desktop/tests/markdown.test.ts` | marcadores não aparecem no render |
| medição SC-007 | script em `tools/` (padrão de `tools/measure_worker_ram.py`) que mede a cobertura por motor nos PDFs de teste e grava o relatório em `docs/specs/page-provenance/` |

## Project Structure

### Documentation (this feature)

```
docs/specs/page-provenance/
├── spec.md
├── plan.md          # este arquivo
├── research.md      # Phase 0
├── data-model.md    # Phase 1
├── quickstart.md    # Phase 1
└── contracts/
    ├── page-markers.md
    ├── queue-result-event.md
    └── http-result.md
```

### Source Code (repository root)

```
src/artigo2md/
├── engines.py            # alterado
├── pagemap.py            # novo
├── router.py             # alterado
├── worker.py             # alterado
├── jobqueue/{schema,contract,slot}.py      # alterados
├── api/consumer.py, api/routes/results.py  # alterados
└── store/{models,repository}.py, store/migrations/0003_page_maps.sql   # alterados / novo
desktop/src/lib/markdown.ts   # alterado
tests/ , desktop/tests/       # testes acima
```

**Structure Decision**: um módulo puro `pagemap.py` concentra a regra (sem importar Docling nem pymupdf4llm; só
pypdfium2, importado sob demanda). Ele roda dentro de `router.convert`, que já executa no processo filho do worker,
então o processo principal do worker continua sem importar os motores (CLAUDE.md, `worker.py`).

## Convencoes de Borda

| Camada | Case style | Validacao | Fonte da verdade |
|--------|------------|-----------|------------------|
| Markdown (marcadores) | `artigo2md:page=N` | expressão regular | `contracts/page-markers.md` |
| Evento da fila (`page_map`) | snake_case | `schema.py` (worker e API) | `contracts/queue-result-event.md` |
| DB (Postgres) | snake_case | `CHECK` + migração | `store/migrations/0003_page_maps.sql` |
| Modelos Python (`store/models.py`) | snake_case | dataclasses + `_text`/`_id` do repositório | `store/models.py` |
| API HTTP (`Result.page_map`) | snake_case | `result_to_json` | `contracts/http-result.md` |
| Cliente Rust do desktop | serde aceita campos desconhecidos | — | `desktop/src-tauri/src/api_types.rs` |

**Mapper layer**: `store/repository.py` (`_row_to_result`) converte linha ↔ modelo; `api/routes/results.py`
converte modelo ↔ JSON. Sem ORM. Offsets em code points Unicode em todas as camadas (data-model.md).

## Re-check da Constitution (pós-design)

Sem serviço, processo ou dependência nova; a única camada nova é um módulo Python. O limite de evento muda de valor
só para eventos e fica pendente de conferência com o broker (Princípio V). Todos os princípios seguem PASS.

## Riscos e pendências registradas

1. **Limite de mensagem do RabbitMQ 4.4** verificado na tarefa 1.1 (16 MiB; research D8) — `MAX_EVENT_BYTES` = 1 MiB mantido.
2. **MinerU** sem verificação de páginas (D4) — só reserva nesta feature.
3. **Caminho `pymupdf_rag`** do pymupdf4llm não verificado (D3) — teste de igualdade com volta ao caminho atual.
4. **FR-001/SC-002 alinhados na spec (ajuste pós-plan, onda-004)**: página sem posição conhecida vai para
   `unlocated_pages`, sem marcador (D7, Princípio V prevalece).
5. **Docling**: item que atravessa páginas gera marcador `pages=A-B` em vez de um marcador por página (D1).
6. **pymupdf4llm em Python 3.10**: verificado na tarefa 1.4 — o pymupdf4llm 2.0 do `uv.lock` é um pacote vazio (só
   metadados; o código vive no `pymupdf` 2.x, que exige Python >= 3.11), então o motor não existe nesse ambiente e não
   há sinal de página a tratar (research D3).
7. **Ordem de implantação (decisão dec-023)**: a API (imagem da `stack/`) tem de ser atualizada antes do worker,
   porque uma API anterior descarta evento acima de 16384 bytes (`schema.MAX_BODY_BYTES`,
   `src/artigo2md/jobqueue/schema.py:27`; `src/artigo2md/api/consumer.py:161`). A ordem é **requisito**: o worker não
   degrada o mapa para `unavailable` por conta de uma API anterior (degradar a 16384 bytes anularia a feature para
   quase todo documento real). API e worker saem do mesmo repositório e a stack local é atualizada em conjunto.
8. **Limite de mensagem do RabbitMQ**: a verificação (item 1) é tarefa **bloqueante**, anterior a qualquer mudança
   em `src/artigo2md/jobqueue/schema.py`.

## Notas de segurança (gate owasp-security, onda-004)

Mitigações a virar tarefas:

- **Limites superiores** para `page_count` (3000), `entries` (9000), `unlocated_pages` (3000) e `warnings` (20):
  valores fixados na tarefa 1.2 (data-model.md, "Limites numéricos do mapa"); excedido => `unavailable` com aviso.
- **Erro de banco ao gravar o mapa**: degrada para `unavailable` e o resultado do job é gravado mesmo assim.
- **Orçamento próprio de `annotate`** (tempo e trabalho): índice de sequências de palavras montado uma vez por
  página, por hash, e não busca de substring por bloco; ao estourar, o mapa fica `unavailable` com aviso. Teste com
  um PDF grande.
- **"Linha"** = trecho separado só por `"\n"`, com `re.fullmatch` por linha; a expressão dos marcadores é uma única
  constante, espelhada em TypeScript com teste de paridade; testes para quase-acertos e variantes com `\r` e
  espaço não separável.
- **Motivos dos avisos** vêm de uma lista fixa em português que nunca ecoa valores recebidos, truncada a
  `MAX_TEXT_CHARS` (`src/artigo2md/api/consumer.py:33`).
- **Clientes** conferem os limites dos offsets antes de fatiar e convertem code points para UTF-16.
- **Memória e latência** de `GET .../result` medidas com mapas de ~1 MiB (a consumidora da API usa
  `prefetch_count` 16, `src/artigo2md/api/broker.py:17`).
- **Fronteira de confiança**: broker só em loopback e com credenciais (`stack/compose.yaml`) — risco aceito.
  Conferido em 2026-12-02 (tarefa 7.4): as três portas da stack são publicadas como `127.0.0.1:<porta>` em texto
  fixo (`stack/compose.yaml`, serviços postgres, rabbitmq e api) e `tests/test_stack_files.py` reprova qualquer
  porta sem o prefixo `127.0.0.1:` (forma curta) ou sem `host_ip: 127.0.0.1` (forma longa); o RabbitMQ exige usuário
  e senha de `stack/.env` (nenhuma credencial versionada). **Risco aceito**: o worker e a consumidora da API confiam
  no conteúdo da fila local — um processo local com as credenciais do broker pode publicar um evento `result`
  forjado. A defesa em profundidade é a validação estrutural do mapa na API (`schema.fit_page_map`: tipos, limites,
  offsets, `page_count` igual ao do relatório), que descarta mapa inválido sem ecoar o conteúdo, mas não autentica a
  origem da mensagem.

## Complexity Tracking

Sem violações de constitution.
