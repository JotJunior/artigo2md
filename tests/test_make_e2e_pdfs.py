"""Gerador de PDFs do teste ponta a ponta do desktop (feature desktop-release, tarefa 5.1)."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pypdfium2 as pdfium

import make_e2e_pdfs

REPO = Path(__file__).resolve().parent.parent


def test_generates_valid_pdfs_and_one_invalid_file(tmp_path):
    result = make_e2e_pdfs.generate(tmp_path / "pdfs")

    assert len(result.valid) == make_e2e_pdfs.VALID_PDF_COUNT
    for path in result.valid:
        assert path.suffix == ".pdf"
        assert len(pdfium.PdfDocument(str(path))) >= 1  # abre de verdade
    assert result.invalid.name == make_e2e_pdfs.INVALID_FILE_NAME
    assert result.invalid.exists()
    try:
        pdfium.PdfDocument(str(result.invalid))
    except pdfium.PdfiumError:
        pass
    else:
        raise AssertionError("o arquivo inválido de propósito abriu como PDF")


def test_valid_count_exceeds_the_worker_count_of_the_e2e_test():
    # Com 2 workers, observar jobs em paralelo exige mais de 2 PDFs válidos (tarefa 1.4).
    assert make_e2e_pdfs.VALID_PDF_COUNT >= 3
    assert make_e2e_pdfs.VALID_PDF_COUNT > make_e2e_pdfs.E2E_WORKERS


def test_valid_pdfs_have_distinct_names(tmp_path):
    result = make_e2e_pdfs.generate(tmp_path)

    names = [p.name for p in result.valid] + [result.invalid.name]
    assert len(names) == len(set(names))


def test_script_prints_one_path_per_line(tmp_path):
    out_dir = tmp_path / "saida"

    proc = subprocess.run(
        [sys.executable, str(REPO / "tests" / "make_e2e_pdfs.py"), str(out_dir)],
        capture_output=True, text=True, check=False, cwd=REPO,
    )

    assert proc.returncode == 0, proc.stderr
    printed = [Path(line) for line in proc.stdout.splitlines() if line.strip()]
    assert len(printed) == make_e2e_pdfs.VALID_PDF_COUNT + 1
    assert all(p.exists() for p in printed)
    assert {p.parent for p in printed} == {out_dir}
