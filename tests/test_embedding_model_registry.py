"""Registro de integridade dos modelos de embeddings (feature document-index, FR-038, tarefa 3.4). Sem rede."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest

from artigo2md.embedding import model_registry as reg

ROOT = Path(__file__).resolve().parent.parent
CONTRACT = ROOT / "docs" / "specs" / "document-index" / "contracts" / "http-index.md"


def _contract_value(variable: str) -> str:
    match = re.search(rf"\| `{variable}` \| `([^`]+)` \|", CONTRACT.read_text(encoding="utf-8"))
    assert match, variable
    return match.group(1)


def test_registry_matches_models_and_revisions_of_the_http_contract() -> None:
    assert reg.EMBEDDING_MODEL.repo_id == _contract_value("ARTIGO2MD_EMBEDDING_MODEL")
    assert reg.EMBEDDING_MODEL.revision == _contract_value("ARTIGO2MD_EMBEDDING_REVISION")
    assert reg.RERANKER_MODEL.repo_id == _contract_value("ARTIGO2MD_RERANKER_MODEL")
    assert reg.RERANKER_MODEL.revision == _contract_value("ARTIGO2MD_RERANKER_REVISION")


@pytest.mark.parametrize("model", reg.MODELS, ids=lambda m: m.repo_id)
def test_registry_entries_have_well_formed_hashes_and_only_safetensors_weights(model: reg.RegisteredModel) -> None:
    assert re.fullmatch(r"[0-9a-f]{40}", model.revision)
    names = [f.name for f in model.files]
    assert len(names) == len(set(names))
    weights = [f for f in model.files if f.name.endswith(".safetensors")]
    assert [f.name for f in weights] == ["model.safetensors"]
    assert not [n for n in names if n.endswith((".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle"))]
    for entry in model.files:
        assert entry.size > 0
        # Exatamente um resumo por arquivo: sha256 (LFS) OU blob git (SHA-1, 40 hex), nunca os dois.
        assert (entry.sha256 is None) != (entry.git_blob_id is None), entry.name
        if entry.sha256 is not None:
            assert re.fullmatch(r"[0-9a-f]{64}", entry.sha256), entry.name
        else:
            assert re.fullmatch(r"[0-9a-f]{40}", entry.git_blob_id or ""), entry.name
    # Os pesos e o tokenizer têm sha256 (são LFS na origem).
    assert all(f.sha256 for f in model.files if f.name in {"model.safetensors", "tokenizer.json"})


def _tiny_model(tmp_path: Path) -> tuple[reg.RegisteredModel, Path]:
    weights = b"pesos-de-teste"
    config = b'{"a": 1}'
    blob = hashlib.sha1(f"blob {len(config)}\0".encode() + config).hexdigest()  # noqa: S324 - formato do git
    model = reg.RegisteredModel(
        repo_id="x/y",
        revision="0" * 40,
        files=(
            reg.RegisteredFile("model.safetensors", len(weights), sha256=hashlib.sha256(weights).hexdigest()),
            reg.RegisteredFile("config.json", len(config), git_blob_id=blob),
        ),
    )
    (tmp_path / "model.safetensors").write_bytes(weights)
    (tmp_path / "config.json").write_bytes(config)
    return model, tmp_path


def test_verify_accepts_intact_snapshot(tmp_path: Path) -> None:
    model, snap = _tiny_model(tmp_path)
    reg.verify_snapshot(model, snap)


def test_verify_refuses_tampered_weights_with_portuguese_message(tmp_path: Path) -> None:
    model, snap = _tiny_model(tmp_path)
    (snap / "model.safetensors").write_bytes(b"pesos-de-TESTE")  # mesmo tamanho, conteúdo diferente
    with pytest.raises(reg.ModelIntegrityError) as err:
        reg.verify_snapshot(model, snap)
    assert "adulterado ou corrompido" in str(err.value) and "--download-models" in str(err.value)


def test_verify_refuses_tampered_small_file_missing_file_and_other_weight_formats(tmp_path: Path) -> None:
    model, snap = _tiny_model(tmp_path)
    (snap / "config.json").write_bytes(b'{"a": 2}')
    with pytest.raises(reg.ModelIntegrityError, match="blob git diferente"):
        reg.verify_snapshot(model, snap)
    (snap / "config.json").unlink()
    with pytest.raises(reg.ModelIntegrityError, match="ausente"):
        reg.verify_snapshot(model, snap)
    (tmp_path / "ok").mkdir()
    model, snap2 = _tiny_model(tmp_path / "ok")
    (snap2 / "pytorch_model.bin").write_bytes(b"x")
    with pytest.raises(reg.ModelIntegrityError, match="Formato de pesos não aceito"):
        reg.verify_snapshot(model, snap2)


def test_verify_refuses_size_mismatch(tmp_path: Path) -> None:
    model, snap = _tiny_model(tmp_path)
    (snap / "model.safetensors").write_bytes(b"curto")
    with pytest.raises(reg.ModelIntegrityError, match="tamanho diferente"):
        reg.verify_snapshot(model, snap)


def test_registry_module_imports_only_the_standard_library() -> None:
    import subprocess
    import sys

    code = "import sys; import artigo2md.embedding.model_registry; " \
           "bad = [m for m in ('torch','sentence_transformers','transformers','pika','docling') if m in sys.modules]; " \
           "raise SystemExit(1 if bad else 0)"
    assert subprocess.run([sys.executable, "-I", "-c", code], check=False).returncode == 0
