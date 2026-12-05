"""Gerador do acervo de referência da medição do índice (tarefas 12.2 a 12.5 de `document-index`): determinismo,
unicidade das agulhas e consistência do manifesto, sem Docker e sem modelo. O script vive em `tools/`."""
from __future__ import annotations

import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "measure_index_corpus.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("measure_index_corpus", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_filler_is_deterministic_distinct_per_seed_and_about_the_target_size(tool):
    assert tool.filler_text(5, 900) == tool.filler_text(5, 900)
    assert tool.filler_text(5, 900) != tool.filler_text(6, 900)
    assert 900 <= len(tool.filler_text(5, 900)) < 1000


def test_exact_terms_are_unique_and_not_in_the_filler(tool):
    acronyms = [tool.acronym_for(i) for i in range(8)]
    tables = [tool.table_number_for(i) for i in range(8)]
    people = [tool.person_for(i) for i in range(8)]
    for group in (acronyms, tables, people):
        assert len(set(group)) == 8
    filler = " ".join(tool.filler_text(s) for s in range(200))
    assert not any(term in filler for term in acronyms + people)


def test_plan_has_one_query_per_needle_on_distinct_pages(tool):
    plan = tool.plan_corpus(60, 12)
    queries = plan["queries"]
    assert len(queries) == len(tool.TOPICS) + 24
    assert Counter(q["kind"] for q in queries) == {"paraphrase": len(tool.TOPICS), "acronym": 8, "table": 8, "name": 8}
    assert len({(q["document"], q["page"]) for q in queries}) == len(queries)
    assert {q["document"] for q in queries} <= set(plan["documents"])
    assert all(1 <= q["page"] <= 12 for q in queries)
    assert plan == tool.plan_corpus(60, 12)  # determinístico


def test_each_needle_text_exists_on_exactly_one_page(tool):
    plan = tool.plan_corpus(30, 10)
    pages = {(d, p): tool.page_text(plan, d, p) for d in range(30) for p in range(1, 11)}
    for q in plan["queries"]:
        marker = q.get("term") or q["text"]
        holders = [(d, p) for (d, p), text in pages.items() if marker in text]
        expected = (plan["documents"].index(q["document"]), q["page"])
        assert holders == [expected], q["id"]


def test_paraphrase_queries_do_not_repeat_the_rare_words_of_the_page(tool):
    plan = tool.plan_corpus(60, 12)
    for q in (x for x in plan["queries"] if x["kind"] == "paraphrase"):
        rare = {w.strip(".,").lower() for w in q["text"].split() if len(w) >= 9}
        asked = {w.strip(".,?").lower() for w in q["query"].split()}
        assert not (rare & asked), (q["id"], rare & asked)


def test_plan_refuses_a_corpus_too_small_for_the_needles(tool):
    with pytest.raises(ValueError):
        tool.plan_corpus(2, 5)
    with pytest.raises(ValueError):
        tool.plan_corpus(0, 12)


def test_make_corpus_writes_pdfs_with_the_planned_page_count_and_a_verifiable_manifest(tool, tmp_path):
    manifest = tool.make_corpus(tmp_path, 12, 4)
    assert len(manifest["documents"]) == 12 and all(d["pages"] == 4 for d in manifest["documents"])
    assert tool.verify_corpus(tmp_path) == []
    stored = json.loads((tmp_path / "manifesto.json").read_text(encoding="utf-8"))
    assert stored["queries"] == manifest["queries"]
    again = tmp_path / "outro"
    tool.make_corpus(again, 12, 4)
    assert [d["sha256"] for d in json.loads((again / "manifesto.json").read_text())["documents"]] == [
        d["sha256"] for d in manifest["documents"]]  # saída reproduzível
    (tmp_path / "doc-001.pdf").write_bytes(b"adulterado")
    assert any("doc-001.pdf" in p for p in tool.verify_corpus(tmp_path))


def test_stuffed_cases_repeat_the_term_of_a_real_needle_in_an_extra_document(tool, tmp_path):
    manifest = tool.make_corpus(tmp_path, 12, 4)
    cases = manifest["stuffed_cases"]
    assert [c["kind"] for c in cases] == ["acronym", "name"] and manifest["stuffed_document"]["pages"] == 2
    by_id = {q["id"]: q for q in manifest["queries"]}
    for case in cases:
        assert case["term"] == by_id[case["true_query_id"]]["term"]
        assert tool.stuffed_page_text(case).count(case["term"]) == tool.STUFFED_REPEATS
    assert (tmp_path / tool.STUFFED_NAME).is_file() and tool.verify_corpus(tmp_path) == []
    assert tool.STUFFED_NAME not in manifest["queries"][0]["document"]
