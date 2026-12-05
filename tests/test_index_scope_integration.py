"""Recusas da marca real/teste contra o Postgres de verdade (feature document-index, tarefa 7.1.5; FR-033, SC-007).

Só com `ARTIGO2MD_DB_TESTS=1` e a stack no ar. Todos os bancos usados são TEMPORÁRIOS, criados e apagados pelo
próprio teste: "índice real" aqui é um banco temporário que ficou com a marca `real` da migração (nunca o banco real
da stack, que a suíte só usa para `CREATE DATABASE`). O teste negativo central prova que a limpeza recusa agir sobre
ele e que as linhas do índice continuam lá depois da recusa.
"""
from __future__ import annotations

import asyncio
import re
import secrets

import pytest
import store_db

from artigo2md.store import Store, apply_migrations, errors

pytestmark = store_db.requires_db

# Banco temporário FORA do prefixo de teste: só serve para provar a checagem por nome. Nome próprio, validado antes
# de criar e de apagar (nunca se apaga outra coisa).
PROBE_PATTERN = re.compile(r"^artigo2md_scopeprobe_[0-9a-f]{16}$")
INDEX_TABLES = ("index_requests", "index_runs", "chunks", "index_documents")


def _run(coro):
    return asyncio.run(coro)


async def _count(settings, table: str) -> int:
    connection = await store_db._connect(settings, settings.database)
    try:
        return await connection.fetchval(f"SELECT count(*) FROM {table}")  # `table` é constante deste arquivo
    finally:
        await connection.close()


async def _sql(settings, statement: str) -> None:
    connection = await store_db._connect(settings, settings.database)
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


async def _seed_index(settings) -> None:
    """Um projeto com um pedido de indexação: o suficiente para a limpeza ter o que apagar."""
    async with await Store.open(settings) as store:
        project = await store.create_project("indice-de-teste")
        await store.create_index_request(project.id, "sample", 1)


async def _clear(settings):
    async with await Store.open(settings) as store:
        return await store.clear_test_index()


async def _scope(settings) -> str:
    async with await Store.open(settings) as store:
        return (await store.get_index_scope()).scope


def test_migration_marks_real_and_clear_refuses_on_a_real_marked_index_leaving_every_row(empty_database):
    """NEGATIVO CENTRAL: banco temporário com a marca `real` (nome de teste, mas marca real): a limpeza recusa.

    Banco PRÓPRIO do teste (`empty_database` + migrações aplicadas aqui, marca `real` da 0005), não o banco de sessão
    `migrated_database`: este é compartilhado e outros arquivos gravam projetos nele, o que quebrava a contagem exata
    `{"index_requests": 1, "projects": 1}` quando a suíte de integração rodava junta (13.5.2). A asserção é a mesma."""
    settings = empty_database
    _run(apply_migrations(settings))
    _run(_seed_index(settings))
    before = {"index_requests": _run(_count(settings, "index_requests")), "projects": _run(_count(settings, "projects"))}
    assert before == {"index_requests": 1, "projects": 1}
    assert _run(_scope(settings)) == "real"
    with pytest.raises(errors.IndexScopeRefusedError, match="não está marcado como índice de teste"):
        _run(_clear(settings))
    assert _run(_count(settings, "index_requests")) == 1 and _run(_count(settings, "projects")) == 1
    assert _run(_scope(settings)) == "real"  # a recusa também não mexeu na marca


def test_prepare_marks_test_and_clear_then_deletes_only_the_index(prepared_test_database):
    settings = prepared_test_database
    assert _run(_scope(settings)) == "test"
    _run(_seed_index(settings))
    outcome = _run(_clear(settings))
    assert outcome.requests == 1 and (outcome.chunks, outcome.runs, outcome.documents) == (0, 0, 0)
    assert all(_run(_count(settings, table)) == 0 for table in INDEX_TABLES)
    assert _run(_count(settings, "projects")) == 1  # projetos e documentos não são índice


def test_missing_or_unreadable_mark_fails_closed(prepared_test_database):
    settings = prepared_test_database
    _run(_seed_index(settings))
    # Marca ilegível: fora do domínio (o CHECK é derrubado só neste banco temporário para simular o dano).
    _run(_sql(settings, "ALTER TABLE index_scope DROP CONSTRAINT index_scope_scope_check"))
    _run(_sql(settings, "UPDATE index_scope SET scope = 'talvez'"))
    for operation in (_scope, _clear):
        with pytest.raises(errors.IndexScopeError, match="ausente ou ilegível"):
            _run(operation(settings))
    # Marca ausente: nenhuma linha.
    _run(_sql(settings, "DELETE FROM index_scope"))
    for operation in (_scope, _clear):
        with pytest.raises(errors.IndexScopeError, match="ausente ou ilegível"):
            _run(operation(settings))

    async def prepare():
        async with await Store.open(settings) as store:
            await store.mark_index_scope_test()

    with pytest.raises(errors.IndexScopeError, match="ausente ou ilegível"):
        _run(prepare())  # o preparo não cria a marca que falta
    assert _run(_count(settings, "index_scope")) == 0
    assert _run(_count(settings, "index_requests")) == 1


def test_only_the_name_wrong_database_refuses_prepare_and_clear(db_base_settings):
    """Banco fora do prefixo `artigo2md_test_`: o preparo recusa sem marcar e a limpeza recusa mesmo com marca
    `test` forçada à mão (as duas checagens são independentes)."""
    name = f"artigo2md_scopeprobe_{secrets.token_hex(8)}"
    assert PROBE_PATTERN.fullmatch(name) and name != db_base_settings.database

    async def admin(statement: str) -> None:
        connection = await store_db._connect(db_base_settings, db_base_settings.database)
        try:
            await connection.execute(statement)
        finally:
            await connection.close()

    import dataclasses

    settings = dataclasses.replace(db_base_settings, database=name)  # sem `settings_for`: o nome é o do sonda
    _run(admin(f"CREATE DATABASE {store_db.quote_ident(name)}"))
    try:
        _run(apply_migrations(settings))
        _run(_seed_index(settings))

        async def prepare():
            async with await Store.open(settings) as store:
                await store.mark_index_scope_test()

        with pytest.raises(errors.IndexScopeRefusedError, match="não é o de um banco de teste"):
            _run(prepare())
        assert _run(_scope(settings)) == "real"  # nada foi marcado
        with pytest.raises(store_db.UnsafeTargetError):
            _run(store_db.prepare_test_index(settings))  # o ambiente de teste nem chega a conectar

        _run(_sql(settings, "UPDATE index_scope SET scope = 'test'"))  # só a marca "test", nome errado
        with pytest.raises(errors.IndexScopeRefusedError, match="não é o de um banco de teste"):
            _run(_clear(settings))
        assert _run(_count(settings, "index_requests")) == 1  # nada apagado
    finally:
        assert PROBE_PATTERN.fullmatch(name)
        _run(admin(f"DROP DATABASE IF EXISTS {store_db.quote_ident(name)} WITH (FORCE)"))


def test_test_environment_refuses_the_configured_real_database_without_connecting(db_base_settings):
    """A configuração da stack (`POSTGRES_DB`, o banco real) nunca vira alvo de teste: recusa antes de conectar."""
    with pytest.raises(store_db.UnsafeTargetError, match="nada foi lido nem escrito"):
        store_db.refuse_real_target(db_base_settings)
    with pytest.raises(store_db.UnsafeTargetError):
        store_db.settings_for(db_base_settings, db_base_settings.database)
