"""Limites do plano de controle: requisições por token, lock por token e gerações simultâneas (research D6 e D7).

Estado em memória do processo da API (limite conhecido: reinicia com ela; com mais de um processo o lock por token não
vale, a segunda barreira de gerações do banco continua). **Sem limite global** de gerações simultâneas nem de tokens
ativos: o operador aceitou o risco (tarefa 1.9.3, dec-046); o limite é POR TOKEN. Algoritmo da janela (tarefa 1.3,
dec-039): janela deslizante por registro de instantes; em qualquer intervalo de `W` segundos passam no máximo `L`
pedidos, e `Retry-After` = `ceil(instante_mais_antigo + W - agora)` em segundos inteiros, no mínimo 1.
"""
from __future__ import annotations

import asyncio
import math
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class RateDecision:
    allowed: bool
    retry_after: int = 0  # segundos inteiros; só quando recusado


class SlidingWindowLimiter:
    """No máximo `limit` pedidos aceitos por chave em qualquer janela de `window_seconds`. Só pedidos ACEITOS entram
    no balde (a recusa não consome). Memória: no máximo `limit` instantes por chave; a chave some em `forget`."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit precisa ser um inteiro maior ou igual a 1.")
        if not isinstance(window_seconds, (int, float)) or isinstance(window_seconds, bool) or window_seconds <= 0:
            raise ValueError("window_seconds precisa ser positivo.")
        self._limit = limit
        self._window = float(window_seconds)
        self._clock = clock
        self._buckets: dict[int, deque[float]] = {}

    def acquire(self, key: int) -> RateDecision:
        now = self._clock()
        bucket = self._buckets.setdefault(key, deque())
        while bucket and now - bucket[0] >= self._window:
            bucket.popleft()
        if len(bucket) >= self._limit:
            return RateDecision(False, max(1, math.ceil(bucket[0] + self._window - now)))
        bucket.append(now)
        return RateDecision(True)

    def forget(self, key: int) -> None:
        self._buckets.pop(key, None)

    def tracked_keys(self) -> int:
        return len(self._buckets)


class TokenLocks:
    """Um `asyncio.Lock` por token: serializa a decisão (teto, sem custo calculado, gerações) com o início da geração
    e a revogação. Uma entrada por token usado; `forget` só remove lock livre."""

    def __init__(self) -> None:
        self._locks: dict[int, asyncio.Lock] = {}

    def lock_for(self, token_id: int) -> asyncio.Lock:
        lock = self._locks.get(token_id)
        if lock is None:
            lock = self._locks[token_id] = asyncio.Lock()
        return lock

    def forget(self, token_id: int) -> None:
        lock = self._locks.get(token_id)
        if lock is not None and not lock.locked():
            del self._locks[token_id]

    def tracked(self) -> int:
        return len(self._locks)


@dataclass(frozen=True)
class GenerationPolicy:
    """Gerações simultâneas por token: **[PROPOSTA/POLÍTICA — operador, dec-024]** padrão 1, configurável (>= 1)."""

    max_concurrent: int

    def __post_init__(self) -> None:
        if isinstance(self.max_concurrent, bool) or not isinstance(self.max_concurrent, int) or self.max_concurrent < 1:
            raise ValueError("max_concurrent precisa ser um inteiro maior ou igual a 1.")


def generation_slot_available(active_in_database: int, active_in_memory: int, policy: GenerationPolicy) -> bool:
    """Etapa E11: vale o MAIOR entre a contagem do banco (mensagens `generating` das conversas do token) e a da
    memória deste processo (gerações já registradas e ainda não visíveis no banco): duas barreiras."""
    return max(active_in_database, active_in_memory) < policy.max_concurrent


class GenerationRegistry:
    """Gerações em andamento por token (id da conversa), para a revogação encerrá-las sob o mesmo lock. Não cancela
    nada sozinho: quem revoga recebe os ids e chama `ChatEngine.cancel` de cada um."""

    def __init__(self) -> None:
        self._active: dict[int, set[int]] = {}

    def register(self, token_id: int, conversation_id: int) -> None:
        self._active.setdefault(token_id, set()).add(conversation_id)

    def finish(self, token_id: int, conversation_id: int) -> None:
        conversations = self._active.get(token_id)
        if conversations is not None:
            conversations.discard(conversation_id)
            if not conversations:
                del self._active[token_id]

    def count(self, token_id: int) -> int:
        return len(self._active.get(token_id, ()))

    def conversations(self, token_id: int) -> list[int]:
        return sorted(self._active.get(token_id, ()))

    def forget(self, token_id: int) -> None:
        self._active.pop(token_id, None)
