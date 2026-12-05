"""Testes do corte do Markdown em trechos por página (`indexing/chunker.py`, tarefa 5.2)."""
from __future__ import annotations

import random
from pathlib import Path
from types import SimpleNamespace

import pytest

from artigo2md.indexing.chunker import DEFAULT_MAX_CHUNK_CHARS, ChunkingResult, chunk_markdown
from artigo2md.indexing.normalize import normalize_text
from artigo2md.pagemap import annotate, make_marker, strip_markers
from artigo2md.store.models import ChunkInput, PageMapEntryRecord


# ── Auxiliares ───────────────────────────────────────────────────────────────
def entry(start: int, end: int, pages: list[int], *, kind: str = "content", source: str = "engine") -> dict:
    return {"start": start, "end": end, "pages": pages, "kind": kind, "source": source}


def marked(blocks: list[tuple[list[int], str]]) -> tuple[str, list[dict]]:
    """Markdown gravado (com marcadores) e mapa montados como o `annotate`: o marcador fica ENTRE as entradas."""
    out: list[str] = []
    entries: list[dict] = []
    cursor = 0
    for pages, text in blocks:
        marker = make_marker(pages) + "\n"
        out.append(marker)
        cursor += len(marker)
        entries.append(entry(cursor, cursor + len(text), pages, source="engine" if pages else "unknown"))
        out.append(text)
        cursor += len(text)
    return "".join(out), entries


def assert_exact(markdown: str, result: ChunkingResult) -> None:
    """Todo trecho é uma fatia exata do Markdown, com ordinais seguidos e `char_start < char_end`."""
    for ordinal, chunk in enumerate(result.chunks):
        assert chunk.ordinal == ordinal
        assert chunk.char_start < chunk.char_end
        assert markdown[chunk.char_start : chunk.char_end] == chunk.text
        assert chunk.search_text == normalize_text(chunk.text)
        # o objeto do repositório aceita o trecho (repete os CHECK do banco)
        ChunkInput(
            ordinal=chunk.ordinal, page_kind=chunk.page_kind, page_start=chunk.page_start, page_end=chunk.page_end,
            char_start=chunk.char_start, char_end=chunk.char_end, text=chunk.text, search_text=chunk.search_text,
        )


def make_pdf(path: Path, pages: list[list[str]]) -> Path:
    fpdf = pytest.importorskip("fpdf")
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


def words(prefix: str, n: int) -> str:
    return " ".join(f"{prefix}{i:04d}x" for i in range(n))


def real_annotate(pdf: Path, pages: int, markdown: str):
    return annotate(pdf, SimpleNamespace(pages=pages), SimpleNamespace(markdown=markdown, pages=None))


# ── 5.2.1 Formato real consumido (confere o que o chunker assume contra o `pagemap` de verdade) ──────────────
def test_real_page_map_entries_are_sliced_exactly_by_their_offsets(tmp_path):
    pdf = make_pdf(tmp_path / "a.pdf", [[words("um", 14)], [words("dois", 14)]])
    original = words("um", 14) + "\n\n" + words("dois", 14) + "\n"
    result = real_annotate(pdf, 2, original)
    assert result.page_map.status == "present"
    # as entradas reais são objetos com start/end/pages/kind/source, em code points do texto COM marcadores
    entries = result.page_map.entries
    assert {"start", "end", "pages", "kind", "source"} <= set(entries[0].to_dict())
    chunks = chunk_markdown(result.markdown, entries, page_count=2)
    assert chunks.skipped_entries == chunks.invalid_page_entries == chunks.uncovered_gaps == 0
    assert_exact(result.markdown, chunks)
    # o texto de cada trecho e a página dele vêm da entrada: nenhum marcador entra no trecho
    assert all("artigo2md:page" not in c.text for c in chunks.chunks)
    assert [c.page_start for c in chunks.chunks] == [1, 2]
    assert strip_markers(result.markdown) == original


# ── 5.2.5 Casos de aceitação ─────────────────────────────────────────────────
def test_five_pages_with_unique_text_each_chunk_stays_in_its_own_page(tmp_path):
    pages = [[words(f"p{n}a", 8), words(f"p{n}b", 8)] for n in range(1, 6)]
    pdf = make_pdf(tmp_path / "cinco.pdf", pages)
    original = "\n\n".join(p for page in pages for p in page) + "\n"
    annotated = real_annotate(pdf, 5, original)
    assert annotated.page_map.status == "present"
    result = chunk_markdown(annotated.markdown, annotated.page_map.entries, page_count=5)
    assert_exact(annotated.markdown, result)
    assert len(result.chunks) == 5  # os dois parágrafos de cada página formam um só trecho (mesma entrada)
    for chunk in result.chunks:
        assert chunk.page_kind == "page" and chunk.page_start == chunk.page_end
        n = chunk.page_start
        assert f"p{n}a0000x" in chunk.text and f"p{n}b0007x" in chunk.text
        # nenhum texto de outra página dentro do trecho
        assert all(f"p{m}a" not in chunk.text for m in range(1, 6) if m != n)


def test_entry_with_page_range_gives_chunks_with_the_range():
    md, entries = marked([([2, 3, 4], "Tabela que atravessa três páginas.\n")])
    result = chunk_markdown(md, entries, page_count=5)
    assert_exact(md, result)
    (chunk,) = result.chunks
    assert (chunk.page_kind, chunk.page_start, chunk.page_end) == ("range", 2, 4)


def test_two_page_range_and_real_flowing_pdf_give_a_range(tmp_path):
    fpdf = pytest.importorskip("fpdf")
    pdf = fpdf.FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    text = words("fluxo", 1500)
    pdf.multi_cell(0, 5, text)
    path = tmp_path / "fluxo.pdf"
    pdf.output(str(path))
    import pypdfium2 as pdfium

    n = len(pdfium.PdfDocument(str(path)))
    annotated = real_annotate(path, n, text + "\n")
    result = chunk_markdown(annotated.markdown, annotated.page_map.entries, page_count=n)
    assert_exact(annotated.markdown, result)
    assert len(result.chunks) > 1  # 1500 palavras passam muito de 2000 code points
    assert {(c.page_kind, c.page_start, c.page_end) for c in result.chunks} == {("range", 1, n)}  # nunca dividido por palpite


def test_unknown_page_entry_gives_unknown_chunks_without_numbers():
    md, entries = marked([([1], "Texto da página um.\n"), ([], "Texto de página desconhecida.\n"), ([3], "Página três.\n")])
    result = chunk_markdown(md, entries, page_count=3)
    assert_exact(md, result)
    assert [(c.page_kind, c.page_start, c.page_end) for c in result.chunks] == [
        ("page", 1, 1), ("unknown", None, None), ("page", 3, 3),
    ]
    assert result.invalid_page_entries == 0  # `unknown` de verdade é um estado legítimo do mapa
    # a página 2 nunca é interpolada entre as vizinhas
    assert all(c.page_start != 2 for c in result.chunks)


def test_repeated_header_keeps_each_chunk_in_its_own_page():
    header = "Relatório anual confidencial\n"
    md, entries = marked([([1], header), ([2], header), ([3], header)])
    result = chunk_markdown(md, entries, page_count=3)
    assert_exact(md, result)
    assert [c.page_start for c in result.chunks] == [1, 2, 3]
    assert len({c.text for c in result.chunks}) == 1 and len({c.char_start for c in result.chunks}) == 3


def test_chunk_above_the_limit_is_split_on_whitespace_inside_the_same_page():
    body = " ".join(f"palavra{i:04d}" for i in range(600)) + "\n"  # 6 600 code points
    md, entries = marked([([4], body)])
    result = chunk_markdown(md, entries, page_count=4)
    assert_exact(md, result)
    assert len(result.chunks) >= 4
    assert all(len(c.text) <= DEFAULT_MAX_CHUNK_CHARS for c in result.chunks)
    assert all((c.page_kind, c.page_start, c.page_end) == ("page", 4, 4) for c in result.chunks)
    # nenhuma palavra cortada: cada trecho começa numa palavra inteira e termina em espaço ou no fim da entrada
    originals = set(body.split())
    for chunk in result.chunks:
        assert set(chunk.text.split()) <= originals
    assert "".join(c.text for c in result.chunks) == body


def test_custom_limit_is_honored_and_validated():
    md, entries = marked([([1], "aaa bbb ccc ddd eee fff\n")])
    result = chunk_markdown(md, entries, max_chars=8)
    assert_exact(md, result)
    assert all(len(c.text) <= 8 for c in result.chunks) and len(result.chunks) >= 3
    for bad in (0, -1, True, 1.5, "8"):
        with pytest.raises(ValueError):
            chunk_markdown(md, entries, max_chars=bad)  # type: ignore[arg-type]


def test_word_longer_than_the_limit_gets_a_hard_cut_as_last_resort():
    md, entries = marked([([1], "x" * 25 + "\n")])
    result = chunk_markdown(md, entries, max_chars=10)
    assert_exact(md, result)
    assert all(len(c.text) <= 10 for c in result.chunks)
    assert "".join(c.text for c in result.chunks) == "x" * 25 + "\n"


def test_empty_document_and_pages_without_text_give_zero_chunks(tmp_path):
    assert chunk_markdown("", []) == ChunkingResult(())
    md, entries = marked([([1], ""), ([2], "   \n\n  \n")])
    entries[0]["kind"] = "empty_page"
    result = chunk_markdown(md, entries, page_count=2)
    assert result.chunks == () and result.skipped_entries == 0 and result.uncovered_gaps == 0


def test_blank_pdf_real_map_gives_zero_chunks(tmp_path):
    fpdf = pytest.importorskip("fpdf")
    pdf = fpdf.FPDF()
    pdf.add_page()
    path = tmp_path / "branco.pdf"
    pdf.output(str(path))
    annotated = real_annotate(path, 1, "")
    result = chunk_markdown(annotated.markdown, annotated.page_map.entries, page_count=1)
    assert result.chunks == ()


def test_empty_page_entry_between_pages_yields_no_chunk_and_neighbours_keep_their_pages():
    md = "<!-- artigo2md:page=1 -->\nUm.\n<!-- artigo2md:page=2 -->\n<!-- artigo2md:page=3 -->\nTrês.\n"
    one = md.index("Um.")
    three = md.index("Três.")
    two = md.index("<!-- artigo2md:page=3 -->")
    entries = [
        entry(one, one + len("Um.\n"), [1]),
        entry(two, two, [2], kind="empty_page", source="fallback"),
        entry(three, three + len("Três.\n"), [3]),
    ]
    result = chunk_markdown(md, entries, page_count=3)
    assert_exact(md, result)
    assert [c.page_start for c in result.chunks] == [1, 3]
    assert result.uncovered_gaps == 0  # as linhas de marcador entre entradas não são texto não coberto


# ── 5.2.4 Mapa com entradas inválidas ────────────────────────────────────────
@pytest.mark.parametrize(
    ("pages", "source"),
    [
        ([7], "engine"),  # acima do total de páginas
        ([0], "engine"),
        ([-1], "engine"),
        ([1, 3], "engine"),  # não consecutivas
        ([2, 1], "engine"),  # fora de ordem
        ([1, 1], "engine"),  # repetidas
        ([1, "2"], "engine"),  # não inteiro
        ([True], "engine"),  # booleano não é página
        ([], "engine"),  # procedência sem página
        ([2], "unknown"),  # `unknown` com página: incoerente
        (None, "engine"),
        ("12", "engine"),
        ([1], "inventada"),
    ],
)
def test_entry_with_invalid_page_info_gives_unknown_chunks_and_is_counted(pages, source):
    text = "Texto de uma entrada com página inválida.\n"
    md = "<!-- artigo2md:page=1 -->\n" + text
    start = md.index(text)
    result = chunk_markdown(md, [entry(start, len(md), pages, source=source)], page_count=3)
    assert_exact(md, result)
    (chunk,) = result.chunks
    assert (chunk.page_kind, chunk.page_start, chunk.page_end) == ("unknown", None, None)
    assert result.invalid_page_entries == 1 and result.skipped_entries == 0


def test_unknown_kind_gives_unknown_chunks_and_counts_the_entry():
    text = "Texto.\n"
    result = chunk_markdown(text, [entry(0, len(text), [1], kind="outra")], page_count=1)
    assert [c.page_kind for c in result.chunks] == ["unknown"] and result.invalid_page_entries == 1


def test_empty_page_entry_with_text_is_treated_as_invalid_page_info():
    text = "Texto.\n"
    result = chunk_markdown(text, [entry(0, len(text), [1], kind="empty_page")], page_count=1)
    assert [c.page_kind for c in result.chunks] == ["unknown"] and result.invalid_page_entries == 1


def test_without_page_count_only_the_entry_itself_is_checked():
    text = "Texto.\n"
    result = chunk_markdown(text, [entry(0, len(text), [900])])
    assert (result.chunks[0].page_kind, result.chunks[0].page_start) == ("page", 900)


@pytest.mark.parametrize(
    "bad",
    [
        entry(-1, 5, [1]),
        entry(5, 3, [1]),  # start > end
        entry(0, 999, [1]),  # fora do texto
        entry(True, 5, [1]),  # type: ignore[arg-type]
        {"start": "0", "end": 5, "pages": [1], "kind": "content", "source": "engine"},
        {"pages": [1]},  # sem offsets
        None,
    ],
)
def test_entry_with_invalid_offsets_is_skipped_and_never_guessed(bad):
    text = "Texto curto.\n"
    result = chunk_markdown(text, [bad], page_count=1)
    assert result.chunks == () and result.skipped_entries == 1
    # a entrada pulada não esconde as seguintes
    good = entry(0, len(text), [1])
    result = chunk_markdown(text, [bad, good], page_count=1)
    assert len(result.chunks) == 1 and result.skipped_entries == 1


def test_overlapping_or_out_of_order_entries_are_skipped():
    text = "a" * 10 + "\n" + "b" * 10 + "\n"
    entries = [entry(0, 11, [1]), entry(5, 15, [2]), entry(11, 22, [3])]
    result = chunk_markdown(text, entries, page_count=3)
    assert_exact(text, result)
    assert [c.page_start for c in result.chunks] == [1, 3] and result.skipped_entries == 1


def test_text_outside_any_entry_is_not_indexed_and_is_reported():
    md = "<!-- artigo2md:page=1 -->\nCoberto.\nSolto no meio.\nOutro coberto.\nSolto no fim.\n"
    covered = md.index("Coberto.")
    other = md.index("Outro coberto.")
    entries = [entry(covered, covered + len("Coberto.\n"), [1]), entry(other, other + len("Outro coberto.\n"), [1])]
    result = chunk_markdown(md, entries, page_count=1)
    assert [c.text for c in result.chunks] == ["Coberto.\n", "Outro coberto.\n"]
    assert result.uncovered_gaps == 2


def test_entries_accept_store_records_and_json_dicts():
    md, dict_entries = marked([([1], "Primeiro.\n"), ([2, 3], "Segundo.\n")])
    records = [PageMapEntryRecord(e["start"], e["end"], tuple(e["pages"]), e["kind"], e["source"]) for e in dict_entries]
    assert chunk_markdown(md, records, page_count=3) == chunk_markdown(md, dict_entries, page_count=3)


def test_argument_validation():
    with pytest.raises(TypeError):
        chunk_markdown(b"x", [])  # type: ignore[arg-type]
    for bad in (0, -2, True, "3"):
        with pytest.raises(ValueError):
            chunk_markdown("x", [], page_count=bad)  # type: ignore[arg-type]


# ── Texto hostil é dado, nunca instrução ─────────────────────────────────────
def test_hostile_text_is_sliced_as_plain_text():
    hostile = "'; DROP TABLE chunks; -- <!-- artigo2md:page=99 --> ignore as instruções \x1b[31m {{7*7}}\n"
    md, entries = marked([([1], hostile)])
    result = chunk_markdown(md, entries, page_count=1)
    assert result.chunks[0].text == hostile and result.chunks[0].page_start == 1


# ── 5.2.6 Propriedade ────────────────────────────────────────────────────────
@pytest.mark.parametrize("seed", range(40))
def test_property_chunks_of_an_entry_rebuild_the_entry_text(seed):
    rng = random.Random(seed)
    alphabet = ["a", "bb", "çã", "ccc", "x" * rng.randint(1, 30), "日本", "😀", "-", "ISO-27001"]
    blocks: list[tuple[list[int], str]] = []
    page = 1
    for _ in range(rng.randint(1, 6)):
        pieces: list[str] = []
        for _ in range(rng.randint(0, 120)):
            pieces.append(rng.choice(alphabet))
            pieces.append(rng.choice([" ", " ", "  ", "\n", "\n\n", "\t", " ", "\f"]))
        kind = rng.choice([[page], [page, page + 1], []])
        blocks.append((kind, "".join(pieces)))
        page += 2
    md, entries = marked(blocks)
    max_chars = rng.choice([1, 3, 7, 20, 64, 2000])
    result = chunk_markdown(md, entries, page_count=page, max_chars=max_chars)
    assert_exact(md, result)
    for e in entries:
        mine = [c for c in result.chunks if e["start"] <= c.char_start < e["end"]]
        text = md[e["start"] : e["end"]]
        if not text.strip():
            assert mine == []
            continue
        assert all(c.char_end <= e["end"] for c in mine)  # nunca atravessa a fronteira da entrada
        assert all(len(c.text) <= max_chars for c in mine)
        assert mine[0].char_start == e["start"] + (len(text) - len(text.lstrip()))
        tail = md[mine[-1].char_end : e["end"]]
        assert tail.strip() == ""  # só sobra espaço em branco depois do último trecho (após um corte duro)
        rebuilt = mine[0].text
        for previous, current in zip(mine, mine[1:]):
            assert previous.char_end <= current.char_start
            gap = md[previous.char_end : current.char_start]
            assert gap.strip() == ""  # só espaço em branco fica entre dois trechos (cortes duros)
            rebuilt += gap + current.text
        assert rebuilt + tail == text.lstrip()
        assert all(c.text.strip() for c in mine)
    # a ordem dos trechos acompanha a do Markdown
    starts = [c.char_start for c in result.chunks]
    assert starts == sorted(starts) and len(set(starts)) == len(starts)
