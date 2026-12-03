"""Cofre da chave e mascaramento (tarefa 2.3)."""

from __future__ import annotations

import copy
import json
import pickle

import pytest

from artigo2md.llm.credentials import CredentialInvalid, CredentialVault, mask_text

KEY = "chave-de-teste-ABCDEFGH-12345678"  # valor fictício de teste, não é uma credencial


def test_entrega_e_status():
    v = CredentialVault()
    assert v.status().present is False and v.snapshot() is None
    st = v.deliver(KEY)
    assert st.present and st.suffix == KEY[-4:] and st.delivered_at is not None
    assert v.snapshot() == KEY


def test_substituicao_e_remocao_idempotente():
    v = CredentialVault()
    v.deliver(KEY)
    v.deliver(KEY + "X")
    assert v.snapshot().endswith("X")
    v.clear()
    v.clear()
    assert v.snapshot() is None and v.status().suffix is None


def test_normalizacao():
    v = CredentialVault()
    v.deliver("  \n" + KEY + "\r\n ")
    assert v.snapshot() == KEY


@pytest.mark.parametrize("bad", ["", "   \n", "a" * 513, "abc\x00def", "abc\x07def", "ab\ncd", None, 123])
def test_recusas(bad):
    v = CredentialVault()
    with pytest.raises(CredentialInvalid) as exc:
        v.deliver(bad)
    assert exc.value.code == "credential_invalid"
    assert v.snapshot() is None
    if isinstance(bad, str) and bad.strip():
        assert bad not in str(exc.value)


def test_limite_exato_de_512_bytes():
    v = CredentialVault()
    v.deliver("a" * 512)
    with pytest.raises(CredentialInvalid):
        v.deliver("é" * 257)  # 514 bytes


def test_repr_str_pickle_copy_nao_expoem_a_chave():
    v = CredentialVault()
    v.deliver(KEY)
    for text in (repr(v), str(v), f"{v}", f"{v!r}"):
        assert KEY not in text and KEY[-4:] not in text
    with pytest.raises(TypeError):
        pickle.dumps(v)
    with pytest.raises(TypeError):
        copy.deepcopy(v)
    with pytest.raises(TypeError):
        json.dumps(v)
    assert not hasattr(v, "__dict__")


def test_mascara_chave_inteira_e_trechos():
    msg = f"erro: a chave {KEY} foi recusada; trecho {KEY[3:20]} também; fim"
    out = mask_text(msg, KEY)
    assert KEY not in out and KEY[3:20] not in out
    assert "erro: a chave ***" in out and out.endswith("fim")


def test_mascara_ecoada_em_erro_do_provedor():
    v = CredentialVault()
    v.deliver(KEY)
    assert KEY not in v.mask(json.dumps({"error": {"message": f"invalid x-api-key: {KEY}"}}))
    assert v.mask("texto sem segredo") == "texto sem segredo"
    CredentialVault().mask("qualquer") == "qualquer"


def test_mascara_nao_mexe_em_palavras_curtas_comuns():
    assert mask_text("de teste de chave", KEY) == "de teste de chave"


def test_chave_curta_so_mascara_inteira():
    assert mask_text("abc12 e abc", "abc12") == "*** e abc"


def test_snapshot_imutavel_quando_a_chave_troca_durante_geracao():
    v = CredentialVault()
    v.deliver(KEY)
    snap = v.snapshot()  # a geração em curso guarda o valor
    v.deliver("outra-chave-qualquer-12345")
    v.clear()
    assert snap == KEY
    assert v.snapshot() is None
