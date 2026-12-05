"""Persistência da trava contra remoção em massa no Postgres real (document-index, tarefa 10.1.4).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a ISOLADA do worktree, nunca a do operador). Banco temporário por
teste (`empty_database` + migrações aplicadas aqui), nunca o da sessão compartilhada. Os cenários são os mesmos do
fake (tests/index_guard_scenarios.py): dois pedidos simultâneos com o mesmo token (só um consome), token reutilizado,
vencido, de outra operação ou projeto, contagem que mudou e transação desfeita.
"""
from __future__ import annotations

import asyncio

import pytest
from index_guard_scenarios import SCENARIOS
from store_db import requires_db

from artigo2md.store import Store, apply_migrations

pytestmark = requires_db


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda fn: fn.__name__)
def test_guard_persistence_on_postgres(empty_database, scenario):
    async def main():
        await apply_migrations(empty_database)
        store = await Store.open(empty_database)
        try:
            await scenario(store, lambda: asyncio.sleep(0.15))
        finally:
            await store.close()

    asyncio.run(main())
