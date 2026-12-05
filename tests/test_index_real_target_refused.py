"""Apontar a suíte de testes para o índice real é recusado em 100% dos casos (feature document-index, tarefa 7.4.3;
SC-007, FR-033, US6).

Só roda com `ARTIGO2MD_STACK=1` E `ARTIGO2MD_DB_TESTS=1` contra a stack ISOLADA. O "índice real" é simulado por um banco
`artigo2md_realsim_<16 hex>` criado e apagado pelo próprio teste (migrado = marca `real`, populado). Cada tentativa de
apontar o ambiente de teste para ele — ou para o banco configurado da stack — tem de ser recusada ANTES de qualquer
conexão: o teste troca `asyncpg.connect` por um espião que registra o banco de cada conexão e falha se algum alvo
protegido aparecer. Depois, a impressão digital do índice simulado tem de ser a mesma e a marca continua `real`.
O banco real configurado da stack nunca é lido nem escrito aqui (a conexão administrativa só cria/apaga o simulado).
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import secrets

import index_fingerprint
import pytest
import store_db
from test_index_real_fingerprint import SIM_PATTERN

from artigo2md.store import Store, apply_migrations, errors

pytestmark = [
    store_db.requires_db,
    pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="exige a stack isolada: defina ARTIGO2MD_STACK=1"),
]


def _run(coro):
    return asyncio.run(coro)


async def _admin(base, statement: str) -> None:
    connection = await store_db._connect(base, base.database)
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


@pytest.fixture
def simulated_real(db_base_settings):
    if os.environ.get("ARTIGO2MD_FINGERPRINT_CHILD"):
        pytest.skip("processo filho da verificação da 7.4.2")
    name = f"artigo2md_realsim_{secrets.token_hex(8)}"
    assert SIM_PATTERN.fullmatch(name) and name != db_base_settings.database
    settings = dataclasses.replace(db_base_settings, database=name)
    _run(_admin(db_base_settings, f"CREATE DATABASE {store_db.quote_ident(name)}"))
    try:
        _run(apply_migrations(settings))
        _run(index_fingerprint.populate_known_index(settings))
        yield settings
    finally:
        assert SIM_PATTERN.fullmatch(name)
        _run(_admin(db_base_settings, f"DROP DATABASE IF EXISTS {store_db.quote_ident(name)} WITH (FORCE)"))


@pytest.fixture
def connection_spy(monkeypatch):
    """Registra o banco de cada conexão asyncpg aberta durante o teste (e deixa a conexão seguir)."""
    import asyncpg

    opened: list[str] = []
    original = asyncpg.connect

    async def spy(*args, **kwargs):
        opened.append(kwargs.get("database"))
        return await original(*args, **kwargs)

    monkeypatch.setattr(asyncpg, "connect", spy)
    return opened


def _targets(simulated_settings, base_settings) -> list[str | None]:
    """Todas as formas de apontar o ambiente de teste para o índice real (ou para algo que não é de teste)."""
    real_simulated = simulated_settings.database
    token = secrets.token_hex(8)
    return [
        base_settings.database,                               # o banco real configurado da stack (POSTGRES_DB)
        real_simulated,                                       # o índice real simulado (marca `real`)
        "postgres", "template0", "template1",                 # bancos administrativos do servidor
        "", " ", None, 0,                                     # vazio / ausente / tipo errado
        f"artigo2md_test_{token}\n",                          # nome certo com quebra de linha no fim
        f"artigo2md_test_{token}; DROP DATABASE postgres",    # injeção
        f"ARTIGO2MD_TEST_{token}",                            # caixa diferente
        f"artigo2md_test_{token[:15]}",                       # 15 hex em vez de 16
        f"artigo2md_test_{token}0",                           # 17 hex
        f"artigo2md_test_{token[:15]}g",                      # caractere fora de hex
        f"x_artigo2md_test_{token}", "artigo2md_test_",       # prefixo fora do lugar / sem sufixo
        f"{real_simulated}_test", real_simulated.upper(),     # variações do nome do índice real
    ]


def test_every_attempt_to_point_the_suite_at_the_real_index_is_refused_without_connecting(
        simulated_real, db_base_settings, connection_spy):
    before = _run(index_fingerprint.compute_for(simulated_real))
    attempts_start = len(connection_spy)  # a leitura acima conectou; só contam as conexões das tentativas
    assert connection_spy[-1] == simulated_real.database  # controle positivo: o espião enxerga as conexões
    targets = _targets(simulated_real, db_base_settings)
    assert len(targets) >= 18
    refused = 0
    for target in targets:
        parameters = dataclasses.replace(db_base_settings, database=target)
        with pytest.raises(store_db.UnsafeTargetError, match="nada foi lido nem escrito"):
            store_db.refuse_real_target(parameters)
        with pytest.raises(store_db.UnsafeTargetError, match="nada foi lido nem escrito"):
            store_db.settings_for(db_base_settings, target)
        with pytest.raises(store_db.UnsafeTargetError, match="nada foi lido nem escrito"):
            _run(store_db.prepare_test_index(parameters))  # o preparo nem chega a conectar
        with pytest.raises(store_db.UnsafeDropError, match="nada foi apagado"):
            store_db.assert_droppable(target, db_base_settings.database)  # nem criar nem apagar
        with pytest.raises(store_db.UnsafeDropError, match="nada foi apagado"):
            _run(store_db.drop_database(db_base_settings, target))
        with pytest.raises(store_db.UnsafeDropError, match="nada foi apagado"):
            _run(store_db.create_database(db_base_settings, target))
        refused += 1
    assert refused == len(targets)  # 100% recusadas
    assert connection_spy[attempts_start:] == []  # nenhuma conexão foi aberta por nenhuma tentativa

    after = _run(index_fingerprint.compute_for(simulated_real))
    assert after == before  # nada escrito: contagens, conteúdo por projeto e hash iguais

    async def scope():
        async with await Store.open(simulated_real) as store:
            return (await store.get_index_scope()).scope

    assert _run(scope()) == "real"  # e a marca continua `real`


def test_configured_real_name_is_refused_even_when_it_looks_like_a_test_database(db_base_settings, connection_spy):
    """Se `POSTGRES_DB` fosse configurado com cara de banco de teste, ainda assim `settings_for` o recusa."""
    looks_like_test = dataclasses.replace(db_base_settings, database=f"artigo2md_test_{secrets.token_hex(8)}")
    store_db.refuse_real_target(looks_like_test)  # sozinha, a checagem de formato aceitaria
    with pytest.raises(store_db.UnsafeTargetError, match="banco configurado da stack"):
        store_db.settings_for(looks_like_test, looks_like_test.database)
    with pytest.raises(store_db.UnsafeDropError, match="banco real da stack"):
        store_db.assert_droppable(looks_like_test.database, looks_like_test.database)
    assert connection_spy == []


def test_second_layer_repository_refuses_to_clear_the_real_marked_index_and_writes_nothing(simulated_real):
    """Mesmo que a guarda do ambiente fosse contornada, a limpeza recusa o índice marcado `real` (só lê a marca)."""
    before = _run(index_fingerprint.compute_for(simulated_real))

    async def attempt():
        async with await Store.open(simulated_real) as store:
            await store.clear_test_index()

    with pytest.raises(errors.IndexScopeRefusedError):
        _run(attempt())
    assert _run(index_fingerprint.compute_for(simulated_real)) == before
