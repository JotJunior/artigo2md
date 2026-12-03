# Cobertura do mapa de páginas por motor (SC-001/SC-007)

Gerado por `tools/measure_page_provenance.py` em 2026-12-02T16:28:56+00:00 (UTC), macOS-27.2.1-arm64-arm-64bit, Python 3.12.16.

Versões: docling 2.151.1, markitdown 0.1.9, pymupdf4llm 2.1, pypdfium2 5.15.2, pdfminer.six 20260107.

PDFs de teste (verdade conhecida por construção; cada token `ZQ<página>K<n>` está na página do nome):

- `prose.pdf` — perfil prose, 8 páginas, 24 tokens, sha256 `6281e433d6167e41…`
- `tables.pdf` — perfil tables, 5 páginas, 15 tokens, sha256 `3084c48517e6a2a2…`
- `blank-page.pdf` — perfil blank-page, 6 páginas, 15 tokens, sha256 `59c37d7f8aabda5b…`

## Resultado por motor

| Motor | PDFs medidos | Trechos | Exato | Intervalo | Errado | Desconhecido | Ausente | Cobertura |
|-------|--------------|---------|-------|-----------|--------|--------------|---------|-----------|
| docling | 3 de 3 | 54 | 39 (72.2%) | 15 (27.8%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 100.0% |
| markitdown | 3 de 3 | 54 | 54 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 100.0% |
| pymupdf | 3 de 3 | 54 | 54 (100.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 0 (0.0%) | 100.0% |
| mineru | não medido (motor não instalado no ambiente) | — | — | — | — | — | — | — |

Cobertura = trechos com página informada ou reconstruída (exato + intervalo + errado) sobre o total. Errado = página inventada; SC-001 exige zero. Intervalo conta como acerto (dec-024); a fração de acertos exatos está na coluna Exato.

## Detalhe por PDF

### docling

| PDF | Status | Sinal do motor | Mapa | Exato | Intervalo | Errado | Desconhecido | Ausente | Origem (motor/reserva/desconhecida) |
|-----|--------|----------------|------|-------|-----------|--------|--------------|---------|-------------------------------------|
| prose.pdf | medido | docling-prov | present | 24 | 0 | 0 | 0 | 0 | 24/0/0 |
| tables.pdf | medido | docling-prov | present | 0 | 15 | 0 | 0 | 0 | 15/0/0 |
| blank-page.pdf | medido | docling-prov | present | 15 | 0 | 0 | 0 | 0 | 15/0/0 |

### markitdown

| PDF | Status | Sinal do motor | Mapa | Exato | Intervalo | Errado | Desconhecido | Ausente | Origem (motor/reserva/desconhecida) |
|-----|--------|----------------|------|-------|-----------|--------|--------------|---------|-------------------------------------|
| prose.pdf | medido | pdfminer-formfeed | present | 24 | 0 | 0 | 0 | 0 | 24/0/0 |
| tables.pdf | medido | nenhum | present | 15 | 0 | 0 | 0 | 0 | 0/15/0 |
| blank-page.pdf | medido | pdfminer-formfeed | present | 15 | 0 | 0 | 0 | 0 | 15/0/0 |

### pymupdf

| PDF | Status | Sinal do motor | Mapa | Exato | Intervalo | Errado | Desconhecido | Ausente | Origem (motor/reserva/desconhecida) |
|-----|--------|----------------|------|-------|-----------|--------|--------------|---------|-------------------------------------|
| prose.pdf | medido | pymupdf-chunks | present | 24 | 0 | 0 | 0 | 0 | 24/0/0 |
| tables.pdf | medido | pymupdf-chunks | present | 15 | 0 | 0 | 0 | 0 | 15/0/0 |
| blank-page.pdf | medido | pymupdf-chunks | present | 15 | 0 | 0 | 0 | 0 | 15/0/0 |
