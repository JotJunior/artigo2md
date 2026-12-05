"""Teste estático das dependências do extra `embeddings` (FR-039; tarefa 3.2 de `document-index`).

Roda sem Docker e sem rede: lê só `pyproject.toml`, `uv.lock` e o registro de licenças.
"""
from __future__ import annotations

from pathlib import Path

import pytest

tomllib = pytest.importorskip("tomllib")  # Python >= 3.11

ROOT = Path(__file__).resolve().parent.parent
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
LOCK = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
LICENSES = (ROOT / "stack" / "THIRD_PARTY_LICENSES.md").read_text(encoding="utf-8")
HEAD = "## Dependências Python do worker de embeddings (extra `embeddings`)"


def _names(requirements: list[str]) -> set[str]:
    out = set()
    for req in requirements:
        name = req.split(";")[0]
        for sep in ("[", "=", "<", ">", "~", "!", " "):
            name = name.split(sep)[0]
        out.add(name.strip().lower())
    return out


def _versions(name: str) -> set[str]:
    return {p["version"] for p in LOCK["package"] if p["name"] == name}


def test_embeddings_extra_declares_the_planned_requirements() -> None:
    extra = PYPROJECT["project"]["optional-dependencies"]["embeddings"]
    assert "sentence-transformers>=6.3,<7" in extra
    assert "transformers>=5.18" in extra
    assert "pika==1.5.0" in extra
    assert "psutil" in extra


def test_embeddings_extra_is_isolated_from_base_dependencies_and_api_group() -> None:
    base = _names(PYPROJECT["project"]["dependencies"])
    api = _names(PYPROJECT["dependency-groups"]["api"])
    for name in ("sentence-transformers", "scikit-learn", "joblib", "threadpoolctl", "narwhals", "cloudpickle"):
        assert name not in base, name
        assert name not in api, name
    assert "transformers" not in api


def test_lock_resolves_the_licensed_versions() -> None:
    assert _versions("sentence-transformers") == {"6.3.0"}
    assert _versions("scikit-learn") == {"1.7.2", "1.9.1"}  # 1.7.2 para Python 3.10, 1.9.1 para >= 3.11
    assert _versions("joblib") == {"1.6.0"}
    assert _versions("threadpoolctl") == {"3.8.0"}
    assert _versions("narwhals") == {"2.30.0"}
    assert _versions("cloudpickle") == {"3.1.3"}


def test_license_registry_has_an_embeddings_section_covering_every_new_package() -> None:
    parts = LICENSES.split(HEAD, 1)
    assert len(parts) == 2, "seção do extra `embeddings` ausente do registro de licenças"
    section = parts[1]
    for row in (
        "| sentence-transformers 6.3.0 |",
        "| scikit-learn 1.9.1 |",
        "| scikit-learn 1.7.2 (Python 3.10) |",
        "| joblib 1.6.0 |",
        "| threadpoolctl 3.8.0 |",
        "| narwhals 2.30.0 |",
        "| cloudpickle 3.1.3 |",
    ):
        assert row in section, row
    assert "GPL" not in section.split("\n## ", 1)[0].replace("sem GPL", "")
