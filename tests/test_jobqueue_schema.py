"""Contrato da fila em `jobqueue/schema.py`: sem dependência de conversão e igual aos dataclasses reais (3.1)."""
from __future__ import annotations

import subprocess
import sys

import pytest

from artigo2md.jobqueue import contract, schema
from artigo2md.router import ENGINES, Attempt, ConversionResult, Quality


def test_engines_literal_equals_router_engines():
    assert schema.ENGINES == ENGINES


def test_quality_kinds_equal_introspection_of_the_dataclass():
    assert schema.QUALITY_KINDS == contract._dataclass_kinds(Quality)


def test_attempt_kinds_equal_introspection_of_the_dataclass():
    assert schema.ATTEMPT_KINDS == contract._dataclass_kinds(Attempt)


def test_analysis_kinds_equal_introspection_of_the_dataclass():
    assert schema.ANALYSIS_KINDS == contract._analysis_kinds()


def test_report_kinds_equal_introspection_of_conversion_result():
    assert schema.REPORT_KINDS == contract._report_kinds()
    assert "markdown" not in schema.REPORT_KINDS


def test_contract_facade_reexports_the_same_objects():
    for name in ("parse_job", "build_job", "build_progress", "build_result", "build_error", "encode",
                 "validate_event", "validate_report", "json_depth", "utc_now_iso", "ContractError", "Job",
                 "ERROR_CODES", "ROUTING_KEYS", "JOB_ID_RE", "MAX_BODY_BYTES", "MAX_JSON_DEPTH",
                 "CONTENT_TYPE", "SCHEMA_VERSION"):
        assert getattr(contract, name) is getattr(schema, name), name


def test_schema_round_trip_without_the_conversion_modules():
    job = schema.parse_job(schema.encode(schema.build_job("j1", "/data/a.pdf", "docling", 2)))
    assert (job.job_id, job.engine, job.attempt) == ("j1", "docling", 2)
    with pytest.raises(schema.ContractError) as err:
        schema.parse_job(schema.encode(schema.build_job("j1", "/data/a.pdf", "inventado")))
    assert err.value.code == "invalid_engine"


_PROBE = """
import sys
import artigo2md.jobqueue.schema
import artigo2md.jobqueue.topology
import artigo2md.jobqueue.amqp
import artigo2md.jobqueue.output
bad = [m for m in ("pypdfium2", "artigo2md.router", "artigo2md.pdfscan", "artigo2md.engines", "docling",
                   "pymupdf4llm", "psutil") if m in sys.modules]
print(",".join(bad))
"""


def test_importing_schema_topology_amqp_output_does_not_load_conversion_modules():
    # processo novo: o ambiente de desenvolvimento tem `router`, mas ele não pode ser puxado pelo contrato.
    done = subprocess.run([sys.executable, "-c", _PROBE], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ""


# ── page_map no evento `result` (page-provenance, 4.1) ─────────────────────────────────────────────────
_REPORT = {
    "source": "a.pdf", "engine": "pymupdf", "attempts": [],
    "analysis": {"pages": 3, "text_pages": 3, "scanned_pages": 0, "total_chars": 10, "table_hints": 0,
                 "formula_score": 0, "article_score": 0, "fully_scanned": False},
}


def _page_map(**over):
    base = {
        "format_version": 1, "status": "present", "page_count": 3,
        "entries": [
            {"start": 26, "end": 121, "pages": [1], "kind": "content", "source": "engine"},
            {"start": 147, "end": 147, "pages": [2], "kind": "empty_page", "source": "engine"},
            {"start": 173, "end": 263, "pages": [3], "kind": "content", "source": "engine"},
        ],
        "unlocated_pages": [], "warnings": [],
    }
    base.update(over)
    return base


def _result(page_map=None, report=_REPORT):
    return schema.build_result("j1", 1, "/data/a.md", "pymupdf", report, page_map=page_map)


def test_limits_come_from_pagemap_and_event_limit_is_declared():
    from artigo2md import pagemap

    assert schema.MAX_EVENT_BYTES == 1048576
    assert schema.MAX_PAGE_MAP_PAGES is pagemap.MAX_PAGE_MAP_PAGES == 3000
    assert schema.MAX_PAGE_MAP_ENTRIES == 9000
    assert schema.MAX_PAGE_MAP_UNLOCATED == 3000
    assert schema.MAX_PAGE_MAP_WARNINGS == 20
    for value in (schema.MAX_EVENT_BYTES, schema.MAX_PAGE_MAP_PAGES, schema.MAX_PAGE_MAP_ENTRIES,
                  schema.MAX_PAGE_MAP_UNLOCATED, schema.MAX_PAGE_MAP_WARNINGS):
        assert 0 < value < 2**31 - 1


def test_result_without_page_map_is_unchanged_and_the_field_is_optional():
    event = _result()
    assert "page_map" not in event
    schema.validate_event(event)
    schema.validate_event({**event, "page_map": _page_map()})  # com campo, ainda válido
    assert set(event) == {"schema_version", "type", "job_id", "attempt", "emitted_at", "markdown_path",
                          "engine", "report"}


def test_result_carries_a_valid_page_map_and_leaves_report_untouched():
    event = _result(_page_map())
    assert event["page_map"] == _page_map()
    assert event["report"] == _REPORT and "page_map" not in event["report"]
    assert schema.json_depth(schema.encode(event)) <= schema.MAX_JSON_DEPTH


def test_worst_case_page_map_fits_the_event_limit():
    # data-model.md: o pior caso dentro dos limites ocupa cerca de 0,89 de `MAX_EVENT_BYTES`.
    entries = [{"start": 10 * i, "end": 10 * i + 5, "pages": [1], "kind": "content", "source": "engine"}
               for i in range(schema.MAX_PAGE_MAP_ENTRIES)]
    big = _page_map(entries=entries, page_count=1, warnings=["\U0001F600" * 2000] * 20)
    report = {**_REPORT, "analysis": {**_REPORT["analysis"], "pages": 1}}
    assert schema.check_page_map(big, report_pages=1) is None
    event = schema.build_result("j", 1, "/x.md", "pymupdf", report, page_map=big)
    assert event["page_map"]["status"] == "present"
    assert len(schema.encode(event)) <= schema.MAX_EVENT_BYTES


def test_event_over_max_event_bytes_downgrades(monkeypatch):
    monkeypatch.setattr(schema, "MAX_EVENT_BYTES", 400)
    event = _result(_page_map())
    assert event["page_map"] == {
        "format_version": 1, "status": "unavailable", "page_count": 3, "entries": [],
        "unlocated_pages": [], "warnings": [schema.WARN_EVENT_TOO_BIG],
    }
    assert len(schema.encode(event)) <= 1048576
    assert event["markdown_path"] == "/data/a.md" and event["report"] == _REPORT


@pytest.mark.parametrize("field,value", [
    ("entries", [{"start": 0, "end": 1, "pages": [1], "kind": "content", "source": "engine"}] * 9001),
    ("unlocated_pages", list(range(1, 3002))),
    ("warnings", ["a"] * 21),
])
def test_numeric_limits_downgrade_with_the_fixed_warning(field, value):
    fitted = schema.fit_page_map(_page_map(**{field: value}))
    assert fitted["status"] == "unavailable"
    assert fitted["warnings"] == [schema.WARN_LIMITS]
    assert fitted["entries"] == [] and fitted["unlocated_pages"] == []
    assert fitted["page_count"] == 3


def test_page_count_over_the_limit_is_downgraded_and_a_bad_count_is_dropped():
    over = schema.fit_page_map(_page_map(page_count=3001))
    assert over["status"] == "unavailable" and over["warnings"] == [schema.WARN_LIMITS]
    assert over["page_count"] == 3001
    bad = schema.fit_page_map(_page_map(page_count=2**31))
    assert bad["status"] == "unavailable" and bad["page_count"] == 0


@pytest.mark.parametrize("mutate,reason", [
    (lambda m: m.pop("entries"), "campos obrigatórios ausentes"),
    (lambda m: m.update(format_version=2), "versão de formato não suportada"),
    (lambda m: m.update(status="talvez"), "estado do mapa desconhecido"),
    (lambda m: m.update(page_count=True), "total de páginas inválido"),
    (lambda m: m.update(page_count="3"), "total de páginas inválido"),
    (lambda m: m.update(entries="x"), "tipos de entradas ou de páginas não localizadas inválidos"),
    (lambda m: m.update(unlocated_pages=["1"]), "tipos de entradas ou de páginas não localizadas inválidos"),
    (lambda m: m.update(warnings=[1]), "avisos inválidos"),
    (lambda m: m["entries"][0].update(kind="outro"), "tipo ou procedência de entrada desconhecidos"),
    (lambda m: m["entries"][0].update(pages=["1"]), "páginas de entrada inválidas"),
    (lambda m: m["entries"][0].pop("source"), "entrada malformada"),
    (lambda m: m["entries"][0].update(start=-1), "posição de entrada inválida"),
    (lambda m: m["entries"][0].update(pages=[9]), "página fora de ordem ou do intervalo"),
    (lambda m: m["entries"][0].update(source="unknown"), "procedência e páginas incoerentes"),
    (lambda m: m["entries"][0].update(pages=[1, 3]), "páginas da entrada repetidas ou não consecutivas"),
    (lambda m: m["entries"][0].update(pages=[1, 1, 2, 3]), "páginas da entrada repetidas ou não consecutivas"),
    (lambda m: m["entries"].reverse(), "página sem marcador nem posição desconhecida registrada"),
    (lambda m: m["entries"][1].update(start=100, end=100), "entradas fora de ordem ou fora do texto"),
])
def test_check_page_map_rejects_invalid_maps_with_a_fixed_reason(mutate, reason):
    page_map = _page_map()
    mutate(page_map)
    assert schema.check_page_map(page_map) == reason


def test_check_page_map_accepts_valid_and_enforces_report_pages_and_text_length():
    assert schema.check_page_map(_page_map()) is None
    assert schema.check_page_map(_page_map(), report_pages=3) is None
    assert schema.check_page_map(_page_map(), report_pages=4) == "total de páginas diferente do relatório"
    assert schema.check_page_map(_page_map(), markdown_length=100) == "entradas fora de ordem ou fora do texto"
    assert schema.check_page_map("lixo") == "o mapa não é um objeto"
    assert schema.check_page_map(_page_map(page_count=2)) is not None  # entrada da página 3 fora do intervalo


def test_invalid_map_becomes_unavailable_with_a_reason_that_never_echoes_input():
    event = _result(_page_map(entries=[{"start": 0, "end": 5, "pages": [99999], "kind": "content",
                                        "source": "engine"}]))
    pm = event["page_map"]
    assert pm["status"] == "unavailable" and pm["entries"] == []
    assert pm["warnings"] == [schema.WARN_PAGE_MAP_INVALID.format(reason="página fora de ordem ou do intervalo")]
    assert "99999" not in pm["warnings"][0]


def test_page_count_must_match_the_report_in_the_event():
    event = _result(_page_map(page_count=2, entries=[
        {"start": 0, "end": 5, "pages": [1], "kind": "content", "source": "engine"}]))
    assert event["page_map"]["status"] == "unavailable"
    assert "diferente do relatório" in event["page_map"]["warnings"][0]


def test_unavailable_map_with_content_is_rejected_and_unavailable_empty_is_valid():
    assert schema.check_page_map(schema.unavailable_page_map(3, "aviso")) is None
    assert schema.check_page_map(_page_map(status="unavailable")) == "mapa indisponível com conteúdo"
