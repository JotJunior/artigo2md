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
