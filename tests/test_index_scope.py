"""Marca real/teste do índice e limpeza que recusa agir em índice real (feature document-index, tarefa 7.1.4; FR-033).

Sem Docker: o repositório real roda sobre o dublê roteirizado de tests/test_store_repository_unit.py, que registra
cada chamada ao banco (a prova de "nada foi apagado" é a ausência de `DELETE` nas chamadas), e o `FakeStore` repete
as mesmas regras. As recusas contra um Postgres de verdade ficam em tests/test_index_scope_integration.py.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest
import store_db
from fake_store import FakeStore
from test_store_repository_unit import _session

from artigo2md.store import DbSettings, errors
from artigo2md.store.models import is_test_database_name

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
TEST_NAME = "artigo2md_test_0123456789abcdef"
REAL_NAME = "artigo2md"
DELETE_ORDER = (
    "project_index_settings", "index_documents", "chunks", "index_runs",
    "index_removal_confirmations", "index_removals", "index_requests",
)


def _run(coro):
    return asyncio.run(coro)


def _scope_rows(*scopes):
    return [{"scope": scope, "marked_at": NOW} for scope in scopes]


def _deletes(db):
    return [call for call in db.calls if call[1].startswith("DELETE")]


# --- nome do banco ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("name", [TEST_NAME, "artigo2md_test_x"])
def test_names_with_the_test_prefix_are_test_databases(name):
    assert is_test_database_name(name)


@pytest.mark.parametrize(
    "name", ["artigo2md", "artigo2md_test_", "artigo2md_tests_1", "ARTIGO2MD_TEST_1", "x_artigo2md_test_1", "", None, 5, b"artigo2md_test_1"]
)
def test_other_names_are_not_test_databases(name):
    assert not is_test_database_name(name)


# --- limpeza no repositório real (SQL roteirizado) ---------------------------------------------------------------


def test_clear_acts_only_when_mark_is_test_and_name_has_the_prefix_and_deletes_in_fk_order():
    counts = {table: n for n, table in enumerate(DELETE_ORDER, start=1)}
    session, db = _session(
        ("fetch", _scope_rows("test")), ("fetchval", TEST_NAME),
        *[("execute", f"DELETE {counts[table]}") for table in DELETE_ORDER],
    )
    outcome = _run(session.clear_test_index())
    assert [call[1].split()[2] for call in _deletes(db)] == list(DELETE_ORDER)
    assert db.calls[0][1].endswith("FROM index_scope FOR SHARE")  # a marca fica travada até o fim da transação
    assert (outcome.chunks, outcome.runs, outcome.documents, outcome.requests) == (3, 4, 2, 7)


@pytest.mark.parametrize(
    ("rows", "name", "error", "message"),
    [
        (_scope_rows("real"), TEST_NAME, errors.IndexScopeRefusedError, "não está marcado como índice de teste"),
        (_scope_rows("test"), REAL_NAME, errors.IndexScopeRefusedError, "não é o de um banco de teste"),
        (_scope_rows("real"), REAL_NAME, errors.IndexScopeRefusedError, "não está marcado como índice de teste"),
        ([], TEST_NAME, errors.IndexScopeError, "ausente ou ilegível"),
        (_scope_rows("test", "test"), TEST_NAME, errors.IndexScopeError, "ausente ou ilegível"),
        (_scope_rows("talvez"), TEST_NAME, errors.IndexScopeError, "ausente ou ilegível"),
        (_scope_rows(None), TEST_NAME, errors.IndexScopeError, "ausente ou ilegível"),
    ],
)
def test_clear_refuses_and_never_issues_a_delete(rows, name, error, message):
    """Só a marca, só o nome, os dois, marca ausente, ambígua ou ilegível: recusa e nenhum DELETE sai."""
    session, db = _session(("fetch", rows), ("fetchval", name))
    with pytest.raises(error, match=message) as caught:
        _run(session.clear_test_index())
    assert _deletes(db) == []
    assert "artigo2md_test_" not in str(caught.value) and "Recusado" in str(caught.value)


def test_clear_refuses_when_the_database_name_cannot_be_read():
    session, db = _session(("fetch", _scope_rows("test")), ("fetchval", None))
    with pytest.raises(errors.IndexScopeError, match="ausente ou ilegível"):
        _run(session.clear_test_index())
    assert _deletes(db) == []


def test_clear_stops_at_the_first_read_when_the_scope_query_itself_fails():
    session, db = _session(("fetch", errors.StoreDatabaseError("falha do banco")))
    with pytest.raises(errors.StoreError):
        _run(session.clear_test_index())
    assert _deletes(db) == [] and len(db.calls) == 1


def test_get_scope_is_fail_closed():
    session, _ = _session(("fetch", _scope_rows("real")))
    assert _run(session.get_index_scope()).scope == "real"
    for rows in ([], _scope_rows("real", "test"), _scope_rows("x")):
        session, _ = _session(("fetch", rows))
        with pytest.raises(errors.IndexScopeError):
            _run(session.get_index_scope())


# --- preparo (marca de teste) ------------------------------------------------------------------------------------


def test_prepare_checks_the_name_before_writing_anything():
    session, db = _session(("fetchval", REAL_NAME))
    with pytest.raises(errors.IndexScopeRefusedError, match="não é o de um banco de teste"):
        _run(session.mark_index_scope_test())
    assert [call[0] for call in db.calls] == ["fetchval"]  # nenhum UPDATE


def test_prepare_marks_test_after_the_name_passes():
    session, db = _session(("fetchval", TEST_NAME), ("fetchrow", {"scope": "test", "marked_at": NOW}))
    assert _run(session.mark_index_scope_test()).scope == "test"
    assert db.calls[0][1] == "SELECT current_database()"
    assert db.calls[1][1].startswith("UPDATE index_scope SET scope = 'test'") and db.calls[1][2] == ()


def test_prepare_does_not_create_a_missing_mark():
    session, db = _session(("fetchval", TEST_NAME), ("fetchrow", None))
    with pytest.raises(errors.IndexScopeError, match="ausente ou ilegível"):
        _run(session.mark_index_scope_test())
    assert not any(call[1].startswith("INSERT") for call in db.calls)


# --- FakeStore: mesmas regras ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"index_scope": "real"}, errors.IndexScopeRefusedError),
        ({"index_scope": "test", "database_name": REAL_NAME}, errors.IndexScopeRefusedError),
        ({"index_scope": "real", "database_name": REAL_NAME}, errors.IndexScopeRefusedError),
        ({"index_scope": None}, errors.IndexScopeError),
        ({"index_scope": "talvez"}, errors.IndexScopeError),
    ],
)
def test_fake_store_refuses_to_clear_like_the_real_one(kwargs, error):
    async def main():
        store = FakeStore(**kwargs)
        with pytest.raises(error):
            await store.clear_test_index()

    _run(main())


def test_fake_store_prepare_and_clear_flow():
    async def main():
        store = FakeStore()
        assert (await store.get_index_scope()).scope == "real"
        with pytest.raises(errors.IndexScopeRefusedError):
            await store.clear_test_index()  # recém-migrado = real
        assert (await store.mark_index_scope_test()).scope == "test"
        assert (await store.clear_test_index()).chunks == 0
        bad = FakeStore(database_name=REAL_NAME)
        with pytest.raises(errors.IndexScopeRefusedError):
            await bad.mark_index_scope_test()
        assert (await bad.get_index_scope()).scope == "real"  # nada foi marcado

    _run(main())


# --- ambiente de teste: configuração apontada para o índice real (7.1.3) ---------------------------------------------


def _settings(database):
    return DbSettings(host="127.0.0.1", port=5432, user="u", password="senha-ficticia", database=database)


@pytest.mark.parametrize("database", [REAL_NAME, "postgres", "artigo2md_test_", "artigo2md_test_x", "artigo2md_test_0123456789ABCDEF", ""])
def test_test_environment_refuses_a_target_that_is_not_a_test_database_without_connecting(database, monkeypatch):
    import asyncpg

    def explode(*_a, **_k):
        raise AssertionError("não pode conectar")

    monkeypatch.setattr(asyncpg, "connect", explode)
    monkeypatch.setattr(asyncpg, "create_pool", explode)
    with pytest.raises(store_db.UnsafeTargetError, match="nada foi lido nem escrito"):
        store_db.settings_for(_settings(REAL_NAME), database)
    with pytest.raises(store_db.UnsafeTargetError):
        store_db.refuse_real_target(_settings(database))
    with pytest.raises(store_db.UnsafeTargetError):
        _run(store_db.prepare_test_index(_settings(database)))


def test_test_environment_accepts_a_temporary_test_database_name():
    store_db.refuse_real_target(_settings(TEST_NAME))
    assert store_db.settings_for(_settings(REAL_NAME), TEST_NAME).database == TEST_NAME
