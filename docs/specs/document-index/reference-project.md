# Projeto e computador de referência (SC-003, tarefa 12.3)

Gerado por `tools/measure_index_search.py report-reference` a partir dos estados gravados por `provision` (`reference-project.raw.json`); contagens exatamente como `GET /v1/projects/{id}/index` as devolveu. Método: `research.md`, Decision 8, linha "Projeto e computador de referência".

## Computador (medido pelos comandos citados, mesmo computador de `docs/specs/conversion-queue/ram-measurement.md`)

- `sysctl -n hw.model`: `Mac17,14`; `sysctl -n machdep.cpu.brand_string`: `Apple M5 Max`
- `sysctl -n hw.memsize`: 68719476736 bytes (64 GiB)
- `sw_vers`: ProductName:		macOS | ProductVersion:		27.2.1 | BuildVersion:		26B131; Python 3.12.16, arm64

## Projetos montados

| Projeto | Papel | Documentos pedidos | Documentos (total) | Indexados | Falhos | Trechos pesquisáveis | Conversão (s) | Indexação (s) | Agulhas conferidas no Markdown |
|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| 2 (`referencia-a`) | referência (SC-003, SC-001, SC-002) | 61 | 61 | 61 | 0 | 722 | 22.4 | 7.0 | 46 de 46 |
| 3 (`referencia-b`) | segundo projeto populado (12.5) | 20 | 20 | 20 | 0 | 240 | 6.1 | 4.3 | 15 de 15 |
| 4 (`referencia-escala`) | escala maior (tendência) | 401 | 401 | 401 | 0 | 4802 | 126.1 | 26.7 | 46 de 46 |

Fontes: PDFs sintéticos gerados por `tools/measure_index_corpus.py` (texto distinto por página, resposta conhecida por construção; os PDFs de `tests/make_e2e_pdfs.py` e de `tools/measure_worker_ram.py make-batch` repetem o mesmo texto em todas as páginas e não servem para saber a página certa), convertidos pelo worker de conversão e indexados pelo `embed-worker` reais (modelos em MPS), na stack isolada. Nenhum PDF de usuário; nada é afirmado sobre o acervo real.
