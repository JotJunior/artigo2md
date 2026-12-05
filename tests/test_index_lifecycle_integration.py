"""Ciclo de vida do acervo no Postgres real (document-index, FASE 11; FR-008, FR-009, FR-027, FR-032, FR-035).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a ISOLADA do worktree, nunca a do operador). Banco temporário por
teste (`empty_database` + migrações aplicadas aqui), nunca o da sessão compartilhada. Os cenários são os mesmos do fake
(tests/index_lifecycle_scenarios.py), incluindo a leitura concorrente durante a troca atômica do ponteiro.
"""
from __future__ import annotations

import asyncio

import pytest
from index_lifecycle_scenarios import SCENARIOS
from store_db import requires_db

from artigo2md.store import Store, apply_migrations

pytestmark = requires_db


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda fn: fn.__name__)
def test_lifecycle_on_postgres(empty_database, scenario):
    async def main():
        await apply_migrations(empty_database)
        store = await Store.open(empty_database)
        try:
            await scenario(store)
        finally:
            await store.close()

    asyncio.run(main())
