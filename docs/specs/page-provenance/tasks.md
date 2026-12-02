# Tarefas artigo2md - page-provenance (pagina de origem de cada trecho do Markdown)

Escopo: marcadores de pagina no Markdown e mapa de paginas por resultado, produzidos no worker, gravados pela `project-api` via `job-store` e expostos na consulta de resultado, com reserva pypdfium2 e pagina desconhecida nunca inventada (Principio V). Fonte: `spec.md`, `plan.md`, `research.md`, `data-model.md`, `contracts/` e `checklists/`.

**Legenda de status:**
- `[ ]` Pendente
- `[~]` Em andamento
- `[x]` Concluido
- `[!]` Bloqueado

**Legenda de criticidade:**
- `[C]` Critico - Impacto financeiro direto, de seguranca ou bloqueante
- `[A]` Alto - Funcionalidade essencial
- `[M]` Medio - Necessario mas sem urgencia imediata

---

## FASE 1 - Fundacao de requisitos e verificacoes bloqueantes

### 1.1 Verificar o limite de mensagem do RabbitMQ da stack (BLOQUEANTE) `[C]`

Ref: checklists/api.md CHK011; plan.md Riscos 1 e 8; research.md Decision 8

- [x] 1.1.1 Ler `stack/compose.yaml` e a versao/imagem do RabbitMQ para identificar a configuracao efetiva de tamanho maximo de mensagem (`max_message_size`) e citar a fonte (doc oficial da versao ou configuracao observada)
- [x] 1.1.2 Verificar na pratica, com `ARTIGO2MD_STACK=1`, que o broker da stack aceita e entrega uma mensagem de 1 MiB e registrar o resultado observado (nao supor)
- [x] 1.1.3 Registrar a fonte e o resultado em `research.md` (Decision 8), trocando 'Nao verificado' pelo dado verificado, ou propor novo valor de `MAX_EVENT_BYTES` se o broker nao aceitar 1 MiB
- [x] 1.1.4 Marcar CHK011 em `checklists/api.md` com a citacao da fonte; nenhuma mudanca em `src/artigo2md/jobqueue/schema.py` pode comecar antes desta tarefa

### 1.2 Fixar os limites numericos do mapa e do evento `[C]`

Ref: checklists/api.md CHK012; plan.md Notas de seguranca; contracts/queue-result-event.md

- [x] 1.2.1 Definir valores numericos de teto para `page_count`, `entries`, `unlocated_pages` e `warnings` (cada inteiro <= 2^31-1), justificados pelos 2000 paginas medidos e pelo `MAX_EVENT_BYTES` verificado em 1.1
- [x] 1.2.2 Registrar os valores em `contracts/queue-result-event.md`, `contracts/http-result.md` e `data-model.md`
- [x] 1.2.3 Definir a regra de rebaixamento para `unavailable` com aviso quando um limite for excedido (worker e API usam as mesmas constantes)
- [x] 1.2.4 Marcar CHK012 em `checklists/api.md` com a citacao dos valores

### 1.3 Definir o orcamento de trabalho de `annotate` e o criterio de medicao `[A]`

Ref: checklists/api.md CHK014; plan.md Notas de seguranca; spec.md FR-013

- [x] 1.3.1 Medir o custo da reserva pypdfium2 em PDFs de teste de 10, 100 e 500 paginas (script temporario) para ancorar o valor em medicao e nao em suposicao
- [x] 1.3.2 Definir o orcamento numerico (tempo de parede e trabalho, por exemplo numero maximo de sequencias de palavras indexadas) e o criterio de medicao
- [x] 1.3.3 Registrar o orcamento e o criterio em `plan.md` (Technical Context, Performance Goals) e em `research.md`
- [x] 1.3.4 Definir o aviso em portugues emitido ao estourar o orcamento (mapa `unavailable`)
- [x] 1.3.5 Marcar CHK014 em `checklists/api.md`

### 1.4 Verificar o comportamento do pymupdf4llm 2.0 (Python 3.10) `[A]`

Ref: checklists/requirements.md CHK034; plan.md Riscos 6; uv.lock

- [x] 1.4.1 Confirmar no `uv.lock` qual versao do pymupdf4llm e resolvida em Python 3.10 e qual em Python >= 3.11
- [x] 1.4.2 Sondar em ambiente Python 3.10 se `page_chunks=True` existe e se `join(chunks) == to_markdown()` na 2.0, citando a saida observada
- [x] 1.4.3 Registrar o resultado em `research.md` (Decision 3); se a 2.0 nao oferecer o sinal, documentar que vale apenas a reserva nesse ambiente
- [x] 1.4.4 Marcar CHK034 em `checklists/requirements.md`

### 1.5 Ajustar spec conforme dec-023, dec-024 e dec-025 `[M]`

Ref: dec-023, dec-024, dec-025; checklists/requirements.md CHK031, CHK032, CHK035; checklists/api.md CHK013

- [x] 1.5.1 Editar SC-001: trecho ligado a intervalo `pages=A-B` que contem a pagina correta conta como acerto; a medicao reporta tambem a fracao de acertos exatos (dec-024)
- [x] 1.5.2 Acrescentar ao spec um glossario: 'trecho' = entrada do mapa, e alinhar FR-002 e US1 a esse termo (CHK035)
- [x] 1.5.3 Editar SC-007: motor nao instalado no ambiente de teste (MinerU) e registrado como 'nao medido', sem valor numerico (dec-025)
- [x] 1.5.4 Registrar em `plan.md` Riscos 7 a decisao dec-023: a ordem de implantacao (API antes do worker) e requisito; o worker nao degrada o mapa por conta de API anterior
- [x] 1.5.5 Marcar CHK013, CHK031, CHK032 e CHK035 nos checklists com a citacao das decisoes

---

## FASE 2 - Marcadores e nucleo `pagemap`

### 2.1 Marcadores de pagina: constante unica, insercao e remocao exata `[C]`

Ref: spec.md FR-001, FR-016; contracts/page-markers.md; plan.md Notas de seguranca (linha e regex)

- [x] 2.1.1 Criar `src/artigo2md/pagemap.py` com a expressao dos marcadores como unica constante (formas `page=N`, `pages=A-B`, `page=unknown`)
- [x] 2.1.2 Implementar insercao de marcador em linha propria e remocao inversa exata, definindo 'linha' como trecho separado so por `\n` com `re.fullmatch` por linha
- [x] 2.1.3 Tratar linha de marcador ja existente no texto do motor sem confundi-la com marcador inserido (contrato)
- [x] 2.1.4 Testes em `tests/test_pagemap.py`: propriedade `remover(inserir(md)) == md`, formas validas, quase-acertos, variantes com `\r` e espaco nao separavel
- [x] 2.1.5 Teste de que um texto do PDF que imita marcador nao e tratado como marcador valido do mapa

### 2.2 Tipos `PageSignals` e `PageMap` e validacao de sinais do motor `[A]`

Ref: spec.md FR-014; data-model.md (PageSignals, PageMap, invariantes 4 e 5)

- [x] 2.2.1 Definir dataclasses `PageSignals`, `PageMapEntry` e `PageMap` com `format_version=1`, `status`, `page_count`, `entries`, `unlocated_pages`, `warnings`
- [x] 2.2.2 Validar sinais do motor contra `1..analysis.pages`: pagina fora do intervalo vira `unknown` com aviso em portugues de lista fixa
- [x] 2.2.3 Serializar o mapa para dict compativel com o evento (snake_case)
- [x] 2.2.4 Testes: pagina fora do total, `unknown` sem numero, `source = unknown` implica `pages = []`

### 2.3 Reserva pypdfium2 por evidencia de texto com indice por hash `[A]`

Ref: spec.md FR-005, FR-003; research.md Decision 5; plan.md Notas de seguranca (orcamento)

- [x] 2.3.1 Extrair o texto por pagina com pypdfium2 (importado sob demanda) e normalizar para comparacao
- [x] 2.3.2 Montar uma vez por pagina um indice por hash de sequencias de palavras, sem busca de substring por bloco
- [x] 2.3.3 Atribuir pagina a um bloco somente com evidencia unica; ambiguidade (por exemplo cabecalho repetido) resulta em `unknown`
- [x] 2.3.4 Aplicar o orcamento de trabalho definido em 1.3: ao estourar, interromper e sinalizar `unavailable` com aviso
- [x] 2.3.5 Testes com PDFs fpdf2 de pagina conhecida: acerto, ambiguidade de cabecalho, bloco de varias paginas, pagina vazia
- [x] 2.3.6 Teste com um PDF grande verificando que o orcamento e respeitado

### 2.4 `annotate`: montagem do mapa, invariantes e falha isolada `[A]`

Ref: spec.md FR-002, FR-003, FR-006, FR-013, FR-014; data-model.md invariantes 1 a 3

- [x] 2.4.1 Implementar `annotate(pdf, analysis, best)` combinando sinais do motor e reserva, inserindo marcadores e calculando offsets finais em code points
- [x] 2.4.2 Aplicar o rebaixamento a `unknown` para bloco localizado em pagina menor que a ultima localizada, com aviso, sem reordenar
- [x] 2.4.3 Preencher `unlocated_pages` para paginas sem posicao conhecida, sem marcador e sem inventar posicao (research Decision 7)
- [x] 2.4.4 Validar os invariantes 1 a 4 numa so passada sobre listas ordenadas, sem materializar `range(1, page_count + 1)`
- [x] 2.4.5 Envolver tudo em `try/except`: qualquer falha ou estouro de orcamento gera mapa `unavailable` com aviso em portugues, mantendo o Markdown sem marcadores
- [x] 2.4.6 Testes: invariantes, falha simulada (FR-013, SC-004), `unlocated_pages`, texto fora dos marcadores identico ao original (FR-001)

---

## FASE 3 - Adaptadores de motor, roteador, CLI e web legada

### 3.1 Sinais de pagina no adaptador Docling `[A]`

Ref: spec.md FR-004; research.md Decision 1

- [x] 3.1.1 Adicionar `EngineOutput.pages: PageSignals | None` em `src/artigo2md/engines.py`
- [x] 3.1.2 Exportar o Docling com sentinela e devolver segmentos com `prov.page_no`, sem alterar o Markdown final fora dos marcadores
- [x] 3.1.3 Item que atravessa paginas gera marcador `pages=A-B` (plan Riscos 5)
- [x] 3.1.4 Teste de sinal com sonda leve; Docling real atras de `ARTIGO2MD_SLOW=1`

### 3.2 Sinais de pagina nos adaptadores MarkItDown e pymupdf4llm `[A]`

Ref: spec.md FR-004; research.md Decisions 2 e 3; plan.md Riscos 3 e 6

- [x] 3.2.1 MarkItDown: detectar `\f` do pdfminer so no caminho de prosa; `None` no caminho do pdfplumber ou com sinal inconsistente
- [x] 3.2.2 pymupdf4llm: usar `page_chunks=True` e garantir `join(chunks) == to_markdown()`; se diferir, voltar ao caminho atual sem sinal
- [x] 3.2.3 Tratar o ambiente Python 3.10 (pymupdf4llm 2.0) conforme o resultado de 1.4
- [x] 3.2.4 Testes em `tests/test_engines.py`: igualdade do pymupdf, `\f` do MarkItDown e sinal inconsistente

### 3.3 MinerU sem sinal de pagina e integracao no roteador `[A]`

Ref: spec.md FR-004, FR-007; research.md Decision 4; plan.md fluxo (worker e CLI)

- [x] 3.3.1 MinerU: `pages=None`; nenhuma pagina atribuida sem a reserva
- [x] 3.3.2 Adicionar `ConversionResult.page_map` em `src/artigo2md/router.py` e chamar `pagemap.annotate` depois da escolha do melhor resultado
- [x] 3.3.3 `report()` passa a remover tambem `page_map`; a avaliacao de qualidade segue sobre o Markdown sem marcadores
- [x] 3.3.4 Testes em `tests/test_router.py`: qualidade, motor escolhido e tentativas iguais com e sem marcadores (FR-007, SC-003); mapa mantido na troca de motor

### 3.4 CLI e web legada com marcadores sem mapa `[M]`

Ref: spec.md FR-016; plan.md Testes

- [x] 3.4.1 `artigo2md convert` grava o Markdown com marcadores e descarta o mapa
- [x] 3.4.2 Interface web legada devolve o Markdown com marcadores e nao guarda mapa
- [x] 3.4.3 Testes em `tests/test_cli.py` e `tests/test_web.py`
- [x] 3.4.4 Confirmar que o processo principal do worker continua sem importar docling/pymupdf4llm

---

## FASE 4 - Worker e contrato do evento da fila

### 4.1 Contrato e schema do evento `result` com `page_map` `[C]`

Ref: spec.md FR-008, FR-014; contracts/queue-result-event.md; plan.md Riscos 8 (depende de 1.1 e 1.2)

- [x] 4.1.1 Declarar `MAX_EVENT_BYTES` (valor verificado em 1.1) e os limites de 1.2 em `src/artigo2md/jobqueue/schema.py`
- [x] 4.1.2 `build_result(..., page_map=None)` com validacao estrutural reutilizavel pela API
- [x] 4.1.3 `_report_kinds` em `src/artigo2md/jobqueue/contract.py` ignora `page_map`, preservando o teste de introspecao dos dataclasses
- [x] 4.1.4 Rebaixar para `unavailable` com aviso quando o evento passar do limite
- [x] 4.1.5 Testes em `tests/test_jobqueue_schema.py` e `tests/test_jobqueue_contract.py`: campo opcional, limite de evento, `report` inalterado, tipos e limites invalidos

### 4.2 Worker e slot publicam o mapa `[A]`

Ref: spec.md FR-008, FR-013; plan.md Mudancas por arquivo (worker.py, slot.py)

- [x] 4.2.1 O filho `spawn` em `src/artigo2md/worker.py` envia `page_map` no payload ao pai
- [x] 4.2.2 `slot._process` passa `page_map` ao `build_result` e grava o Markdown com marcadores
- [x] 4.2.3 Teste em `tests/test_jobqueue_slot.py`: mapa no evento, troca para `unavailable` acima do limite, falha do mapa nao falha o job
- [x] 4.2.4 Teste de que o worker nao importa banco nem rede externa (FR-008)

---

## FASE 5 - Persistencia e API

### 5.1 Migracao `0003_page_maps.sql` e camada `store` `[A]`

Ref: spec.md FR-009, FR-010, FR-012; data-model.md; plan.md Mudancas por arquivo (store)

- [x] 5.1.1 Criar `src/artigo2md/store/migrations/0003_page_maps.sql` com colunas em `job_results` e tabela `job_page_maps` e seus `CHECK`
- [x] 5.1.2 `PageMapRecord` e campos novos em `Result` (`page_map_status`, `page_map_warnings`, `page_map`) em `src/artigo2md/store/models.py`
- [x] 5.1.3 Estender `complete_job` e `get_result` em `repository.py`: mapa, resultado, evento na mesma transacao; coerencia status <=> linha
- [x] 5.1.4 Erro de banco ao gravar o mapa degrada para `unavailable` e grava o resultado do job mesmo assim
- [x] 5.1.5 Paridade em `tests/fake_store.py` e `tests/test_fake_store_parity.py`
- [x] 5.1.6 Testes em `tests/test_store_contract.py` e `tests/test_store_integration.py` (Postgres de teste): migracao, ordem preservada, leitura identica (SC-005), resultados antigos com `NULL`

### 5.2 Consumidora da API: validacao e gravacao do mapa `[C]`

Ref: spec.md FR-009, FR-014; contracts/queue-result-event.md Validacao na API; plan.md Notas de seguranca

- [x] 5.2.1 Limite de corpo de evento = `MAX_EVENT_BYTES` em `src/artigo2md/api/consumer.py`
- [x] 5.2.2 Validar o mapa (estrutura, limites, offsets, `page_count == report.analysis.pages`) antes de gravar; invalido => `unavailable` com aviso e resultado gravado
- [x] 5.2.3 Motivos dos avisos vem de lista fixa em portugues, nunca ecoam valores recebidos e sao truncados a `MAX_TEXT_CHARS`
- [x] 5.2.4 Testes em `tests/test_api_consumer.py`: gravacao, reentrega sem duplicacao (SC-005), mapa invalido, worker antigo (sem campo), limites

### 5.3 Consulta de resultado com `page_map` `[A]`

Ref: spec.md FR-010, FR-012; contracts/http-result.md

- [x] 5.3.1 `result_to_json` em `src/artigo2md/api/routes/results.py` acrescenta `page_map` com estado `present`, `unavailable` ou `none`
- [x] 5.3.2 Resultado anterior a feature indica 'sem mapa de paginas' sem representar a ausencia como mapa vazio
- [x] 5.3.3 Testes em `tests/test_api_results.py`: tres estados, leitura identica, resultado antigo (SC-006)
- [x] 5.3.4 Teste de reprocessamento: novo resultado com mapa e job anterior intacto (FR-011)
- [x] 5.3.5 Conferir que a API atualizada continua cobrindo o contrato em `tests/test_api_contract_coverage.py`

### 5.4 Ordem de implantacao API antes do worker (dec-023) `[A]`

Ref: dec-023; checklists/api.md CHK013; plan.md Riscos 7; contracts/queue-result-event.md Ordem de implantacao

- [x] 5.4.1 Documentar em `contracts/queue-result-event.md` e `stack/` (README ou `up.sh`, onde couber) que a imagem da API deve ser atualizada antes do worker
- [x] 5.4.2 Verificar contra o validador anterior (revisao `main`) se o campo `page_map` desconhecido e tolerado em evento pequeno, registrando o resultado observado
- [x] 5.4.3 Teste que caracteriza o descarte conhecido de evento acima de 16384 bytes por API anterior, sem esconder o risco, e que worker antigo + API nova segue valido (FR-010)
- [x] 5.4.4 Registrar no `quickstart.md` o passo de implantacao ordenado

---

## FASE 6 - App desktop e consumidores

### 6.1 Desktop oculta as linhas de marcador e espelha a regex `[C]`

Ref: spec.md FR-016; contracts/page-markers.md Renderizacao; plan.md Notas de seguranca

- [x] 6.1.1 `desktop/src/lib/markdown.ts` remove linhas de marcador antes de renderizar, mantendo `html: false`
- [x] 6.1.2 Espelhar a regex unica do Python em TypeScript e criar teste de paridade entre as duas expressoes (mesmos casos validos e invalidos)
- [x] 6.1.3 Testes em `desktop/tests/markdown.test.ts`: marcadores nao aparecem, quase-acertos permanecem visiveis, variantes com `\r` e espaco nao separavel
- [x] 6.1.4 Rodar `npm test` em `desktop/`

### 6.2 Utilitario de offsets seguro para clientes `[M]`

Ref: plan.md Notas de seguranca (clientes); data-model.md Offsets em code points

- [x] 6.2.1 Criar utilitario TypeScript (`desktop/src/lib/pagemap.ts`) que confere `0 <= start <= end <= length` antes de fatiar
- [x] 6.2.2 Converter offsets de code points para UTF-16 (e documentar a conversao para bytes UTF-8 em Rust)
- [x] 6.2.3 Testes com emoji, caracteres combinados e offsets fora do limite
- [x] 6.2.4 Confirmar que `desktop/src-tauri/src/api_types.rs` aceita o campo novo (serde tolera campos desconhecidos) com teste em `cargo test --locked`

---

## FASE 7 - Medicao, validacao de contratos e seguranca

### 7.1 Script de medicao de cobertura SC-007 `[A]`

Ref: spec.md SC-007; checklists/requirements.md CHK033; dec-025; tools/measure_worker_ram.py

- [x] 7.1.1 Criar script versionado em `tools/` (padrao de `tools/measure_worker_ram.py`) que mede a cobertura do mapa por motor em PDFs de teste e as paginas corretas
- [x] 7.1.2 Reportar a fracao de acertos exatos e de acertos em intervalo (dec-024) e a parcela `unknown`
- [x] 7.1.3 Motor ausente (MinerU) e registrado como 'nao medido', sem valor numerico (dec-025)
- [x] 7.1.4 Gravar o relatorio versionado em `docs/specs/page-provenance/` e substituir os numeros da sonda preliminar em `research.md`
- [x] 7.1.5 Teste do script no padrao de `tests/test_measure_worker_ram.py`
- [x] 7.1.6 Marcar CHK033 em `checklists/requirements.md`

### 7.2 Validar os tres contratos marcados PROPOSTA `[A]`

Ref: checklists/api.md CHK015; contracts/page-markers.md, queue-result-event.md, http-result.md

- [x] 7.2.1 Apos implementar as fases 2 a 5, conferir cada contrato contra o codigo e os testes reais
- [x] 7.2.2 Remover a marca `[PROPOSTA — a validar na implementacao]` onde confirmado e corrigir o contrato onde divergir
- [x] 7.2.3 Registrar data, responsavel (agente de execucao) e evidencia da validacao em cada contrato
- [x] 7.2.4 Marcar CHK015 em `checklists/api.md`

### 7.3 Medir memoria e latencia de `GET .../result` com mapas de ~1 MiB `[A]`

Ref: plan.md Notas de seguranca (memoria e latencia); src/artigo2md/api/broker.py (prefetch_count 16)

- [x] 7.3.1 Criar teste/script que grava e le mapas de ~1 MiB pela camada `store` e pela rota de resultado
- [x] 7.3.2 Medir memoria e latencia e registrar os numeros observados em `research.md`
- [x] 7.3.3 Verificar o efeito com `prefetch_count` 16 na consumidora
- [x] 7.3.4 Se estourar o orcamento, reduzir os limites de 1.2 e registrar decisao

### 7.4 Registrar a fronteira de confianca (risco aceito) `[M]`

Ref: plan.md Notas de seguranca (fronteira de confianca); stack/compose.yaml

- [x] 7.4.1 Documentar em `plan.md` que o broker so escuta em loopback e com credenciais (`stack/compose.yaml`)
- [x] 7.4.2 Conferir em `tests/test_stack_files.py` que as portas continuam em `127.0.0.1`
- [x] 7.4.3 Registrar o risco aceito de worker/consumidor confiarem na fila local

---

## FASE 8 - Documentacao, reconciliacao e gates finais

### 8.1 Reconciliar specs anteriores `[M]`

Ref: plan.md Mudancas por arquivo (docs)

- [x] 8.1.1 Atualizar `docs/specs/conversion-queue/contracts/queue-messages.md` com o campo `page_map` e o limite de evento
- [x] 8.1.2 Atualizar `docs/specs/project-api/contracts/http-api.md` com o campo `page_map` do resultado
- [x] 8.1.3 Registrar a mudanca de comportamento (marcadores no Markdown, resultado do job) em `docs/specs/job-store` se aplicavel
- [x] 8.1.4 Atualizar `CLAUDE.md` e `README.md` se o mapa do repositorio mudar (modulo `pagemap.py`)

### 8.2 Gates de testes e validacao do quickstart `[C]`

Ref: constitution.md principio IV; CLAUDE.md regras do projeto; quickstart.md

- [x] 8.2.1 Rodar `uv run pytest` sem Docker e confirmar que a suite anterior segue verde (SC-003)
- [x] 8.2.2 Rodar `cargo test --locked` em `desktop/src-tauri` com `~/.cargo/bin` no `PATH`
- [x] 8.2.3 Rodar `npm test` em `desktop/`
- [ ] 8.2.4 Executar o roteiro de `quickstart.md` e, se possivel, `ARTIGO2MD_STACK=1` para o fluxo com broker e banco reais
- [x] 8.2.5 Revisar o diff contra o Principio V: nenhum nome de campo, endpoint ou valor sem fonte rastreavel

---

## Matriz de Dependencias

```mermaid
flowchart TD
    F1[Fase 1 - Fundacao de requisitos e verificacoes]
    F2[Fase 2 - Marcadores e nucleo pagemap]
    F3[Fase 3 - Adaptadores, roteador, CLI e web]
    F4[Fase 4 - Worker e contrato da fila]
    F5[Fase 5 - Persistencia e API]
    F6[Fase 6 - App desktop]
    F7[Fase 7 - Medicao, contratos e seguranca]
    F8[Fase 8 - Documentacao e gates finais]

    F1 --> F2
    F1 --> F4
    F2 --> F3
    F3 --> F4
    F4 --> F5
    F2 --> F6
    F5 --> F7
    F3 --> F7
    F6 --> F8
    F7 --> F8
```

Nota: a tarefa 1.1 (limite do RabbitMQ) bloqueia qualquer mudanca em `src/artigo2md/jobqueue/schema.py` (tarefa 4.1).

## Resumo Quantitativo

| Fase | Tarefas | Subtarefas | Criticidade |
|------|---------|------------|-------------|
| 1 - Fundacao de requisitos e verificacoes bloqueantes | 5 | 22 | C |
| 2 - Marcadores e nucleo `pagemap` | 4 | 21 | A |
| 3 - Adaptadores de motor, roteador, CLI e web legada | 4 | 16 | A |
| 4 - Worker e contrato do evento da fila | 2 | 9 | A |
| 5 - Persistencia e API | 4 | 19 | A |
| 6 - App desktop e consumidores | 2 | 8 | M |
| 7 - Medicao, validacao de contratos e seguranca | 4 | 17 | A |
| 8 - Documentacao, reconciliacao e gates finais | 2 | 9 | A |
| **Total** | **27** | **121** | - |

## Escopo Coberto

| Item | Descricao | Fase |
|------|-----------|------|
| FR-001, FR-003, FR-005, FR-006 | Marcadores, pagina desconhecida, reserva pypdfium2 e procedencia | 2 |
| FR-002, FR-004, FR-007, FR-016 | Sinais por motor, mapa no resultado, qualidade inalterada, CLI e web legada | 3 |
| FR-008, FR-013, FR-014 | Worker publica o mapa, falha isolada, validacao em dois niveis | 2, 4, 5 |
| FR-009, FR-010, FR-011, FR-012 | Persistencia atomica, resultados antigos, reprocessamento, leitura identica | 5 |
| FR-015, FR-017 | Mensagens em portugues e testes sem Docker | 2 a 6, 8 |
| SC-001 a SC-007 | Criterios de sucesso, incluindo medicao versionada por motor | 1, 3, 7, 8 |
| CHK011, CHK012, CHK014, CHK015, CHK033, CHK034 | Gaps de checklist convertidos em tarefas | 1, 7 |
| CHK013, CHK031, CHK032, CHK035 | Ambiguidades resolvidas por dec-023, dec-024 e dec-025 | 1, 5 |
| Notas de seguranca (plan.md) | Limites superiores, degradacao por erro de banco, orcamento de `annotate`, regex unica e paridade, avisos de lista fixa, offsets nos clientes, memoria e latencia, fronteira de confianca | 1 a 7 |
| Tier de entrega usado na geracao deste backlog | Nao informado nos args (feature-00c nao propaga o tier); backlog completo | - |

## Escopo Excluido

| Item | Descricao | Motivo |
|------|-----------|--------|
| CHK016 | Aceite do formato de marcador como interface estavel para `document-index` e `desktop-chat` | Decisao do dono do produto (`{humano}`); pendente de decisao humana |
| CHK017 | Adequacao do teto de 1 MiB por evento para documentos longos | Decisao do dono do produto (`{humano}`); pendente de decisao humana |
| CHK036 | Aceitar marcadores visiveis na CLI e na web legada | Decisao do dono do produto (`{humano}`); pendente de decisao humana |
| CHK037 | Documentos antigos so ganham mapa ao reprocessar | Decisao do dono do produto (`{humano}`); pendente de decisao humana |
| Reprocesso em massa | Gerar mapa para todo o acervo antigo | Fora do escopo (FR-011): so reprocessamento pedido |
| Medicao do MinerU | Cobertura numerica do MinerU | Motor opcional nao instalado; registrado como 'nao medido' (dec-025) |
| Consumo do mapa pelo chat/indice | Uso do mapa em `document-index` e `desktop-chat` | Features futuras (spec Origem) |


---

## FASE 9 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 9.1 Página vazia informada pelo motor absorve o espaço seguinte e derruba o mapa `[C]`

Ref: task 2.4 (FR-001, FR-002, FR-004; US1) · tipo: `contradicts` · severidade: `HIGH`

Em `src/artigo2md/pagemap.py`, `_spans_from_signals.add_gap` estende `spans[-1].end` sobre trecho só de espaço
em branco mesmo quando `spans[-1]` é a página vazia (`kind="empty_page"`) recém-criada. Com o Markdown do
MarkItDown `"um texto\n\n\f\n\n\ftres texto"` e os sinais `(0,10,[1]),(10,10,[2]),(13,23,[3])` (fixture de
`tests/test_engines.py`), o span da página 2 fica `(10,13)`; `_validate` exige `start == end` para página vazia e
levanta "página vazia inválida", então `annotate` devolve o mapa indisponível e o Markdown sem marcadores. A spec
pede marcadores e mapa para páginas vazias (FR-001/FR-002, caso de borda "Página sem texto"). Nenhum teste roda
`annotate` sobre essa forma de saída do adaptador, nem confere que a linha de marcador fica antes do `\f`.

- [x] 9.1.1 Corrigir `src/artigo2md/pagemap.py` conforme task 2.4: espaço em branco após uma página vazia não pode estender o span `empty_page` (vai para o trecho anterior de conteúdo ou para o seguinte)
- [x] 9.1.2 Teste de regressão em `tests/test_pagemap.py` com a saída do MarkItDown com página vazia (`"\f\n\n\f"`) passando por `annotate`: mapa `available`, entrada `empty_page` com `start == end` e linhas de marcador antes de cada `\f`

<!-- converge-key: caed94dc086d -->

### 9.2 Validador do mapa aceita páginas não consecutivas ou repetidas numa entrada `[A]`

Ref: task 5.2 (FR-014 b; US4 cenário 6) · tipo: `partial` · severidade: `MEDIUM`

`check_page_map` em `src/artigo2md/jobqueue/schema.py`, usado pela API antes de gravar, aceita uma entrada com
páginas `[1,3]` e outra com `[1,1,2,3]`. `data-model.md` (entidade PageMapEntry) exige páginas crescentes e
consecutivas. `_validate` em `src/artigo2md/pagemap.py` só confere que as páginas não decrescem. Completar exige
apenas acrescentar a checagem.

- [x] 9.2.1 Implementar em `src/artigo2md/jobqueue/schema.py` (e em `_validate` de `src/artigo2md/pagemap.py`) a recusa de páginas repetidas ou não consecutivas numa entrada, conforme `data-model.md`, com testes em `tests/test_jobqueue_schema.py` e `tests/test_pagemap.py`

<!-- converge-key: 938ecde5b71a -->

### 9.3 Regra de evidência do recurso de reserva sem registro nos artefatos `[C]`

Ref: task 2.3 (FR-005; US3) · tipo: `partial` · severidade: `HIGH`

`src/artigo2md/pagemap.py` usa `NGRAM_WORDS = 5` e `MIN_EVIDENCE_FRACTION = 0.5` como regra de evidência da
reserva pypdfium2, ainda marcadas `[PROPOSTA]` no código. O valor 0.5 não aparece em `spec.md`, `plan.md` nem
`research.md`, e só foi medido em PDFs sintéticos com tokens únicos. FR-005 exige atribuir página só com evidência;
o critério que define "evidência" precisa estar documentado e justificado.

- [x] 9.3.1 Registrar em `docs/specs/page-provenance/research.md` a regra de evidência da reserva (n-gramas de 5 palavras, fração mínima 0.5), com a justificativa e a medição de `coverage-measurement.md`; manter `[PROPOSTA]` no código e no documento enquanto o dono do produto não ratificar o valor

<!-- converge-key: d87bab5ea643 -->

### 9.4 Rótulos e afirmações desatualizados na Decision 8 e no contrato do evento `[A]`

Ref: task 1.1 (FR-008; US4) · tipo: `contradicts` · severidade: `MEDIUM`

`docs/specs/page-provenance/research.md` ainda rotula `MAX_EVENT_BYTES` = 1 MiB como `[PROPOSTA]` (linha ~212) logo
antes do parágrafo "Verificado (tarefa 1.1, onda-007)" que o confirma; a versão "RabbitMQ 4.4.1" vem de uma instância
efêmera, enquanto `stack/compose.yaml:30` usa a tag flutuante `rabbitmq:4.4-management`. Em
`contracts/queue-result-event.md`, o tamanho "474 bytes" do evento de teste (tarefa 5.4.2) não tem comando ou
transcrição que permita reproduzi-lo.

- [x] 9.4.1 Corrigir `docs/specs/page-provenance/research.md` conforme task 1.1: remover o `[PROPOSTA]` já verificado, deixar explícito que 4.4.1 é a versão observada da tag flutuante `rabbitmq:4.4-management` na data da verificação
- [x] 9.4.2 Em `docs/specs/page-provenance/contracts/queue-result-event.md`, registrar o comando que reproduz o evento de 474 bytes (sem a stack), ou remover o número se não for reproduzível

<!-- converge-key: 658120f918a2 -->


## FASE 10 - Convergência

> Fase gerada automaticamente pela skill `converge` (reconciliação
> spec-vs-código). Cada tarefa abaixo corresponde a um achado (`Gap`)
> entre o que `spec.md`/`plan.md`/`tasks.md` descreveram e o estado
> presente do código. Tarefas sem o prefixo `[Revisar]` são acionáveis
> (`missing`/`partial`/`contradicts`); tarefas com `[Revisar]` são item de
> revisão (`unrequested`, FR-013) — nunca "implementar", o código já
> existe. Append-only: esta fase nunca reescreve fases/tarefas anteriores
> do arquivo (FR-009).

### 10.1 Números da sonda preliminar ainda prometem substituição que só ocorreu para a cobertura `[A]`

Ref: task 7.1.4 (SC-007) · tipo: `partial` · severidade: `MEDIUM`

A nota "Valores da sonda" de `docs/specs/page-provenance/research.md` (linhas 16-19) diz que todo número da sonda
exploratória (contagens de quebras e de `\f`, listas de `prov`, tamanhos de mapa, tabela de cobertura) seria refeito
"com script versionado em `tools/`" e substituído. Só a tabela de cobertura foi substituída (seção "Cobertura medida
por motor", com `tools/measure_page_provenance.py`). As Decisions 1, 2, 3 e 8 (linhas ~33, ~73, ~98 e ~220) e
`plan.md` (Scale/Scope, linhas 28-29, e a linha do princípio V, linha 44) ainda repetem a promessa de substituição. Os
tamanhos de mapa da Decision 8 têm hoje medição reproduzível em `tests/test_jobqueue_schema.py`
(`test_worst_case_page_map_fits_the_event_limit`, pior caso descrito em `data-model.md`), que `research.md` e
`plan.md` não referenciam.

- [x] 10.1.1 Atualizar `docs/specs/page-provenance/research.md` e `docs/specs/page-provenance/plan.md` conforme task 7.1.4: onde houver medição versionada (script em `tools/` ou teste), citá-la no lugar da promessa; onde não houver, declarar o número como histórico da sonda, sem promessa de substituição. Não escrever número que não venha de comando executado e citável (Princípio V)

<!-- converge-key: 3eefc7309351 -->
