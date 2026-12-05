"""Normalização de texto da busca (feature document-index, tarefa 5.1; FR-018, FR-019, Decision 6). Sem banco."""
from __future__ import annotations

import subprocess
import sys
import unicodedata

import pytest

from artigo2md.indexing.normalize import normalize_text


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("Ação", "acao"), ("AÇÃO", "acao"), ("acao", "acao"), ("café", "cafe"), ("Crème Brûlée", "creme brulee"),
        ("Müller", "muller"), ("naïve", "naive"), ("Straße", "strasse"), ("ﬁnal", "final"),
        ("São Paulo — rede neural", "sao paulo — rede neural"), ("Neural Networks", "neural networks"),
        ("deep-learning", "deep-learning"), ("ISO-27001", "iso-27001"), ("SQL", "sql"), ("p<0,05", "p<0,05"),
        ("", ""), ("   ", "   "),
    ],
)
def test_accents_case_and_compatibility_forms_are_folded(raw, expected):
    assert normalize_text(raw) == expected


def test_forms_with_and_without_accent_and_case_normalize_to_the_same_term():
    for variants in (("Ação", "acao", "AÇÃO", "A̧ÇÃO"), ("É", "e", "E", "é"), ("İstanbul", "istanbul")):
        assert len({normalize_text(v) for v in variants}) == 1


def test_composed_and_decomposed_inputs_give_the_same_result():
    assert normalize_text(unicodedata.normalize("NFC", "ação")) == normalize_text(unicodedata.normalize("NFD", "ação"))


def test_acronyms_numbers_and_hyphenated_terms_stay_usable_as_exact_terms():
    assert normalize_text("ISO-27001 e HbA1c, 3,14 e 2026-12-04") == "iso-27001 e hba1c, 3,14 e 2026-12-04"
    assert normalize_text("T-cell") == "t-cell"


def test_quotes_slashes_and_database_commands_are_kept_as_plain_text():
    hostile = '\'; DROP TABLE chunks; -- \\ "frase" <-> & | !'
    assert normalize_text(hostile) == hostile.casefold()  # nada é removido nem interpretado
    assert "DROP" not in normalize_text(hostile)  # só a caixa muda


def test_symmetry_chunk_and_query_normalized_by_the_same_function_give_the_same_term():
    chunk = "O Modelo de Redes Neurais Profundas, ISO-27001 e Ação"
    query = "REDES neurais PROFUNDAS iso-27001 ACAO"
    chunk_terms = {word.strip(",.;") for word in normalize_text(chunk).split()}
    query_terms = {normalize_text(word) for word in query.split()}
    assert query_terms == {"redes", "neurais", "profundas", "iso-27001", "acao"}
    assert query_terms <= chunk_terms  # a consulta com outra caixa e sem acento acha os mesmos termos do trecho
    assert normalize_text(query) == normalize_text(normalize_text(query))


@pytest.mark.parametrize("text", ["Ação", "İSTANBUL", "ǅ", "ﬃ", "Å", "é̂", "İ̇", "x" * 50, "日本語", "🙂 ok"])
def test_normalization_is_idempotent_and_leaves_no_combining_marks(text):
    once = normalize_text(text)
    assert normalize_text(once) == once
    assert not any(unicodedata.combining(ch) for ch in once)


def test_non_text_input_is_a_programming_error():
    for bad in (None, 5, b"abc"):
        with pytest.raises(TypeError):
            normalize_text(bad)  # type: ignore[arg-type]


# --- Isolamento de import (convenção da feature) ------------------------------------------------------------


def _loaded(import_stmt: str, prefixes: tuple[str, ...]) -> set[str]:
    code = (
        "import sys\n"
        f"{import_stmt}\n"
        f"print('\\n'.join(sorted(m for m in sys.modules if m.split('.')[0] in {prefixes!r} "
        "or m == 'artigo2md.indexing' or m.startswith('artigo2md.indexing.'))))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    return {line for line in out.splitlines() if line}


def test_the_indexing_package_loads_only_the_standard_library():
    heavy = ("asyncpg", "httpx", "torch", "sentence_transformers", "transformers", "pika", "numpy", "docling")
    modules = ("normalize", "chunker", "vectors", "fusion", "guard")
    found = _loaded("import artigo2md.indexing, " + ", ".join(f"artigo2md.indexing.{m}" for m in modules), heavy)
    assert found == {"artigo2md.indexing"} | {f"artigo2md.indexing.{m}" for m in modules}


def test_the_conversion_paths_never_import_the_indexing_package():
    found = _loaded("import artigo2md.cli, artigo2md.router, artigo2md.pdfscan, artigo2md.engines, artigo2md.web", ())
    assert found == set()
