"""Limite de recusas por origem e proteção contra adivinhação de token (chat-gateway, tarefa 6.5; research D5 e D7; FR-019;
checklists/security.md CHK024; Plan, Riscos 3).

Estado EM MEMÓRIA do processo do gateway (reinicia com ele). Algoritmo único da janela (tarefa 1.3, dec-039): janela
deslizante por registro de instantes. Em qualquer intervalo de `W` segundos entram no máximo `L` recusas por origem;
`Retry-After` = `ceil(instante_mais_antigo + W - agora)` em segundos inteiros, no mínimo 1. Valores padrão
**[POLÍTICA — operador, dec-024]**: `L` = 10, `W` = 60 s, `M` = 10 000 origens, balde global = 10 vezes `L` na mesma janela.

Estruturas, todas de tamanho limitado:
- balde por origem: no máximo `L` instantes; no máximo `M` origens (LRU: estourar `M` descarta as MAIS ANTIGAS, nunca cresce);
- balde global de recusas (não depende do IP): no máximo `10 * L` instantes;
- tokens já validados na janela: guardados só por DIGEST (nunca o token), no máximo `M` (LRU).

O que entra nos baldes são as recusas de CREDENCIAL (formato inválido, ou `401 gateway_token_invalid` da API). A recusa por
limite (429) não entra: senão quem insiste nunca se recuperaria. Só pedidos de credencial inválida são limitados (FR-019).

Regra de não-bloqueio (achado de revisão de segurança, research D7): o balde global só freia origens que JÁ têm ao menos uma
recusa recente; uma origem sem recusa recente NUNCA é barrada por ele. Um pedido com token JÁ VALIDADO na janela (a API o
aceitou há menos de `W` s) nunca é barrado por balde nenhum: apresentar credencial válida não é adivinhar, e sem isso um ator
sem credencial esgotaria o balde e negaria o serviço a quem tem token. Um token revogado ou expirado deixa de valer aqui na
primeira recusa da API (`forget_validated`).

LIMITAÇÃO DECLARADA (origem forjável): a origem é `CF-Connecting-IP` quando presente e válido, senão o endereço do par
(research D5). Quem alcança o gateway pela rede do compose pode forjar o cabeçalho, e atrás do túnel ele é só informativo
(a documentação lida diz que só se confia nele depois de autenticar a conexão Cloudflare -> origem). Logo o limite por
origem é defesa em profundidade e proteção de capacidade, não a barreira principal (esta é o tamanho do token, 256 bits,
research D3). Quem gira IPs forjados paga, por origem nova, uma consulta por hash à API: custo limitado pela capacidade da
API e registrado como limite conhecido.

`GET /health` NÃO é uma recusa, responde sem I/O e fica FORA do limite (decisão da tarefa 1.2, dec-038): ver `applies_to`.
"""
from __future__ import annotations

import hashlib
import ipaddress
import math
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from dataclasses import dataclass

from starlette.types import Scope

GLOBAL_FACTOR = 10  # balde global = 10 vezes o limite por origem na mesma janela (research D7, POLÍTICA dec-024)
EXEMPT_ROUTES = frozenset({("GET", "/health")})  # decisão da tarefa 1.2 (dec-038)
_CLIENT_IP_HEADER = b"cf-connecting-ip"


@dataclass(frozen=True)
class OriginDecision:
    allowed: bool
    retry_after: int = 0  # segundos inteiros (>= 1); só quando recusado


ALLOWED = OriginDecision(True)


def client_origin(scope: Scope) -> str | None:
    """IP de origem do pedido: `CF-Connecting-IP` (exatamente um cabeçalho, IP válido), senão o endereço do par. Só IP
    válido, em forma canônica; qualquer outro texto é descartado (nunca registrado nem usado como chave). `None` quando
    nenhum dos dois é um IP."""
    values = [value for key, value in scope.get("headers", ()) if key == _CLIENT_IP_HEADER]
    candidates: list[str] = []
    if len(values) == 1:
        candidates.append(values[0].decode("latin-1"))
    peer = scope.get("client")
    if peer and peer[0]:
        candidates.append(str(peer[0]))
    for text in candidates:
        try:
            return str(ipaddress.ip_address(text.strip()))
        except ValueError:
            continue
    return None


def token_digest(token: str) -> str:
    """Digest do token para a lista de já validados: o token nunca fica em memória guardada por este módulo."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class OriginLimiter:
    def __init__(
        self, limit: int = 10, window_seconds: float = 60.0, max_origins: int = 10_000,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
            raise ValueError("limit precisa ser um inteiro maior ou igual a 1.")
        if isinstance(max_origins, bool) or not isinstance(max_origins, int) or max_origins < 1:
            raise ValueError("max_origins precisa ser um inteiro maior ou igual a 1.")
        if isinstance(window_seconds, bool) or not isinstance(window_seconds, (int, float)) or not 0 < window_seconds < float("inf"):
            raise ValueError("window_seconds precisa ser positivo.")
        self._limit = limit
        self._global_limit = GLOBAL_FACTOR * limit
        self._window = float(window_seconds)
        self._max_origins = max_origins
        self._clock = clock
        self._origins: OrderedDict[str | None, deque[float]] = OrderedDict()  # do mais antigo ao mais recente
        self._global: deque[float] = deque()
        self._validated: OrderedDict[str, float] = OrderedDict()  # digest -> instante em que deixa de valer

    # ── quais pedidos entram ───────────────────────────────────────────────────
    @staticmethod
    def applies_to(method: str, path: str) -> bool:
        """`False` para `GET /health` (decisão 1.2, dec-038): não é recusa, não toca API nem banco, não é canal de exaustão."""
        return (method.upper(), path) not in EXEMPT_ROUTES

    # ── consulta (etapa E3) ────────────────────────────────────────────────────
    def check(self, origin: str | None, token: str | None = None) -> OriginDecision:
        """Etapa E3. Não consome nada: só as recusas de credencial (`record_refusal`) entram nos baldes."""
        now = self._clock()
        if token is not None and self._is_validated(token_digest(token), now):
            return ALLOWED  # token já validado na janela: nunca barrado (regra de não-bloqueio)
        bucket = self._purged(origin, now)
        if not bucket:
            return ALLOWED  # sem recusa recente nesta origem: nem o balde global a freia
        if len(bucket) >= self._limit:
            return self._refusal(bucket[0], now)
        self._purge_global(now)
        if len(self._global) >= self._global_limit:
            return self._refusal(self._global[0], now)
        return ALLOWED

    # ── registro ───────────────────────────────────────────────────────────────
    def record_refusal(self, origin: str | None, token: str | None = None) -> None:
        """Uma recusa de credencial (formato inválido, ou `401 gateway_token_invalid` da API). O balde guarda no máximo
        `L` instantes (já recusando ao chegar a `L`, guardar mais não muda nada) e o global no máximo `10 * L`."""
        now = self._clock()
        if token is not None:
            self.forget_validated(token)  # a API acabou de recusá-lo: deixa de ser "validado"
        bucket = self._purged(origin, now, create=True)
        if len(bucket) < self._limit:
            bucket.append(now)
        self._purge_global(now)
        if len(self._global) < self._global_limit:
            self._global.append(now)
        while len(self._origins) > self._max_origins:
            self._origins.popitem(last=False)  # descarta a origem menos recentemente vista

    def mark_validated(self, token: str) -> None:
        """A API aceitou o token agora: por `W` segundos ele não é barrado por balde nenhum."""
        now = self._clock()
        digest = token_digest(token)
        self._validated.pop(digest, None)
        self._validated[digest] = now + self._window
        while len(self._validated) > self._max_origins:
            self._validated.popitem(last=False)

    def forget_validated(self, token: str) -> None:
        self._validated.pop(token_digest(token), None)

    # ── internos ───────────────────────────────────────────────────────────────
    def _is_validated(self, digest: str, now: float) -> bool:
        until = self._validated.get(digest)
        if until is None:
            return False
        if now >= until:
            del self._validated[digest]
            return False
        return True

    def _purged(self, origin: str | None, now: float, *, create: bool = False) -> deque[float]:
        bucket = self._origins.get(origin)
        if bucket is None:
            if not create:
                return deque()
            bucket = self._origins[origin] = deque()
        while bucket and now - bucket[0] >= self._window:
            bucket.popleft()
        if create:
            self._origins.move_to_end(origin)
        elif not bucket:
            del self._origins[origin]  # origem sem recusa recente não ocupa lugar
        return bucket

    def _purge_global(self, now: float) -> None:
        while self._global and now - self._global[0] >= self._window:
            self._global.popleft()

    def _refusal(self, oldest: float, now: float) -> OriginDecision:
        return OriginDecision(False, max(1, math.ceil(oldest + self._window - now)))

    # ── observabilidade para testes ─────────────────────────────────────────────
    def tracked_origins(self) -> int:
        return len(self._origins)

    def tracked_validated(self) -> int:
        return len(self._validated)
