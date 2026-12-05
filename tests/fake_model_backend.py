"""Carregadores de `Backend` falsos para os testes do filho de inferência (tarefa 6.5 de `document-index`).

São importados PELO FILHO `spawn` (`ChildConfig.loader = "fake_model_backend:<função>"`); nenhum baixa modelo nem
importa torch/`sentence_transformers`. Cada função é um cenário: o carregamento comum, a sonda de ambiente, a recusa de
inicialização e os defeitos de inferência (dimensão errada, exceção com texto sensível, queda, lentidão, NaN).
"""
from __future__ import annotations

import json
import os
import sys
import time

from fake_embedder import FakeEmbedder

from artigo2md.embedding.model_process import HEAVY_MODULES, StartupRefused


class FakeBackend:
    def __init__(self, dimension: int, device: str = "fake") -> None:
        self.device = device
        self.embedder = FakeEmbedder(dimension=dimension)

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self.embedder.vector(text) for text in texts]

    def rerank(self, query: str, passages: list[str]) -> list[float]:
        return [self.embedder.score(query, passage) for passage in passages]


def load_fake(config, log):
    log("carregador falso em uso")
    return FakeBackend(config.dimension)


def load_env_probe(config, log):
    """O `device` devolve o ambiente que o filho enxergava quando o carregador foi chamado."""
    seen = {name: os.environ.get(name) for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE",
                                                    "HF_HUB_DISABLE_TELEMETRY", "HF_ENDPOINT")}
    seen["heavy_modules"] = sorted(m for m in HEAVY_MODULES if m in sys.modules)
    return FakeBackend(config.dimension, device=json.dumps(seen))


def load_refused(config, log):
    raise StartupRefused("model_unavailable", "Pesos ausentes (cenário de teste).")


def load_broken(config, log):
    raise RuntimeError("texto interno do carregador que não deve vazar")


class _Wrong(FakeBackend):
    def embed(self, texts):
        return [[0.5] * 512 for _ in texts]


def load_wrong_dimension(config, log):
    return _Wrong(config.dimension)


class _Exploding(FakeBackend):
    def embed(self, texts):
        raise RuntimeError(f"falhou com o trecho: {texts[0]}")

    def rerank(self, query, passages):
        raise RuntimeError(f"falhou com a consulta: {query}")


def load_exploding(config, log):
    return _Exploding(config.dimension)


class _Crashing(FakeBackend):
    def embed(self, texts):
        if "morra" in texts:
            os._exit(9)
        return super().embed(texts)


def load_crashing(config, log):
    return _Crashing(config.dimension)


class _Slow(FakeBackend):
    def embed(self, texts):
        if "lento" in texts:
            time.sleep(30)
        return super().embed(texts)


def load_slow(config, log):
    return _Slow(config.dimension)


class _NotFinite(FakeBackend):
    def embed(self, texts):
        vectors = super().embed(texts)
        vectors[0][0] = float("nan")
        return vectors


def load_not_finite(config, log):
    return _NotFinite(config.dimension)
