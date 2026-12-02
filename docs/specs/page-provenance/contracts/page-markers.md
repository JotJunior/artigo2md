# Contrato: marcadores de página no Markdown

Feature `page-provenance` · vale para app, CLI e web legada (FR-016)

## Formas

| Marcador | Significado |
|----------|-------------|
| `<!-- artigo2md:page=N -->` | o trecho seguinte é da página N (N ≥ 1) |
| `<!-- artigo2md:pages=A-B -->` | o trecho seguinte atravessa as páginas A até B (A < B) |
| `<!-- artigo2md:page=unknown -->` | a página do trecho seguinte é desconhecida (FR-003) |

Expressão de reconhecimento (uma linha inteira):
`^<!-- artigo2md:(?:page=(?:[1-9][0-9]*|unknown)|pages=[1-9][0-9]*-[1-9][0-9]*) -->$`

- **Linha** = trecho do Markdown obtido dividindo o texto **só** por `"\n"` (nenhum outro separador, como `\r`,
  conta como fim de linha).
- O reconhecimento usa `re.fullmatch` da expressão em cada linha.
- A expressão é uma única constante (`MARKER_RE_SOURCE` em `src/artigo2md/pagemap.py`), espelhada em TypeScript no app
  desktop (`MARKER_RE_SOURCE` em `desktop/src/lib/markdown.ts`), com teste de paridade que lê o arquivo Python.

## Inserção

- Um marcador é inserido somente no **início de uma linha** (posição 0 ou logo depois de `"\n"`), como o texto do
  marcador seguido de `"\n"`. Nenhum outro caractere é acrescentado, removido ou alterado.
- Fronteira de página que cai no meio de uma linha não recebe marcador próprio: a linha que a contém vira um trecho
  de várias páginas (`pages=A-B`).
- Página sem conteúdo recebe seu marcador imediatamente seguido do marcador da próxima página (ou do fim do texto).
- O `\f` do MarkItDown (pdfminer) fica no texto; o marcador é inserido antes dele, no início da linha.

## Remoção (inversa exata)

Remover todas as linhas que casam com a expressão acima, junto do `"\n"` que as termina, devolve exatamente o
Markdown que o motor produziu (FR-001). Se o Markdown do motor já tiver uma linha que casa com a expressão, os
marcadores não são inseridos, o mapa fica `unavailable` e o aviso "O Markdown do motor já contém linhas no formato
dos marcadores de página; marcadores e mapa não foram gerados." é registrado.

## Renderização

- Renderizadores que aceitam HTML não exibem comentários.
- O app desktop (markdown-it com `html: false`, `createMarkdown` em `desktop/src/lib/markdown.ts`) remove as linhas de marcador
  antes de renderizar (`stripPageMarkers`); `html` continua `false`.
- A interface web legada mostra o Markdown cru (`src/artigo2md/static/index.html`, função que carrega `/api/jobs/{id}/markdown` em `textContent`); lá os marcadores aparecem
  como texto, como qualquer outra linha do arquivo.

## Validação

Validado em 2026-12-02 pelo agente de execução (feature-00c, `page-provenance`, onda-009), conferindo cada afirmação do contrato contra o código e os testes reais:

- Formas, expressão e `re.fullmatch` por linha (só `\n`): `src/artigo2md/pagemap.py` (`MARKER_RE_SOURCE`, `make_marker`, `is_marker_line`); `tests/test_pagemap.py::test_valid_marker_forms`, `test_near_misses_are_not_markers`, `test_make_marker_forms`.
- Inserção só em início de linha e remoção como inversa exata: `insert_markers`/`strip_markers`; `test_insert_then_strip_is_exact_property` (propriedade com `\r`, `\f`, emoji).
- Markdown do motor com linha em formato de marcador: mapa `unavailable` com o aviso fixo; `test_engine_markdown_with_marker_line_is_not_confused`.
- Marcador antes do `\f` do MarkItDown: sustentado só em parte — `tests/test_engines.py::test_markitdown_formfeed_gives_one_page_per_form_feed` confirma que o segmento começa no `\f`, e a propriedade de inserção/remoção de `tests/test_pagemap.py` inclui `\f` no alfabeto; não há teste dedicado da inserção do marcador antes do `\f` (lacuna conhecida).
- Desktop: `desktop/tests/markdown.test.ts` (paridade com o Python, quase-acertos, `\r`, espaço não separável, renderização); `npm test` em `desktop/` verde na execução de 2026-12-02 (28 arquivos; 518 testes passados, 12 pulados).
- Medição com motores reais: nenhum marcador errado em 162 trechos (`../coverage-measurement.md`).
- Correção: as referências de linha antigas (`markdown.ts:38`, `index.html:202`) foram trocadas por nomes de símbolo, que não envelhecem.
