"""Gera os PDFs de entrada do teste ponta a ponta do desktop (`desktop/src-tauri/tests/e2e_flow.rs`).

Uso: `uv run --no-sync --project <repo> python tests/make_e2e_pdfs.py <pasta>`

Gera `VALID_PDF_COUNT` PDFs válidos e 1 arquivo inválido de propósito (`INVALID_FILE_NAME`), todos
localmente, sem rede e sem documentos reais. Imprime um caminho por linha. Com 2 workers, observar
jobs em paralelo exige mais de 2 PDFs válidos (feature desktop-release, tarefa 1.4); se os PDFs
forem curtos demais para se sobrepor no tempo, a contingência é aumentar o conteúdo gerado.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import NamedTuple

from conftest import _article

# Constante única: quantos PDFs válidos o teste ponta a ponta processa (maior que E2E_WORKERS).
VALID_PDF_COUNT = 4
# Workers do pool do teste ponta a ponta (fonte: research R13, decisão 6).
E2E_WORKERS = 2
INVALID_FILE_NAME = "invalido.pdf"


class GeneratedPdfs(NamedTuple):
    valid: list[Path]
    invalid: Path


def generate(out_dir: Path) -> GeneratedPdfs:
    out_dir.mkdir(parents=True, exist_ok=True)
    valid = [_article(out_dir / f"artigo-{i:02d}.pdf") for i in range(1, VALID_PDF_COUNT + 1)]
    invalid = out_dir / INVALID_FILE_NAME
    invalid.write_bytes(b"isto nao e pdf")
    return GeneratedPdfs(valid=valid, invalid=invalid)


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print("Uso: make_e2e_pdfs.py <pasta de saída>", file=sys.stderr)
        return 2
    result = generate(Path(argv[1]))
    for path in [*result.valid, result.invalid]:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
