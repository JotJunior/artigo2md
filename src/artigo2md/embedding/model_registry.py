"""Registro versionado da integridade dos arquivos dos dois modelos (FR-038, tarefa 3.4 de `document-index`).

Só biblioteca padrão. Cada arquivo traz o tamanho e UM resumo, conforme o que a API do Hugging Face informa com
`?blobs=true` na revisão fixada (research.md, Decision 7):

- arquivos LFS (pesos `model.safetensors` e `tokenizer.json`): campo `lfs.sha256` da resposta, em `sha256`;
- demais arquivos pequenos: a resposta só traz `blobId`, o identificador de blob do git (SHA-1 de
  `b"blob <tamanho>\\0" + conteúdo`), registrado em `git_blob_id`. NÃO é sha256 e não é apresentado como tal.

Nenhum valor aqui é presumido: todos vieram da resposta real lida em 2026-12-04 (onda-009).
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

# Pesos só em `safetensors`: outro formato de pesos faz o worker recusar iniciar.
WEIGHTS_SUFFIX = ".safetensors"


class ModelIntegrityError(Exception):
    """Arquivo ausente, de tamanho diferente ou com resumo diferente do registrado."""


@dataclass(frozen=True)
class RegisteredFile:
    name: str
    size: int
    sha256: str | None = None  # só para arquivos LFS (`lfs.sha256` da API)
    git_blob_id: str | None = None  # só para arquivos fora do LFS (`blobId` da API)


@dataclass(frozen=True)
class RegisteredModel:
    repo_id: str
    revision: str
    files: tuple[RegisteredFile, ...]


EMBEDDING_MODEL = RegisteredModel(
    repo_id="Alibaba-NLP/gte-multilingual-base",
    revision="6dde5e2ebcac02a5459a3cf310346901fa1dc8ff",
    files=(
        RegisteredFile("1_Pooling/config.json", 190, git_blob_id="da5bfd57e34ca45582e4bdbaa3e6deb9efffa08d"),
        RegisteredFile("config.json", 713, git_blob_id="4f3172fa5985f67081d1d48d38f2ea7708c3ab73"),
        RegisteredFile(
            "model.safetensors",
            610753338,
            sha256="f5a35a10faa54da7717870af1517c9b41e9bd8e3880bc5a8e9363d4c3c63e9b0",
        ),
        RegisteredFile("modules.json", 349, git_blob_id="952a9b81c0bfd99800fabf352f69c7ccd46c5e43"),
        RegisteredFile("sentence_bert_config.json", 55, git_blob_id="b3030f4edaca7791ed3d3bfd6dd41bb25b54718c"),
        RegisteredFile("special_tokens_map.json", 964, git_blob_id="b1879d702821e753ffe4245048eee415d54a9385"),
        RegisteredFile(
            "tokenizer.json",
            17082756,
            sha256="f59925fcb90c92b894cb93e51bb9b4a6105c5c249fe54ce1c704420ac39b81af",
        ),
        RegisteredFile("tokenizer_config.json", 1149, git_blob_id="9b34bdaff958c3af7ffd359f71ee05fe7651e3fa"),
    ),
)

RERANKER_MODEL = RegisteredModel(
    repo_id="Alibaba-NLP/gte-multilingual-reranker-base",
    revision="9ba3cad4568fc0c9299265c963d1eb11df23840d",
    files=(
        RegisteredFile("config.json", 759, git_blob_id="8445222284f964bad2f06ea2028697cb824e62c4"),
        RegisteredFile(
            "model.safetensors",
            611934706,
            sha256="10ebaa49322dd7e01a13a91c49810939e3f91f231aceaa47fdf0cab3083954f6",
        ),
        RegisteredFile("special_tokens_map.json", 964, git_blob_id="b1879d702821e753ffe4245048eee415d54a9385"),
        RegisteredFile(
            "tokenizer.json",
            17083021,
            sha256="d6f76fe13d42f80dcee0cb86a1aeb5f14f8909bb8a8782f7a4a4ad76697ef164",
        ),
        RegisteredFile("tokenizer_config.json", 1340, git_blob_id="ddf5350d3f7b2c0bf20ee2b10e3349dd6d8291bd"),
    ),
)

MODELS: tuple[RegisteredModel, ...] = (EMBEDDING_MODEL, RERANKER_MODEL)

_CHUNK = 1024 * 1024


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def _git_blob_id(path: Path, size: int) -> str:
    digest = hashlib.sha1(f"blob {size}\0".encode("ascii"), usedforsecurity=False)  # noqa: S324 - formato do git
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(_CHUNK), b""):
            digest.update(block)
    return digest.hexdigest()


def iter_problems(model: RegisteredModel, snapshot_dir: Path) -> Iterator[str]:
    """Rende uma mensagem em português por problema encontrado na pasta do snapshot do modelo."""
    for entry in model.files:
        path = snapshot_dir / entry.name
        if not path.is_file():
            yield f"Arquivo do modelo ausente: {entry.name}."
            continue
        if path.stat().st_size != entry.size:
            yield f"Arquivo do modelo com tamanho diferente do registrado: {entry.name}."
            continue
        if entry.sha256 is not None:
            if _sha256_file(path) != entry.sha256:
                yield f"Arquivo do modelo adulterado ou corrompido (sha256 diferente): {entry.name}."
        elif entry.git_blob_id is not None:
            if _git_blob_id(path, entry.size) != entry.git_blob_id:
                yield f"Arquivo do modelo adulterado ou corrompido (blob git diferente): {entry.name}."
    # Qualquer arquivo de pesos fora do formato aceito recusa o modelo.
    for found in snapshot_dir.rglob("*"):
        if found.is_file() and found.suffix in {".bin", ".pt", ".pth", ".ckpt", ".pkl", ".pickle"}:
            yield f"Formato de pesos não aceito (só {WEIGHTS_SUFFIX}): {found.name}."


def verify_snapshot(model: RegisteredModel, snapshot_dir: Path) -> None:
    """Confere os arquivos do modelo; levanta `ModelIntegrityError` com a mensagem do primeiro problema.

    O worker (tarefa 6.5) chama esta função antes de carregar os modelos e recusa iniciar se ela levantar.
    """
    for problem in iter_problems(model, Path(snapshot_dir)):
        raise ModelIntegrityError(f"{problem} Baixe os modelos de novo com `artigo2md embed-worker --download-models`.")
