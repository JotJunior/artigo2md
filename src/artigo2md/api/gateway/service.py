"""Serviço do plano de controle do gateway: compõe tokens, uso, limites e registros (plan.md; research D2, D4, D6).

Ordem de decisão por pedido (tarefa 1.1, dec-037; `gateway-external-http.md`): E4 formato do token, E5 estado do token,
E6 limite de requisições do token, E7 corpo (rota), E8 escopo/propriedade, E9 teto de custo, E10 limite sem custo
calculado, E11 gerações simultâneas, E12 conversa ocupada/projeto arquivado/assistente (rota). Este serviço implementa
E4 a E6 em `authenticate`, E8 de escopo em `check_scope` e E9 a E11 em `generation_slot`; a primeira recusa responde e
registra, e as seguintes não são avaliadas. O cliente recebe o MESMO 401 para qualquer falha de credencial; a causa real
(`outcome`) vai só ao registro de acesso local.
"""
from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from ...store.models import GatewayToken, GatewayUsage
from . import limits, records, tokens, usage
from .records import AccessPolicy, AccessRecorder
from .tokens import IssuePolicy, IssueRequest

logger = logging.getLogger("artigo2md.api")

TOKEN_INVALID_MESSAGE = "Token inválido ou sem permissão para este acesso."
# outcome -> (status, code do contrato externo, mensagem em português). Estados do token (inexistente, expirado, revogado)
# colapsam no mesmo 401; só o `outcome` do registro os distingue.
REFUSALS: dict[str, tuple[int, str, str]] = {
    "token_invalid": (401, "gateway_token_invalid", TOKEN_INVALID_MESSAGE),
    "token_expired": (401, "gateway_token_invalid", TOKEN_INVALID_MESSAGE),
    "token_revoked": (401, "gateway_token_invalid", TOKEN_INVALID_MESSAGE),
    "project_not_allowed": (403, "gateway_project_not_allowed", "O projeto informado não está liberado para este token."),
    "cost_cap_reached": (403, "gateway_cost_cap_reached", "O teto de custo deste token foi atingido."),
    "unpriced_limit_reached": (
        403, "gateway_unpriced_limit_reached", "Este token atingiu o limite de respostas sem custo calculado."),
    "not_found": (404, "not_found", "Recurso não encontrado."),
    "rate_limited": (
        429, "gateway_rate_limited", "Muitos pedidos em pouco tempo; tente de novo em alguns segundos."),
    "generation_limit": (
        429, "gateway_generation_limit", "Há gerações demais em andamento para este token; aguarde uma terminar."),
}


class GatewayRefusal(Exception):
    """Recusa do plano de controle. `retry_after` (segundos inteiros) só em `rate_limited`; `generation_limit` nunca o
    envia (o fim de uma geração não é previsível). A mensagem nunca contém valor de token."""

    def __init__(self, outcome: str, retry_after: int | None = None) -> None:
        status, code, message = REFUSALS[outcome]
        super().__init__(message)
        self.outcome = outcome
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


@dataclass(frozen=True)
class RequestInfo:
    """O que o registro precisa saber do pedido, sem conteúdo: método, rota INTERNA chamada (`None` = desconhecida) e IP
    de origem (o registro descarta o que não for IP válido)."""

    method: str
    route: str | None
    origin: str | None = None


@dataclass(frozen=True)
class GatewayPolicy:
    issue: IssuePolicy
    usage: usage.UsagePolicy
    generations: limits.GenerationPolicy
    rate_limit: int  # L: requisições por token por janela [POLÍTICA — operador, dec-024]
    rate_window_seconds: float  # W
    access: AccessPolicy


@dataclass(frozen=True)
class IssuedToken:
    """Resposta da emissão: o ÚNICO momento em que o valor do token existe (FR-008)."""

    token: GatewayToken
    value: str

    def __repr__(self) -> str:  # o valor nunca aparece em repr, log nem traceback
        return f"IssuedToken(token={self.token!r}, value=<omitido>)"


@dataclass(frozen=True)
class TokenView:
    """Token com os valores derivados e o motivo de bloqueio, para a gestão local (sem o valor do token)."""

    token: GatewayToken
    state: str
    usage: GatewayUsage
    blocked_reason: str | None


@dataclass(frozen=True)
class RevokeOutcome:
    token: GatewayToken
    cancelled_generations: int


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class GatewayService:
    def __init__(
        self,
        store: Any,
        policy: GatewayPolicy,
        *,
        clock: Callable[[], datetime] = _utc_now,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        self._store = store
        self._policy = policy
        self._clock = clock
        kwargs = {} if monotonic is None else {"clock": monotonic}
        self._limiter = limits.SlidingWindowLimiter(policy.rate_limit, policy.rate_window_seconds, **kwargs)
        self._locks = limits.TokenLocks()
        self._generations = limits.GenerationRegistry()
        self._recorder = AccessRecorder(store, policy.access)

    @property
    def policy(self) -> GatewayPolicy:
        return self._policy

    @property
    def recorder(self) -> AccessRecorder:
        return self._recorder

    # -- emissão e leitura de gestão --

    async def issue_token(
        self, label: object, project_ids: object, expires_at: object, cost_cap_usd: object
    ) -> IssuedToken:
        """Valida, gera o valor, grava só o hash e devolve o valor uma única vez. Erros de validação:
        `GatewayInputError`; projeto inexistente/arquivado/repetido: erros do store (a rota os traduz em 422)."""
        request: IssueRequest = tokens.validate_issue(
            label, project_ids, expires_at, cost_cap_usd, self._clock(), self._policy.issue
        )
        value = tokens.generate_token()
        token = await self._store.create_gateway_token(
            request.label, tokens.hash_token(value), request.cost_cap_usd, request.expires_at, list(request.project_ids)
        )
        return IssuedToken(token, value)

    async def describe(self, tokens_: list[GatewayToken]) -> list[TokenView]:
        """Valores derivados de uma página de tokens numa consulta só; nenhum valor de token."""
        usages = await self._store.list_gateway_usages([t.id for t in tokens_])
        now = self._clock()
        views = []
        for token in tokens_:
            current = usages.get(token.id, GatewayUsage())
            views.append(TokenView(
                token, token.state(now), current, usage.blocked_reason(token, current, self._policy.usage, now)))
        return views

    # -- registro de acesso --

    async def record(
        self, info: RequestInfo, *, outcome: str, status: int, token_id: int | None = None
    ) -> None:
        """Registro da API (`source = 'api'`), sem conteúdo. Falha de gravação nunca derruba o pedido: loga só o
        fato, sem dado do pedido. `accepted` também marca `last_used_at` (só pedido aceito)."""
        try:
            await self._recorder.record_api(
                token_id=token_id, method=info.method, route=info.route, status=status, outcome=outcome,
                origin=info.origin,
            )
            if outcome == "accepted" and token_id is not None:
                await self._store.touch_gateway_token(token_id)
        except Exception:  # noqa: BLE001 - o registro é auditoria, não pode quebrar o atendimento
            logger.warning("gateway: falha ao gravar o registro de acesso")

    async def _refuse(
        self, info: RequestInfo, outcome: str, token_id: int | None = None, retry_after: int | None = None
    ) -> GatewayRefusal:
        refusal = GatewayRefusal(outcome, retry_after)
        await self.record(info, outcome=outcome, status=refusal.status, token_id=token_id)
        return refusal

    async def refuse(self, info: RequestInfo, outcome: str, token_id: int | None = None) -> GatewayRefusal:
        """Recusa de `REFUSALS` já registrada, para as rotas que a decidem fora do serviço (`raise await ...refuse(...)`)."""
        return await self._refuse(info, outcome, token_id)

    # -- autorização por pedido (E4 a E6, E8) --

    async def authenticate(self, value: str | None, info: RequestInfo) -> GatewayToken:
        """E4 (formato), E5 (estado, sem cache) e E6 (limite de requisições do token). Devolve o token ativo ou lança
        `GatewayRefusal` (já registrada)."""
        if value is None or not tokens.is_valid_token_format(value):
            raise await self._refuse(info, "token_invalid")
        found = await self._store.find_gateway_token_by_hash(tokens.hash_token(value))
        decision = tokens.decide_token(found, self._clock())
        if not decision.accepted:
            raise await self._refuse(info, decision.outcome, token_id=None if found is None else found.id)
        assert decision.token is not None
        rate = self._limiter.acquire(decision.token.id)
        if not rate.allowed:
            raise await self._refuse(info, "rate_limited", decision.token.id, rate.retry_after)
        return decision.token

    async def check_scope(self, token: GatewayToken, project_id: int, info: RequestInfo) -> None:
        """E8: `project_id` precisa estar no escopo do token; o MESMO 403 exista o projeto ou não (sem enumerar)."""
        if project_id not in token.project_ids:
            raise await self._refuse(info, "project_not_allowed", token.id)

    async def get_conversation(self, token: GatewayToken, conversation_id: int, info: RequestInfo) -> Any:
        """E8 (propriedade): só a conversa criada por ESTE token; conversa de outro token, do app ou inexistente dão o
        mesmo 404 `not_found` (FR-011)."""
        from ...store.errors import ConversationNotFoundError

        try:
            return await self._store.get_gateway_conversation(token.id, conversation_id)
        except ConversationNotFoundError:
            raise await self._refuse(info, "not_found", token.id) from None

    # -- geração (E9 a E11) sob o lock do token --

    @asynccontextmanager
    async def generation_slot(self, token: GatewayToken, info: RequestInfo) -> AsyncIterator[None]:
        """Segura o lock do token enquanto confere estado atual, teto, respostas sem custo calculado e gerações
        simultâneas, e mantém o lock até o corpo do `with` terminar (quem chama inicia a geração DENTRO dele, para o
        próximo pedido do mesmo token já enxergar a geração em andamento). Recusa antes de qualquer chamada ao provedor."""
        async with self._locks.lock_for(token.id):
            current = tokens.decide_token(await self._safe_get(token.id), self._clock())
            if not current.accepted:  # revogado ou expirado depois da autenticação (FR-013)
                raise await self._refuse(info, current.outcome, token.id)
            assert current.token is not None
            totals = await self._store.get_gateway_usage(token.id)
            decision = usage.check_before_generation(current.token, totals, self._policy.usage)
            if not decision.allowed:
                raise await self._refuse(info, decision.outcome, token.id)
            if not limits.generation_slot_available(
                totals.active_generations, self._generations.count(token.id), self._policy.generations
            ):
                raise await self._refuse(info, "generation_limit", token.id)
            yield

    async def _safe_get(self, token_id: int) -> GatewayToken | None:
        from ...store.errors import GatewayTokenNotFoundError

        try:
            return await self._store.get_gateway_token(token_id)
        except GatewayTokenNotFoundError:
            return None

    def seconds_until_expiry(self, token: GatewayToken) -> float:
        """Segundos até o token expirar (0 se já expirou): quem inicia a geração agenda o encerramento dela nesse
        instante (FR-013: a expiração durante a geração a encerra)."""
        return max(0.0, (token.expires_at - self._clock()).total_seconds())

    def generation_running(self, token_id: int, conversation_id: int) -> bool:
        return conversation_id in self._generations.conversations(token_id)

    def generation_started(self, token_id: int, conversation_id: int) -> None:
        self._generations.register(token_id, conversation_id)

    def generation_finished(self, token_id: int, conversation_id: int) -> None:
        self._generations.finish(token_id, conversation_id)

    # -- revogação (FR-013, FR-014) --

    async def revoke(
        self, token_id: int, cancel: Callable[[int], Awaitable[bool]]
    ) -> RevokeOutcome:
        """Revoga sob o MESMO lock das perguntas (sem isso uma pergunta já aprovada registraria a geração depois do
        cancelamento e sobreviveria), idempotente, e cancela cada geração ativa das conversas do token por `cancel`
        (`ChatEngine.cancel`). O pedido seguinte falha porque o estado é conferido a cada chamada, sem cache."""
        async with self._locks.lock_for(token_id):
            token = await self._store.revoke_gateway_token(token_id)
            in_database = {conversation for conversation, _ in await self._store.list_gateway_generations(token_id)}
            conversations = sorted(in_database | set(self._generations.conversations(token_id)))
            cancelled = 0
            for conversation_id in conversations:
                if await cancel(conversation_id):
                    cancelled += 1
            self._generations.forget(token_id)
            self._limiter.forget(token_id)
        self._locks.forget(token_id)
        return RevokeOutcome(token, cancelled)

    async def revoke_all(self, cancel: Callable[[int], Awaitable[bool]]) -> tuple[int, int]:
        """Revoga todos os tokens ATIVOS (cada um sob o próprio lock) e devolve `(tokens revogados, gerações
        canceladas)`. Idempotente: sem ativos, `(0, 0)`."""
        revoked = cancelled = 0
        offset = 0
        while True:
            page = await self._store.list_gateway_tokens(limit=500, offset=offset)
            if not page:
                return revoked, cancelled
            for token in page:
                if token.state(self._clock()) == "active":
                    outcome = await self.revoke(token.id, cancel)
                    revoked += 1
                    cancelled += outcome.cancelled_generations
            offset += len(page)


# Janela de coalescência dos registros sem token = janela do limite por origem (research D7: 60 s, **[POLÍTICA —
# operador, dec-024]**). Não há variável própria: o contrato não cria uma; muda junto com a decisão do operador.
UNATTRIBUTED_COALESCE_SECONDS = 60


def build_gateway_service(store: Any, config: Any) -> GatewayService:
    """Monta o serviço a partir de `GatewayConfig` (`api/settings.py`); cada limite vem de uma variável
    `ARTIGO2MD_GATEWAY_*` já validada (inteiros >= 1, teto positivo)."""
    policy = GatewayPolicy(
        issue=IssuePolicy(max_validity_days=config.max_validity_days, max_cost_cap_usd=config.max_cost_cap_usd),
        usage=usage.UsagePolicy(config.unpriced_limit),
        generations=limits.GenerationPolicy(config.max_concurrent_generations),
        rate_limit=config.rate_limit,
        rate_window_seconds=config.rate_window_seconds,
        access=AccessPolicy(
            unattributed_cap=config.access_records_cap,
            coalesce_window=timedelta(seconds=UNATTRIBUTED_COALESCE_SECONDS),
            max_batch=config.report_batch_size,
        ),
    )
    return GatewayService(store, policy)
