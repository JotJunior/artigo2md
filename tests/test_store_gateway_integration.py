"""Repositório do gateway externo contra o Postgres e contra o fake (chat-gateway, tarefas 2.3 e 2.4).

O que depende de TEMPO (token expirado, janela de coalescência vencida) é montado alterando as colunas direto no
banco temporário (ou no estado do fake): o domínio recusa emitir token já vencido, então não há outro caminho.
O resto (cenários completos e paridade fake x banco) está em tests/test_fake_store_parity.py (`scenario_gateway`).
Parte com banco só roda com `ARTIGO2MD_DB_TESTS=1`.
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import asyncpg
import pytest
from fake_store import FakeStore
from store_db import requires_db

from artigo2md.store import errors
from artigo2md.store.repository import Store

HASH = b"\x0a" * 32
OTHER_HASH = b"\x0b" * 32
SOON = datetime.now(timezone.utc) + timedelta(days=1)
WINDOW = timedelta(seconds=60)


def run_store(settings, scenario):
    async def main():
        async with await Store.open(settings) as store:
            return await scenario(store)

    return asyncio.run(main())


async def raw(settings):
    return await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
        password=settings.password, database=settings.database, timeout=10,
    )


async def project(store, name: str):
    return await store.create_project(name)


# --- Banco real ---------------------------------------------------------------------------------------------


@requires_db
def test_expired_token_state_revocation_and_revoke_all(prepared_test_database):
    async def scenario(store):
        p = await project(store, "gw expiry")
        live = await store.create_gateway_token("live", HASH, "1", SOON, [p.id])
        old = await store.create_gateway_token("old", OTHER_HASH, "1", SOON, [p.id])
        connection = await raw(prepared_test_database)
        try:  # `expires_at > created_at` vale na emissão; depois o tempo passa: recua os dois instantes do token
            await connection.execute(
                "UPDATE gateway_tokens SET created_at = now() - interval '2 days', "
                "expires_at = now() - interval '1 day' WHERE id = $1", old.id)
        finally:
            await connection.close()
        expired = await store.get_gateway_token(old.id)
        found = await store.find_gateway_token_by_hash(OTHER_HASH)
        revoked_now = await store.revoke_all_gateway_tokens()  # só os ativos: o expirado não conta
        after_all = await store.get_gateway_token(old.id)
        revoked_expired = await store.revoke_gateway_token(old.id)  # expirado → revogado é permitido
        repeated = await store.revoke_gateway_token(old.id)
        return live, expired, found, revoked_now, after_all, revoked_expired, repeated

    live, expired, found, revoked_now, after_all, revoked_expired, repeated = run_store(prepared_test_database, scenario)
    assert expired.state() == "expired" and found == expired and live.state() == "active"
    assert revoked_now == [live.id] and after_all.revoked_at is None and after_all.state() == "expired"
    assert revoked_expired.state() == "revoked" and repeated.revoked_at == revoked_expired.revoked_at  # nunca volta


@requires_db
def test_issue_is_atomic_inside_a_transaction_and_the_hash_is_the_only_secret_stored(prepared_test_database):
    async def scenario(store):
        p = await project(store, "gw atomic")
        with pytest.raises(RuntimeError):
            async with store.transaction() as session:
                await session.create_gateway_token("tx", HASH, "1", SOON, [p.id])
                raise RuntimeError("desfaz a emissão inteira")
        gone = await store.find_gateway_token_by_hash(HASH)
        kept = await store.create_gateway_token("ok", HASH, "1", SOON, [p.id])
        connection = await raw(prepared_test_database)
        try:
            columns = [r["column_name"] for r in await connection.fetch(
                "SELECT column_name FROM information_schema.columns WHERE table_name = 'gateway_tokens'")]
            stored = await connection.fetchval("SELECT token_hash FROM gateway_tokens WHERE id = $1", kept.id)
        finally:
            await connection.close()
        return gone, columns, stored

    gone, columns, stored = run_store(prepared_test_database, scenario)
    assert gone is None and stored == HASH
    assert not [c for c in columns if "token" in c and c not in ("token_hash",)]  # nenhuma coluna guarda o valor


@requires_db
def test_external_conversation_is_always_read_only_and_cascades_with_the_app_delete(prepared_test_database):
    async def scenario(store):
        p = await project(store, "gw conv")
        token = await store.create_gateway_token("c", HASH, "1", SOON, [p.id])
        conversation = await store.create_gateway_conversation(token.id, p.id)
        connection = await raw(prepared_test_database)
        try:
            marked = await connection.fetchval(
                "SELECT count(*) FROM gateway_conversations WHERE conversation_id = $1", conversation.id)
            await store.delete_conversation(conversation.id)  # o app apaga: a marca vai junto
            left = await connection.fetchval("SELECT count(*) FROM gateway_conversations")
        finally:
            await connection.close()
        return conversation, marked, left

    conversation, marked, left = run_store(prepared_test_database, scenario)
    assert conversation.mode == "read_only" and conversation.project_id is not None
    assert conversation.gateway_token_id and marked == 1 and left == 0


@requires_db
def test_unattributed_records_coalesce_inside_the_window_and_respect_the_cap(prepared_test_database):
    kwargs = {"method": "GET", "route": "unmatched", "status": 404, "outcome": "route_not_found", "source": "gateway"}

    async def scenario(store):
        first = await store.record_gateway_access(**kwargs, origin="198.51.100.1", coalesce_window=WINDOW, unattributed_cap=2)
        second = await store.record_gateway_access(
            **kwargs, origin="198.51.100.1", occurrences=4, coalesce_window=WINDOW, unattributed_cap=2)
        connection = await raw(prepared_test_database)
        try:  # a janela venceu: a próxima ocorrência abre outra linha
            await connection.execute("UPDATE gateway_access_records SET occurred_at = now() - interval '2 minutes'")
        finally:
            await connection.close()
        third = await store.record_gateway_access(**kwargs, origin="198.51.100.1", coalesce_window=WINDOW, unattributed_cap=2)
        await store.record_gateway_access(**kwargs, origin="198.51.100.2", coalesce_window=WINDOW, unattributed_cap=2)
        connection = await raw(prepared_test_database)
        try:
            rows = await connection.fetch("SELECT id, occurrences FROM gateway_access_records ORDER BY id")
        finally:
            await connection.close()
        return first, second, third, [(r["id"], r["occurrences"]) for r in rows]

    first, second, third, rows = run_store(prepared_test_database, scenario)
    assert second.id == first.id and second.occurrences == 5 and third.id != first.id
    assert [row[0] for row in rows] == [third.id, third.id + 1] and len(rows) == 2  # as mais antigas saíram (R = 2)


@requires_db
def test_cap_of_unattributed_records_never_removes_token_records_and_deleting_keeps_the_token(prepared_test_database):
    kwargs = {"method": "GET", "route": "unmatched", "status": 401, "outcome": "token_invalid", "source": "gateway"}

    async def scenario(store):
        p = await project(store, "gw records")
        token = await store.create_gateway_token("r", HASH, "1", SOON, [p.id])
        for _ in range(3):
            await store.record_gateway_access(**kwargs, token_id=token.id)
        for index in range(5):
            await store.record_gateway_access(**kwargs, origin=f"198.51.100.{index + 1}", unattributed_cap=1)
        mine = await store.list_gateway_access_records(token.id)
        removed = await store.delete_gateway_access_records(token.id)
        connection = await raw(prepared_test_database)
        try:
            unattributed = await connection.fetchval("SELECT count(*) FROM gateway_access_records")
        finally:
            await connection.close()
        return len(mine), removed, unattributed, await store.get_gateway_token(token.id)

    mine, removed, unattributed, token = run_store(prepared_test_database, scenario)
    assert (mine, removed, unattributed) == (3, 3, 1) and token.id  # R = 1: o teto vale só para linhas sem token


@requires_db
def test_usage_counts_each_cost_status_without_summing_unknown_or_unavailable(prepared_test_database):
    async def scenario(store):
        p = await project(store, "gw usage")
        token = await store.create_gateway_token("u", HASH, "10", SOON, [p.id])
        conversation = await store.create_gateway_conversation(token.id, p.id)
        for status, amount in (("computed", "1.5"), ("computed", "0.25"), ("unknown", None), ("unavailable", None),
                               ("local_zero", "0"), (None, None)):
            message = await store.start_assistant_message(conversation.id)
            await store.finish_assistant_message(
                message.id, status="completed", content="r", cost_status=status, cost_amount_usd=amount)
        return await store.get_gateway_usage(token.id)

    usage = run_store(prepared_test_database, scenario)
    assert str(usage.computed_usd) == "1.75" and usage.unpriced_responses == 2 and usage.local_zero_responses == 1
    assert usage.active_generations == 0  # resposta sem `cost_status` (erro antes do provedor) não conta como sem custo


# --- Fake (tempo montado no estado) -------------------------------------------------------------------------


def test_fake_store_models_time_dependent_rules_like_the_database():
    async def main():
        async with FakeStore() as store:
            p = await project(store, "gw fake")
            live = await store.create_gateway_token("live", HASH, "1", SOON, [p.id])
            old = await store.create_gateway_token("old", OTHER_HASH, "1", SOON, [p.id])
            state = store._state
            state.gateway_tokens[old.id] = replace(
                old, created_at=datetime(2020, 1, 1, tzinfo=timezone.utc), expires_at=datetime(2020, 1, 2, tzinfo=timezone.utc))
            revoked = await store.revoke_all_gateway_tokens()
            kwargs = {"method": "GET", "route": "unmatched", "status": 404, "outcome": "route_not_found",
                      "source": "gateway", "origin": "198.51.100.1", "coalesce_window": WINDOW, "unattributed_cap": 5}
            first = await store.record_gateway_access(**kwargs)
            again = await store.record_gateway_access(**kwargs)
            state.gateway_access[first.id] = replace(first, occurred_at=datetime(2020, 1, 1, tzinfo=timezone.utc))
            later = await store.record_gateway_access(**kwargs)
            return live, revoked, first, again, later

    live, revoked, first, again, later = asyncio.run(main())
    assert revoked == [live.id] and again.id == first.id and again.occurrences == 2 and later.id != first.id


def test_every_gateway_operation_is_registered_and_exposed_by_the_fake():
    from artigo2md.store.repository import _OPERATIONS, StoreSession

    names = [name for name in _OPERATIONS if "gateway" in name]
    assert len(names) == 15
    for name in names:
        assert callable(getattr(StoreSession, name)) and callable(getattr(FakeStore, name))
    with pytest.raises(errors.GatewayTokenNotFoundError):
        asyncio.run(FakeStore().get_gateway_token(1))
