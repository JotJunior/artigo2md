"""Corte do Markdown gravado em trechos por página (FR-003, FR-004; research.md Decision 8).

Formato real consumido (lido de `src/artigo2md/pagemap.py` e de `docs/specs/page-provenance/data-model.md`, tarefa
5.2.1; nada presumido):

- cada entrada do mapa tem `start`, `end` (code points do `str` do Python, no Markdown GRAVADO, isto é, com os
  marcadores `<!-- artigo2md:page=N -->`; `start` inclusivo, `end` exclusivo), `pages` (lista de páginas crescentes
  e consecutivas, vazia quando `source = "unknown"`), `kind` (`"content"` | `"empty_page"`) e `source`
  (`"engine"` | `"fallback"` | `"unknown"`);
- as entradas vêm em ordem, sem sobreposição; a linha do marcador fica ENTRE as entradas, nunca dentro de uma;
- `kind = "empty_page"` tem `start == end` e uma só página: não há texto a cortar;
- `unlocated_pages` (páginas sem posição no Markdown) não gera trecho: não há texto para elas.

Regras deste módulo:

- um trecho nunca atravessa a fronteira de uma entrada; a página dele é a da entrada, copiada, nunca interpolada;
- entrada cuja informação de página é inválida (fora de `1..page_count`, não consecutiva, `pages` incoerente com
  `source`) gera trechos `unknown`; o texto continua pesquisável, sem número de página;
- entrada cujos offsets não conferem com o texto (fora do Markdown, `start > end`, sobreposta ou fora de ordem) é
  PULADA e contada em `skipped_entries`: o texto dela não pode ser localizado com segurança e nenhum trecho é
  inventado; quem chama decide o que fazer com a contagem;
- todo trecho é uma fatia exata do Markdown: `markdown[char_start:char_end] == text` e `char_start < char_end`;
- o texto do trecho nunca é interpretado: só é fatiado e normalizado.

Só biblioteca padrão (e `pagemap`, também só biblioteca padrão para a parte usada aqui).
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from artigo2md.indexing.normalize import normalize_text
from artigo2md.pagemap import strip_markers

# [PROPOSTA — research.md Decision 8, a recalibrar com a amostra]: o limite do contrato de mensagens (tarefa 6.1)
# é o mesmo, de 2000 code points por texto.
DEFAULT_MAX_CHUNK_CHARS = 2000

PAGE_KINDS = ("page", "range", "unknown")

_MISSING = object()


@dataclass(frozen=True)
class ChunkSpec:
    """Trecho calculado (ainda sem vetor). Mesmos campos de `store.models.ChunkInput`, para a API converter."""

    ordinal: int
    page_kind: str  # "page" | "range" | "unknown"
    page_start: int | None
    page_end: int | None
    char_start: int
    char_end: int
    text: str
    search_text: str


@dataclass(frozen=True)
class ChunkingResult:
    """Trechos e contagens de anomalias do mapa (nenhuma anomalia é corrigida por palpite)."""

    chunks: tuple[ChunkSpec, ...]
    skipped_entries: int = 0  # offsets inválidos: nenhum trecho foi gerado para a entrada
    invalid_page_entries: int = 0  # página inválida: trechos gerados como `unknown`
    uncovered_gaps: int = 0  # texto fora de qualquer entrada (e fora de linhas de marcador): não indexado


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _get(entry: Any, name: str) -> Any:
    if isinstance(entry, Mapping):
        return entry.get(name, _MISSING)
    return getattr(entry, name, _MISSING)


def _page_info(entry: Any, page_count: int | None) -> tuple[str, int | None, int | None, bool]:
    """`(page_kind, page_start, page_end, valid)`; sem evidência confiável a página é `unknown`.

    `valid = False` só quando a entrada traz página que não passa nas regras do mapa (não quando é `unknown` de
    verdade, que é um estado legítimo do mapa).
    """
    pages = _get(entry, "pages")
    source = _get(entry, "source")
    kind = _get(entry, "kind")
    if kind != "content" and kind != "empty_page":
        return "unknown", None, None, False
    if source not in ("engine", "fallback", "unknown"):
        return "unknown", None, None, False
    if isinstance(pages, (str, bytes)) or not isinstance(pages, (list, tuple)):
        return "unknown", None, None, False
    if source == "unknown":
        return ("unknown", None, None, True) if len(pages) == 0 else ("unknown", None, None, False)
    if len(pages) == 0 or not all(_is_int(p) for p in pages):
        return "unknown", None, None, False
    first = pages[0]
    if first < 1 or list(pages) != list(range(first, first + len(pages))):
        return "unknown", None, None, False
    if page_count is not None and pages[-1] > page_count:
        return "unknown", None, None, False
    if len(pages) == 1:
        return "page", first, first, True
    return "range", first, pages[-1], True


def _has_real_text(fragment: str) -> bool:
    """Há texto além de linhas de marcador e espaço em branco?"""
    return strip_markers(fragment).strip() != ""


def _find_cut(markdown: str, pos: int, max_chars: int) -> int:
    """Fim do trecho que começa em `pos` (a entrada tem mais de `max_chars` code points a partir dali).

    Corta num início de palavra (depois de espaço em branco), o mais perto possível do limite; o espaço fica no
    trecho anterior. Só quando a janela inteira é uma palavra sem espaço (ou sem início de palavra) o corte é
    duro, em `max_chars`: o contrato de mensagens recusa texto acima do limite (decisão desta tarefa, [PROPOSTA]).
    """
    limit = pos + max_chars
    for cut in range(limit, pos, -1):
        if markdown[cut - 1].isspace() and not markdown[cut].isspace():
            return cut
    return limit


def _split_entry(markdown: str, start: int, end: int, max_chars: int) -> list[tuple[int, int]]:
    """Fatias `(char_start, char_end)` do texto de uma entrada; cada uma começa em caractere que não é espaço."""
    pos = start
    while pos < end and markdown[pos].isspace():
        pos += 1
    pieces: list[tuple[int, int]] = []
    while pos < end:
        if end - pos <= max_chars:
            pieces.append((pos, end))
            break
        cut = _find_cut(markdown, pos, max_chars)
        pieces.append((pos, cut))
        pos = cut
        while pos < end and markdown[pos].isspace():  # só após corte duro; o corte normal já cai numa palavra
            pos += 1
    return pieces


def chunk_markdown(
    markdown: str,
    entries: Iterable[Any],
    *,
    page_count: int | None = None,
    max_chars: int = DEFAULT_MAX_CHUNK_CHARS,
) -> ChunkingResult:
    """Corta `markdown` (o texto GRAVADO, com marcadores) em trechos conforme as `entries` do mapa de páginas.

    `entries`: objetos com os atributos, ou dicionários com as chaves, `start`, `end`, `pages`, `kind` e `source`
    (por exemplo `store.models.PageMapEntryRecord` ou o JSON da API). `page_count`: total de páginas do mapa;
    quando informado, página acima dele invalida a entrada (vira `unknown`).
    """
    if not isinstance(markdown, str):
        raise TypeError("O Markdown a cortar precisa ser str.")
    if not _is_int(max_chars) or max_chars < 1:
        raise ValueError("O tamanho máximo do trecho precisa ser um inteiro positivo.")
    if page_count is not None and (not _is_int(page_count) or page_count < 1):
        raise ValueError("O total de páginas precisa ser um inteiro positivo.")
    total = len(markdown)
    chunks: list[ChunkSpec] = []
    skipped = invalid_pages = gaps = 0
    covered_until = 0
    for entry in entries:
        start, end = _get(entry, "start"), _get(entry, "end")
        if not (_is_int(start) and _is_int(end)) or not (covered_until <= start <= end <= total):
            skipped += 1
            continue
        if _has_real_text(markdown[covered_until:start]):
            gaps += 1
        covered_until = end
        page_kind, page_start, page_end, valid = _page_info(entry, page_count)
        if _get(entry, "kind") == "empty_page" and start != end:  # invariante do mapa: página vazia não tem texto
            page_kind, page_start, page_end, valid = "unknown", None, None, False
        if not valid:
            invalid_pages += 1
        if start == end:
            continue  # página vazia (ou entrada sem texto): nada a cortar
        for char_start, char_end in _split_entry(markdown, start, end, max_chars):
            text = markdown[char_start:char_end]
            chunks.append(
                ChunkSpec(
                    ordinal=len(chunks),
                    page_kind=page_kind,
                    page_start=page_start,
                    page_end=page_end,
                    char_start=char_start,
                    char_end=char_end,
                    text=text,
                    search_text=normalize_text(text),
                )
            )
    if _has_real_text(markdown[covered_until:]):
        gaps += 1
    return ChunkingResult(tuple(chunks), skipped, invalid_pages, gaps)
