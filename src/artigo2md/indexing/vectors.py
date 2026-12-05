"""Conversão de vetores de embedding (plan.md §Convenções de Borda; contracts/queue-index.md; FR-008).

Três formas, todas só com a biblioteca padrão:

- no broker: base64 de `dimension` floats IEEE-754 de 32 bits little-endian (`decode_vector`/`encode_vector`);
- em Python: lista de `float`;
- no SQL: o texto `[x,y,...]` que o cast `::vector` do pgvector aceita (`vector_text`).

`vector_text` repete, de propósito, o formato de `store.repository.vector_text` (o pacote `indexing` não pode
importar o store); `tests/test_index_vectors.py` prova que as duas funções produzem o mesmo texto e recusam as
mesmas entradas.

Todo vetor é recusado se a dimensão for diferente da esperada ou se algum valor não for finito (NaN, infinito),
como exige o contrato. As mensagens são fixas, em português, e nunca ecoam o conteúdo recebido.
"""
from __future__ import annotations

import base64
import binascii
import math
import struct
from collections.abc import Sequence

# `chunks.embedding vector(768)`: outra dimensão exige migração nova (data-model.md). O valor é repetido aqui
# porque `indexing` não importa o store; o teste de paridade garante que os dois coincidem.
EMBEDDING_DIMENSION = 768


class VectorError(ValueError):
    """Vetor recusado: dimensão, tamanho, base64 ou valor inválido."""


def _check_dimension(dimension: object) -> int:
    if isinstance(dimension, bool) or not isinstance(dimension, int) or dimension < 1:
        raise ValueError("A dimensão do vetor precisa ser um inteiro positivo.")
    return dimension


def _encoded_length(dimension: int) -> int:
    """Tamanho do base64 canônico (com preenchimento) de `dimension × 4` bytes."""
    return 4 * ((dimension * 4 + 2) // 3)


def _check_values(values: object, dimension: int, label: str) -> None:
    if isinstance(values, (str, bytes, bytearray)) or not isinstance(values, Sequence):
        raise VectorError(f"O vetor {label} precisa ser uma sequência de números.")
    if len(values) != dimension:
        raise VectorError(f"O vetor {label} precisa ter {dimension} dimensões.")
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise VectorError(f"O vetor {label} só aceita números finitos.")


def decode_vector(encoded: str, dimension: int = EMBEDDING_DIMENSION) -> list[float]:
    """Base64 de `dimension` floats de 32 bits little-endian → lista de floats finitos.

    Recusa texto que não seja base64 canônico, tamanho decodificado diferente de `dimension × 4` bytes e qualquer
    valor não finito. O comprimento do texto é conferido ANTES de decodificar (entrada enorme não é processada).
    """
    dimension = _check_dimension(dimension)
    if not isinstance(encoded, str):
        raise VectorError("O vetor codificado precisa ser um texto base64.")
    if len(encoded) != _encoded_length(dimension):
        raise VectorError(f"O vetor codificado não tem o tamanho de {dimension} dimensões.")
    try:
        raw = base64.b64decode(encoded.encode("ascii"), validate=True)
    except (UnicodeEncodeError, binascii.Error, ValueError):
        raise VectorError("O vetor codificado não é base64 válido.") from None
    if len(raw) != dimension * 4:
        raise VectorError(f"O vetor codificado não tem o tamanho de {dimension} dimensões.")
    values = list(struct.unpack(f"<{dimension}f", raw))
    if not all(math.isfinite(v) for v in values):
        raise VectorError("O vetor só aceita números finitos.")
    return values


def encode_vector(values: Sequence[float], dimension: int = EMBEDDING_DIMENSION) -> str:
    """Lista de `dimension` floats finitos → base64 de floats de 32 bits little-endian (inversa de `decode_vector`)."""
    dimension = _check_dimension(dimension)
    _check_values(values, dimension, "a codificar")
    try:
        raw = struct.pack(f"<{dimension}f", *values)
    except (OverflowError, struct.error):
        raise VectorError("O vetor tem um valor fora do intervalo de um float de 32 bits.") from None
    return base64.b64encode(raw).decode("ascii")


def vector_text(values: Sequence[float], dimension: int = EMBEDDING_DIMENSION, label: str = "do trecho") -> str:
    """Vetor como texto `[x,y,...]` para o cast `::vector` (mesmo formato de `store.repository.vector_text`)."""
    dimension = _check_dimension(dimension)
    _check_values(values, dimension, label)
    return "[" + ",".join(repr(float(value)) for value in values) + "]"
