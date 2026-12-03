"""FR-024 / SC-009: o pacote `artigo2md.llm` e o `httpx` não são importados pelos caminhos do conversor."""

from __future__ import annotations

import subprocess
import sys


def _modules_after(import_stmt: str) -> set[str]:
    code = (
        "import sys\n"
        f"{import_stmt}\n"
        "print('\\n'.join(sorted(m for m in sys.modules if m == 'httpx' or m.startswith('httpx.') "
        "or m == 'artigo2md.llm' or m.startswith('artigo2md.llm.'))))\n"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True).stdout
    return {line for line in out.splitlines() if line}


def test_cli_nao_importa_a_camada_llm_nem_httpx():
    assert _modules_after("import artigo2md.cli") == set()


def test_ramo_convert_serve_doctor_nao_importa_a_camada_llm():
    assert _modules_after("import artigo2md.cli, artigo2md.router, artigo2md.pdfscan, artigo2md.engines") == set()


def test_importar_o_pacote_llm_nao_puxa_httpx():
    found = _modules_after("import artigo2md.llm, artigo2md.llm.types, artigo2md.llm.errors")
    assert not any(m == "httpx" or m.startswith("httpx.") for m in found)
