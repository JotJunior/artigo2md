"""Página de origem de cada trecho do Markdown: marcadores e mapa de páginas.

Contratos em `docs/specs/page-provenance/` (`contracts/page-markers.md`, `data-model.md`).

Regras que valem em todo o módulo (constitution, princípio V):

- uma página só é atribuída a um trecho com evidência: o sinal do motor ou o texto da própria página;
- sem evidência, o trecho é `unknown` (marcador `page=unknown`), nunca interpolado entre vizinhos;
- uma página sem posição conhecida no Markdown vai para `unlocated_pages` e não recebe marcador.

O módulo não importa nenhum motor (docling/pymupdf4llm) e só importa o pypdfium2 sob demanda, na reserva.
Falha na anotação nunca derruba a conversão: `annotate` devolve o Markdown original e um mapa `unavailable`.
"""
from __future__ import annotations

import re
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

# ── Marcadores ───────────────────────────────────────────────────────────────
# Única constante da expressão (contracts/page-markers.md). O app desktop espelha esta expressão em
# TypeScript, com teste de paridade. Reconhecimento: `re.fullmatch` em cada linha (separada só por "\n").
MARKER_RE_SOURCE = (
    r"<!-- artigo2md:(?:page=(?:[1-9][0-9]*|unknown)|pages=[1-9][0-9]*-[1-9][0-9]*) -->"
)
MARKER_RE = re.compile(MARKER_RE_SOURCE)

# ── Limites (tarefa 1.2; data-model.md "Limites numéricos do mapa") ──────────
FORMAT_VERSION = 1
MAX_PAGE_MAP_PAGES = 3000
MAX_PAGE_MAP_ENTRIES = 9000
MAX_PAGE_MAP_UNLOCATED = 3000
MAX_PAGE_MAP_WARNINGS = 20
MAX_WARNING_CHARS = 2000  # igual a `MAX_TEXT_CHARS` da consumidora da API

# ── Orçamento de `annotate` (tarefa 1.3; plan.md Performance Goals) ──────────
MAX_ANNOTATE_SECONDS = 30.0
MAX_INDEXED_SEQUENCES = 3_000_000

# ── Parâmetros da reserva por evidência de texto (research, Decision 5) [PROPOSTA] ──
NGRAM_WORDS = 5  # tamanho da sequência de palavras usada como evidência
MIN_EVIDENCE_FRACTION = 0.5  # fração mínima das sequências do bloco com página única conhecida

# ── Avisos: lista fixa em português, nunca ecoam valores recebidos (FR-015) ──
WARN_ENGINE_HAS_MARKERS = (
    "O Markdown do motor já contém linhas no formato dos marcadores de página; marcadores e mapa não foram gerados."
)
WARN_SIGNAL_OUT_OF_RANGE = (
    "O motor informou uma página fora do intervalo do documento; o trecho foi marcado como página desconhecida."
)
WARN_SIGNAL_INCONSISTENT = (
    "O sinal de páginas do motor ficou inconsistente e foi ignorado; as páginas foram reconstruídas pelo texto do PDF."
)
WARN_NON_MONOTONIC = (
    "Um trecho foi localizado numa página anterior à de um trecho já localizado e foi marcado como página desconhecida."
)
WARN_NON_CONSECUTIVE = (
    "Um trecho cobria páginas não consecutivas e foi marcado como página desconhecida."
)
WARN_BUDGET = (
    "O mapa de páginas não foi gerado porque a anotação passou do orçamento de tempo ou de trabalho."
)
WARN_FAILURE = "O mapa de páginas não foi gerado por uma falha interna; o Markdown segue sem marcadores."
WARN_LIMITS = "O mapa de páginas excedeu os limites de tamanho e não foi gravado."
WARN_NO_PAGES = "O PDF não informou nenhuma página; o mapa de páginas não foi gerado."


# ── Tipos ────────────────────────────────────────────────────────────────────
@dataclass
class PageSignals:
    """Páginas informadas pelo motor, ao lado do Markdown (data-model.md, entidade PageSignals).

    `segments`: `(start, end, pages)` em code points do Markdown do motor (sem marcadores), em ordem e sem
    sobreposição; `start == end` indica uma página sem conteúdo informada pelo motor.
    """

    segments: list[tuple[int, int, list[int]]]
    origin: str


@dataclass
class PageMapEntry:
    start: int
    end: int
    pages: list[int]
    kind: str  # "content" | "empty_page"
    source: str  # "engine" | "fallback" | "unknown"

    def to_dict(self) -> dict:
        return {
            "start": self.start,
            "end": self.end,
            "pages": list(self.pages),
            "kind": self.kind,
            "source": self.source,
        }


@dataclass
class PageMap:
    status: str  # "present" | "unavailable"
    page_count: int
    entries: list[PageMapEntry] = field(default_factory=list)
    unlocated_pages: list[int] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    format_version: int = FORMAT_VERSION

    def to_dict(self) -> dict:
        """Dict compatível com o evento `result` (snake_case; contracts/queue-result-event.md)."""
        return {
            "format_version": self.format_version,
            "status": self.status,
            "page_count": self.page_count,
            "entries": [e.to_dict() for e in self.entries],
            "unlocated_pages": list(self.unlocated_pages),
            "warnings": [w[:MAX_WARNING_CHARS] for w in self.warnings],
        }


@dataclass
class Annotated:
    markdown: str
    page_map: PageMap


def unavailable(page_count: int, *warnings: str) -> PageMap:
    return PageMap(status="unavailable", page_count=page_count, warnings=list(warnings))


class PageMapError(Exception):
    """Falha de montagem ou de invariante do mapa; `annotate` a converte em mapa `unavailable`."""


class _BudgetExceeded(Exception):
    pass


# ── Marcadores: inserção e remoção exata ─────────────────────────────────────
def make_marker(pages: list[int]) -> str:
    """Texto do marcador (sem o `\\n` final) para `pages`; lista vazia = página desconhecida."""
    if not pages:
        text = "<!-- artigo2md:page=unknown -->"
    elif len(pages) == 1:
        text = f"<!-- artigo2md:page={pages[0]} -->"
    else:
        text = f"<!-- artigo2md:pages={pages[0]}-{pages[-1]} -->"
    return text


def is_marker_line(line: str) -> bool:
    return MARKER_RE.fullmatch(line) is not None


def contains_marker_line(markdown: str) -> bool:
    """Há alguma linha (separada só por `\\n`) no formato de marcador?"""
    return any(MARKER_RE.fullmatch(line) for line in markdown.split("\n"))


def strip_markers(markdown: str) -> str:
    """Inversa exata da inserção: remove as linhas de marcador, junto do `\\n` que as termina."""
    lines = markdown.split("\n")
    if not any(MARKER_RE.fullmatch(line) for line in lines):
        return markdown
    return "\n".join(line for line in lines if not MARKER_RE.fullmatch(line))


def insert_markers(markdown: str, placements: list[tuple[int, list[int]]]) -> str:
    """Insere marcadores no início de linha. `placements`: `(posição, pages)` em ordem crescente de posição.

    Cada posição tem de ser 0 ou vir logo depois de `"\\n"`; nenhum outro caractere é alterado. Duas
    inserções na mesma posição (página vazia seguida de conteúdo) saem na ordem recebida.
    """
    out: list[str] = []
    cursor = 0
    for pos, pages in placements:
        if pos < cursor or pos > len(markdown) or (pos > 0 and markdown[pos - 1] != "\n"):
            raise PageMapError("posição de marcador inválida")
        out.append(markdown[cursor:pos])
        out.append(make_marker(pages) + "\n")
        cursor = pos
    out.append(markdown[cursor:])
    return "".join(out)


# ── Reserva: texto por página com pypdfium2 ──────────────────────────────────
_WORD_RE = re.compile(r"[^\W_]+")


def _words(text: str) -> list[str]:
    """Palavras normalizadas (NFKC, minúsculas, só letras e dígitos): a sintaxe do Markdown some sozinha."""
    return _WORD_RE.findall(unicodedata.normalize("NFKC", text).casefold())


def _ngram_keys(words: list[str]) -> list[int]:
    n = NGRAM_WORDS
    return [hash(" ".join(words[i : i + n])) for i in range(len(words) - n + 1)]


class _Budget:
    def __init__(self) -> None:
        self.deadline = time.monotonic() + MAX_ANNOTATE_SECONDS
        self.sequences = 0

    def tick(self, sequences: int = 0) -> None:
        self.sequences += sequences
        if self.sequences > MAX_INDEXED_SEQUENCES or time.monotonic() > self.deadline:
            raise _BudgetExceeded


class _PageTexts:
    """Texto por página (pypdfium2, sob demanda) e índice por hash de sequências de palavras."""

    def __init__(self, pdf: Path, page_count: int, budget: _Budget) -> None:
        self._pdf = pdf
        self._page_count = page_count
        self._budget = budget
        self._words: list[list[str]] | None = None
        self._index: dict[int, int] | None = None

    def words(self) -> list[list[str]]:
        if self._words is None:
            import pypdfium2 as pdfium  # sob demanda: só a reserva precisa do texto por página

            doc = pdfium.PdfDocument(str(self._pdf))
            try:
                words: list[list[str]] = []
                for i in range(min(len(doc), self._page_count)):
                    self._budget.tick()
                    page = doc[i]
                    textpage = page.get_textpage()
                    try:
                        words.append(_words(textpage.get_text_range()))
                    finally:
                        textpage.close()
                        page.close()
            finally:
                doc.close()
            while len(words) < self._page_count:
                words.append([])
            self._words = words
        return self._words

    def is_empty(self, page: int) -> bool:
        """A página não tem nenhuma palavra no texto do PDF (em branco ou só imagem)."""
        return not self.words()[page - 1]

    def index(self) -> dict[int, int]:
        """hash da sequência -> página única que a contém; 0 = aparece em mais de uma página (ambígua)."""
        if self._index is None:
            index: dict[int, int] = {}
            for number, words in enumerate(self.words(), start=1):
                keys = _ngram_keys(words)
                self._budget.tick(len(keys))
                for key in keys:
                    seen = index.get(key)
                    if seen is None:
                        index[key] = number
                    elif seen != number:
                        index[key] = 0
            self._index = index
        return self._index

    def locate(self, text: str) -> list[int] | None:
        """Páginas do bloco por evidência de texto, ou `None` quando não há evidência suficiente.

        Cada sequência do bloco que aparece em uma única página dá um voto a essa página. O bloco recebe
        páginas somente quando a fração de votos sobre as sequências do bloco é suficiente e as páginas
        votadas são consecutivas; cabeçalho repetido (ambíguo) e bloco curto não geram evidência.
        """
        keys = _ngram_keys(_words(text))
        if not keys:
            return None
        index = self.index()
        votes: dict[int, int] = {}
        for key in keys:
            page = index.get(key)
            if page:
                votes[page] = votes.get(page, 0) + 1
        if not votes or sum(votes.values()) / len(keys) < MIN_EVIDENCE_FRACTION:
            return None
        pages = sorted(votes)
        if pages[-1] - pages[0] + 1 != len(pages):
            return None
        return pages


# ── Montagem ─────────────────────────────────────────────────────────────────
@dataclass
class _Span:
    start: int
    end: int
    pages: list[int] | None  # None = ainda sem página (vai para a reserva); [] = desconhecida
    source: str  # "engine" | "fallback" | "unknown"
    kind: str = "content"


def _floor_line(md: str, pos: int) -> int:
    return md.rfind("\n", 0, pos) + 1


def _ceil_line(md: str, pos: int) -> int:
    if pos == 0 or md[pos - 1] == "\n" or pos >= len(md):
        return min(pos, len(md))
    nl = md.find("\n", pos)
    return len(md) if nl < 0 else nl + 1


def _is_consecutive(pages: list[int]) -> bool:
    return pages == list(range(pages[0], pages[0] + len(pages)))


def _spans_from_signals(md: str, signals: PageSignals, page_count: int, warnings: list[str]) -> list[_Span] | None:
    """Spans que cobrem todo o Markdown a partir dos sinais do motor; `None` se o sinal for inconsistente."""
    last_end = 0
    for start, end, pages in signals.segments:
        if not (last_end <= start <= end <= len(md)) or not isinstance(pages, list):
            return None
        last_end = end
    spans: list[_Span] = []
    pos = 0  # tudo antes de `pos` já pertence a um span

    def add_gap(until: int) -> None:
        nonlocal pos
        if until > pos:
            if md[pos:until].strip() == "" and spans:
                if spans[-1].kind != "empty_page":
                    spans[-1].end = until  # só espaço em branco: fica com o trecho anterior
                # após uma página vazia (start == end) o espaço não a estende: fica sem trecho próprio
            else:
                spans.append(_Span(pos, until, None, "fallback"))
            pos = until

    for start, end, pages in signals.segments:
        pages = sorted(set(pages))
        out_of_range = (not pages) or pages[0] < 1 or pages[-1] > page_count
        if out_of_range or not _is_consecutive(pages):
            warning = WARN_SIGNAL_OUT_OF_RANGE if out_of_range else WARN_NON_CONSECUTIVE
            if warning not in warnings:
                warnings.append(warning)
            pages, source = [], "unknown"
        else:
            source = "engine"
        s = _floor_line(md, start)
        if start == end:  # página sem conteúdo informada pelo motor
            if source == "engine" and s >= pos:
                add_gap(s)
                spans.append(_Span(s, s, pages, "engine", kind="empty_page"))
            continue
        e = _ceil_line(md, end)
        if s < pos:
            # a fronteira cai no meio de uma linha que já pertence ao trecho anterior: só essa linha vira
            # um trecho de várias páginas (contracts/page-markers.md, "Inserção")
            prev = spans[-1] if spans else None
            if prev is not None and prev.kind == "content" and prev.pages is not None and prev.start <= s:
                merged_pages, merged_source = _merge_pages(prev.pages, pages, source, warnings)
                if s > prev.start:
                    spans.append(_Span(s, prev.end, merged_pages, merged_source))
                    prev.end = s
                else:
                    prev.pages, prev.source = merged_pages, merged_source
            s = pos
        else:
            add_gap(s)
        if e > pos:
            spans.append(_Span(s, e, pages, source))
            pos = e
    add_gap(len(md))
    return spans


def _merge_pages(a: list[int] | None, b: list[int], source_b: str, warnings: list[str]) -> tuple[list[int], str]:
    """União das páginas de duas linhas que dividem uma linha do texto (fronteira no meio da linha)."""
    if a is None:
        return b, source_b
    if not a or not b:
        return [], "unknown"
    merged = sorted(set(a) | set(b))
    if not _is_consecutive(merged):
        if WARN_NON_CONSECUTIVE not in warnings:
            warnings.append(WARN_NON_CONSECUTIVE)
        return [], "unknown"
    return merged, "engine"


_BLOCK_SPLIT_RE = re.compile(r"\n[ \t]*\n+")


def _split_blocks(md: str, start: int, end: int) -> list[tuple[int, int]]:
    """Divide [start, end) em blocos separados por linha em branco; a separação fica no fim do bloco anterior."""
    blocks: list[tuple[int, int]] = []
    cursor = start
    for match in _BLOCK_SPLIT_RE.finditer(md, start, end):
        cut = match.end()
        if cut > cursor:
            blocks.append((cursor, cut))
            cursor = cut
    if cursor < end:
        blocks.append((cursor, end))
    return blocks


def _resolve_fallback(md: str, spans: list[_Span], texts: _PageTexts, budget: _Budget) -> list[_Span]:
    resolved: list[_Span] = []
    for span in spans:
        if span.pages is not None:
            resolved.append(span)
            continue
        pending: int | None = None  # início de um bloco só de espaço, que fica com o bloco seguinte
        for b_start, b_end in _split_blocks(md, span.start, span.end):
            budget.tick()
            if md[b_start:b_end].strip() == "":
                if resolved and pending is None and resolved[-1].end == b_start and resolved[-1].kind == "content":
                    resolved[-1].end = b_end
                elif pending is None:
                    pending = b_start
                continue
            if pending is not None:
                b_start, pending = pending, None
            pages = texts.locate(md[b_start:b_end])
            if pages is None:
                resolved.append(_Span(b_start, b_end, [], "unknown"))
            else:
                resolved.append(_Span(b_start, b_end, pages, "fallback"))
        if pending is not None:  # sobrou só espaço no fim: junta ao último trecho
            if resolved and resolved[-1].end == pending:
                resolved[-1].end = span.end
            else:
                resolved.append(_Span(pending, span.end, [], "unknown"))
    return resolved


def _enforce_order(spans: list[_Span], warnings: list[str]) -> None:
    """Bloco localizado numa página menor que a da última localizada vira `unknown` (nunca reordenado)."""
    last_max = 0
    for span in spans:
        if span.kind != "content" or not span.pages:
            continue
        if span.pages[0] < last_max:
            span.pages, span.source = [], "unknown"
            if WARN_NON_MONOTONIC not in warnings:
                warnings.append(WARN_NON_MONOTONIC)
        else:
            last_max = span.pages[-1]


def _merge_adjacent(spans: list[_Span]) -> list[_Span]:
    """Trechos contíguos com as mesmas páginas e procedência viram um só (menos marcadores)."""
    merged: list[_Span] = []
    for span in spans:
        prev = merged[-1] if merged else None
        if (
            prev is not None
            and prev.kind == "content"
            and span.kind == "content"
            and prev.end == span.start
            and prev.pages == span.pages
            and prev.source == span.source
        ):
            prev.end = span.end
        else:
            merged.append(span)
    return merged


def _place_empty_pages(
    spans: list[_Span], page_count: int, texts: _PageTexts
) -> tuple[list[_Span], list[int]]:
    """Páginas sem trecho: `empty_page` quando a posição é conhecida e o PDF não tem texto nelas; senão, sem posição."""
    covered: set[int] = set()
    for span in spans:
        covered.update(span.pages or [])
    missing = [p for p in range(1, page_count + 1) if p not in covered]
    if not missing:
        return spans, []
    out: list[_Span] = []
    placed: set[int] = set()
    for i, span in enumerate(spans):
        nxt = spans[i + 1] if i + 1 < len(spans) else None
        out.append(span)
        if not (nxt and span.kind == "content" and nxt.kind == "content" and span.pages and nxt.pages):
            continue
        for page in range(span.pages[-1] + 1, nxt.pages[0]):
            if page not in covered and texts.is_empty(page):
                out.append(_Span(nxt.start, nxt.start, [page], "fallback", kind="empty_page"))
                placed.add(page)
    return out, [p for p in missing if p not in placed]


def _validate(page_map: PageMap, md_length: int) -> None:
    """Invariantes 1 a 4 do data-model numa só passada sobre listas ordenadas (sem `range(1, page_count + 1)`)."""
    prev_end = 0
    last_page = 0
    expected = 1  # menor página ainda não vista como coberta por um marcador ou por `unlocated_pages`
    unlocated = page_map.unlocated_pages
    u = 0
    for entry in page_map.entries:
        if entry.start < prev_end or entry.start > entry.end or entry.end > md_length:
            raise PageMapError("entradas fora de ordem ou fora do texto")
        if (entry.source == "unknown") != (not entry.pages):
            raise PageMapError("procedência e páginas incoerentes")
        if entry.kind == "empty_page" and (entry.start != entry.end or len(entry.pages) != 1):
            raise PageMapError("página vazia inválida")
        if entry.pages and not _is_consecutive(entry.pages):
            raise PageMapError("páginas da entrada repetidas ou não consecutivas")
        prev_end = entry.end
        for page in entry.pages:
            if page < last_page or page < 1 or page > page_map.page_count:
                raise PageMapError("página fora de ordem ou do intervalo")
            last_page = page
            while expected < page:  # páginas puladas só podem estar em `unlocated_pages`
                if u >= len(unlocated) or unlocated[u] != expected:
                    raise PageMapError("página sem marcador nem posição desconhecida registrada")
                u += 1
                expected += 1
            if expected == page:
                expected += 1
                if u < len(unlocated) and unlocated[u] == page:
                    raise PageMapError("página em marcador e em unlocated_pages")
    while expected <= page_map.page_count:
        if u >= len(unlocated) or unlocated[u] != expected:
            raise PageMapError("página sem marcador nem posição desconhecida registrada")
        u += 1
        expected += 1
    if u != len(unlocated):
        raise PageMapError("unlocated_pages com sobras")


def _within_limits(page_map: PageMap) -> bool:
    return (
        0 < page_map.page_count <= MAX_PAGE_MAP_PAGES
        and len(page_map.entries) <= MAX_PAGE_MAP_ENTRIES
        and len(page_map.unlocated_pages) <= MAX_PAGE_MAP_UNLOCATED
        and len(page_map.warnings) <= MAX_PAGE_MAP_WARNINGS
    )


def annotate(pdf: str | Path, analysis, best) -> Annotated:
    """Insere os marcadores de página em `best.markdown` e monta o mapa. Nunca levanta.

    `analysis`: tem `pages` (total de páginas do PDF); `best`: tem `markdown` e, opcionalmente, `pages`
    (`PageSignals`). Qualquer falha ou estouro de orçamento devolve o Markdown original, sem marcadores,
    e um mapa `unavailable` com aviso em português (FR-013).
    """
    markdown = best.markdown
    page_count = int(getattr(analysis, "pages", 0) or 0)
    try:
        return _annotate(Path(pdf), page_count, markdown, getattr(best, "pages", None))
    except _BudgetExceeded:
        return Annotated(markdown, unavailable(page_count, WARN_BUDGET))
    except Exception:  # noqa: BLE001 - falha isolada: a conversão nunca falha por causa do mapa (FR-013)
        return Annotated(markdown, unavailable(page_count, WARN_FAILURE))


def _annotate(pdf: Path, page_count: int, md: str, signals: PageSignals | None) -> Annotated:
    if page_count <= 0:
        return Annotated(md, unavailable(max(page_count, 0), WARN_NO_PAGES))
    if contains_marker_line(md):
        return Annotated(md, unavailable(page_count, WARN_ENGINE_HAS_MARKERS))
    warnings: list[str] = []
    budget = _Budget()
    texts = _PageTexts(pdf, page_count, budget)
    spans: list[_Span] | None = None
    if signals is not None:
        spans = _spans_from_signals(md, signals, page_count, warnings)
        if spans is None:
            warnings.append(WARN_SIGNAL_INCONSISTENT)
    if spans is None:
        spans = [_Span(0, len(md), None, "fallback")] if md else []
    spans = _resolve_fallback(md, spans, texts, budget)
    _enforce_order(spans, warnings)
    spans = _merge_adjacent(spans)
    spans, unlocated = _place_empty_pages(spans, page_count, texts)

    entries: list[PageMapEntry] = []
    placements: list[tuple[int, list[int]]] = []
    offset = 0  # deslocamento acumulado pelos marcadores inseridos até aqui, em code points
    for span in spans:
        marker_len = len(make_marker(span.pages or [])) + 1
        offset += marker_len
        entries.append(PageMapEntry(span.start + offset, span.end + offset, list(span.pages or []), span.kind, span.source))
        placements.append((span.start, list(span.pages or [])))

    page_map = PageMap("present", page_count, entries, unlocated, warnings)
    _validate(page_map, len(md) + sum(len(make_marker(p)) + 1 for _, p in placements))
    marked = insert_markers(md, placements)
    if not _within_limits(page_map):
        return Annotated(marked, unavailable(page_count, WARN_LIMITS))
    return Annotated(marked, page_map)
