"""Persistência da trava contra remoção em massa sobre o `FakeStore` (document-index, tarefa 10.1.5; FR-027 a FR-032).

Os mesmos cenários rodam no Postgres real em tests/test_index_guard_integration.py (`ARTIGO2MD_DB_TESTS=1`). Sem
Docker, sem rede e sem relógio externo.
"""
from __future__ import annotations

import asyncio

import pytest
from fake_store import FakeStore
from index_guard_scenarios import SCENARIOS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda fn: fn.__name__)
def test_guard_persistence_on_the_fake_store(scenario):
    store = FakeStore(index_scope="real")

    async def wait() -> None:
        store._state.clock += 5_000_000  # 5 s do relógio interno: vence ttl e janela de 30 ms

    asyncio.run(scenario(store, wait))
