"""Testes do núcleo `pagemap`: marcadores, sinais, reserva pypdfium2 e `annotate` (page-provenance)."""
from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from artigo2md import pagemap
from artigo2md.pagemap import PageSignals, annotate, contains_marker_line, make_marker, strip_markers

fpdf = pytest.importorskip("fpdf")


# ── Auxiliares ───────────────────────────────────────────────────────────────
def _words(prefix: str, n: int) -> str:
    return " ".join(f"{prefix}{i:04d}x" for i in range(n))


def make_pdf(path: Path, pages: list[list[str]]) -> Path:
    """PDF com um parágrafo por item de cada página (`[]` = página em branco)."""
    pdf = fpdf.FPDF()
    pdf.set_auto_page_break(auto=False)
    for paragraphs in pages:
        pdf.add_page()
        pdf.set_font("Helvetica", size=10)
        for text in paragraphs:
            pdf.multi_cell(0, 5, text, new_x="LMARGIN", new_y="NEXT")
            pdf.ln(3)
    pdf.output(str(path))
    return path


def make_flowing_pdf(path: Path, text: str) -> Path:
    """PDF com um único texto longo que o FPDF quebra em várias páginas."""
    pdf = fpdf.FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 5, text)
    pdf.output(str(path))
    return path


def run(pdf: Path, pages: int, markdown: str, signals: PageSignals | None = None):
    return annotate(pdf, SimpleNamespace(pages=pages), SimpleNamespace(markdown=markdown, pages=signals))


# ── 2.1 Marcadores ───────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    "line",
    [
        "<!-- artigo2md:page=1 -->",
        "<!-- artigo2md:page=42 -->",
        "<!-- artigo2md:pages=3-4 -->",
        "<!-- artigo2md:page=unknown -->",
    ],
)
def test_valid_marker_forms(line):
    assert pagemap.is_marker_line(line)


@pytest.mark.parametrize(
    "line",
    [
        "<!-- artigo2md:page=0 -->",
        "<!-- artigo2md:page=01 -->",
        "<!-- artigo2md:page=1 --> ",
        " <!-- artigo2md:page=1 -->",
        "<!-- artigo2md:page=1 -->\r",
        "<!-- artigo2md:page=1 --> ",
        "<!-- artigo2md:page=1 -->",
        "<!-- artigo2md:page=١ -->",  # dígito árabe-índico: [0-9] não casa
        "<!-- artigo2md:page=Unknown -->",
        "<!-- artigo2md:pages=3 -->",
        "<!-- artigo2md:page=1 --> texto",
        "texto <!-- artigo2md:page=1 -->",
        "<!--artigo2md:page=1-->",
    ],
)
def test_near_misses_are_not_markers(line):
    assert not pagemap.is_marker_line(line)
    assert strip_markers(line + "\nfim") == line + "\nfim"


def test_make_marker_forms():
    assert make_marker([7]) == "<!-- artigo2md:page=7 -->"
    assert make_marker([3, 4, 5]) == "<!-- artigo2md:pages=3-5 -->"
    assert make_marker([]) == "<!-- artigo2md:page=unknown -->"


def test_insert_then_strip_is_exact_property():
    rng = random.Random(11)
    alphabet = ["a", "b", " ", "\n", "\n\n", "\r", "\r\n", "<!-- x -->", " ", "\f", "é", "😀", "|", "#"]
    for _ in range(300):
        md = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40)))
        if contains_marker_line(md):
            continue
        starts = [0] + [i + 1 for i, c in enumerate(md) if c == "\n"]
        picks = sorted(rng.sample(starts, k=min(len(starts), rng.randint(0, 4))))
        placements = [(pos, rng.choice([[], [1], [2, 3]])) for pos in picks]
        marked = pagemap.insert_markers(md, placements)
        assert strip_markers(marked) == md


def test_insert_rejects_position_in_middle_of_line():
    with pytest.raises(pagemap.PageMapError):
        pagemap.insert_markers("abc\ndef", [(2, [1])])


def test_engine_markdown_with_marker_line_is_not_confused(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["um"]])
    md = "antes\n<!-- artigo2md:page=3 -->\ndepois\n"
    result = run(pdf, 1, md)
    assert result.markdown == md  # nada inserido
    assert result.page_map.status == "unavailable"
    assert result.page_map.warnings == [pagemap.WARN_ENGINE_HAS_MARKERS]
    assert result.page_map.entries == []


def test_pdf_text_imitating_marker_is_not_a_marker(tmp_path):
    """Texto do PDF parecido com marcador, no meio de uma linha, não é marcador nem quebra o mapa."""
    text = "Veja o marcador <!-- artigo2md:page=3 --> no meio da linha " + _words("alfa", 12)
    pdf = make_pdf(tmp_path / "a.pdf", [[text]])
    result = run(pdf, 1, text + "\n")
    assert result.page_map.status == "present"
    assert strip_markers(result.markdown) == text + "\n"
    assert text in result.markdown


# ── 2.2 Tipos e validação dos sinais ─────────────────────────────────────────
def test_to_dict_shape():
    pm = pagemap.PageMap(
        "present",
        2,
        [pagemap.PageMapEntry(26, 40, [1], "content", "engine")],
        [2],
        ["aviso"],
    )
    assert pm.to_dict() == {
        "format_version": 1,
        "status": "present",
        "page_count": 2,
        "entries": [{"start": 26, "end": 40, "pages": [1], "kind": "content", "source": "engine"}],
        "unlocated_pages": [2],
        "warnings": ["aviso"],
    }


def test_signal_page_out_of_range_becomes_unknown_with_warning(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"]])
    md = "primeiro\nsegundo\n"
    signals = PageSignals([(0, 9, [1]), (9, 17, [5])], "teste")
    result = run(pdf, 2, md, signals)
    pm = result.page_map
    assert pm.status == "present"
    assert [e.source for e in pm.entries] == ["engine", "unknown"]
    assert pm.entries[1].pages == []
    assert pagemap.WARN_SIGNAL_OUT_OF_RANGE in pm.warnings
    assert pm.unlocated_pages == [2]
    assert "<!-- artigo2md:page=unknown -->\nsegundo\n" in result.markdown
    assert strip_markers(result.markdown) == md


def test_unknown_has_no_page_numbers_and_source_implies_empty_pages(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"]])
    result = run(pdf, 1, "bloco sem sinal\n", PageSignals([(0, 16, [9])], "teste"))
    for entry in result.page_map.entries:
        assert (entry.source == "unknown") == (entry.pages == [])


def test_inconsistent_signal_is_ignored_with_warning(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [[_words("alfa", 12)]])
    md = _words("alfa", 12) + "\n"
    result = run(pdf, 1, md, PageSignals([(5, 3, [1])], "teste"))
    assert pagemap.WARN_SIGNAL_INCONSISTENT in result.page_map.warnings
    assert result.page_map.entries[0].source == "fallback"


# ── 2.3 Reserva pypdfium2 ────────────────────────────────────────────────────
def test_fallback_locates_each_block_in_its_page(tmp_path):
    p1 = [_words("um", 14), _words("dois", 14)]
    p2 = [_words("tres", 14)]
    p3 = [_words("quatro", 14)]
    pdf = make_pdf(tmp_path / "a.pdf", [p1, p2, p3])
    md = "\n\n".join(p1 + p2 + p3) + "\n"
    result = run(pdf, 3, md)
    pm = result.page_map
    assert pm.status == "present"
    assert [e.pages for e in pm.entries] == [[1], [2], [3]]  # blocos contíguos da página 1 viram um só trecho
    assert all(e.source == "fallback" for e in pm.entries)
    assert pm.unlocated_pages == []
    assert strip_markers(result.markdown) == md
    text = result.markdown
    assert text.startswith("<!-- artigo2md:page=1 -->\n")
    for entry in pm.entries:
        assert text[entry.start : entry.end].strip()  # offsets dentro do texto gravado


def test_fallback_repeated_header_is_unknown_never_guessed(tmp_path):
    header = "Relatorio anual de testes documento interno confidencial copia controlada"
    pdf = make_pdf(
        tmp_path / "a.pdf",
        [[header, _words("um", 14)], [header, _words("dois", 14)]],
    )
    md = "\n\n".join([header, _words("um", 14), header, _words("dois", 14)]) + "\n"
    result = run(pdf, 2, md)
    pm = result.page_map
    sources = [(e.source, e.pages) for e in pm.entries]
    assert ("unknown", []) in sources
    assert ("fallback", [1]) in sources and ("fallback", [2]) in sources
    # a ordem do texto é preservada e o cabeçalho nunca recebe página
    assert sources[0] == ("unknown", [])
    assert strip_markers(result.markdown) == md


def test_fallback_block_crossing_page_break_gets_both_pages(tmp_path):
    text = _words("fluxo", 1500)
    pdf = make_flowing_pdf(tmp_path / "a.pdf", text)
    import pypdfium2 as pdfium

    n = len(pdfium.PdfDocument(str(pdf)))
    assert n >= 2
    result = run(pdf, n, text + "\n")
    pm = result.page_map
    assert [e.pages for e in pm.entries] == [list(range(1, n + 1))]
    assert result.markdown.startswith(f"<!-- artigo2md:pages=1-{n} -->\n")


def test_fallback_empty_page_between_located_neighbors(tmp_path):
    p1 = [_words("um", 14)]
    p3 = [_words("tres", 14)]
    pdf = make_pdf(tmp_path / "a.pdf", [p1, [], p3])
    md = "\n\n".join(p1 + p3) + "\n"
    result = run(pdf, 3, md)
    pm = result.page_map
    kinds = [(e.kind, e.pages) for e in pm.entries]
    assert kinds == [("content", [1]), ("empty_page", [2]), ("content", [3])]
    empty = pm.entries[1]
    assert empty.start == empty.end
    assert result.markdown.count("<!-- artigo2md:page=2 -->\n<!-- artigo2md:page=3 -->\n") == 1
    assert pm.unlocated_pages == []


def test_page_without_known_position_goes_to_unlocated_not_a_marker(tmp_path):
    """Página com texto cujo bloco não está no Markdown do motor: sem marcador e sem posição inventada."""
    p1 = [_words("um", 14)]
    p2 = [_words("dois", 14)]
    p3 = [_words("tres", 14)]
    pdf = make_pdf(tmp_path / "a.pdf", [p1, p2, p3])
    md = "\n\n".join(p1 + p3) + "\n"  # o motor perdeu a página 2
    result = run(pdf, 3, md)
    pm = result.page_map
    assert [e.pages for e in pm.entries] == [[1], [3]]
    assert pm.unlocated_pages == [2]
    assert "page=2" not in result.markdown


def test_scanned_pdf_without_text_layer_gives_unknown_blocks(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [[], []])
    md = _words("ocr", 14) + "\n\n" + _words("ocr2", 14) + "\n"
    result = run(pdf, 2, md)
    pm = result.page_map
    assert [(e.source, e.pages) for e in pm.entries] == [("unknown", [])]
    assert pm.unlocated_pages == [1, 2]


def test_budget_exceeded_makes_map_unavailable_without_markers(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", [[_words("um", 40)], [_words("dois", 40)]])
    md = _words("um", 40) + "\n\n" + _words("dois", 40) + "\n"
    monkeypatch.setattr(pagemap, "MAX_INDEXED_SEQUENCES", 10)
    result = run(pdf, 2, md)
    assert result.markdown == md
    assert result.page_map.status == "unavailable"
    assert result.page_map.warnings == [pagemap.WARN_BUDGET]
    assert result.page_map.entries == []


def test_time_budget_exceeded_makes_map_unavailable(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", [[_words("um", 40)]])
    monkeypatch.setattr(pagemap, "MAX_ANNOTATE_SECONDS", -1.0)
    result = run(pdf, 1, _words("um", 40) + "\n")
    assert result.page_map.warnings == [pagemap.WARN_BUDGET]


def test_budget_respected_on_large_pdf(tmp_path, monkeypatch):
    """PDF grande: com orçamento pequeno a anotação termina rápido e sinaliza `unavailable`."""
    import time

    pages = [[_words(f"p{i}_", 120)] for i in range(60)]
    pdf = make_pdf(tmp_path / "grande.pdf", pages)
    md = "\n\n".join(p[0] for p in pages) + "\n"
    monkeypatch.setattr(pagemap, "MAX_INDEXED_SEQUENCES", 2000)
    started = time.monotonic()
    result = run(pdf, 60, md)
    assert time.monotonic() - started < pagemap.MAX_ANNOTATE_SECONDS
    assert result.page_map.status == "unavailable"
    assert result.page_map.warnings == [pagemap.WARN_BUDGET]


# ── 2.4 annotate: invariantes e falha isolada ────────────────────────────────
def test_engine_signals_give_engine_source_and_exact_offsets(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"], ["z"]])
    md = "pagina um\n\npagina dois\n\npagina tres\n"
    signals = PageSignals([(0, 11, [1]), (11, 24, [2]), (24, 36, [3])], "teste")
    result = run(pdf, 3, md, signals)
    pm = result.page_map
    assert [(e.pages, e.source) for e in pm.entries] == [([1], "engine"), ([2], "engine"), ([3], "engine")]
    for entry in pm.entries:
        piece = result.markdown[entry.start : entry.end]
        assert piece in {"pagina um\n\n", "pagina dois\n\n", "pagina tres\n"}
    assert pm.unlocated_pages == []
    assert strip_markers(result.markdown) == md  # FR-001: texto fora dos marcadores idêntico


def test_boundary_in_middle_of_line_makes_that_line_a_range(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"]])
    md = "primeira linha\nlinha que atravessa a quebra\nultima linha\n"
    cut = md.index("atravessa") + 4  # no meio da segunda linha
    signals = PageSignals([(0, cut, [1]), (cut, len(md), [2])], "teste")
    result = run(pdf, 2, md, signals)
    pm = result.page_map
    assert [e.pages for e in pm.entries] == [[1], [1, 2], [2]]
    assert "<!-- artigo2md:pages=1-2 -->\nlinha que atravessa a quebra\n" in result.markdown
    assert strip_markers(result.markdown) == md


def test_non_monotonic_located_block_is_downgraded_with_warning(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"], ["z"]])
    md = "um\ndois\ntres\n"
    signals = PageSignals([(0, 3, [3]), (3, 8, [1]), (8, 13, [3])], "teste")
    result = run(pdf, 3, md, signals)
    pm = result.page_map
    assert [(e.pages, e.source) for e in pm.entries][:2] == [([3], "engine"), ([], "unknown")]
    assert pagemap.WARN_NON_MONOTONIC in pm.warnings
    markers = [line for line in result.markdown.split("\n") if pagemap.is_marker_line(line)]
    nums = [int(m.split("=")[1].split(" ")[0]) for m in markers if "unknown" not in m]
    assert nums == sorted(nums)


def test_engine_empty_page_signal_becomes_empty_entry(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], [], ["z"]])
    md = "um\n\ntres\n"
    signals = PageSignals([(0, 4, [1]), (4, 4, [2]), (4, 9, [3])], "teste")
    result = run(pdf, 3, md, signals)
    pm = result.page_map
    assert [(e.kind, e.pages) for e in pm.entries] == [("content", [1]), ("empty_page", [2]), ("content", [3])]
    assert pm.entries[1].start == pm.entries[1].end


def test_engine_empty_page_with_markitdown_form_feed_keeps_map_available(tmp_path):
    # saída do MarkItDown com página vazia: "\f\n\n\f" entre textos (regressão da tarefa 9.1)
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], [], ["z"]])
    md = "um texto\n\n\f\n\n\ftres texto"
    signals = PageSignals([(0, 10, [1]), (10, 10, [2]), (13, 23, [3])], "teste")
    result = run(pdf, 3, md, signals)
    pm = result.page_map
    assert pm.status == "present"
    assert [(e.kind, e.pages) for e in pm.entries] == [("content", [1]), ("empty_page", [2]), ("content", [3])]
    assert pm.entries[1].start == pm.entries[1].end
    assert strip_markers(result.markdown) == md
    assert result.markdown == (
        "<!-- artigo2md:page=1 -->\num texto\n\n<!-- artigo2md:page=2 -->\n\f\n\n"
        "<!-- artigo2md:page=3 -->\n\ftres texto"
    )


def test_validate_rejects_repeated_or_non_consecutive_pages_in_an_entry():
    for pages in ([1, 3], [1, 1, 2, 3]):
        broken = pagemap.PageMap(
            "present", 3, [pagemap.PageMapEntry(0, 4, pages, "content", "engine")], [], []
        )
        with pytest.raises(pagemap.PageMapError):
            pagemap._validate(broken, 4)


def test_every_page_in_a_marker_or_unlocated(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"]] * 5)
    md = "a\nb\n"
    signals = PageSignals([(0, 2, [2]), (2, 4, [4])], "teste")
    pm = run(pdf, 5, md, signals).page_map
    covered = {p for e in pm.entries for p in e.pages} | set(pm.unlocated_pages)
    assert covered == {1, 2, 3, 4, 5}
    assert not ({p for e in pm.entries for p in e.pages} & set(pm.unlocated_pages))


def test_validate_rejects_broken_maps():
    good = pagemap.PageMap("present", 2, [pagemap.PageMapEntry(0, 4, [1], "content", "engine")], [2], [])
    pagemap._validate(good, 4)
    overlapping = pagemap.PageMap(
        "present",
        2,
        [
            pagemap.PageMapEntry(0, 4, [1], "content", "engine"),
            pagemap.PageMapEntry(3, 6, [2], "content", "engine"),
        ],
        [],
        [],
    )
    with pytest.raises(pagemap.PageMapError):
        pagemap._validate(overlapping, 6)
    missing = pagemap.PageMap("present", 3, [pagemap.PageMapEntry(0, 4, [1], "content", "engine")], [2], [])
    with pytest.raises(pagemap.PageMapError):
        pagemap._validate(missing, 4)
    unknown_with_pages = pagemap.PageMap("present", 1, [pagemap.PageMapEntry(0, 4, [1], "content", "unknown")], [], [])
    with pytest.raises(pagemap.PageMapError):
        pagemap._validate(unknown_with_pages, 4)
    both = pagemap.PageMap("present", 1, [pagemap.PageMapEntry(0, 4, [1], "content", "engine")], [1], [])
    with pytest.raises(pagemap.PageMapError):
        pagemap._validate(both, 4)


def test_validate_does_not_materialize_the_page_range():
    huge = pagemap.PageMap("present", 2_000_000_000, [], [], [])
    with pytest.raises(pagemap.PageMapError):
        pagemap._validate(huge, 0)  # falha rápido, sem montar range(1, 2e9)


def test_internal_failure_is_isolated_and_keeps_markdown_unmarked(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"]])

    def boom(*args, **kwargs):
        raise RuntimeError("falha simulada com segredo-123")

    monkeypatch.setattr(pagemap, "_annotate", boom)
    result = run(pdf, 1, "texto\n")
    assert result.markdown == "texto\n"
    assert result.page_map.status == "unavailable"
    assert result.page_map.warnings == [pagemap.WARN_FAILURE]
    assert "segredo-123" not in str(result.page_map.to_dict())


def test_missing_or_unreadable_pdf_does_not_raise(tmp_path):
    result = run(tmp_path / "nao-existe.pdf", 2, _words("a", 14) + "\n")
    assert result.page_map.status == "unavailable"
    assert result.markdown == _words("a", 14) + "\n"


def test_zero_pages_is_unavailable(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"]])
    result = run(pdf, 0, "texto\n")
    assert result.page_map.status == "unavailable"
    assert result.markdown == "texto\n"


def test_over_limits_downgrades_map_but_keeps_markers(tmp_path, monkeypatch):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"]])
    monkeypatch.setattr(pagemap, "MAX_PAGE_MAP_ENTRIES", 1)
    md = "um\ndois\n"
    result = run(pdf, 2, md, PageSignals([(0, 3, [1]), (3, 8, [2])], "teste"))
    assert result.page_map.status == "unavailable"
    assert result.page_map.warnings == [pagemap.WARN_LIMITS]
    assert pagemap.contains_marker_line(result.markdown)
    assert strip_markers(result.markdown) == md


def test_empty_markdown_lists_all_pages_as_unlocated(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [["x"], ["y"]])
    result = run(pdf, 2, "")
    assert result.markdown == ""
    assert result.page_map.status == "present"
    assert result.page_map.entries == []
    assert result.page_map.unlocated_pages == [1, 2]


def test_module_import_pulls_no_engine():
    import subprocess
    import sys

    code = (
        "import sys, artigo2md.pagemap;"
        "bad=[m for m in ('docling','pymupdf4llm','pypdfium2','markitdown') if m in sys.modules];"
        "print(bad)"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout.strip()
    assert out == "[]"
