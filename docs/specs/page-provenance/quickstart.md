# Quickstart: page-provenance

**Feature**: `page-provenance` | **Plan**: [plan.md](./plan.md)

PDFs de teste gerados com fpdf2 (dependência de desenvolvimento, `pyproject.toml:29`), com texto único e conhecido
por página. Nenhum documento real.

## Cenário 1 — marcadores e mapa com motor que informa páginas (US1, US3)

1. Gerar um PDF de 5 páginas, cada página com uma frase única; a página 4 em branco.
2. Converter com `artigo2md convert <pdf> --engine pymupdf` (e depois `docling`, `markitdown`).
3. **Expected (pymupdf4llm e MarkItDown no caminho de prosa)**: o Markdown tem `<!-- artigo2md:page=1 -->` ...
   `<!-- artigo2md:page=5 -->` em ordem; a frase de cada página vem depois do marcador dela; a página 4 tem
   marcador `page=4` com entrada `empty_page`, seguido direto do marcador da página 5.
4. **Expected (Docling)**: toda página está num marcador de uma página, num marcador de intervalo `pages=A-B` ou em
   `unlocated_pages`; a página 4 pode ficar dentro de um marcador de intervalo ou em `unlocated_pages`
   (research, Decisions 1 e 7).
5. **Expected (todos os motores)**: remover os marcadores devolve exatamente o Markdown que o motor produz sem a
   feature.

## Cenário 2 — motor sem informação de página usa a reserva (US2, US3)

1. Simular um resultado de motor sem `PageSignals` (ou forçar o caminho do pdfplumber no MarkItDown com uma página de
   formulário).
2. Montar o mapa.
3. **Expected**: blocos com frase única recebem a página certa e `source = fallback`; o cabeçalho repetido em todas as
   páginas fica `unknown`, sem número; nenhuma página é interpolada.

## Cenário 3 — informação contraditória (US2, cenário 4)

1. Simular sinais do motor com página 9 num PDF de 5 páginas.
2. Montar o mapa.
3. **Expected**: o trecho fica `unknown`, o aviso em português aparece em `warnings`, o job não falha.

## Cenário 4 — falha da produção do mapa (US6)

1. Forçar exceção na montagem do mapa.
2. Converter.
3. **Expected**: job concluído; Markdown e qualidade iguais aos de uma conversão sem a feature; `page_map.status =
   unavailable` com aviso em português.

## Cenário 5 — qualidade inalterada (FR-007)

1. Converter os PDFs de teste existentes (`tests/conftest.py`) com e sem a feature.
2. **Expected**: nota, aceite, tabelas, caracteres por página, avisos, motor escolhido e tentativas iguais.

## Cenário 6 — evento, gravação e leitura (US4) — fake de AMQP e Postgres de teste

1. Consumir um evento `result` com `page_map` válido (canal falso de `tests/fake_amqp.py`; banco de
   `tests/store_db.py`).
2. Ler `GET /v1/jobs/{id}/result`.
3. **Expected**: `page_map.status = present` e `page_map.map` igual ao `page_map` do evento sem `status` e
   `warnings`: mesmos `format_version`, `page_count`, `entries` (mesma ordem) e `unlocated_pages`
   ([contracts/http-result.md](./contracts/http-result.md)).
4. Reentregar o mesmo evento. **Expected**: descartado como job final; um único mapa no banco; nenhum erro de API.
5. Consumir evento com página fora do total. **Expected**: resultado gravado, `status = unavailable`, aviso.
6. Consumir evento sem `page_map` (worker antigo). **Expected**: `status = none`.

## Cenário 7 — resultado antigo e reprocessamento (US5)

1. Banco com resultado gravado antes da migração 0003.
2. Aplicar a migração e consultar. **Expected**: `page_map.status = none`; nenhum job novo criado.
3. Pedir reprocessamento (rota existente). **Expected**: job novo com mapa; resultado anterior intacto.

## Cenário 8 — Roundtrip End-to-End (borda worker ↔ API ↔ desktop) — `ARTIGO2MD_STACK=1`

1. Stack no ar (`stack/up.sh`), worker real.
2. Criar projeto, fonte e documento com o PDF de 5 páginas; pedir a conversão pela API real.
3. Ao concluir, chamar `GET /v1/documents/{id}/result` de verdade e capturar o JSON.
4. **Expected**: o JSON real tem `page_map` com os nomes e tipos de [contracts/http-result.md](./contracts/http-result.md);
   o mapa bate com os marcadores do arquivo devolvido por `GET /v1/documents/{id}/markdown`.

## Cenário 9 — app desktop não mostra marcadores

1. Renderizar com `createMarkdown()` um Markdown com marcadores (teste em `desktop/`, `npm test`).
2. **Expected**: nenhum texto `artigo2md:page` no HTML; o restante idêntico ao render sem marcadores; `html` continua
   `false`.

## Cenário 10 — ordem de implantação: API antes do worker (dec-023)

1. Atualizar a imagem da API: `sh stack/up.sh --atualizar-imagens` (a API nova aceita eventos até
   `MAX_EVENT_BYTES` e grava o mapa).
2. Só depois reiniciar o worker (`artigo2md worker`) na versão com o mapa.
3. **Expected**: eventos `result` com `page_map` acima de 16384 bytes são gravados. Com a ordem invertida, uma API
   anterior descarta o evento (`corpo-grande`) e o job fica sem resultado: por isso a ordem é requisito.
4. Worker antigo com API nova: resultado gravado com `page_map.status = none` (sem erro).

## Resultado da verificação (tarefa 8.2.4, 2026-12-04)

Executado na `main` (commit `84277b7`), com a stack real no ar (Docker Desktop 29.9.2; `sh stack/up.sh
--atualizar-imagens`; migrações 0001 a 0004 aplicadas). PDFs de teste gerados com fpdf2, apagados depois.

| # | Cenário | Resultado | Evidência |
|---|---------|-----------|-----------|
| 1 | Marcadores e mapa com motor que informa páginas | passa | `artigo2md convert` real com `pymupdf`, `markitdown` e `docling` num PDF de 5 páginas (a 4 em branco): nos três, marcadores `page=1` a `page=5` em ordem, cada frase depois do marcador da própria página e a página 4 com marcador próprio. A igualdade "sem marcadores = Markdown do motor" fica pelos testes automáticos (`tests/test_pagemap.py`, `tests/test_router.py`) |
| 2 a 5 | Reserva, contradição, falha do mapa, qualidade inalterada | passa | suíte padrão (`uv run pytest`) |
| 6 e 7 | Evento, gravação, leitura e resultado antigo | passa | suíte padrão e, com Postgres real, `ARTIGO2MD_DB_TESTS=1 uv run pytest tests/test_store_page_map_integration.py tests/test_store_integration.py tests/test_store_repository_integration.py tests/test_store_extensions_integration.py tests/test_store_migrations.py tests/test_fake_store_parity.py tests/test_store_config.py`: 150 passed |
| 8 | Roundtrip ponta a ponta (worker ↔ API ↔ banco reais) | passa | projeto, fonte e documento criados pela API real; worker nativo real; motor `docling+ocr`. `GET /v1/documents/{id}/result` devolveu `page_map` com `status = present`, `warnings = []` e `map` com `format_version = 1`, `page_count = 5`, 5 entradas (a da página 4 com `kind = empty_page`, `source = fallback`) e `unlocated_pages = []`. Cada trecho `[start:end]` do Markdown servido por `GET /v1/documents/{id}/markdown` contém a frase da página da entrada e vem depois do marcador dela. `GET /v1/jobs/{id}/result` devolveu o mesmo `page_map`. Projeto de teste removido ao final |
| 9 | App desktop não mostra marcadores | passa | `npm test` (`desktop/tests/markdown.test.ts`) |
| 10 | Ordem de implantação (API antes do worker) | passa na ordem certa; ordem invertida **não executada** | PDF de 300 páginas com `markitdown`: `page_map` de 23063 bytes em JSON (acima dos 16384 do limite anterior) gravado e lido com `status = present` e 300 entradas. A ordem invertida exigiria uma imagem da API anterior à feature e não foi montada |

Regressão com infraestrutura real em stacks descartáveis: `ARTIGO2MD_STACK=1 uv run pytest
tests/test_api_integration.py tests/test_jobqueue_integration.py`: 28 passed (worker nativo com Docling, RabbitMQ e
Postgres reais, imagem da API reconstruída do código atual).

Dois defeitos de teste apareceram só com Postgres real e foram corrigidos nesta verificação (o produto não mudou):

- `tests/test_store_page_map_integration.py::test_result_without_map_has_null_status_and_unavailable_has_no_row`
  exigia `job_page_maps` vazia no banco temporário da sessão, que outros testes também usam; passou a consultar só
  os jobs do próprio teste.
- `tests/test_store_repository_integration.py::test_atomicity_state_result_and_event_all_or_nothing` substituía
  `_row_to_result` por uma função de um argumento; a função ganhou o parâmetro `page_map` nesta feature.
