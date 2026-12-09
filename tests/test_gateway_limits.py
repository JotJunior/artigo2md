"""Limite de requisições, lock por token e gerações simultâneas (chat-gateway, tarefa 3.3) com relógio injetável."""
from __future__ import annotations

import asyncio

import pytest

from artigo2md.api.gateway import limits


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def limiter(limit=3, window=60.0):
    clock = Clock()
    return limits.SlidingWindowLimiter(limit, window, clock), clock


def test_requests_inside_the_limit_are_never_refused_and_the_excess_is():
    bucket, clock = limiter(limit=3)
    assert [bucket.acquire(1).allowed for _ in range(3)] == [True, True, True]
    refused = bucket.acquire(1)
    assert refused.allowed is False and refused.retry_after == 60  # nenhum instante liberou ainda
    clock.now += 20
    assert bucket.acquire(1).retry_after == 40  # ceil(inst_mais_antigo + W - agora) = 40
    clock.now += 39.2
    assert bucket.acquire(1).retry_after == 1  # mínimo de 1 s, nunca 0
    clock.now += 0.8  # os três instantes (todos em t0) completam W segundos juntos: liberam as três vagas
    assert [bucket.acquire(1).allowed for _ in range(4)] == [True, True, True, False]


def test_retry_after_is_ceiling_and_at_least_one():
    bucket, clock = limiter(limit=1, window=10)
    bucket.acquire(1)
    clock.now += 9.01
    assert bucket.acquire(1).retry_after == 1
    clock.now = 1000.0 + 0.5
    assert bucket.acquire(1).retry_after == 10  # ceil(9.5) = 10


def test_sliding_window_has_no_boundary_burst():
    bucket, clock = limiter(limit=2, window=60)
    assert bucket.acquire(1).allowed
    clock.now += 59
    assert bucket.acquire(1).allowed  # 2 em 59 s
    clock.now += 1  # o primeiro saiu (idade 60), o segundo ainda conta
    assert bucket.acquire(1).allowed
    assert not bucket.acquire(1).allowed  # janela fixa deixaria passar até 2L na fronteira; aqui não
    admitted = []
    for _ in range(300):  # qualquer intervalo de W segundos admite no máximo L
        clock.now += 1
        admitted.append((clock.now, bucket.acquire(1).allowed))
    stamps = [t for t, ok in admitted if ok]
    assert all(sum(1 for u in stamps if t <= u < t + 60) <= 2 for t in stamps)


def test_refusals_do_not_consume_the_bucket_and_tokens_are_independent():
    bucket, clock = limiter(limit=1)
    assert bucket.acquire(1).allowed and bucket.acquire(2).allowed
    for _ in range(50):
        assert not bucket.acquire(1).allowed
    clock.now += 60
    assert bucket.acquire(1).allowed  # as 50 recusas não prolongaram o bloqueio


def test_forget_drops_the_state_and_memory_is_bounded_by_the_limit():
    bucket, clock = limiter(limit=4)
    for token_id in range(100):
        bucket.acquire(token_id)
    assert bucket.tracked_keys() == 100
    for token_id in range(100):
        bucket.forget(token_id)
    assert bucket.tracked_keys() == 0
    for _ in range(1000):
        bucket.acquire(1)
        clock.now += 0.01
    assert len(bucket._buckets[1]) <= 4  # no máximo L instantes por chave


@pytest.mark.parametrize("args", [(0, 60), (-1, 60), (True, 60), (1.5, 60), (1, 0), (1, -5), (1, True), (1, "60")])
def test_limiter_rejects_invalid_configuration(args):
    with pytest.raises(ValueError):
        limits.SlidingWindowLimiter(*args)


def test_generation_policy_and_slot_use_the_larger_of_database_and_memory():
    policy = limits.GenerationPolicy(1)
    assert limits.generation_slot_available(0, 0, policy)
    assert not limits.generation_slot_available(1, 0, policy) and not limits.generation_slot_available(0, 1, policy)
    assert limits.generation_slot_available(2, 0, limits.GenerationPolicy(3))
    assert not limits.generation_slot_available(2, 3, limits.GenerationPolicy(3))
    for bad in (0, -1, True, 1.5):
        with pytest.raises(ValueError):
            limits.GenerationPolicy(bad)


def test_registry_tracks_generations_per_token_and_forgets_on_revocation():
    registry = limits.GenerationRegistry()
    registry.register(1, 10)
    registry.register(1, 11)
    registry.register(2, 20)
    assert registry.count(1) == 2 and registry.conversations(1) == [10, 11] and registry.count(3) == 0
    registry.finish(1, 10)
    registry.finish(1, 999)  # idempotente
    assert registry.conversations(1) == [11]
    registry.forget(1)
    assert registry.count(1) == 0 and registry.count(2) == 1  # outro token não é afetado


def test_token_lock_serializes_the_same_token_and_not_different_tokens():
    async def main():
        locks = limits.TokenLocks()
        order: list[str] = []

        async def worker(token_id, name, hold):
            async with locks.lock_for(token_id):
                order.append(f"{name}+")
                await asyncio.sleep(hold)
                order.append(f"{name}-")

        await asyncio.gather(worker(1, "a", 0.05), worker(1, "b", 0), worker(2, "c", 0))
        return order, locks

    order, locks = asyncio.run(main())
    assert order.index("a-") < order.index("b+")  # mesmo token: serializado
    assert order.index("c+") < order.index("a-")  # outro token: não espera
    assert locks.tracked() == 2


def test_forget_never_removes_a_lock_that_is_held():
    async def main():
        locks = limits.TokenLocks()
        lock = locks.lock_for(1)
        async with lock:
            locks.forget(1)
            held = locks.tracked()
        locks.forget(1)
        return held, locks.tracked(), locks.lock_for(1) is not lock

    assert asyncio.run(main()) == (1, 0, True)
