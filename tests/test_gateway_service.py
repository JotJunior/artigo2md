"""Serviço do plano de controle com `FakeStore` (chat-gateway, tarefa 3.5): ordem de decisão, recusas sem chamar o
provedor (SC-001), 404 uniforme, concorrência (SC-005), revogação e registro de acesso."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from fake_store import FakeStore

from artigo2md.api.gateway import limits, records, service, tokens, usage
from artigo2md.store import errors

# Data fixa e distante no futuro: o fake do repositório e `gateway_token_state` comparam a validade com o relógio real
# ("a validade precisa estar no futuro"), então uma data próxima de hoje vence sozinha e quebra o teste com o tempo.
START = datetime(2036, 12, 8, 12, 0, tzinfo=timezone.utc)
INFO = service.RequestInfo(
    method="POST", route="/v1/gateway-engine/conversations/{conversation_id}/messages", origin="203.0.113.7")


class World:
    """FakeStore + serviço com relógios injetáveis; todos os números são do TESTE (não são a política do operador)."""

    def __init__(self, *, rate_limit=50, unpriced_limit=2, max_generations=1) -> None:
        self.now = START
        self.mono = 0.0
        self.store = FakeStore()
        policy = service.GatewayPolicy(
            issue=tokens.IssuePolicy(max_validity_days=30, max_cost_cap_usd=Decimal("20")),
            usage=usage.UsagePolicy(unpriced_limit), generations=limits.GenerationPolicy(max_generations),
            rate_limit=rate_limit, rate_window_seconds=60.0,
            access=records.AccessPolicy(unattributed_cap=100, coalesce_window=timedelta(seconds=60), max_batch=10),
        )
        self.svc = service.GatewayService(self.store, policy, clock=lambda: self.now, monotonic=lambda: self.mono)
        self.provider_calls = 0

    async def token(self, *, cap="1", project_names=("P1",), days=1):
        projects = [await self.store.create_project(name) for name in project_names]
        issued = await self.svc.issue_token(
            "Cliente", [p.id for p in projects], START + timedelta(days=days), cap)
        return issued, projects

    async def answer(self, conversation_id, status, amount=None, finish="completed"):
        message = await self.store.start_assistant_message(conversation_id)
        await self.store.finish_assistant_message(
            message.id, status=finish, content="" if finish != "completed" else "r", cost_status=status,
            cost_amount_usd=amount)

    async def provider(self, token, info=INFO):
        """Simula a rota: o 'provedor' só é chamado DENTRO do `generation_slot`, depois das checagens."""
        async with self.svc.generation_slot(token, info):
            self.provider_calls += 1


def run(coro):
    return asyncio.run(coro)


async def outcomes(world, token_id):
    return [r.outcome for r in reversed(await world.store.list_gateway_access_records(token_id))]


# --- emissão ----------------------------------------------------------------------------------------------------


def test_issue_returns_the_value_once_and_only_the_hash_is_stored():
    async def main():
        world = World()
        issued, (project,) = await world.token()
        found = await world.store.find_gateway_token_by_hash(tokens.hash_token(issued.value))
        listed = await world.svc.describe(await world.store.list_gateway_tokens())
        return issued, found, listed, repr(listed)

    issued, found, listed, text = run(main())
    assert tokens.is_valid_token_format(issued.value) and found == issued.token
    assert issued.value not in repr(issued) and issued.value not in text
    assert listed[0].state == "active" and listed[0].blocked_reason is None and listed[0].usage.computed_usd == 0


def test_issue_refuses_invalid_input_and_unavailable_projects_without_creating_a_token():
    async def main():
        world = World()
        archived = await world.store.create_project("Arquivado")
        await world.store.archive_project(archived.id)
        project = await world.store.create_project("Ativo")
        attempts = [
            ("label", dict(label="", project_ids=[project.id], expires_at=START + timedelta(days=1), cap="1")),
            ("expires", dict(label="a", project_ids=[project.id], expires_at=START + timedelta(days=31), cap="1")),
            ("cap", dict(label="a", project_ids=[project.id], expires_at=START + timedelta(days=1), cap="21")),
            ("archived", dict(label="a", project_ids=[archived.id], expires_at=START + timedelta(days=1), cap="1")),
            ("missing", dict(label="a", project_ids=[999], expires_at=START + timedelta(days=1), cap="1")),
        ]
        raised = []
        for name, kw in attempts:
            try:
                await world.svc.issue_token(kw["label"], kw["project_ids"], kw["expires_at"], kw["cap"])
            except (tokens.GatewayInputError, errors.StoreError) as exc:
                raised.append((name, type(exc).__name__))
        return raised, await world.store.list_gateway_tokens()

    raised, left = run(main())
    assert raised == [("label", "GatewayInputError"), ("expires", "GatewayInputError"), ("cap", "GatewayInputError"),
                      ("archived", "ProjectArchivedError"), ("missing", "ProjectNotFoundError")]
    assert left == []


# --- autenticação (E4 a E6) e 401 único ------------------------------------------------------------------------------


def test_every_credential_failure_gives_the_same_401_and_only_the_record_tells_the_cause():
    async def main():
        world = World()
        issued, _ = await world.token(days=1)
        revoked, _ = await world.token(project_names=("P2",))
        await world.svc.revoke(revoked.token.id, _never_cancel)
        expired, _ = await world.token(project_names=("P3",), days=1)
        unknown = tokens.generate_token()
        refusals = {}
        for name, value in (("none", None), ("malformed", "a2m_gw_curto"), ("app_token", "ab" * 32),
                            ("unknown", unknown), ("revoked", revoked.value)):
            with pytest.raises(service.GatewayRefusal) as caught:
                await world.svc.authenticate(value, INFO)
            refusals[name] = (caught.value.status, caught.value.code, caught.value.message, caught.value.retry_after)
        world.now = START + timedelta(days=2)  # todos os tokens expiram
        with pytest.raises(service.GatewayRefusal) as caught:
            await world.svc.authenticate(expired.value, INFO)
        refusals["expired"] = (caught.value.status, caught.value.code, caught.value.message, caught.value.retry_after)
        return refusals, await outcomes(world, revoked.token.id), await outcomes(world, expired.token.id), world

    refusals, revoked_outcomes, expired_outcomes, world = run(main())
    assert len(set(refusals.values())) == 1  # mesmo status, código, mensagem e sem Retry-After
    assert next(iter(refusals.values())) == (401, "gateway_token_invalid", service.TOKEN_INVALID_MESSAGE, None)
    assert revoked_outcomes == ["token_revoked"] and expired_outcomes == ["token_expired"]
    unattributed = [r for r in world.store._state.gateway_access.values() if r.token_id is None]
    assert {r.outcome for r in unattributed} == {"token_invalid"} and all(r.source == "api" for r in unattributed)


async def _never_cancel(conversation_id):
    raise AssertionError("não há geração para cancelar")


def test_authenticate_accepts_an_active_token_without_cache_and_stops_when_it_expires():
    async def main():
        world = World()
        issued, _ = await world.token()
        first = await world.svc.authenticate(issued.value, INFO)
        world.now = START + timedelta(days=1)  # expira exatamente agora
        with pytest.raises(service.GatewayRefusal) as caught:
            await world.svc.authenticate(issued.value, INFO)
        return first, caught.value.outcome

    first, outcome = run(main())
    assert first.id and outcome == "token_expired"


def test_rate_limit_refuses_the_excess_with_a_whole_second_retry_after_and_never_after_the_other_checks():
    async def main():
        world = World(rate_limit=2)
        a, _ = await world.token()
        b, _ = await world.token(project_names=("P2",))
        for _ in range(2):
            await world.svc.authenticate(a.value, INFO)
        with pytest.raises(service.GatewayRefusal) as caught:
            await world.svc.authenticate(a.value, INFO)
        await world.svc.authenticate(b.value, INFO)  # outro token não é afetado
        world.mono = 20.5
        with pytest.raises(service.GatewayRefusal) as later:
            await world.svc.authenticate(a.value, INFO)
        # token malformado não consome o balde de ninguém e nunca vira 429 (E4 vem antes de E6)
        with pytest.raises(service.GatewayRefusal) as bad:
            await world.svc.authenticate("a2m_gw_curto", INFO)
        world.mono = 61
        again = await world.svc.authenticate(a.value, INFO)
        return caught.value, later.value, bad.value, again, await outcomes(world, a.token.id)

    first, later, bad, again, recorded = run(main())
    assert (first.status, first.code, first.retry_after) == (429, "gateway_rate_limited", 60)
    assert later.retry_after == 40 and bad.status == 401 and again.id
    assert recorded.count("rate_limited") == 2


# --- escopo e propriedade (E8) -----------------------------------------------------------------------------------


def test_scope_refusal_is_the_same_whether_the_project_exists_or_not():
    async def main():
        world = World()
        issued, (project,) = await world.token()
        other = await world.store.create_project("De outro")
        token = await world.svc.authenticate(issued.value, INFO)
        await world.svc.check_scope(token, project.id, INFO)
        seen = []
        for project_id in (other.id, 424242):
            with pytest.raises(service.GatewayRefusal) as caught:
                await world.svc.check_scope(token, project_id, INFO)
            seen.append((caught.value.status, caught.value.code, caught.value.message))
        return seen, await outcomes(world, token.id)

    seen, recorded = run(main())
    assert seen[0] == seen[1] == (403, "gateway_project_not_allowed", "O projeto informado não está liberado para este token.")
    assert recorded == ["project_not_allowed", "project_not_allowed"]


def test_foreign_and_missing_conversations_give_the_same_404():
    async def main():
        world = World()
        a, (pa,) = await world.token()
        b, (pb,) = await world.token(project_names=("P2",))
        ta = await world.svc.authenticate(a.value, INFO)
        tb = await world.svc.authenticate(b.value, INFO)
        own = await world.store.create_gateway_conversation(ta.id, pa.id)
        foreign = await world.store.create_gateway_conversation(tb.id, pb.id)
        app = await world.store.create_conversation(pa.id, "do app")
        found = await world.svc.get_conversation(ta, own.id, INFO)
        seen = []
        for conversation_id in (foreign.id, app.id, 999):
            with pytest.raises(service.GatewayRefusal) as caught:
                await world.svc.get_conversation(ta, conversation_id, INFO)
            seen.append((caught.value.status, caught.value.code, caught.value.message))
        return found, seen, await outcomes(world, ta.id)

    found, seen, recorded = run(main())
    assert found.mode == "read_only" and found.gateway_token_id
    assert len(set(seen)) == 1 and seen[0] == (404, "not_found", "Recurso não encontrado.")
    assert recorded == ["not_found"] * 3


# --- geração (E9 a E11): nada recusado chega ao provedor (SC-001) -------------------------------------------------------


def test_refused_requests_never_reach_the_provider_and_the_order_is_cap_then_unpriced_then_generations():
    async def main():
        world = World(unpriced_limit=2)
        issued, (project,) = await world.token(cap="1")
        token = await world.svc.authenticate(issued.value, INFO)
        conversation = await world.store.create_gateway_conversation(token.id, project.id)
        await world.provider(token)  # permitido: nada gasto ainda
        seen = [("ok", world.provider_calls)]

        async def attempt(label):
            with pytest.raises(service.GatewayRefusal) as caught:
                await world.provider(token)
            seen.append((label, caught.value.status, caught.value.code, caught.value.retry_after, world.provider_calls))

        await world.answer(conversation.id, "unknown")
        await world.answer(conversation.id, "unavailable", finish="interrupted")
        await attempt("unpriced")  # 2 sem custo calculado >= N = 2
        await world.answer(conversation.id, "computed", "1")
        await attempt("cap+unpriced")  # o teto vem antes do limite sem custo calculado
        generating = await world.store.start_assistant_message(conversation.id)
        await world.store.delete_conversation(conversation.id)  # apagar devolve orçamento
        conversation2 = await world.store.create_gateway_conversation(token.id, project.id)
        await world.store.start_assistant_message(conversation2.id)
        await attempt("generation_limit")  # uma geração em andamento e o limite é 1
        assert generating.id
        return seen, await outcomes(world, token.id)

    seen, recorded = run(main())
    assert seen == [
        ("ok", 1),
        ("unpriced", 403, "gateway_unpriced_limit_reached", None, 1),
        ("cap+unpriced", 403, "gateway_cost_cap_reached", None, 1),
        ("generation_limit", 429, "gateway_generation_limit", None, 1),  # sem Retry-After; provedor ainda em 1 chamada
    ]
    assert recorded == ["unpriced_limit_reached", "cost_cap_reached", "generation_limit"]


def test_concurrent_questions_of_one_token_start_exactly_one_generation_and_other_tokens_are_independent():
    async def main():
        world = World(max_generations=1)
        a, (pa,) = await world.token()
        b, (pb,) = await world.token(project_names=("P2",))
        ta = await world.svc.authenticate(a.value, INFO)
        tb = await world.svc.authenticate(b.value, INFO)
        ca = await world.store.create_gateway_conversation(ta.id, pa.id)
        cb = await world.store.create_gateway_conversation(tb.id, pb.id)
        started: list[str] = []

        async def ask(token, conversation, name):
            try:
                async with world.svc.generation_slot(token, INFO):
                    await asyncio.sleep(0)  # cede a vez: sem lock os outros passariam juntos
                    await world.store.start_assistant_message(conversation.id)  # o `ask` grava `generating` antes de devolver
                    world.svc.generation_started(token.id, conversation.id)
                    started.append(name)
                return "ok"
            except service.GatewayRefusal as refusal:
                return refusal.code
            except errors.GenerationActiveError:
                return "unexpected"

        results = await asyncio.gather(*[ask(ta, ca, f"a{i}") for i in range(6)], ask(tb, cb, "b"))
        return results, started

    results, started = run(main())
    assert results.count("ok") == 2 and results[-1] == "ok" and "b" in started  # 1 do token A + 1 do token B
    assert results[:6].count("ok") == 1 and results[:6].count("gateway_generation_limit") == 5
    assert "unexpected" not in results


def test_a_token_revoked_after_authentication_is_refused_inside_the_slot():
    async def main():
        world = World()
        issued, _ = await world.token()
        token = await world.svc.authenticate(issued.value, INFO)
        await world.svc.revoke(token.id, _never_cancel)
        with pytest.raises(service.GatewayRefusal) as caught:
            await world.provider(token)
        return caught.value.outcome, world.provider_calls

    assert run(main()) == ("token_revoked", 0)


# --- revogação (FR-013, FR-014) -----------------------------------------------------------------------------------


def test_revocation_cancels_every_active_generation_of_the_token_only_and_is_idempotent():
    async def main():
        world = World()
        a, (pa,) = await world.token()
        b, (pb,) = await world.token(project_names=("P2",))
        ta = await world.svc.authenticate(a.value, INFO)
        tb = await world.svc.authenticate(b.value, INFO)
        ca = await world.store.create_gateway_conversation(ta.id, pa.id)
        cb = await world.store.create_gateway_conversation(tb.id, pb.id)
        await world.store.start_assistant_message(ca.id)
        await world.store.start_assistant_message(cb.id)
        world.svc.generation_started(ta.id, ca.id)
        cancelled: list[int] = []

        async def cancel(conversation_id):
            cancelled.append(conversation_id)
            return True

        first = await world.svc.revoke(ta.id, cancel)
        second = await world.svc.revoke(ta.id, cancel)
        with pytest.raises(service.GatewayRefusal) as after:
            await world.svc.authenticate(a.value, INFO)
        still = await world.svc.authenticate(b.value, INFO)
        return first, second, cancelled, after.value.outcome, still, ca.id

    first, second, cancelled, after, still, ca_id = run(main())
    assert first.cancelled_generations == 1 and cancelled[0] == ca_id and cancelled.count(ca_id) == 2  # 2ª chamada: ainda no banco
    assert first.token.revoked_at == second.token.revoked_at and after == "token_revoked" and still.id


def test_revoke_all_revokes_only_active_tokens_and_counts_cancelled_generations():
    async def main():
        world = World()
        a, (pa,) = await world.token()
        await world.token(project_names=("P2",))
        c, _ = await world.token(project_names=("P3",))
        await world.svc.revoke(c.token.id, _never_cancel)
        ta = await world.svc.authenticate(a.value, INFO)
        conversation = await world.store.create_gateway_conversation(ta.id, pa.id)
        await world.store.start_assistant_message(conversation.id)

        async def cancel(conversation_id):
            return True

        first = await world.svc.revoke_all(cancel)
        again = await world.svc.revoke_all(cancel)
        return first, again

    assert run(main()) == ((2, 1), (0, 0))


# --- registro: `accepted` marca o uso e a falha do registro não derruba o pedido -----------------------------------------


def test_accepted_records_mark_last_used_and_a_failing_store_never_breaks_the_request(caplog):
    async def main():
        world = World()
        issued, _ = await world.token()
        token = await world.svc.authenticate(issued.value, INFO)
        before = (await world.store.get_gateway_token(token.id)).last_used_at
        await world.svc.record(INFO, outcome="accepted", status=200, token_id=token.id)
        after = (await world.store.get_gateway_token(token.id)).last_used_at
        world.store.inject_failure("record_gateway_access", errors.DatabaseUnavailableError("banco fora"))
        await world.svc.record(INFO, outcome="accepted", status=200, token_id=token.id)  # não lança
        return before, after

    before, after = run(main())
    assert before is None and after is not None
    assert "falha ao gravar o registro de acesso" in caplog.text and "banco fora" not in caplog.text
