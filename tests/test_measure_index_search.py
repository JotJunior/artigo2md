"""Ferramenta de medição da busca (tarefas 12.2 a 12.4 de `document-index`): só as funções puras e os relatórios, com
amostras sintéticas, sem Docker, sem modelo e sem rede. O script vive em `tools/` (fora do pacote instalado)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
TOOL = ROOT / "tools" / "measure_index_search.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("measure_index_search_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _result(chunk_id, doc, start, end=None, semantic=None, keyword=None, kind="page"):
    return {"chunk_id": chunk_id, "document_id": doc, "page_kind": kind, "page_start": start,
            "page_end": start if end is None else end, "scores": {"semantic": semantic, "keyword": keyword}}


# ── isolamento ─────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("url", ["http://127.0.0.1:8778", "http://127.0.0.1:5432", "http://127.0.0.1:5672",
                                 "https://127.0.0.1:55443", "http://example.com:55443", "http://localhost:55443",
                                 "http://127.0.0.1"])
def test_api_url_refuses_operator_ports_and_non_loopback(tool, url):
    with pytest.raises(SystemExit):
        tool.check_api_url(url)


def test_api_url_accepts_the_isolated_loopback_port(tool):
    assert tool.check_api_url("http://127.0.0.1:55443/") == "http://127.0.0.1:55443"


# ── estatística ────────────────────────────────────────────────────────────────────────────────
def test_percentile_and_summary(tool):
    values = [float(i) for i in range(1, 101)]
    assert tool.percentile(values, 0.95) == 95.0
    assert tool.percentile([3.0], 0.95) == 3.0
    stat = tool.summarize([1.0, 2.0, 3.0])
    assert (stat["n"], stat["min"], stat["median"], stat["max"]) == (3, 1.0, 2.0, 3.0)
    assert tool.summarize([]) == {"n": 0}


# ── Markdown e agulhas ─────────────────────────────────────────────────────────────────────────
def test_split_pages_and_needle_check(tool):
    markdown = "<!-- artigo2md:page=1 -->\nabc\n<!-- artigo2md:page=2 -->\nA sigla KRV-482 aqui\n"
    assert set(tool.split_pages(markdown)) == {1, 2}
    query = {"term": "KRV-482", "page": 2, "text": "x"}
    assert tool.needle_found(query, markdown)
    assert not tool.needle_found({**query, "page": 1}, markdown)
    assert tool.needle_probe({"text": "t" * 100, "page": 1}) == "t" * 60


# ── posições ───────────────────────────────────────────────────────────────────────────────────
def test_covers_and_position_of(tool):
    results = [_result(1, 7, 3), _result(2, 8, 4, 6), _result(3, 8, None, None, kind="unknown"), _result(4, 8, 5)]
    assert tool.covers(results[1], 8, 5) and not tool.covers(results[1], 7, 5)
    assert not tool.covers({**results[2], "page_start": 5, "page_end": 5}, 8, 5)  # página desconhecida nunca vale
    assert tool.position_of(results, 8, 5) == 2
    assert tool.position_of(results, 9, 1) is None


def test_part_ranking_is_rebuilt_from_scores_and_rrf_changes_with_k(tool):
    results = [_result(1, 1, 1, semantic=0.9, keyword=None), _result(2, 1, 2, semantic=0.8, keyword=5.0),
               _result(3, 1, 3, semantic=None, keyword=9.0)]
    assert [r["chunk_id"] for r in tool.part_ranking(results, "semantic")] == [1, 2]
    assert [r["chunk_id"] for r in tool.part_ranking(results, "keyword")] == [3, 2]
    assert [r["chunk_id"] for r in tool.rrf_order(results, 60)] == [2, 1, 3]  # 2 está nas duas partes
    # k pequeno aumenta o peso do topo de cada parte: empate de topos desempata por id
    assert tool.rrf_order(results, 1)[0]["chunk_id"] == 2


def test_top_hit_rate(tool):
    assert tool.top_hit_rate([1, 5, 6, None], 5) == 0.5
    assert tool.top_hit_rate([], 5) == 0.0


# ── relatórios ─────────────────────────────────────────────────────────────────────────────────
def _status(indexed=61, chunks=722):
    return {"counts": {"indexed": indexed, "total": indexed, "failed": 0}, "searchable_chunks": chunks}


def _latency_raw(slow=False):
    def row(seconds, status=200, code=None):
        r = {"label": "x", "worker": 0, "query_id": "q001", "status": status, "seconds": seconds}
        if status == 200:
            r.update(results=10, keyword="ok", semantic="ok", rerank="ok", warnings=0)
        else:
            r["code"] = code
        return r

    seq = [row(0.1 + i / 1000) for i in range(100)] if not slow else [row(3.0) for _ in range(100)]
    busy = [row(0.2) for _ in range(9)] + [row(1.1, 503, "search_busy")]
    return {"project_id": 2, "index_status": _status(), "queries": 44, "passes": 5, "warmup": [row(0.5)],
            "scenarios": [{"name": "sequential", "clients": 1, "rows": seq},
                          {"name": "clients-3", "clients": 3, "rows": busy}]}


def test_latency_report_states_the_verdict_from_the_raw(tool):
    text = tool.render_latency_report(_latency_raw())
    assert "**ATINGIDA**" not in text and "Meta ATINGIDA" in text
    assert "503 search_busy: 1" in text and "722 trechos" in text
    slow = tool.render_latency_report(_latency_raw(slow=True))
    assert "Meta NÃO ATINGIDA" in slow


def _quality_row(i, kind, default, sem, kw, rerank=None):
    return {"id": f"q{i:03d}", "kind": kind, "lang": "pt", "pos_default": default, "pos_semantic_only": sem,
            "pos_keyword_only": kw, "pos_hybrid_no_rerank": default,
            "pos_by_n": {"0": default, "20": rerank if rerank is not None else default},
            "pos_by_k": {"60": default}}


def _quality_raw(hybrid_top5=True):
    rows = [_quality_row(i, "paraphrase", 1, 2, None) for i in range(5)]
    rows += [_quality_row(10 + i, "acronym", 1, None, 1) for i in range(5)]
    if not hybrid_top5:
        rows = [{**r, "pos_default": 9} for r in rows]
    return {"project_id": 2, "index_status": _status(), "ks": [60], "ns": [0, 20], "default_n": 20, "rows": rows,
            "stuffed": [{"kind": "acronym", "term": "MRZ-104", "repeats": 60, "pos_true_page": 2,
                         "pos_stuffed_page": 1, "top_document": "doc-recheado.pdf"}]}


def test_quality_report_checks_sc001_and_sc002_from_the_raw(tool):
    text = tool.render_quality_report(_quality_raw())
    assert "SC-001 (≥ 80% com a página certa entre os 5 primeiros): híbrida com reordenação **100.0%** — ATINGIDA" in text
    assert "SC-002" in text and "**5 de 5**" in text
    assert "MRZ-104" in text and "doc-recheado.pdf" in text
    weak = tool.render_quality_report(_quality_raw(hybrid_top5=False))
    assert "híbrida ≥ cada parte isolada, top-5" in weak and "NÃO ATINGIDA" in weak


def test_reference_report_counts_come_from_the_state(tool):
    state = {"project_id": 2, "project_name": "referencia-a", "role": "referência", "documents_requested": 61,
             "convert_seconds": 22.4, "index_seconds": 7.0, "index_status": _status(),
             "needle_checks": [{"id": "q001", "found_on_expected_page": True}]}
    machine = {"hw_model": "MacX", "cpu": "Chip", "hw_memsize_bytes": "68719476736", "sw_vers": "ProductName: macOS",
               "machine": "arm64", "python": "3.12"}
    text = tool.render_reference_report([state], machine)
    assert "| 2 (`referencia-a`) | referência | 61 | 61 | 61 | 0 | 722 | 22.4 | 7.0 | 1 de 1 |" in text
    assert "722" in text and "64 GiB" in text and "`MacX`" in text and "1 de 1" in text


def test_reference_report_without_sysctl_does_not_invent_memory(tool):
    # Fora do macOS (ex.: CI em Linux) `sysctl`/`sw_vers` não existem e `machine_info` devolve campos vazios.
    state = {"project_id": 2, "project_name": "referencia-a", "role": "referência", "documents_requested": 61,
             "convert_seconds": 22.4, "index_seconds": 7.0, "index_status": _status(),
             "needle_checks": [{"id": "q001", "found_on_expected_page": True}]}
    machine = {"hw_model": "", "cpu": "", "hw_memsize_bytes": "", "sw_vers": "", "machine": "x86_64", "python": "3.12"}
    text = tool.render_reference_report([state], machine)
    assert "`sysctl -n hw.memsize`: não informado pelo comando" in text
    assert "GiB" not in text


def test_collect_and_report_reference_roundtrip(tool, tmp_path, capsys):
    import json

    state = {"project_id": 2, "project_name": "referencia-a", "corpus": "/x", "documents_requested": 61,
             "convert_seconds": 22.4, "index_seconds": 7.0, "index_status": _status(),
             "needle_checks": [{"id": "q001", "found_on_expected_page": True}]}
    (tmp_path / "a.json").write_text(json.dumps(state), encoding="utf-8")
    bundle = tmp_path / "ref.json"
    assert tool.main(["collect-reference", f"referência={tmp_path / 'a.json'}", "--out", str(bundle)]) == 0
    raw = json.loads(bundle.read_text(encoding="utf-8"))
    assert "corpus" not in raw["states"][0] and raw["states"][0]["role"] == "referência" and "hw_model" in raw["machine"]
    out = tmp_path / "ref.md"
    assert tool.main(["report-reference", str(bundle), "--out", str(out)]) == 0
    assert "referencia-a" in out.read_text(encoding="utf-8")
