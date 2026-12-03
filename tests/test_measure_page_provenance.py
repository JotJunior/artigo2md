"""Ferramenta de medição de cobertura do mapa de páginas (tarefa 7.1 da `page-provenance`): funções puras e lote.

O script vive em `tools/` (fora do pacote instalado) e é carregado por caminho; o pacote nunca o importa. Não roda
motores reais (isso é a medição manual, pesada); usa um mapa e um Markdown sintéticos.
"""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "measure_page_provenance.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("measure_page_provenance", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _entry(start, end, pages, source="engine", kind="content"):
    return {"start": start, "end": end, "pages": pages, "kind": kind, "source": source}


def test_tokens_are_unique_and_filler_differs_per_position(tool):
    tokens = {tool.token_for(p, k) for p in range(1, 30) for k in range(1, 4)}
    assert len(tokens) == 29 * 3
    assert tool.filler(1, 1) != tool.filler(1, 2) != tool.filler(2, 1)
    assert tool.filler(3, 2) == tool.filler(3, 2)  # determinístico


def test_classify_covers_every_class(tool):
    assert tool.classify([2], 2) == "exact"
    assert tool.classify([2, 3], 3) == "interval"
    assert tool.classify([4], 2) == "wrong"
    assert tool.classify([4, 5], 2) == "wrong"
    assert tool.classify([], 2) == "unknown"


def test_locate_token_requires_exactly_one_occurrence(tool):
    assert tool.locate_token("a ZQ01K1 b", "ZQ01K1") == 2
    assert tool.locate_token("a b", "ZQ01K1") is None
    assert tool.locate_token("ZQ01K1 ZQ01K1", "ZQ01K1") is None


def test_score_markdown_counts_classes_and_sources(tool):
    md = "<!-- artigo2md:page=1 -->\nZQ01K1 x\n<!-- artigo2md:pages=2-3 -->\nZQ03K1 y\n" \
         "<!-- artigo2md:page=unknown -->\nZQ04K1 z\n<!-- artigo2md:page=9 -->\nZQ05K1 w\n"
    a, b = md.index("ZQ01K1"), md.index("ZQ03K1")
    c, d = md.index("ZQ04K1"), md.index("ZQ05K1")
    page_map = {"status": "present", "warnings": ["aviso"], "unlocated_pages": [7], "entries": [
        _entry(a - 2, a + 8, [1]), _entry(b - 2, b + 8, [2, 3], "fallback"),
        _entry(c - 2, c + 8, [], "unknown"), _entry(d - 2, d + 8, [9])]}
    truths = {"ZQ01K1": 1, "ZQ03K1": 3, "ZQ04K1": 4, "ZQ05K1": 5, "ZQ06K1": 6}
    score = tool.score_markdown(md, page_map, truths)
    assert score["counts"] == {"exact": 1, "interval": 1, "wrong": 1, "unknown": 1, "missing": 1}
    assert score["by_source"] == {"engine": 2, "fallback": 1, "unknown": 1, "none": 0}
    assert score["wrong_tokens"] == ["ZQ05K1"]
    assert score["warnings"] == ["aviso"] and score["unlocated_pages"] == [7]


def test_unavailable_map_makes_every_located_token_unknown(tool):
    score = tool.score_markdown("ZQ01K1 a", {"status": "unavailable", "warnings": ["x"]}, {"ZQ01K1": 1})
    assert score["counts"]["unknown"] == 1 and score["by_source"]["none"] == 1


def test_fractions_never_invent_numbers_without_tokens(tool):
    assert tool.fractions({}, 0)["covered"] is None
    fr = tool.fractions({"exact": 3, "interval": 1, "wrong": 0, "unknown": 1, "missing": 0}, 5)
    assert fr["exact"] == 0.6 and fr["covered"] == 0.8


def test_aggregate_ignores_failed_pdfs(tool):
    def measured(c):
        counts = {n: 0 for n in tool.CLASSES} | c
        return {"status": "measured", "score": {"total": sum(counts.values()), "counts": counts,
                                                 "by_source": {"engine": sum(counts.values())}}}
    agg = tool.aggregate_engine([measured({"exact": 4}), measured({"unknown": 2}), {"status": "failed", "error": "x"}])
    assert (agg["pdfs_measured"], agg["pdfs_failed"], agg["total"]) == (2, 1, 6)
    assert agg["counts"]["exact"] == 4


def test_report_marks_missing_engine_as_not_measured_without_numbers(tool):
    raw = {"generated_at": "2026-12-02T00:00:00+00:00", "platform": "p", "python": "3.12", "versions": {"docling": "1"},
           "pdfs": [{"name": "a.pdf", "profile": "prose", "pages": 2, "tokens": 6, "sha256": "ab" * 32}],
           "engines": {"mineru": {"status": "not_measured", "reason": "motor não instalado no ambiente"}}}
    text = tool.render_report(raw)
    row = next(line for line in text.splitlines() if line.startswith("| mineru"))
    assert "não medido" in row and not any(ch.isdigit() for ch in row.split("|", 2)[2].replace("—", ""))


def test_make_batch_builds_pdfs_whose_ground_truth_matches_the_text(tool, tmp_path):
    pypdfium2 = pytest.importorskip("pypdfium2")
    pytest.importorskip("fpdf")
    manifest = tool.make_batch(tmp_path)
    assert json.loads((tmp_path / "manifest.json").read_text())[0]["name"] == "prose.pdf"
    assert {m["profile"] for m in manifest} == set(tool.PROFILES)
    for item in manifest:
        doc = pypdfium2.PdfDocument(str(tmp_path / item["name"]))
        for token, page in item["truths"].items():
            textpage = doc[page - 1].get_textpage()
            assert token in textpage.get_text_range()
            textpage.close()
        doc.close()
    blank = next(m for m in manifest if m["profile"] == "blank-page")
    assert not any(t.startswith("ZQ03") for t in blank["truths"])
