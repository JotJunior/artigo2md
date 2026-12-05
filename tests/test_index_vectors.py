"""Testes da conversão de vetores (`indexing/vectors.py`, tarefa 5.3)."""
from __future__ import annotations

import base64
import math
import random
import struct

import pytest

from artigo2md.indexing import vectors
from artigo2md.indexing.vectors import EMBEDDING_DIMENSION, VectorError, decode_vector, encode_vector, vector_text
from artigo2md.store import repository as store_repository
from artigo2md.store.errors import StoreValidationError
from artigo2md.store.models import EMBEDDING_DIMENSION as STORE_DIMENSION


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def b64(values: list[float]) -> str:
    return base64.b64encode(struct.pack(f"<{len(values)}f", *values)).decode("ascii")


def sample(dim: int = EMBEDDING_DIMENSION, seed: int = 1) -> list[float]:
    rng = random.Random(seed)
    return [f32(rng.uniform(-1, 1)) for _ in range(dim)]


# ── 5.3.1 base64 float32 little-endian ───────────────────────────────────────
def test_dimension_matches_the_store_column():
    assert EMBEDDING_DIMENSION == STORE_DIMENSION == 768


def test_round_trip_is_exact_for_float32_values():
    values = sample()
    assert decode_vector(encode_vector(values)) == values
    assert encode_vector(decode_vector(b64(values))) == b64(values)


def test_wire_format_is_little_endian_float32():
    values = [0.0] * EMBEDDING_DIMENSION
    values[0], values[1] = 1.0, -2.5
    raw = base64.b64decode(encode_vector(values))
    assert len(raw) == EMBEDDING_DIMENSION * 4
    assert raw[:4] == b"\x00\x00\x80\x3f"  # 1.0f little-endian
    assert raw[4:8] == b"\x00\x00\x20\xc0"  # -2.5f little-endian


def test_encode_accepts_ints_and_rounds_to_float32():
    values = [1] * EMBEDDING_DIMENSION
    assert decode_vector(encode_vector(values)) == [1.0] * EMBEDDING_DIMENSION
    values[0] = 0.1
    assert decode_vector(encode_vector(values))[0] == f32(0.1)


def test_custom_dimension():
    assert decode_vector(b64([1.0, 2.0, 3.0]), 3) == [1.0, 2.0, 3.0]
    assert encode_vector([1.0, 2.0, 3.0], 3) == b64([1.0, 2.0, 3.0])
    with pytest.raises(VectorError):
        decode_vector(b64([1.0, 2.0, 3.0]), 4)


@pytest.mark.parametrize("bad", [0, -1, True, 1.5, "3", None])
def test_invalid_expected_dimension_is_a_programming_error(bad):
    for call in (lambda: decode_vector("AAAA", bad), lambda: encode_vector([1.0], bad), lambda: vector_text([1.0], bad)):
        with pytest.raises(ValueError) as caught:
            call()
        assert not isinstance(caught.value, VectorError)


@pytest.mark.parametrize("dim", [EMBEDDING_DIMENSION - 1, EMBEDDING_DIMENSION + 1, 0, 1, 2 * EMBEDDING_DIMENSION])
def test_wrong_size_is_refused(dim):
    encoded = b64([0.5] * dim) if dim else ""
    with pytest.raises(VectorError):
        decode_vector(encoded)


def test_size_off_by_one_byte_is_refused_even_with_valid_base64():
    raw = struct.pack(f"<{EMBEDDING_DIMENSION}f", *([0.5] * EMBEDDING_DIMENSION))
    for tampered in (raw[:-1], raw + b"\x00", raw[:-4] + b"\x00" * 3):
        with pytest.raises(VectorError):
            decode_vector(base64.b64encode(tampered).decode("ascii"))


@pytest.mark.parametrize("special", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_values_are_refused_on_decode_and_encode(special):
    values = sample()
    values[100] = special
    with pytest.raises(VectorError):
        decode_vector(b64(values))
    with pytest.raises(VectorError):
        encode_vector(values)
    with pytest.raises(VectorError):
        vector_text(values)


def test_float32_overflow_is_refused_on_encode():
    values = sample()
    values[0] = 1e39  # finito em float64, fora do intervalo de float32
    with pytest.raises(VectorError):
        encode_vector(values)


def test_a_payload_nan_with_other_bit_patterns_is_refused():
    for pattern in (b"\x00\x00\xc0\x7f", b"\x01\x00\x80\x7f", b"\x00\x00\x80\xff", b"\xff\xff\xff\xff"):
        raw = bytearray(struct.pack(f"<{EMBEDDING_DIMENSION}f", *([0.5] * EMBEDDING_DIMENSION)))
        raw[8:12] = pattern
        with pytest.raises(VectorError):
            decode_vector(base64.b64encode(bytes(raw)).decode("ascii"))


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "não é base64",
        "!" * 1024,
        None,
        123,
        b"AAAA",
        ["AAAA"],
    ],
)
def test_invalid_base64_input_is_refused(bad):
    with pytest.raises(VectorError):
        decode_vector(bad)  # type: ignore[arg-type]


def test_base64_with_the_right_length_but_invalid_characters_or_padding_is_refused():
    good = b64(sample())
    for tampered in (
        good[:-1] + "!",  # caractere fora do alfabeto
        good[:10] + "\n" + good[11:],  # quebra de linha no meio
        good[:-2] + "==",  # preenchimento errado
        good[:-1] + "é",  # não ASCII
    ):
        with pytest.raises(VectorError):
            decode_vector(tampered)


def test_oversized_input_is_refused_before_decoding(monkeypatch):
    def boom(*_a, **_k):
        raise AssertionError("não devia decodificar")

    monkeypatch.setattr(vectors.base64, "b64decode", boom)
    with pytest.raises(VectorError):
        decode_vector("A" * 10_000_000)


@pytest.mark.parametrize("bad", ["abc", b"abc", None, 5, [1.0] * 767, [1.0] * 769, [1.0, "x"] + [1.0] * 766, [True] * 768])
def test_encode_refuses_invalid_sequences(bad):
    with pytest.raises(VectorError):
        encode_vector(bad)  # type: ignore[arg-type]


def test_error_messages_never_echo_the_input():
    secret = "SEGREDO-NO-VETOR"
    for call in (
        lambda: decode_vector(secret),
        lambda: decode_vector(secret * 200),
        lambda: encode_vector(secret),  # type: ignore[arg-type]
        lambda: vector_text([secret] * EMBEDDING_DIMENSION),  # type: ignore[list-item]
    ):
        with pytest.raises(VectorError) as caught:
            call()
        assert secret not in str(caught.value) and secret not in repr(caught.value)


# ── 5.3.2 Texto `[x,...]` e paridade com o repositório ───────────────────────
def test_vector_text_format():
    assert vector_text([1.0, 2, -0.5], 3) == "[1.0,2.0,-0.5]"
    text = vector_text(sample())
    assert text.startswith("[") and text.endswith("]") and text.count(",") == EMBEDDING_DIMENSION - 1


@pytest.mark.parametrize("seed", range(10))
def test_vector_text_is_identical_to_the_store_function(seed):
    values = sample(seed=seed)
    assert vector_text(values) == store_repository.vector_text(values, "do trecho")
    ints = [random.Random(seed).randint(-5, 5)] * EMBEDDING_DIMENSION
    assert vector_text(ints) == store_repository.vector_text(ints, "do trecho")
    assert vector_text(tuple(values)) == store_repository.vector_text(tuple(values), "do trecho")


def test_vector_text_special_float_values_match_the_store():
    values = [0.0, -0.0, 1e-45, 3.4028234663852886e38, 1e16, 123456789.123456789] + [0.25] * (EMBEDDING_DIMENSION - 6)
    assert vector_text(values) == store_repository.vector_text(values, "do trecho")


def test_decoded_vectors_feed_the_same_text_as_the_store():
    values = sample(seed=99)
    decoded = decode_vector(encode_vector(values))
    assert vector_text(decoded) == store_repository.vector_text(decoded, "do trecho")


def _bad_inputs():
    good = sample()
    yield "string", "abc"
    yield "bytes", b"abc"
    yield "none", None
    yield "short", good[:-1]
    yield "long", good + [0.0]
    yield "empty", []
    yield "nan", good[:5] + [float("nan")] + good[6:]
    yield "inf", good[:5] + [float("inf")] + good[6:]
    yield "neg-inf", good[:5] + [float("-inf")] + good[6:]
    yield "bool", good[:5] + [True] + good[6:]
    yield "text-item", good[:5] + ["1.0"] + good[6:]
    yield "none-item", good[:5] + [None] + good[6:]
    yield "dict", {i: 0.0 for i in range(EMBEDDING_DIMENSION)}


@pytest.mark.parametrize(("name", "bad"), list(_bad_inputs()), ids=[n for n, _ in _bad_inputs()])
def test_vector_text_refuses_exactly_what_the_store_refuses(name, bad):
    with pytest.raises(VectorError):
        vector_text(bad)  # type: ignore[arg-type]
    with pytest.raises(StoreValidationError):
        store_repository.vector_text(bad, "do trecho")


def test_finite_float64_beyond_float32_still_formats_like_the_store_for_sql():
    # `vector_text` só formata: o limite de float32 vale para o broker (encode/decode), não para o texto SQL
    values = [1e39] + [0.0] * (EMBEDDING_DIMENSION - 1)
    assert vector_text(values) == store_repository.vector_text(values, "do trecho")


def test_non_finite_never_reaches_the_text_property():
    rng = random.Random(7)
    for _ in range(30):
        values = sample(seed=rng.randint(0, 10_000))
        values[rng.randrange(EMBEDDING_DIMENSION)] = rng.choice([float("nan"), math.inf, -math.inf])
        with pytest.raises(VectorError):
            vector_text(values)
