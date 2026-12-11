"""O programa fixo do app desktop que lê o registro de integridade dos modelos de indexação (desktop-index 4.1).

Executa o MESMO arquivo que o app embute (`include_str!`) com `python -I` e compara a saída com `MODELS`. Se um atributo
do registro for renomeado, quebra esta suíte, e não o app.
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from artigo2md.embedding.model_registry import MODELS

PROBE = Path(__file__).resolve().parents[1] / "desktop" / "src-tauri" / "src" / "stack" / "embed_registry_probe.py"


def _run(source: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-I", "-c", source], capture_output=True, text=True, timeout=30, check=False
    )


def test_probe_output_matches_models() -> None:
    result = _run(PROBE.read_text(encoding="utf-8"))
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    assert len(lines) == 1
    data = json.loads(lines[0])
    assert set(data) == {"models", "total_bytes"}
    assert [m["repo_id"] for m in data["models"]] == [m.repo_id for m in MODELS]
    assert [m["revision"] for m in data["models"]] == [m.revision for m in MODELS]
    expected = [sum(f.size for f in m.files) for m in MODELS]
    assert [m["bytes"] for m in data["models"]] == expected
    assert all(set(m) == {"repo_id", "revision", "bytes"} for m in data["models"])
    assert data["total_bytes"] == sum(expected)


def test_probe_fails_when_a_registry_attribute_is_renamed() -> None:
    broken = PROBE.read_text(encoding="utf-8").replace("model.files", "model.arquivos")
    result = _run(broken)
    assert result.returncode != 0
    assert "arquivos" in result.stderr


def test_probe_uses_only_the_registry_and_the_standard_library() -> None:
    source = PROBE.read_text(encoding="utf-8")
    imports = [line.strip() for line in source.splitlines() if line.startswith(("import ", "from "))]
    assert imports == ["import json", "from artigo2md.embedding.model_registry import MODELS"]
