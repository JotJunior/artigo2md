# Data Model: page-provenance

**Feature**: `page-provenance` | **Date**: 2026-12-02 | **Plan**: [plan.md](./plan.md)

> Formato novo, desenhado nesta feature: **[PROPOSTA — a validar na implementação]**. Nomes de campos em inglês
> (regra do projeto); textos ao usuário em português. Tabelas e colunas já existentes citam a migração de origem.

## Entity: PageMap (mapa de páginas)

Um por resultado de job concluído no caminho do app desktop. Na CLI e na web legada ele é calculado (para pôr os
marcadores) e descartado.

| Campo | Tipo | Obrigatório | Regra |
|-------|------|-------------|-------|
| `format_version` | int | sim | `1` |
| `status` | `"present"` \| `"unavailable"` | sim | `unavailable` quando a produção falhou, o mapa foi descartado na validação ou o evento passaria do limite (FR-013, FR-014) |
| `page_count` | int | sim | total de páginas do PDF contado pelo pypdfium2; na API, igual a `report.analysis.pages` |
| `entries` | list[PageMapEntry] | sim | vazia quando `status = unavailable`; em ordem crescente de `start`, sem sobreposição |
| `unlocated_pages` | list[int] | sim | páginas sem posição conhecida no Markdown, em ordem crescente (research, Decision 7) |
| `warnings` | list[str] | sim | avisos em português (FR-015); cada um com até 2000 caracteres: o worker trunca os avisos mais longos, e a API aplica o mesmo corte de `MAX_TEXT_CHARS = 2000` (`src/artigo2md/api/consumer.py:33`) aos textos que grava |

## Limites numéricos do mapa (tarefa 1.2)

Constantes únicas em `src/artigo2md/jobqueue/schema.py`, usadas pelo worker (ao publicar) e pela API (ao validar).
Cada valor é um inteiro bem abaixo de 2^31-1.

| Constante | Valor | Justificativa |
|-----------|-------|---------------|
| `MAX_PAGE_MAP_PAGES` (teto de `page_count`) | 3000 | 1,5 x as 2000 páginas medidas (research, Decision 8) |
| `MAX_PAGE_MAP_ENTRIES` (teto de `entries`) | 9000 | 3 entradas por página no teto de páginas, o pior caso medido (research, Decision 8) |
| `MAX_PAGE_MAP_UNLOCATED` (teto de `unlocated_pages`) | 3000 | no máximo uma por página |
| `MAX_PAGE_MAP_WARNINGS` (teto de `warnings`) | 20 | lista fixa de avisos em português; cada um truncado a `MAX_TEXT_CHARS` = 2000 |
| `MAX_EVENT_BYTES` | 1048576 | verificado contra o broker (16 MiB; research, Decision 8) |

Pior caso construído (3000 páginas, 9000 entradas com offsets de 7 dígitos, 3000 páginas não localizadas, 20 avisos de
2000 caracteres com acento): evento `result` de 847110 bytes (0,81 do `MAX_EVENT_BYTES`; com avisos de 4 bytes por
caractere, cerca de 0,89). Os limites são, portanto, coerentes entre si: um mapa dentro de todos eles cabe no evento.

**Rebaixamento (worker e API, mesmas constantes)**: se qualquer teto for excedido, ou o evento serializado passar de
`MAX_EVENT_BYTES`, o mapa vira `status = "unavailable"` com `entries = []`, `unlocated_pages = []` e o aviso fixo "O
mapa de páginas excedeu os limites de tamanho e não foi gravado." (o `page_count` informado é mantido se for inteiro
dentro de 1..2^31-1; senão o mapa é descartado como inválido). O resultado do job é gravado mesmo assim (FR-013).

## Entity: PageMapEntry (entrada do mapa)

| Campo | Tipo | Regra |
|-------|------|-------|
| `start` | int | início do trecho, em code points Unicode, no Markdown **gravado** (com marcadores); inclusivo |
| `end` | int | fim do trecho, exclusivo; `start <= end <= len(markdown)` |
| `pages` | list[int] | páginas de origem, crescentes e consecutivas, cada uma em `1..page_count`; vazia quando `source = unknown` |
| `kind` | `"content"` \| `"empty_page"` | `empty_page`: página sem conteúdo (`start = end`, uma página em `pages`) |
| `source` | `"engine"` \| `"fallback"` \| `"unknown"` | procedência (FR-006): informada pelo motor, reconstruída pela reserva, desconhecida |

**Invariantes** (validados no worker antes de publicar e, na parte estrutural, na API antes de gravar — FR-014):

1. As entradas cobrem o texto do Markdown fora das linhas de marcador, em ordem, sem lacuna de texto não vazio e
   sem sobreposição.
2. Cada entrada `content` começa logo depois de um marcador cujo valor corresponde às `pages` da entrada
   (`page=N` para uma página, `pages=A-B` para várias, `page=unknown` para `source = unknown`).
3. Os números de página dos marcadores são **não decrescentes**. A mesma página pode receber um marcador `page=N`
   repetido quando volta depois de um segmento `unknown` (a primeira ocorrência marca onde a página começa). Um
   bloco localizado cuja página é **menor** que a da última página localizada é rebaixado a `unknown`, com aviso em
   português (nunca reordenado). Toda página de `1..page_count` está em pelo menos um marcador ou em
   `unlocated_pages` (nunca nos dois).
4. `source = unknown` ⇔ `pages = []`.
5. Informação de página fora de `1..page_count` é descartada antes da montagem; o trecho vira `unknown` e um aviso é
   acrescentado (FR-014).

**Validação da cobertura**: a checagem do invariante 3 é feita numa só passada sobre listas ordenadas (páginas dos
marcadores e `unlocated_pages`), nunca materializando `range(1, page_count + 1)`.

**Offsets em code points**: é a unidade natural do `str` do Python. Consumidores em TypeScript (UTF-16) ou Rust
(bytes UTF-8) convertem; o contrato registra isso.

## Entity: PageSignals (interno ao worker, não persistido)

Saída do adaptador de motor, ao lado do Markdown (`EngineOutput.pages`, `src/artigo2md/engines.py`).

| Campo | Tipo | Regra |
|-------|------|-------|
| `segments` | list[(start, end, pages)] | trechos do Markdown do motor (sem marcadores) com as páginas informadas pelo motor |
| `origin` | str | `docling-prov`, `pdfminer-formfeed`, `pymupdf-chunks` (research, Decisions 1 a 3) |

`None` = o motor não informou nada (MinerU, MarkItDown no caminho do pdfplumber, sinal inconsistente): o mapa sai
inteiro da reserva.

## Entity: JobResult (existente, estendida)

Tabela `job_results` (`src/artigo2md/store/migrations/0001_initial.sql:153-173`). Migração nova
`src/artigo2md/store/migrations/0003_page_maps.sql`:

| Coluna nova | Tipo | Regra |
|-------------|------|-------|
| `page_map_status` | text NULL | `CHECK (page_map_status IN ('present', 'unavailable'))`; `NULL` = resultado anterior à feature ou de worker antigo ("sem mapa de páginas", FR-010) |
| `page_map_warnings` | text[] NOT NULL DEFAULT `'{}'` | avisos do mapa, separados de `issues` (que são os avisos de qualidade e não mudam — FR-007) |

As linhas existentes ficam com `page_map_status = NULL`; nenhuma é reescrita (FR-010, FR-011).

## Entity: JobPageMap (nova tabela `job_page_maps`)

| Coluna | Tipo | Regra |
|--------|------|-------|
| `job_id` | bigint PK | `REFERENCES job_results (job_id) ON DELETE CASCADE`; um mapa por resultado |
| `format_version` | integer NOT NULL | `CHECK (format_version = 1)` |
| `page_count` | integer NOT NULL | `CHECK (page_count > 0)` |
| `entries` | jsonb NOT NULL | array de `PageMapEntry`; ordem preservada pelo `jsonb`; `CHECK (jsonb_typeof(entries) = 'array')` |
| `unlocated_pages` | integer[] NOT NULL DEFAULT `'{}'` | `CHECK (0 < ALL (unlocated_pages))`: só valores positivos (rede de segurança no banco) |
| `created_at` | timestamptz NOT NULL DEFAULT now() | |

**Regra de coerência** (garantida pelo repositório na mesma transação de `complete_job`): existe linha em
`job_page_maps` ⇔ `job_results.page_map_status = 'present'`.

## Relacionamentos

```
jobs 1 ── 0..1 job_results 1 ── 0..1 job_page_maps
```

## Transições de estado do mapa (por resultado)

```
(sem campo page_map no evento)        → page_map_status NULL      → API: "none"
evento com status=present e válido    → 'present' + job_page_maps → API: "present"
evento com status=present e inválido  → 'unavailable' + aviso     → API: "unavailable"
evento com status=unavailable         → 'unavailable' + avisos    → API: "unavailable"
```

O estado é gravado uma vez, junto do resultado; não há transição depois (reprocessar cria job e resultado novos —
FR-011).
