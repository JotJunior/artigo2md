"""Contrato v1 das mensagens de indexação e do RPC (tarefa 6.1 de `document-index`): sem broker, sem rede."""
from __future__ import annotations

import base64
import json
import math
import struct
import subprocess
import sys

import pytest

from artigo2md.embedding import contract
from artigo2md.embedding.contract import (
    Chunk,
    ContractError,
    ModelRef,
    Passage,
    Vector,
    build_batch_embedded,
    build_batch_failed,
    build_embed_query,
    build_embed_query_result,
    build_index_batch,
    build_rerank,
    build_rerank_result,
    build_rpc_error,
    decode_embedding,
    encode,
    encode_embedding,
    parse_batch_embedded,
    parse_batch_failed,
    parse_embed_query,
    parse_index_batch,
    parse_rerank,
    parse_rpc_response,
)

NONCE = "Zm9vYmFyYmF6cXV4MTIzNA"  # 22 caracteres (128 bits em base64 sem preenchimento)
MODEL = ModelRef("gte-multilingual-base", "rev-1", 4)
RERANKER = ModelRef("reranker-base", "rev-2")
SECRET_TEXT = "TRECHO-CONFIDENCIAL-NAO-ECOAR"


def _body(obj) -> bytes:
    return json.dumps(obj).encode("utf-8")


def _batch(**overrides) -> dict:
    base = build_index_batch(7, NONCE, 0, 2, MODEL, [Chunk(0, "primeiro"), Chunk(1, "segundo")], 1)
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not ...}


def _vector(seed: float = 1.0) -> list[float]:
    return [seed, 0.5, -0.25, 0.0]


def _embedded(**overrides) -> dict:
    base = build_batch_embedded(
        7, NONCE, 0, 2, 1, MODEL, [Vector(0, _vector()), Vector(1, _vector(2.0))], 1.5
    )
    base.update(overrides)
    return {k: v for k, v in base.items() if v is not ...}


def _rerank(**overrides) -> dict:
    base = build_rerank(RERANKER, "consulta", [Passage(10, "um"), Passage(11, "dois")])
    base.update(overrides)
    return base


def _refused(parse, obj_or_body, code: str | None = "invalid_message") -> ContractError:
    body = obj_or_body if isinstance(obj_or_body, bytes) else _body(obj_or_body)
    with pytest.raises(ContractError) as info:
        parse(body)
    if code is not None:
        assert info.value.code == code
    assert info.value.code in contract.ERROR_CODES
    return info.value


# ── index_batch ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_valid_index_batch_round_trips_through_bytes():
    parsed = parse_index_batch(encode(_batch(), max_bytes=contract.MAX_INDEX_BATCH_BYTES))
    assert (parsed.run_id, parsed.run_nonce, parsed.batch_index, parsed.batch_count, parsed.attempt) == (
        7, NONCE, 0, 2, 1)
    assert parsed.model == MODEL
    assert parsed.chunks == (Chunk(0, "primeiro"), Chunk(1, "segundo"))
    assert parsed.schema_version == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"run_id": 0}, {"run_id": "7"}, {"run_id": True}, {"run_id": 2**63},
        {"run_nonce": "curto"}, {"run_nonce": "a" * 129}, {"run_nonce": "com espaço 1234567890123"}, {"run_nonce": 5},
        {"batch_index": -1}, {"batch_index": 2}, {"batch_count": 0}, {"batch_count": "2"},
        {"attempt": 0}, {"attempt": 1.5},
        {"model": "gte"}, {"model": {"name": "x", "revision": "r"}},
        {"model": {"name": "", "revision": "r", "dimension": 4}},
        {"model": {"name": "x", "revision": "r", "dimension": 0}},
        {"model": {"name": "x", "revision": "r", "dimension": contract.MAX_DIMENSION + 1}},
        {"model": {"name": "x", "revision": "r", "dimension": 4, "extra": 1}},
        {"chunks": []}, {"chunks": "texto"}, {"chunks": [{"ordinal": 0}]},
        {"chunks": [{"ordinal": 0, "text": "a", "extra": 1}]},
        {"chunks": [{"ordinal": -1, "text": "a"}]}, {"chunks": [{"ordinal": 0, "text": ""}]},
        {"chunks": [{"ordinal": 0, "text": 5}]}, {"chunks": ["a"]},
        {"chunks": [{"ordinal": 0, "text": "a"}, {"ordinal": 0, "text": "b"}]},
        {"chunks": [{"ordinal": 0, "text": "\ud800"}]},
    ],
)
def test_index_batch_rule_violations_are_refused_with_stable_code(overrides):
    err = _refused(parse_index_batch, _batch(**overrides))
    assert err.reason  # mensagem em português, nunca vazia


def test_missing_field_is_refused_for_each_required_field():
    for name in ("run_id", "run_nonce", "batch_index", "batch_count", "model", "chunks", "attempt", "schema_version"):
        _refused(parse_index_batch, _batch(**{name: ...}))


def test_wrong_type_is_refused():
    _refused(parse_index_batch, _batch(type="batch_embedded"))
    _refused(parse_index_batch, _batch(type=...))


def test_unknown_key_is_refused_and_its_name_is_not_echoed():
    err = _refused(parse_index_batch, _batch(chave_secreta_xyz="valor"))
    assert "chave_secreta_xyz" not in err.reason and "valor" not in err.reason


def test_unsupported_schema_version_has_its_own_code_and_carries_the_run_id():
    err = _refused(parse_index_batch, _batch(schema_version=2), "unsupported_schema_version")
    assert err.run_id == 7
    _refused(parse_index_batch, _batch(schema_version="1"))
    _refused(parse_index_batch, _batch(schema_version=True))


def test_error_carries_run_id_only_when_valid():
    assert _refused(parse_index_batch, _batch(chunks=[])).run_id == 7
    assert _refused(parse_index_batch, _batch(run_id="x", chunks=[])).run_id is None


@pytest.mark.parametrize("count", [1, contract.MAX_CHUNKS])
def test_exact_chunk_limits_are_accepted(count):
    chunks = [{"ordinal": i, "text": "t"} for i in range(count)]
    assert len(parse_index_batch(_body(_batch(chunks=chunks))).chunks) == count


def test_33_chunks_are_refused():
    chunks = [{"ordinal": i, "text": "t"} for i in range(contract.MAX_CHUNKS + 1)]
    _refused(parse_index_batch, _batch(chunks=chunks))


def test_text_limits_are_counted_in_code_points_2000_and_2001():
    assert len(parse_index_batch(_body(_batch(chunks=[{"ordinal": 0, "text": "a" * 2000}]))).chunks[0].text) == 2000
    _refused(parse_index_batch, _batch(chunks=[{"ordinal": 0, "text": "a" * 2001}]))
    # 2000 code points fora do plano básico (4 bytes em UTF-8 cada) continuam aceitos: o limite é em code points
    emoji = "\U0001F600" * 2000
    assert parse_index_batch(_body(_batch(chunks=[{"ordinal": 0, "text": emoji}]))).chunks[0].text == emoji
    _refused(parse_index_batch, _batch(chunks=[{"ordinal": 0, "text": "\U0001F600" * 2001}]))


def test_refusal_never_echoes_the_chunk_text():
    err = _refused(parse_index_batch, _batch(chunks=[{"ordinal": 0, "text": SECRET_TEXT * 100}]))
    assert SECRET_TEXT not in err.reason and SECRET_TEXT not in str(err)
    err = _refused(parse_index_batch, _batch(chunks=[{"ordinal": 0, "text": SECRET_TEXT, "x": 1}]))
    assert SECRET_TEXT not in err.reason


def test_body_limit_is_exact_and_checked_before_reading_the_json(monkeypatch):
    base = _body(_batch())
    padded = base + b" " * (contract.MAX_INDEX_BATCH_BYTES - len(base))
    assert len(padded) == contract.MAX_INDEX_BATCH_BYTES
    assert parse_index_batch(padded).run_id == 7  # exatamente no limite: aceito

    def boom(*_a, **_k):
        raise AssertionError("o JSON não pode ser lido acima do limite")

    monkeypatch.setattr(contract.json, "loads", boom)
    err = _refused(parse_index_batch, padded + b" ")
    assert str(contract.MAX_INDEX_BATCH_BYTES) in err.reason


def test_depth_8_is_accepted_and_depth_9_is_refused_without_parsing(monkeypatch):
    nested8 = b"[" * 8 + b"]" * 8
    nested9 = b"[" * 9 + b"]" * 9
    # profundidade 8 passa pela checagem de profundidade e cai na de "objeto na raiz"
    assert "objeto" in _refused(parse_index_batch, nested8).reason
    monkeypatch.setattr(contract.json, "loads", lambda *a, **k: (_ for _ in ()).throw(AssertionError("lido")))
    assert "aninhado" in _refused(parse_index_batch, nested9).reason


def test_deep_json_inside_strings_does_not_count_as_depth():
    assert parse_index_batch(_body(_batch(chunks=[{"ordinal": 0, "text": "[" * 100}]))).chunks[0].text == "[" * 100


@pytest.mark.parametrize("body", [b"", b"nao-json", b"\xff\xfe", b"[]", b"1", b'"x"', b"null"])
def test_garbage_bodies_are_refused(body):
    _refused(parse_index_batch, body)


def test_non_finite_constants_and_duplicate_keys_are_refused_at_parse():
    base = _body(_batch())
    _refused(parse_index_batch, base.replace(b'"attempt": 1', b'"attempt": NaN'))
    _refused(parse_index_batch, base.replace(b'"attempt": 1', b'"attempt": Infinity'))
    _refused(parse_index_batch, base[:-1] + b', "attempt": 2}')  # chave repetida


def test_builder_applies_the_same_validation_as_the_consumer():
    with pytest.raises(ContractError):
        build_index_batch(7, NONCE, 0, 2, MODEL, [], 1)
    with pytest.raises(ContractError):
        build_index_batch(7, "curto", 0, 2, MODEL, [Chunk(0, "a")], 1)


# ── batch_embedded ──────────────────────────────────────────────────────────────────────────────────────────────
def test_valid_batch_embedded_round_trips_with_exact_floats():
    parsed = parse_batch_embedded(encode(_embedded(), max_bytes=contract.MAX_EVENT_BYTES))
    assert (parsed.run_id, parsed.run_nonce, parsed.batch_index, parsed.batch_count, parsed.attempt) == (
        7, NONCE, 0, 2, 1)
    assert parsed.seconds == 1.5 and parsed.model == MODEL
    assert [v.ordinal for v in parsed.vectors] == [0, 1]
    assert parsed.vectors[0].values == tuple(_vector())  # valores exatos em 32 bits
    assert parsed.vectors[1].values == tuple(_vector(2.0))


def test_routing_keys_have_no_dot_in_type_and_match_the_contract():
    assert contract.ROUTING_KEYS == {"batch_embedded": "index.batch_embedded", "batch_failed": "index.batch_failed"}
    assert "." not in contract.TYPE_BATCH_EMBEDDED and "." not in contract.TYPE_BATCH_FAILED


def _b64(raw: bytes) -> str:
    return base64.b64encode(raw).decode("ascii")


@pytest.mark.parametrize(
    "embedding",
    [
        _b64(struct.pack("<3f", 1, 2, 3)),  # curto (3 floats em vez de 4)
        _b64(struct.pack("<5f", 1, 2, 3, 4, 5)),  # longo
        _b64(struct.pack("<4f", 1, float("nan"), 3, 4)),  # NaN
        _b64(struct.pack("<4f", 1, float("inf"), 3, 4)),  # infinito
        _b64(struct.pack("<4f", 1, float("-inf"), 3, 4)),
        _b64(struct.pack("<4d", 1, 2, 3, 4)),  # 64 bits em vez de 32
        "###################=", "", 5, None, _b64(b"\x00" * 16)[:-1],
    ],
)
def test_bad_embedding_is_refused(embedding):
    event = _embedded()
    event["vectors"][0]["embedding"] = embedding
    _refused(parse_batch_embedded, event)


def test_embedding_with_the_right_size_but_non_canonical_base64_is_refused():
    event = _embedded()
    event["vectors"][0]["embedding"] = _b64(struct.pack("<4f", 1, 2, 3, 4)) + "\n"
    _refused(parse_batch_embedded, event)


@pytest.mark.parametrize(
    "overrides",
    [
        {"seconds": -1}, {"seconds": "1"}, {"seconds": True}, {"seconds": 10**400},
        {"vectors": []}, {"vectors": [{"ordinal": 0}]},
        {"model": {"name": "x", "revision": "r"}},
        {"run_nonce": "curto"}, {"batch_index": 5},
    ],
)
def test_batch_embedded_rule_violations_are_refused(overrides):
    _refused(parse_batch_embedded, _embedded(**overrides))


def test_duplicate_ordinals_and_more_than_32_vectors_are_refused():
    vec = encode_embedding(_vector())
    _refused(parse_batch_embedded, _embedded(vectors=[{"ordinal": 0, "embedding": vec}] * 2))
    many = [{"ordinal": i, "embedding": vec} for i in range(33)]
    _refused(parse_batch_embedded, _embedded(vectors=many))
    ok = [{"ordinal": i, "embedding": vec} for i in range(32)]
    assert len(parse_batch_embedded(_body(_embedded(vectors=ok))).vectors) == 32


def test_event_body_limit_is_1_mib():
    base = _body(_embedded())
    padded = base + b" " * (contract.MAX_EVENT_BYTES - len(base))
    assert parse_batch_embedded(padded).run_id == 7
    _refused(parse_batch_embedded, padded + b" ")


def test_encode_refuses_output_above_the_limit_and_non_finite_numbers():
    with pytest.raises(ContractError):
        encode({"a": "x" * 100}, max_bytes=50)
    with pytest.raises(ContractError):
        encode({"a": float("nan")}, max_bytes=1000)


def test_builder_refuses_non_finite_vectors():
    for bad in (float("nan"), float("inf"), 1e300):
        with pytest.raises(ContractError):
            build_batch_embedded(7, NONCE, 0, 1, 1, MODEL, [Vector(0, [1.0, 2.0, 3.0, bad])], 1.0)
    with pytest.raises(ContractError):
        build_batch_embedded(7, NONCE, 0, 1, 1, MODEL, [Vector(0, [1.0, 2.0])], 1.0)  # dimensão errada


def test_embedding_helpers_reject_wrong_length_and_roundtrip():
    text = encode_embedding([0.1, 0.2, 0.3, 0.4])
    assert decode_embedding(text, 4) == pytest.approx((0.1, 0.2, 0.3, 0.4), rel=1e-6)
    with pytest.raises(ContractError):
        decode_embedding(text, 5)
    with pytest.raises(ContractError):
        decode_embedding(text, 0)
    with pytest.raises(ContractError):
        encode_embedding([])


# ── batch_failed ────────────────────────────────────────────────────────────────────────────────────────────────
def test_valid_batch_failed_round_trips():
    event = build_batch_failed(7, NONCE, 1, 3, "inference_failed", "A inferência falhou.")
    parsed = parse_batch_failed(encode(event, max_bytes=contract.MAX_EVENT_BYTES))
    assert (parsed.run_id, parsed.batch_index, parsed.attempt, parsed.code) == (7, 1, 3, "inference_failed")
    assert parsed.message == "A inferência falhou."


def test_batch_failed_message_is_cut_at_500_and_refused_above_it():
    event = build_batch_failed(7, NONCE, 0, 1, "worker_crashed", "x" * 900)
    assert len(event["message"]) == 500
    event["message"] = "x" * 501
    _refused(parse_batch_failed, event)


@pytest.mark.parametrize("code", ["batch_refused", "batch_timeout", "low_memory", "inventado", "", 5])
def test_batch_failed_only_accepts_codes_the_worker_can_publish(code):
    event = build_batch_failed(7, NONCE, 0, 1, "worker_crashed", "queda")
    event["code"] = code
    _refused(parse_batch_failed, event)
    with pytest.raises(ContractError):
        build_batch_failed(7, NONCE, 0, 1, code, "m")


def test_retry_table_matches_the_contract():
    assert contract.ERROR_CODES["inference_failed"] is True
    assert contract.ERROR_CODES["worker_crashed"] is True
    for code in ("invalid_message", "unsupported_schema_version", "model_mismatch", "model_unavailable",
                 "batch_refused", "batch_timeout"):
        assert contract.ERROR_CODES[code] is False
    assert set(contract.ERROR_CODES) == {
        "invalid_message", "unsupported_schema_version", "model_mismatch", "model_unavailable", "low_memory",
        "inference_failed", "batch_refused", "batch_timeout", "worker_crashed"}


# ── embed_query ─────────────────────────────────────────────────────────────────────────────────────────────────
def test_valid_embed_query_round_trips_and_limits_are_exact():
    assert parse_embed_query(_body(build_embed_query(MODEL, "q"))).query == "q"
    assert len(parse_embed_query(_body(build_embed_query(MODEL, "a" * 1000))).query) == 1000
    _refused(parse_embed_query, build_embed_query(MODEL, "q") | {"query": "a" * 1001})
    _refused(parse_embed_query, build_embed_query(MODEL, "q") | {"query": ""})
    _refused(parse_embed_query, build_embed_query(MODEL, "q") | {"query": 5})


def test_embed_query_requires_exact_keys_and_model_with_dimension():
    good = build_embed_query(MODEL, "q")
    _refused(parse_embed_query, good | {"extra": 1})
    _refused(parse_embed_query, good | {"model": {"name": "x", "revision": "r"}})
    _refused(parse_embed_query, {k: v for k, v in good.items() if k != "query"})
    _refused(parse_embed_query, good | {"type": "rerank"})
    _refused(parse_embed_query, good | {"schema_version": 9}, "unsupported_schema_version")


def test_embed_query_refusal_never_echoes_the_query():
    err = _refused(parse_embed_query, build_embed_query(MODEL, "q") | {"query": SECRET_TEXT * 100})
    assert SECRET_TEXT not in err.reason


# ── rerank ──────────────────────────────────────────────────────────────────────────────────────────────────────
def test_valid_rerank_round_trips():
    parsed = parse_rerank(_body(_rerank()))
    assert parsed.model == RERANKER and parsed.model.dimension is None
    assert parsed.query == "consulta"
    assert parsed.passages == (Passage(10, "um"), Passage(11, "dois"))


@pytest.mark.parametrize("count", [1, contract.MAX_PASSAGES])
def test_exact_passage_limits_are_accepted(count):
    passages = [{"id": i, "text": "p"} for i in range(count)]
    assert len(parse_rerank(_body(_rerank(passages=passages))).passages) == count


def test_51_passages_and_zero_passages_are_refused():
    _refused(parse_rerank, _rerank(passages=[{"id": i, "text": "p"} for i in range(51)]))
    _refused(parse_rerank, _rerank(passages=[]))


def test_passage_text_2000_and_2001_code_points():
    assert parse_rerank(_body(_rerank(passages=[{"id": 1, "text": "a" * 2000}]))).passages[0].id == 1
    _refused(parse_rerank, _rerank(passages=[{"id": 1, "text": "a" * 2001}]))
    _refused(parse_rerank, _rerank(passages=[{"id": 1, "text": ""}]))


@pytest.mark.parametrize(
    "overrides",
    [
        {"passages": [{"id": 1, "text": "a"}, {"id": 1, "text": "b"}]},
        {"passages": [{"id": -1, "text": "a"}]}, {"passages": [{"id": "1", "text": "a"}]},
        {"passages": [{"id": 1, "text": "a", "x": 0}]}, {"passages": [{"id": 1}]},
        {"query": ""}, {"query": "a" * 1001},
        {"model": {"name": "x", "revision": "r", "dimension": 4}},  # o reordenador não tem dimensão
        {"model": {"name": "x"}},
    ],
)
def test_rerank_rule_violations_are_refused(overrides):
    _refused(parse_rerank, _rerank(**overrides))


def test_rerank_worst_case_fits_the_request_limit():
    # 50 passagens de 2000 code points de 4 bytes + consulta de 1000: o pior caso do contrato cabe em 512 KiB
    big = [{"id": i, "text": "\U0001F600" * 2000} for i in range(50)]
    body = encode(_rerank(passages=big, query="\U0001F600" * 1000), max_bytes=contract.MAX_RPC_REQUEST_BYTES)
    assert len(body) <= contract.MAX_RPC_REQUEST_BYTES
    assert len(parse_rerank(body).passages) == 50
    assert parse_rerank(body + b" " * (contract.MAX_RPC_REQUEST_BYTES - len(body))).query


def test_rerank_body_above_limit_is_refused_without_reading_json(monkeypatch):
    base = _body(_rerank())
    padded = base + b" " * (contract.MAX_RPC_REQUEST_BYTES - len(base) + 1)
    monkeypatch.setattr(contract.json, "loads", lambda *a, **k: (_ for _ in ()).throw(AssertionError("lido")))
    _refused(parse_rerank, padded)


# ── respostas do RPC (lado da API) ──────────────────────────────────────────────────────────────────────────────
def test_embed_query_result_is_accepted_when_everything_matches():
    body = _body(build_embed_query_result(MODEL, _vector()))
    result = parse_rpc_response(body, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL)
    assert result.values == tuple(_vector())


def test_embed_query_result_with_other_model_dimension_or_bad_vector_is_refused():
    body = _body(build_embed_query_result(MODEL, _vector()))
    for other in (ModelRef("outro", "rev-1", 4), ModelRef("gte-multilingual-base", "rev-x", 4),
                  ModelRef("gte-multilingual-base", "rev-1", 8)):
        _refused(lambda b, o=other: parse_rpc_response(b, contract.TYPE_EMBED_QUERY_RESULT, expected_model=o),
                 body, "model_mismatch")
    bad = build_embed_query_result(MODEL, _vector()) | {"embedding": _b64(struct.pack("<4f", 1, math.nan, 0, 0))}
    _refused(lambda b: parse_rpc_response(b, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL), bad)
    short = build_embed_query_result(MODEL, _vector()) | {"embedding": _b64(struct.pack("<3f", 1, 2, 3))}
    _refused(lambda b: parse_rpc_response(b, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL), short)


def test_rerank_result_requires_the_exact_ids_and_finite_scores():
    ids = frozenset({10, 11})
    good = build_rerank_result(RERANKER, [(10, 0.9), (11, -3)])
    result = parse_rpc_response(_body(good), contract.TYPE_RERANK_RESULT, expected_model=RERANKER, expected_ids=ids)
    assert dict(result.scores) == {10: 0.9, 11: -3.0}

    def parse(obj, expected_ids=ids):
        return parse_rpc_response(
            _body(obj), contract.TYPE_RERANK_RESULT, expected_model=RERANKER, expected_ids=expected_ids)

    with pytest.raises(ContractError):
        parse(build_rerank_result(RERANKER, [(10, 0.9)]))  # id faltando
    with pytest.raises(ContractError):
        parse(build_rerank_result(RERANKER, [(10, 0.9), (11, 0.1), (12, 0.0)]))  # id sobrando
    with pytest.raises(ContractError):
        parse(good | {"scores": [{"id": 10, "score": 1}, {"id": 12, "score": 1}]})  # id trocado
    with pytest.raises(ContractError):
        parse(good | {"scores": [{"id": 10, "score": 1}, {"id": 10, "score": 1}]})  # id repetido
    with pytest.raises(ContractError):
        parse(good | {"scores": [{"id": 10, "score": "1"}, {"id": 11, "score": 1}]})
    with pytest.raises(ContractError):
        parse(good | {"scores": [{"id": 10, "score": 1}, {"id": 11, "score": 10**400}]})
    with pytest.raises(ContractError):
        parse(good, expected_ids=None)
    with pytest.raises(ContractError) as info:
        parse(build_rerank_result(ModelRef("outro", "rev-2"), [(10, 1), (11, 2)]))
    assert info.value.code == "model_mismatch"
    for literal in (b"NaN", b"Infinity", b"-Infinity"):
        body = _body(good).replace(b'"score": 0.9', b'"score": ' + literal)
        with pytest.raises(ContractError):
            parse_rpc_response(body, contract.TYPE_RERANK_RESULT, expected_model=RERANKER, expected_ids=ids)


def test_rpc_error_is_returned_as_a_value_with_a_stable_code():
    body = _body(build_rpc_error("model_mismatch", "O modelo carregado é outro."))
    result = parse_rpc_response(body, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL)
    assert (result.code, result.message) == ("model_mismatch", "O modelo carregado é outro.")
    for code in ("batch_refused", "worker_crashed", "low_memory", "inventado"):
        with pytest.raises(ContractError):
            build_rpc_error(code, "x")
        _refused(lambda b: parse_rpc_response(b, contract.TYPE_RERANK_RESULT, expected_model=RERANKER,
                                              expected_ids=frozenset({1})),
                 {"schema_version": 1, "type": "rpc_error", "code": code, "message": "x"})


def test_response_of_the_wrong_type_or_oversized_is_refused():
    body = _body(build_embed_query_result(MODEL, _vector()))
    _refused(lambda b: parse_rpc_response(b, contract.TYPE_RERANK_RESULT, expected_model=RERANKER,
                                          expected_ids=frozenset({1})), body)
    _refused(lambda b: parse_rpc_response(b, "tipo-invalido", expected_model=MODEL), body)
    padded = body + b" " * (contract.MAX_RPC_RESPONSE_BYTES - len(body) + 1)
    _refused(lambda b: parse_rpc_response(b, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL), padded)
    exact = body + b" " * (contract.MAX_RPC_RESPONSE_BYTES - len(body))
    assert parse_rpc_response(exact, contract.TYPE_EMBED_QUERY_RESULT, expected_model=MODEL).values


# ── isolamento de import (6.1.5) ────────────────────────────────────────────────────────────────────────────────
def test_contract_imports_only_the_standard_library_in_a_fresh_process():
    code = (
        "import sys; import artigo2md.embedding.contract; "
        "std = set(sys.stdlib_module_names) | set(sys.builtin_module_names); "
        "extra = sorted({m.split('.')[0] for m in sys.modules} - std - {'artigo2md', 'sitecustomize'}); "
        "print(','.join(m for m in extra if not m.startswith('_')))"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""


def test_contract_does_not_load_forbidden_modules():
    code = (
        "import sys; import artigo2md.embedding.contract; "
        "bad = [m for m in sys.modules if m.split('.')[0] in ('pika','psutil','torch','sentence_transformers',"
        "'transformers','httpx','docling','pymupdf4llm','pypdfium2') or m.startswith('artigo2md.llm') "
        "or m == 'artigo2md.embedding.model_process']; print(','.join(sorted(bad)))"
    )
    out = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == ""
