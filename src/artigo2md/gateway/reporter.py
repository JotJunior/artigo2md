"""Relator de registros de acesso do gateway (chat-gateway, tarefa 6.6; research D8; contrato interno `POST
/v1/gateway-engine/access-records`; FR-020, FR-021, SC-008).

O gateway relata à API SÓ o que ele mesmo encerra sem chamar a API (token ausente, repetido ou fora do formato, rota ou
método inexistente, `Origin` recusado, origem bloqueada, `Host` malformado, 413, 415, 422 de domínio, API inalcançável, 500 dele); o que a
API atende ou recusa ela grava (`source = 'api'`). `GET /health` NÃO é relatado.

Garantias:
- NUNCA entra conteúdo: cada relato tem só método de conjunto fixo, rota-MODELO (ou `unmatched`, nunca o caminho cru),
  status, `outcome` da lista fechada, IP válido (ou nulo) e contagem. Token, cabeçalhos, corpo, pergunta, resposta e trecho
  não chegam aqui nem ao log (só contagens).
- `report()` é síncrono, O(1) e NUNCA levanta nem faz I/O: a falha ou a lentidão do envio nunca derrubam nem atrasam o
  pedido do cliente (o envio roda em tarefa de fundo, `start()`).
- Fila LIMITADA (`queue_size`, padrão 1000): ao encher, descarta o relato MAIS ANTIGO e incrementa o contador de descarte
  (`dropped`), que só vai ao log como número (US5 cenário 5). Nunca cresce sem controle.
- Envio em lote de no máximo `batch_size` (padrão 100); o que passa disso é dividido em vários lotes. Lote que falhou
  (API fora do ar, recusa) volta ao INÍCIO da fila para o próximo envio; nada é repetido na hora.
- Recusas por limite de origem (`origin_blocked`) são agregadas: UM relato por (origem, janela) com `occurrences = n`, para
  uma rajada não virar milhares de linhas (desvio controlado de "um registro por pedido", research D8).
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from starlette.types import Scope

from .origin_limiter import client_origin
from .routes import MAX_ID_DIGITS

logger = logging.getLogger("artigo2md.gateway")

# Conjuntos fechados do contrato (`gateway-engine-http.md`, `access-records`; `data-model.md`, AccessRecord).
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
UNMATCHED_ROUTE = "unmatched"
# `outcome` que o gateway encerra sozinho, com os status que cada um admite (`unavailable` cobre 503 e o 500 mapeado; `validation_failed` é o 422 de domínio que o gateway decide sozinho).
REPORTABLE_OUTCOMES: dict[str, frozenset[int]] = {
    "token_invalid": frozenset({401}),
    "route_not_found": frozenset({404}),
    "origin_not_allowed": frozenset({403}),
    "origin_blocked": frozenset({429}),
    "invalid_request": frozenset({400}),
    "validation_failed": frozenset({422}),
    "payload_too_large": frozenset({413}),
    "unsupported_media_type": frozenset({415}),
    "unavailable": frozenset({503, 500}),
    "internal_error": frozenset({500}),
}
# Código de erro da borda -> `outcome`, só para o que o gateway decide sozinho (gancho `EdgeGuard.on_refusal` e 404 de rota).
# Os demais (`token_invalid` por formato, `origin_blocked`, `unavailable`) o chamador relata com `report(...)`.
CODE_TO_OUTCOME = {
    "origin_not_allowed": "origin_not_allowed",
    "invalid_request": "invalid_request",
    "payload_too_large": "payload_too_large",
    "unsupported_media_type": "unsupported_media_type",
    "not_found": "route_not_found",
}
# O id do caminho tem o mesmo teto de dígitos do roteador (`MAX_ID_DIGITS`): acima dele a rota não existe (`unmatched`).
_ID = f"[0-9]{{1,{MAX_ID_DIGITS}}}"
_ROUTE_PATTERNS = (
    (re.compile(r"/v1/conversations"), "/v1/conversations"),
    (re.compile(rf"/v1/conversations/{_ID}"), "/v1/conversations/{conversation_id}"),
    (re.compile(rf"/v1/conversations/{_ID}/messages"), "/v1/conversations/{conversation_id}/messages"),
)
HEALTH_PATH = "/health"
DEFAULT_QUEUE_SIZE = 1000
DEFAULT_BATCH_SIZE = 100
DEFAULT_FLUSH_SECONDS = 5.0
DEFAULT_COALESCE_SECONDS = 60.0

Sender = Callable[[list[dict[str, Any]]], Awaitable[bool]]


def route_model(path: str) -> str:
    """Modelo externo da rota, ou `unmatched`: o caminho cru (com ids) nunca vai ao relato."""
    for pattern, model in _ROUTE_PATTERNS:
        if pattern.fullmatch(path):
            return model
    return UNMATCHED_ROUTE


def _is_health(method: object, path: str) -> bool:
    """`GET /health` não gera registro (decisão 1.2, dec-038); outro método nele é rota inexistente e é relatado."""
    return path == HEALTH_PATH and isinstance(method, str) and method.upper() == "GET"


def normalize_method(method: object) -> str:
    return method.upper() if isinstance(method, str) and method.upper() in METHODS else "OTHER"


@dataclass
class _Pending:
    occurred_at: datetime
    method: str
    route: str
    status: int
    outcome: str
    origin: str | None
    occurrences: int
    seen_at: float  # relógio monotônico da primeira ocorrência (janela de agregação)

    def payload(self) -> dict[str, Any]:
        return {
            "occurred_at": self.occurred_at.isoformat(), "method": self.method, "route": self.route, "status": self.status,
            "outcome": self.outcome, "origin": self.origin, "occurrences": self.occurrences,
        }


class AccessReporter:
    def __init__(
        self, sender: Sender, *, queue_size: int = DEFAULT_QUEUE_SIZE, batch_size: int = DEFAULT_BATCH_SIZE,
        flush_seconds: float = DEFAULT_FLUSH_SECONDS, coalesce_seconds: float = DEFAULT_COALESCE_SECONDS,
        clock: Callable[[], float] = time.monotonic, now: Callable[[], datetime] | None = None,
    ) -> None:
        for label, value in (("queue_size", queue_size), ("batch_size", batch_size)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{label} precisa ser um inteiro maior ou igual a 1.")
        for label, number in (("flush_seconds", flush_seconds), ("coalesce_seconds", coalesce_seconds)):
            if isinstance(number, bool) or not isinstance(number, (int, float)) or not 0 < number < float("inf"):
                raise ValueError(f"{label} precisa ser positivo.")
        self._sender = sender
        self._queue_size = queue_size
        self._batch_size = batch_size
        self._flush_seconds = float(flush_seconds)
        self._coalesce = float(coalesce_seconds)
        self._clock = clock
        self._now = now if now is not None else (lambda: datetime.now(timezone.utc))
        self._queue: deque[_Pending] = deque()
        self._index: dict[tuple[str | None, str, str], _Pending] = {}  # origin_blocked ainda na fila, por (origem, método, rota)
        self._lock = asyncio.Lock()
        self._task: asyncio.Task[None] | None = None
        self._logged_drops = 0
        self.dropped = 0  # relatos descartados por fila cheia (só o número; nenhum conteúdo)

    # ── entrada (síncrona, nunca levanta) ──────────────────────────────────────
    def on_refusal(self, code: str, status: int, scope: Scope) -> None:
        """Gancho de `EdgeGuard`: relata a recusa da borda ou o 404 de rota. Código que o gateway não decide sozinho é ignorado."""
        try:
            outcome = CODE_TO_OUTCOME.get(code)
            path = str(scope.get("path", ""))
            if outcome is None or _is_health(scope.get("method"), path):  # `GET /health` não gera registro (dec-038)
                return
            self.report(method=scope.get("method"), path=path, status=status, outcome=outcome, origin=client_origin(scope))
        except Exception:  # noqa: BLE001 - o relato nunca muda a resposta
            logger.warning("gateway: falha ao enfileirar relato de acesso")

    def report(self, *, method: object, path: str, status: int, outcome: str, origin: str | None) -> bool:
        """Enfileira um relato. Devolve `False` (sem levantar) quando o par `outcome`/`status` não é relatável."""
        try:
            if _is_health(method, path) or status not in REPORTABLE_OUTCOMES.get(outcome, frozenset()):
                return False
            item = _Pending(
                self._now(), normalize_method(method), route_model(path), status, outcome, origin, 1, self._clock())
            if outcome == "origin_blocked" and not self._open_aggregate(item):
                return True  # somou-se ao agregado da origem que ainda está na fila
            self._enqueue(item)
            return True
        except Exception:  # noqa: BLE001
            logger.warning("gateway: falha ao enfileirar relato de acesso")
            return False

    def _open_aggregate(self, item: _Pending) -> bool:
        """`False` quando `item` somou-se ao agregado existente (mesma origem, dentro da janela); `True` quando ele passa a ser
        o agregado novo da origem (o chamador o enfileira)."""
        key = (item.origin, item.method, item.route)
        existing = self._index.get(key)
        if existing is not None and item.seen_at - existing.seen_at < self._coalesce:
            existing.occurrences += 1
            return False
        self._index[key] = item
        return True

    def _enqueue(self, item: _Pending) -> None:
        self._queue.append(item)
        self._trim()

    def _trim(self) -> None:
        while len(self._queue) > self._queue_size:
            oldest = self._queue.popleft()  # fila cheia: sai o mais antigo
            self.dropped += oldest.occurrences
            if self._index.get((oldest.origin, oldest.method, oldest.route)) is oldest:
                del self._index[(oldest.origin, oldest.method, oldest.route)]

    # ── envio ──────────────────────────────────────────────────────────────────
    def pending(self) -> int:
        return len(self._queue)

    async def flush(self) -> int:
        """Envia a fila em lotes de no máximo `batch_size`, do mais antigo ao mais novo. Para no primeiro lote que falha
        (ele volta ao INÍCIO da fila). Devolve quantos relatos foram aceitos pela API. Nunca levanta."""
        if self._lock.locked():
            return 0
        sent = 0
        async with self._lock:
            self._log_drops()
            while self._queue:
                batch = [self._queue.popleft() for _ in range(min(self._batch_size, len(self._queue)))]
                for item in batch:  # em voo: deixa de ser alvo de agregação
                    if self._index.get((item.origin, item.method, item.route)) is item:
                        del self._index[(item.origin, item.method, item.route)]
                try:
                    accepted = await self._sender([item.payload() for item in batch])
                except Exception as exc:  # noqa: BLE001 - só o TIPO vai ao log
                    logger.warning("gateway: envio de relatos de acesso falhou (%s)", type(exc).__name__)
                    accepted = False
                if not accepted:
                    self._queue.extendleft(reversed(batch))  # volta ao início, na mesma ordem
                    self._trim()
                    break
                sent += sum(item.occurrences for item in batch)
        return sent

    def _log_drops(self) -> None:
        if self.dropped > self._logged_drops:
            logger.warning("gateway: %d relato(s) de acesso descartado(s) por fila cheia", self.dropped)
            self._logged_drops = self.dropped

    # ── ciclo de vida (tarefa de fundo) ─────────────────────────────────────────
    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.ensure_future(self._run())

    async def _run(self) -> None:
        while True:
            await asyncio.sleep(self._flush_seconds)
            try:
                await self.flush()
            except Exception:  # noqa: BLE001 - nunca derruba a tarefa
                logger.warning("gateway: falha no envio periódico de relatos de acesso")

    async def aclose(self, *, final_timeout: float = 5.0) -> None:
        """Para a tarefa de fundo e tenta UM último envio, sem esperar além de `final_timeout`."""
        task, self._task = self._task, None
        if task is not None:
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        try:
            await asyncio.wait_for(self.flush(), final_timeout)
        except Exception:  # noqa: BLE001
            logger.warning("gateway: relatos de acesso pendentes não foram enviados ao encerrar")
