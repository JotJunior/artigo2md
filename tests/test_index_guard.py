"""Testes da regra da trava e dos tokens de confirmação (`indexing/guard.py`, tarefa 5.5, criticidade [C])."""
from __future__ import annotations

import copy
import dataclasses
import pickle
import re
from datetime import datetime, timedelta, timezone

import pytest

from artigo2md.indexing import guard
from artigo2md.indexing.guard import (
    DEFAULT_FLOOR,
    DEFAULT_LIMIT_PERCENT,
    GuardError,
    IssuedToken,
    RemovalRecord,
    check_confirmation,
    documents_removed_in_window,
    evaluate_removal,
    hash_token,
    issue_token,
    new_confirmation,
    token_matches,
)

NOW = datetime(2026, 12, 4, 12, 0, 0, tzinfo=timezone.utc)


def decide(*, indexed, removing, window=0, op="delete_documents", base="current", **kw):
    return evaluate_removal(
        operation=op, indexed_documents=indexed, removing_documents=removing, window_removed_documents=window,
        window_base=base, **kw,
    )


# ── 5.5.1 Decisão de acionamento ─────────────────────────────────────────────
def test_defaults_are_the_operator_confirmed_values():
    assert (DEFAULT_LIMIT_PERCENT, DEFAULT_FLOOR) == (20, 5)


def test_twenty_indexed_threshold_is_strictly_more_than_twenty_percent():
    assert decide(indexed=20, removing=4).requires_confirmation is False  # 20 % exatos: não passa de 20 %
    assert decide(indexed=20, removing=5).requires_confirmation is True  # 25 %
    assert decide(indexed=20, removing=5).reason == "over_limit"
    assert decide(indexed=20, removing=1).reason == "within_limit"


def test_no_rounding_on_odd_totals():
    # 7 indexados: 20 % = 1,4; 1 doc = 14,3 % passa; 2 docs = 28,6 % aciona
    assert decide(indexed=7, removing=1).requires_confirmation is False
    assert decide(indexed=7, removing=2).requires_confirmation is True
    # 6 indexados: 1 doc = 16,7 % passa; 2 docs = 33,3 % aciona
    assert decide(indexed=6, removing=1).requires_confirmation is False
    assert decide(indexed=6, removing=2).requires_confirmation is True
    # 5 indexados (no piso): 1 doc = exatamente 20 % passa; 2 docs aciona
    assert decide(indexed=5, removing=1).requires_confirmation is False
    assert decide(indexed=5, removing=2).requires_confirmation is True
    # 101 indexados: 20 docs = 19,8 % passa; 21 docs = 20,8 % aciona
    assert decide(indexed=101, removing=20).requires_confirmation is False
    assert decide(indexed=101, removing=21).requires_confirmation is True


def test_whole_index_always_requires_confirmation_when_something_is_indexed():
    for op in ("delete_index", "rebuild_index", "delete_project"):
        d = decide(indexed=20, removing=20, op=op)
        assert (d.requires_confirmation, d.reason) == (True, "whole_index")
    # mesmo uma operação de índice inteiro que remove menos documentos do que o previsto (índice inteiro por natureza)
    assert decide(indexed=20, removing=3, op="delete_index").requires_confirmation is True
    # remover, um a um ou em lote, todos os documentos indexados também é o índice inteiro
    assert decide(indexed=20, removing=20, op="delete_documents").reason == "whole_index"


def test_below_the_floor_only_the_whole_index_triggers_scenario_8():
    d = decide(indexed=4, removing=1)
    assert (d.requires_confirmation, d.reason) == (False, "below_floor")
    assert decide(indexed=4, removing=3).requires_confirmation is False  # 75 %, mas abaixo do piso
    d = decide(indexed=4, removing=4, op="delete_index")
    assert (d.requires_confirmation, d.reason) == (True, "whole_index")
    assert decide(indexed=4, removing=4).requires_confirmation is True  # todos os 4 = índice inteiro
    assert decide(indexed=1, removing=1).requires_confirmation is True


def test_nothing_indexed_or_nothing_to_remove_never_triggers():
    assert decide(indexed=0, removing=0, op="delete_index").reason == "nothing_to_remove"
    assert decide(indexed=0, removing=0, op="delete_project").requires_confirmation is False
    assert decide(indexed=12, removing=0, op="delete_documents").requires_confirmation is False


def test_configurable_limit_and_floor():
    assert decide(indexed=20, removing=3, limit_percent=10).requires_confirmation is True  # 15 % > 10 %
    assert decide(indexed=20, removing=2, limit_percent=10).requires_confirmation is False  # 10 % exatos
    assert decide(indexed=20, removing=19, limit_percent=100).requires_confirmation is False
    assert decide(indexed=20, removing=1, limit_percent=0).requires_confirmation is True
    assert decide(indexed=4, removing=2, floor=3).requires_confirmation is True  # piso menor: a regra do % vale
    assert decide(indexed=10, removing=3, floor=11).requires_confirmation is False  # piso maior


@pytest.mark.parametrize("bad", [-1, 101, 20.5, True, "20", None])
def test_invalid_limit_percent(bad):
    with pytest.raises(GuardError):
        decide(indexed=20, removing=1, limit_percent=bad)


@pytest.mark.parametrize("bad", [-1, 1.5, True, "5", None])
def test_invalid_counts_and_floor(bad):
    for kw in ({"indexed": bad, "removing": 0}, {"indexed": 5, "removing": bad}, {"indexed": 5, "removing": 1, "window": bad}):
        with pytest.raises(GuardError):
            decide(**kw)
    with pytest.raises(GuardError):
        decide(indexed=5, removing=1, floor=bad)


def test_cannot_remove_more_than_indexed():
    with pytest.raises(GuardError):
        decide(indexed=3, removing=4)


def test_unknown_operation_or_window_base_is_a_programming_error():
    with pytest.raises(GuardError):
        decide(indexed=20, removing=1, op="drop_everything")
    with pytest.raises(GuardError):
        decide(indexed=20, removing=1, base="whatever")
    with pytest.raises(TypeError):  # a base é obrigatória: ninguém decide por omissão
        evaluate_removal(operation="delete_documents", indexed_documents=20, removing_documents=1, window_removed_documents=0)  # type: ignore[call-arg]


# ── Soma na janela (FR-032) ──────────────────────────────────────────────────
def rec(op, docs, ago):
    return RemovalRecord(op, docs, NOW - ago)


def test_accumulated_removals_in_the_window_trigger_the_request_that_crosses_the_limit_scenario_5():
    window = documents_removed_in_window([rec("delete_documents", 2, timedelta(hours=3)), rec("delete_documents", 2, timedelta(hours=1))], NOW)
    assert window == 4
    # 20 indexados no começo da janela, 4 removidos -> 16 hoje; mais 1 -> acumulado 5 (25 % de 20; 31 % de 16)
    assert decide(indexed=16, removing=1, window=window, base="current").requires_confirmation is True
    assert decide(indexed=16, removing=1, window=window, base="window_start").requires_confirmation is True
    # o pedido anterior, ainda abaixo do limite, passou: 4 de 20 = 20 % exatos
    assert decide(indexed=18, removing=2, window=2, base="window_start").requires_confirmation is False


def test_the_two_window_bases_can_disagree_and_both_are_exact():
    # 30 indexados agora, 6 removidos na janela, 0 agora: nada a remover. Com 1 a remover: acumulado 7
    # current: 7*100 > 20*30 (700 > 600) aciona; window_start: base 36, 700 > 720 não aciona
    assert decide(indexed=30, removing=1, window=6, base="current").requires_confirmation is True
    assert decide(indexed=30, removing=1, window=6, base="window_start").requires_confirmation is False
    assert decide(indexed=30, removing=1, window=6, base="current").base_documents == 30
    assert decide(indexed=30, removing=1, window=6, base="window_start").base_documents == 36
    assert decide(indexed=30, removing=1, window=6, base="window_start").accumulated_documents == 7


def test_window_without_previous_removals_makes_both_bases_identical():
    for removing in range(0, 21):
        a = decide(indexed=20, removing=removing, base="current")
        b = decide(indexed=20, removing=removing, base="window_start")
        assert (a.requires_confirmation, a.reason) == (b.requires_confirmation, b.reason)


def test_old_removals_leave_the_window():
    removals = [
        rec("delete_documents", 3, timedelta(hours=23, minutes=59)),  # dentro
        rec("delete_documents", 5, timedelta(hours=24)),  # exatamente no fim da janela: fora
        rec("delete_documents", 7, timedelta(hours=30)),  # fora
    ]
    assert documents_removed_in_window(removals, NOW) == 3
    assert documents_removed_in_window(removals, NOW, window=timedelta(hours=25)) == 8  # janela vencida alargada
    assert documents_removed_in_window([], NOW) == 0
    # janela vencida na decisão: as remoções antigas não somam
    assert decide(indexed=20, removing=4, window=documents_removed_in_window(removals[1:], NOW)).requires_confirmation is False


def test_document_reprocess_never_triggers_and_never_adds_to_the_window_fr_032():
    removals = [rec("document_reprocess", 1, timedelta(minutes=m)) for m in range(1, 50)]
    assert documents_removed_in_window(removals, NOW) == 0
    d = decide(indexed=20, removing=1, op="document_reprocess", window=0)
    assert (d.requires_confirmation, d.reason) == (False, "document_reprocess")
    # nem mesmo com todos os documentos, nem abaixo do piso
    assert decide(indexed=1, removing=1, op="document_reprocess").requires_confirmation is False
    # e não conta para outra remoção depois
    assert decide(indexed=20, removing=4, window=documents_removed_in_window(removals, NOW)).requires_confirmation is False


def test_window_invalid_arguments():
    with pytest.raises(GuardError):
        documents_removed_in_window([], NOW, window=timedelta(0))
    with pytest.raises(GuardError):
        documents_removed_in_window([], NOW, window=24)  # type: ignore[arg-type]
    with pytest.raises(GuardError):
        documents_removed_in_window([rec("coisa_estranha", 1, timedelta(minutes=1))], NOW)
    with pytest.raises(GuardError):
        documents_removed_in_window([rec("delete_documents", -1, timedelta(minutes=1))], NOW)


# ── 5.5.3 Token: geração, hash e comparação ─────────────────────────────────
def test_token_is_32_random_bytes_urlsafe():
    token = issue_token()
    text = token.reveal()
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", text)  # 32 bytes em base64 sem preenchimento
    import base64

    assert len(base64.urlsafe_b64decode(text + "=")) == 32
    assert token.sha256 == hash_token(text) and len(token.sha256) == 32


def test_hash_is_deterministic_sha256_of_the_ascii_text():
    import hashlib

    assert hash_token("abc") == hashlib.sha256(b"abc").digest() == hash_token("abc")
    assert hash_token("abc") != hash_token("abd")
    for bad in (None, 1, b"abc", "não-ascii-é"):
        with pytest.raises(GuardError):
            hash_token(bad)  # type: ignore[arg-type]


def test_comparison_uses_hmac_compare_digest_and_refuses_junk(monkeypatch):
    token = issue_token()
    calls = []
    real = guard.hmac.compare_digest
    monkeypatch.setattr(guard.hmac, "compare_digest", lambda a, b: calls.append((a, b)) or real(a, b))
    assert token_matches(token.reveal(), token.sha256) is True
    assert calls == [(token.sha256, token.sha256)]  # compara os hashes de tamanho fixo, em tempo constante
    other = issue_token()
    assert token_matches(other.reveal(), token.sha256) is False
    for junk in (None, 5, b"x", "", "é" * 3, "A" * 300, ["x"]):
        assert token_matches(junk, token.sha256) is False
    assert token_matches(token.reveal(), None) is False  # type: ignore[arg-type]
    assert token_matches(token.reveal(), token.reveal()) is False  # não aceita o texto no lugar do hash


# ── 5.5.5 Propriedades do token ──────────────────────────────────────────────
def test_tokens_never_repeat():
    seen = {issue_token().reveal() for _ in range(2000)}
    assert len(seen) == 2000


def test_each_token_has_its_own_hash_and_only_it_matches():
    tokens = [issue_token() for _ in range(50)]
    assert len({t.sha256 for t in tokens}) == 50
    for i, t in enumerate(tokens):
        assert token_matches(t.reveal(), t.sha256)
        assert not token_matches(t.reveal(), tokens[(i + 1) % 50].sha256)


def test_token_text_never_appears_in_repr_str_format_or_serialization():
    token = issue_token()
    text = token.reveal()
    for shown in (repr(token), str(token), f"{token}", f"{token!r}", "%s" % token, format(token), repr([token]), repr({"t": token})):
        assert text not in shown
    with pytest.raises(TypeError):
        pickle.dumps(token)
    with pytest.raises(TypeError):
        dataclasses.asdict(token)  # type: ignore[arg-type]
    assert not hasattr(token, "__dict__")
    assert text not in repr(copy.copy(token)) and copy.deepcopy(token) is token
    with pytest.raises(AttributeError):
        token.sha256 = b"x"  # type: ignore[misc]
    with pytest.raises(AttributeError):
        token._token = "outro"  # type: ignore[misc]


def test_confirmation_record_and_decision_never_carry_the_token_text():
    token = issue_token()
    record = new_confirmation(token, operation="delete_index", documents_count=20, chunks_count=900, now=NOW)
    for shown in (repr(record), str(record), repr(dataclasses.asdict(record))):
        assert token.reveal() not in shown
    assert not any(token.reveal() == getattr(record, f.name) for f in dataclasses.fields(record) if isinstance(getattr(record, f.name), str))


# ── Uso único, validade, operação e contagem (FR-029) ───────────────────────
def confirmation(op="delete_index", docs=20, chunks=900):
    token = issue_token()
    return token, new_confirmation(token, operation=op, documents_count=docs, chunks_count=chunks, now=NOW)


def check(record, token, *, op="delete_index", docs=20, chunks=900, now=NOW):
    return check_confirmation(record, token, operation=op, documents_count=docs, chunks_count=chunks, now=now)


def test_valid_confirmation_is_ok():
    token, record = confirmation()
    assert record.expires_at == NOW + timedelta(minutes=10)
    assert check(record, token.reveal()) == "ok"
    assert check(record, token.reveal(), now=NOW + timedelta(minutes=9, seconds=59)) == "ok"


def test_expired_used_wrong_operation_and_changed_count_are_refused():
    token, record = confirmation()
    assert check(record, token.reveal(), now=NOW + timedelta(minutes=10)) == "expired"  # no instante do vencimento já venceu
    assert check(record, token.reveal(), now=NOW + timedelta(hours=1)) == "expired"
    assert check(dataclasses.replace(record, used=True), token.reveal()) == "used"
    assert check(record, token.reveal(), op="delete_project") == "operation_mismatch"
    assert check(record, token.reveal(), docs=21) == "count_mismatch"  # um documento a mais foi indexado: cenário 3
    assert check(record, token.reveal(), chunks=901) == "count_mismatch"


def test_wrong_or_missing_token_is_invalid_whatever_the_rest_says():
    token, record = confirmation()
    other = issue_token()
    for presented in (other.reveal(), "", None, token.reveal()[:-1], token.reveal() + "x"):
        assert check(record, presented) == "invalid"
    # sem token válido, o motivo não revela se o resto (contagem, validade, uso) conferiria
    assert check(dataclasses.replace(record, used=True), other.reveal(), docs=99, now=NOW + timedelta(days=1)) == "invalid"


def test_a_token_from_one_confirmation_does_not_open_another():
    t1, r1 = confirmation()
    t2, r2 = confirmation()
    assert check(r1, t2.reveal()) == "invalid" and check(r2, t1.reveal()) == "invalid"


def test_new_confirmation_validations():
    token = issue_token()
    with pytest.raises(GuardError):
        new_confirmation(token, operation="outra", documents_count=1, chunks_count=1, now=NOW)
    with pytest.raises(GuardError):
        new_confirmation(token, operation="delete_index", documents_count=-1, chunks_count=1, now=NOW)
    with pytest.raises(GuardError):
        new_confirmation(token, operation="delete_index", documents_count=1, chunks_count=1, now=NOW, ttl=timedelta(0))
    with pytest.raises(GuardError):  # `document_reprocess` não tem confirmação: nunca aciona a trava
        new_confirmation(token, operation="document_reprocess", documents_count=1, chunks_count=1, now=NOW)


def test_error_messages_never_contain_the_token():
    token = issue_token()
    text = token.reveal()
    with pytest.raises(GuardError) as caught:
        new_confirmation(token, operation=text, documents_count=1, chunks_count=1, now=NOW)  # type: ignore[arg-type]
    assert text not in str(caught.value) and text not in repr(caught.value)
    with pytest.raises(GuardError) as caught:
        hash_token(text + "é")
    assert text not in str(caught.value)
