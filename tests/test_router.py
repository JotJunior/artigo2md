"""Testes do roteador (`artigo2md.router`): motor pedido e ausente, nota, falhas, OCR e progresso."""
import sys

import pytest

from artigo2md import engines, pagemap, router
from artigo2md.pdfscan import Analysis

MINERU_INSTALL = 'uv tool install "mineru[core]>=3.4,<4" --with six'


@pytest.fixture
def make_engine_missing(monkeypatch):
    """Simula a ausência de um motor, do jeito que cada adaptador a percebe."""

    def _missing(name: str) -> None:
        if name == "pymupdf":
            monkeypatch.setitem(sys.modules, "pymupdf4llm", None)
        elif name == "markitdown":
            monkeypatch.setitem(sys.modules, "markitdown", None)
        elif name == "docling":
            monkeypatch.setattr(engines, "_docling_cache", {})
            monkeypatch.setitem(sys.modules, "docling.datamodel.base_models", None)
            monkeypatch.setitem(sys.modules, "docling.datamodel.pipeline_options", None)
            monkeypatch.setitem(sys.modules, "docling.document_converter", None)
        elif name == "mineru":
            monkeypatch.delenv("ARTIGO2MD_MINERU", raising=False)
            monkeypatch.setattr(engines, "_mineru_cache", {})
            monkeypatch.setattr(engines.shutil, "which", lambda _name: None)
        else:
            raise ValueError(name)

    return _missing


@pytest.fixture
def engine_calls(monkeypatch):
    """Registra quais motores o roteador tentou, sem mudar o que eles fazem."""
    calls: list[str] = []
    real_run = router._run

    def _spy(name, path, analysis):
        calls.append(name)
        return real_run(name, path, analysis)

    monkeypatch.setattr(router, "_run", _spy)
    return calls


# ── motor pedido e ausente (FR-017) ──────────────────────────────────────────
@pytest.mark.parametrize(
    "engine, hint",
    [
        ("pymupdf", "uv sync --extra pymupdf"),
        ("mineru", MINERU_INSTALL),
        ("docling", "uv sync"),
        ("markitdown", "uv sync"),
    ],
)
def test_requested_engine_missing_fails_with_install_hint(
    engine, hint, article_pdf, make_engine_missing, engine_calls
):
    make_engine_missing(engine)

    with pytest.raises(RuntimeError) as info:
        router.convert(article_pdf, engine=engine)

    message = str(info.value)
    assert message.startswith("Nenhum motor conseguiu converter artigo.pdf.")
    assert "não está instalado" in message or "não instalado" in message
    assert hint in message
    assert engine_calls == [engine]  # o roteador não troca para outro motor


def test_auto_mode_skips_missing_required_engine(article_pdf, make_engine_missing, monkeypatch):
    monkeypatch.setattr(engines, "mineru_available", lambda: False)
    monkeypatch.setattr(engines, "pymupdf_available", lambda: False)
    make_engine_missing("docling")

    result = router.convert(article_pdf)

    assert result.engine == "markitdown"
    assert "Docling não está instalado" in result.attempts[0].error


# ── nota de qualidade (FR-007, FR-008, FR-009) ───────────────────────────────
def test_evaluate_penalizes_short_markdown():
    analysis = Analysis(pages=2, text_pages=2)
    quality = router.evaluate(analysis, engines.EngineOutput("x", "a" * 50, tables=0))

    assert quality.score == 65.0
    assert quality.chars_per_page == 25.0
    assert quality.issues == ["Markdown muito curto para a quantidade de páginas."]
    assert quality.accepted  # 65 ainda é aceito


def test_evaluate_penalizes_output_with_less_than_half_of_native_text():
    analysis = Analysis(pages=1, text_pages=1, total_chars=1000)
    quality = router.evaluate(analysis, engines.EngineOutput("x", "a" * 400, tables=0))

    assert quality.score == 80.0
    assert quality.issues == ["Saída tem menos da metade do texto nativo do PDF."]
    assert quality.accepted


def test_evaluate_combines_penalties_against_the_acceptance_score():
    short_and_incomplete = router.evaluate(
        Analysis(pages=2, text_pages=2, total_chars=1000), engines.EngineOutput("x", "a" * 50, tables=0)
    )
    everything_wrong = router.evaluate(
        Analysis(pages=2, text_pages=2, total_chars=1000, table_hints=1),
        engines.EngineOutput("x", "a" * 50, tables=0),
    )

    assert short_and_incomplete.score == 45.0 and not short_and_incomplete.accepted
    assert everything_wrong.score == 0.0 and not everything_wrong.accepted
    assert len(everything_wrong.issues) == 3


# ── falhas do roteador (FR-012, FR-013) ──────────────────────────────────────
def test_convert_rejects_engine_outside_the_list_before_inspecting(tmp_path, monkeypatch):
    def fail_if_called(_path):
        raise AssertionError("a inspeção não deveria ter sido chamada")

    monkeypatch.setattr(router, "analyze", fail_if_called)

    with pytest.raises(ValueError) as info:
        router.convert(tmp_path / "nao-existe.pdf", engine="nada")

    assert str(info.value) == "Motor inválido: nada. Opções: auto, docling, pymupdf, mineru, markitdown"


def test_convert_fails_with_every_engine_error_when_none_produces_output(article_pdf, monkeypatch):
    monkeypatch.setattr(engines, "mineru_available", lambda: False)
    monkeypatch.setattr(engines, "pymupdf_available", lambda: True)

    def always_fails(name, _path, _analysis):
        raise RuntimeError(f"{name} quebrou")

    monkeypatch.setattr(router, "_run", always_fails)

    with pytest.raises(RuntimeError) as info:
        router.convert(article_pdf)

    assert str(info.value) == (
        "Nenhum motor conseguiu converter artigo.pdf. "
        "docling: docling quebrou; pymupdf: pymupdf quebrou; markitdown: markitdown quebrou"
    )


# ── OCR e avisos de progresso (FR-014, FR-015) ───────────────────────────────
@pytest.fixture
def fake_docling(monkeypatch):
    """Troca o adaptador do Docling por um que registra o OCR pedido."""
    state = {"ocr": [], "tables": 1}

    def _run_docling(_path, ocr=False):
        state["ocr"].append(ocr)
        return engines.EngineOutput("docling", "texto " * 400, tables=state["tables"])

    monkeypatch.setattr(engines, "run_docling", _run_docling)
    monkeypatch.setattr(engines, "mineru_available", lambda: False)
    monkeypatch.setattr(engines, "pymupdf_available", lambda: False)
    return state


def test_docling_gets_ocr_only_for_scanned_pages(fake_docling, blank_pdf, article_pdf):
    router.convert(blank_pdf)
    router.convert(article_pdf)

    assert fake_docling["ocr"] == [True, False]


def test_convert_reports_progress(fake_docling, article_pdf):
    messages: list[str] = []

    router.convert(article_pdf, progress=messages.append)

    assert messages == ["Inspecionando o PDF", "Convertendo com docling"]


def test_convert_reports_rejected_result_before_trying_the_next_engine(fake_docling, article_pdf):
    fake_docling["tables"] = 0  # o artigo cita tabela; sem tabela estruturada a nota não é aceita
    messages: list[str] = []

    result = router.convert(article_pdf, progress=messages.append)

    assert messages == [
        "Inspecionando o PDF",
        "Convertendo com docling",
        "docling não passou na avaliação (55/100); tentando outro motor",
        "Convertendo com markitdown",
    ]
    assert [attempt.engine for attempt in result.attempts] == ["docling", "markitdown"]


# ── Markdown vazio é falha (sessão manual de 2026-11-30) ─────────────────────
# Um PDF escaneado terminou "convertido" com nota 65 e um Markdown de 0 bytes.
EMPTY_DETAIL = "não devolveu nenhum texto"


@pytest.fixture
def scripted_engines(monkeypatch):
    """Troca os motores por saídas fixas: {motor: Markdown devolvido, ou exceção a levantar}."""
    calls: list[str] = []

    def _script(outputs: dict, mineru: bool = False) -> list[str]:
        def _run(name, _path, _analysis):
            calls.append(name)
            output = outputs[name]
            if isinstance(output, Exception):
                raise output
            return engines.EngineOutput(name, output, tables=0)

        monkeypatch.setattr(engines, "mineru_available", lambda: mineru)
        monkeypatch.setattr(engines, "pymupdf_available", lambda: False)
        monkeypatch.setattr(router, "_run", _run)
        return calls

    return _script


@pytest.mark.parametrize("markdown", ["", " \n\t\n  "])
def test_evaluate_rejects_empty_or_whitespace_only_markdown(markdown):
    scanned = Analysis(pages=1, scanned_pages=1)  # sem texto nativo nem indício de tabela: só a regra da densidade
    quality = router.evaluate(scanned, engines.EngineOutput("docling+ocr+cpu", markdown, tables=0))

    assert not quality.accepted
    assert quality.score == 0.0
    assert quality.issues == [
        "O motor não devolveu nenhum texto.",
        "Markdown muito curto para a quantidade de páginas.",
    ]


def test_evaluate_still_accepts_short_markdown_that_has_text():
    scanned = Analysis(pages=1, scanned_pages=1)
    quality = router.evaluate(scanned, engines.EngineOutput("docling+ocr+cpu", "a", tables=0))

    assert quality.score == 65.0 and quality.accepted  # igual a antes: curto, mas com texto
    assert quality.issues == ["Markdown muito curto para a quantidade de páginas."]


def test_convert_still_returns_short_markdown_that_has_text(scripted_engines, blank_pdf):
    calls = scripted_engines({"docling": "Resumo."})

    result = router.convert(blank_pdf)

    assert pagemap.strip_markers(result.markdown) == "Resumo." and result.engine == "docling"
    assert calls == ["docling"]
    assert result.attempts[0].quality.score == 65.0 and result.attempts[0].quality.accepted


@pytest.mark.parametrize("markdown", ["", "\n \n"])
def test_convert_tries_the_next_engine_after_an_empty_output(scripted_engines, blank_pdf, markdown):
    # PDF escaneado com o MinerU disponível: o plano é Docling e depois MinerU.
    calls = scripted_engines({"docling": markdown, "mineru": "texto " * 400}, mineru=True)
    messages: list[str] = []

    result = router.convert(blank_pdf, progress=messages.append)

    assert calls == ["docling", "mineru"]
    assert result.engine == "mineru" and pagemap.strip_markers(result.markdown) == "texto " * 400
    empty = result.attempts[0]
    assert empty.engine == "docling" and empty.error is None
    assert empty.quality.score == 0.0 and not empty.quality.accepted
    assert "docling não passou na avaliação (0/100); tentando outro motor" in messages


@pytest.mark.parametrize("order", ["empty_first", "empty_last"])
def test_empty_output_never_beats_one_with_text_even_at_the_same_score(scripted_engines, article_pdf, order):
    # No artigo, um texto curto e sem tabela perde 45 + 35 + 20 e fica com 0, a mesma nota da saída vazia.
    weak = "a" * 50
    empty_engine, weak_engine = ("docling", "markitdown") if order == "empty_first" else ("markitdown", "docling")
    calls = scripted_engines({empty_engine: "", weak_engine: weak})

    result = router.convert(article_pdf)

    assert calls == ["docling", "markitdown"]
    assert [attempt.quality.score for attempt in result.attempts] == [0.0, 0.0]
    assert result.engine == weak_engine and pagemap.strip_markers(result.markdown) == weak


def test_convert_fails_when_every_engine_returns_empty_markdown(scripted_engines, article_pdf):
    calls = scripted_engines({"docling": "", "markitdown": "  \n"})

    with pytest.raises(RuntimeError) as info:
        router.convert(article_pdf)

    assert calls == ["docling", "markitdown"]
    assert str(info.value) == (
        "Nenhum motor conseguiu converter artigo.pdf. "
        f"docling: {EMPTY_DETAIL}; markitdown: {EMPTY_DETAIL}"
    )


def test_convert_failure_lists_engine_errors_next_to_empty_outputs(scripted_engines, article_pdf):
    scripted_engines({"docling": RuntimeError("docling quebrou"), "markitdown": ""})

    with pytest.raises(RuntimeError) as info:
        router.convert(article_pdf)

    assert str(info.value) == (
        f"Nenhum motor conseguiu converter artigo.pdf. docling: docling quebrou; markitdown: {EMPTY_DETAIL}"
    )


def test_scanned_pdf_with_empty_ocr_output_fails_instead_of_succeeding(monkeypatch, blank_pdf):
    """O caso da sessão manual: Docling com OCR devolveu 0 bytes num PDF escaneado e a nota foi 65."""
    monkeypatch.setattr(engines, "mineru_available", lambda: False)
    monkeypatch.setattr(engines, "run_docling", lambda _path, ocr=False: engines.EngineOutput("docling+ocr+cpu", ""))

    with pytest.raises(RuntimeError) as info:
        router.convert(blank_pdf)

    assert str(info.value) == f"Nenhum motor conseguiu converter branco.pdf. docling+ocr+cpu: {EMPTY_DETAIL}"


# ── page-provenance: marcadores e mapa no roteador (FR-007, SC-003) ──────────
def test_report_never_carries_the_page_map(scripted_engines, blank_pdf):
    scripted_engines({"docling": "Resumo."})
    result = router.convert(blank_pdf)

    assert result.page_map is not None and result.page_map["format_version"] == 1
    assert "page_map" not in result.report() and "markdown" not in result.report()


def test_quality_and_attempts_are_the_same_with_and_without_markers(scripted_engines, article_pdf, monkeypatch):
    scripted_engines({"docling": "texto longo " * 300})
    with_markers = router.convert(article_pdf)

    def no_annotation(path, analysis, best):
        return pagemap.Annotated(best.markdown, pagemap.unavailable(analysis.pages))

    monkeypatch.setattr(pagemap, "annotate", no_annotation)
    scripted_engines({"docling": "texto longo " * 300})
    without_markers = router.convert(article_pdf)

    assert with_markers.engine == without_markers.engine
    a, b = with_markers.report(), without_markers.report()
    for report in (a, b):
        for attempt in report["attempts"]:
            attempt.pop("seconds")
    assert a == b


def test_markdown_outside_markers_is_the_engine_markdown(scripted_engines, article_pdf):
    scripted_engines({"docling": "texto longo " * 300})
    result = router.convert(article_pdf)
    assert pagemap.strip_markers(result.markdown) == "texto longo " * 300


def test_page_map_belongs_to_the_engine_that_was_kept(scripted_engines, article_pdf, monkeypatch):
    seen = []
    real = pagemap.annotate

    def spy(path, analysis, best):
        seen.append(best.engine)
        return real(path, analysis, best)

    monkeypatch.setattr(pagemap, "annotate", spy)
    scripted_engines({"docling": "", "markitdown": "texto longo " * 300})
    result = router.convert(article_pdf)

    assert seen == ["markitdown"] and result.engine == "markitdown"


def test_annotation_failure_does_not_fail_the_conversion(scripted_engines, article_pdf, monkeypatch):
    monkeypatch.setattr(pagemap, "_annotate", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    scripted_engines({"docling": "texto longo " * 300})
    result = router.convert(article_pdf)

    assert result.markdown == "texto longo " * 300  # sem marcadores
    assert result.page_map["status"] == "unavailable"
