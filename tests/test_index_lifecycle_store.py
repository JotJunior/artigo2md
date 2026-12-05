"""Ciclo de vida do acervo no `FakeStore` (document-index, FASE 11; FR-008, FR-009, FR-027, FR-032, FR-035).

Os mesmos cenários rodam no Postgres real em tests/test_index_lifecycle_integration.py (`ARTIGO2MD_DB_TESTS=1`). Sem
Docker, sem rede e sem relógio externo.
"""
from __future__ import annotations

import asyncio

import pytest
from fake_store import FakeStore
from index_lifecycle_scenarios import SCENARIOS


@pytest.mark.parametrize("scenario", SCENARIOS, ids=lambda fn: fn.__name__)
def test_lifecycle_on_the_fake_store(scenario):
    asyncio.run(scenario(FakeStore(index_scope="real")))
