"""`Services.get_gateway` (chat-gateway, tarefa 3.5.1): um serviço por processo, montado da configuração da API."""
from __future__ import annotations

import asyncio
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from artigo2md.api.deps import Services
from artigo2md.api.errors import ApiError
from artigo2md.api.gateway.service import GatewayService, UNATTRIBUTED_COALESCE_SECONDS
from artigo2md.api.settings import ApiSettings
from fake_store import FakeStore


def settings(**env: str) -> ApiSettings:
    return ApiSettings.from_env(env, Path("/nonexistent-cwd-for-tests"))


def test_the_service_is_built_once_and_reflects_the_configured_limits():
    env = {
        "ARTIGO2MD_GATEWAY_UNPRICED_LIMIT": "5", "ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS": "30",
        "ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD": "2.5", "ARTIGO2MD_GATEWAY_RATE_LIMIT": "10",
        "ARTIGO2MD_GATEWAY_RATE_WINDOW_SECONDS": "30", "ARTIGO2MD_GATEWAY_MAX_CONCURRENT_GENERATIONS": "2",
        "ARTIGO2MD_GATEWAY_ACCESS_RECORDS_CAP": "500", "ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE": "20",
    }
    services = Services(settings(**env), store=FakeStore())

    async def run():
        return await asyncio.gather(services.get_gateway(), services.get_gateway(), services.get_gateway())

    first, second, third = asyncio.run(run())
    assert first is second is third and isinstance(first, GatewayService)
    policy = first.policy
    assert (policy.issue.max_validity_days, policy.issue.max_cost_cap_usd) == (30, Decimal("2.5"))
    assert policy.usage.unpriced_limit == 5 and policy.generations.max_concurrent == 2
    assert (policy.rate_limit, policy.rate_window_seconds) == (10, 30.0)
    assert (policy.access.unattributed_cap, policy.access.max_batch) == (500, 20)
    assert policy.access.coalesce_window == timedelta(seconds=UNATTRIBUTED_COALESCE_SECONDS)


def test_a_store_that_fails_to_open_leaves_nothing_cached_and_the_next_call_retries():
    attempts = []

    async def factory(_settings):
        attempts.append(1)
        if len(attempts) == 1:
            raise ApiError("database_unavailable")
        return FakeStore()

    services = Services(settings(), store_factory=factory)

    async def run():
        with pytest.raises(ApiError):
            await services.get_gateway()
        return await services.get_gateway()

    assert isinstance(asyncio.run(run()), GatewayService) and len(attempts) == 2


def test_close_drops_the_in_memory_state():
    services = Services(settings(), store=FakeStore())

    async def run():
        await services.get_gateway()
        await services.close()

    asyncio.run(run())
    assert services._gateway is None
