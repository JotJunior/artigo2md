"""Migração `0007_gateway.sql` (feature chat-gateway, tarefa 2.1).

Parte SEM banco: confere o texto do SQL contra o `data-model.md` (constraints, índices, gatilho, lista fechada de
`outcome`, ausência de coluna que guarde o valor do token). Parte COM banco (`ARTIGO2MD_DB_TESTS=1`, banco temporário
da stack isolada): aplicação em ordem, idempotência, recusas dos `CHECK`/gatilho e cascatas.
"""
from __future__ import annotations

import asyncio
import re
import uuid
from pathlib import Path

import asyncpg
import pytest
from store_db import requires_db

from artigo2md.store import migrator, models

MIGRATIONS_DIR = Path(migrator.__file__).parent / "migrations"
SQL_0007 = (MIGRATIONS_DIR / "0007_gateway.sql").read_text(encoding="utf-8")


def _code_without_comments(sql: str) -> str:
    return "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))


CODE = _code_without_comments(SQL_0007)
# Lista fechada do data-model.md ("Lista fechada de `outcome`"): 22 valores.
OUTCOMES = (
    "accepted", "token_invalid", "token_expired", "token_revoked", "project_not_allowed", "not_found",
    "route_not_found", "rate_limited", "origin_blocked", "cost_cap_reached", "unpriced_limit_reached",
    "generation_limit", "origin_not_allowed", "invalid_request", "validation_failed", "payload_too_large",
    "unsupported_media_type", "conversation_busy", "project_archived", "assistant_unavailable", "unavailable",
    "internal_error",
)
METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "OTHER")


# --- Sem banco ---------------------------------------------------------------------------------------------


def test_migration_0007_follows_0006_contiguously():
    names = [m.name for m in migrator.known_migrations()]
    assert names[5:7] == ["0006_chat.sql", "0007_gateway.sql"]


def test_migration_0007_is_additive_only():
    """Só tabelas, índices, uma função e um gatilho novos; nenhuma tabela anterior é alterada nem apagada."""
    statements = re.sub(r"(?i)ON DELETE CASCADE|'[^']*'", "", CODE)  # cascata e literais ('DELETE') não são comandos
    assert not re.search(r"(?i)\b(ALTER|DROP|UPDATE|DELETE|TRUNCATE)\b", statements)
    tables = re.findall(r"CREATE TABLE (\w+)", CODE)
    assert tables == ["gateway_tokens", "gateway_token_projects", "gateway_conversations", "gateway_access_records"]


def test_gateway_tokens_declares_the_data_model_constraints_and_never_the_token_value():
    block = CODE[CODE.index("CREATE TABLE gateway_tokens") : CODE.index("CREATE TABLE gateway_token_projects")]
    assert "token_hash    bytea NOT NULL" in block
    assert "CHECK (octet_length(token_hash) = 32)" in block
    assert "UNIQUE (token_hash)" in block
    assert "CHECK (cost_cap_usd > 0)" in block
    assert "CHECK (expires_at > created_at)" in block
    assert "CHECK (char_length(btrim(label)) BETWEEN 1 AND 200)" in block
    assert "revoked_at    timestamptz," in block  # nulo até a revogação
    assert "last_used_at  timestamptz," in block
    # O valor do token nunca é coluna (FR-008): só o hash. Nenhuma coluna de custo acumulado (derivado na leitura).
    columns = re.findall(r"^\s{4}(\w+)\s+(?:bigint|text|bytea|numeric|timestamptz)\b", block, re.M)
    assert columns == ["id", "label", "token_hash", "cost_cap_usd", "expires_at", "revoked_at", "created_at",
                       "last_used_at"]


def test_scope_and_conversations_have_the_documented_keys_and_cascades():
    assert "PRIMARY KEY (token_id, project_id)" in CODE
    assert "project_id  bigint NOT NULL REFERENCES projects (id) ON DELETE CASCADE" in CODE
    assert "conversation_id  bigint PRIMARY KEY REFERENCES chat_conversations (id) ON DELETE CASCADE" in CODE
    assert "CREATE INDEX gateway_conversations_token_idx ON gateway_conversations (token_id, conversation_id);" in CODE


def test_read_only_trigger_mirrors_the_chat_proposals_pattern():
    assert "CREATE FUNCTION gateway_conversations_require_read_only() RETURNS trigger" in CODE
    assert "CREATE TRIGGER gateway_conversations_require_read_only" in CODE
    assert "BEFORE INSERT ON gateway_conversations" in CODE
    assert "conversation_mode <> 'read_only'" in CODE and "conversation_project IS NULL" in CODE
    assert "ERRCODE = 'check_violation'" in CODE


def test_closed_lists_match_the_model_constants():
    assert models.GATEWAY_ACCESS_OUTCOMES == OUTCOMES
    assert models.GATEWAY_ACCESS_METHODS == METHODS
    assert models.GATEWAY_ACCESS_SOURCES == ("api", "gateway")


def test_access_records_declare_the_closed_lists_and_the_indexes():
    block = CODE[CODE.index("CREATE TABLE gateway_access_records") :]
    outcome_list = block[block.index("gateway_access_records_outcome_check") : block.index("gateway_access_records_source_check")]
    assert tuple(re.findall(r"'([a-z_]+)'", outcome_list)) == OUTCOMES and len(OUTCOMES) == 22
    method_list = block[block.index("gateway_access_records_method_check") : block.index("gateway_access_records_outcome_check")]
    assert tuple(re.findall(r"'([A-Z]+)'", method_list)) == METHODS
    assert "CHECK (source IN ('api', 'gateway'))" in block
    assert "CHECK (occurrences >= 1)" in block
    assert "occurrences  integer NOT NULL DEFAULT 1" in block
    assert "origin       inet," in block  # IP quando válido; nulo senão
    assert "CREATE INDEX gateway_access_records_token_idx ON gateway_access_records (token_id, id DESC);" in block
    # Nunca grava conteúdo nem credencial: nenhuma coluna para cabeçalho, corpo, token ou título.
    names = set(re.findall(r"^\s{4}(\w+)\s", block[: block.index("CONSTRAINT")], re.M))
    assert names == {"id", "occurred_at", "token_id", "method", "route", "status", "outcome", "origin",
                     "occurrences", "source"}


# --- Com banco (ARTIGO2MD_DB_TESTS=1) ----------------------------------------------------------------------


async def _connect(settings):
    return await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
        password=settings.password, database=settings.database, timeout=10,
    )


def _hash() -> bytes:
    return uuid.uuid4().bytes * 2  # 32 bytes


async def _token(connection, **overrides) -> int:
    values = {"label": "token de teste", "token_hash": _hash(), "cost_cap_usd": 1, "expires_in": "1 day"}
    values.update(overrides)
    return await connection.fetchval(
        "INSERT INTO gateway_tokens (label, token_hash, cost_cap_usd, expires_at) "
        f"VALUES ($1, $2, $3, now() + interval '{values['expires_in']}') RETURNING id",
        values["label"], values["token_hash"], values["cost_cap_usd"],
    )


@requires_db
def test_migration_0007_applies_once_and_is_idempotent(empty_database):
    async def scenario():
        connection = await _connect(empty_database)
        try:
            first = await migrator.apply_migrations_on(connection)
            second = await migrator.apply_migrations_on(connection)
            tables = {r["tablename"] for r in await connection.fetch(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public' AND tablename LIKE 'gateway\\_%'")}
            trigger = await connection.fetchval(
                "SELECT count(*) FROM pg_trigger WHERE tgname = 'gateway_conversations_require_read_only'")
            return first, second, tables, trigger
        finally:
            await connection.close()

    first, second, tables, trigger = asyncio.run(scenario())
    expected = tuple(m.version for m in migrator.known_migrations())
    assert first.applied == expected and 7 in first.applied and second.applied == ()
    assert tables == {"gateway_tokens", "gateway_token_projects", "gateway_conversations", "gateway_access_records"}
    assert trigger == 1


@requires_db
def test_token_checks_refuse_values_outside_the_rules(migrated_database):
    async def scenario():
        connection = await _connect(migrated_database)
        try:
            refused = 0
            bad = [
                {"token_hash": b"\x00" * 31},
                {"token_hash": b"\x00" * 33},
                {"cost_cap_usd": 0},
                {"cost_cap_usd": -1},
                {"label": "   "},
                {"label": "x" * 201},
                {"expires_in": "-1 second"},
            ]
            for override in bad:
                try:
                    await _token(connection, **override)
                except asyncpg.CheckViolationError:
                    refused += 1
            ok = await _token(connection, label="y" * 200)
            same = _hash()
            await _token(connection, token_hash=same)
            duplicated = False
            try:
                await _token(connection, token_hash=same)
            except asyncpg.UniqueViolationError:
                duplicated = True
            return len(bad), refused, ok, duplicated
        finally:
            await connection.close()

    total, refused, ok, duplicated = asyncio.run(scenario())
    assert refused == total and ok and duplicated


@requires_db
def test_trigger_refuses_non_read_only_and_global_conversations_and_scope_cascades(migrated_database):
    async def scenario():
        connection = await _connect(migrated_database)
        try:
            token = await _token(connection)
            project = await connection.fetchval("INSERT INTO projects (name, name_key) VALUES ($1, $1) RETURNING id",
                                                f"gw {uuid.uuid4().hex[:8]}")
            full = await connection.fetchval(
                "INSERT INTO chat_conversations (project_id, title, mode) VALUES ($1, 't', 'full') RETURNING id", project)
            scoped = await connection.fetchval(
                "INSERT INTO chat_conversations (project_id, title, mode) VALUES ($1, 't', 'read_only') RETURNING id",
                project)
            everywhere = await connection.fetchval(
                "INSERT INTO chat_conversations (project_id, title, mode) VALUES (NULL, 't', 'read_only') RETURNING id")
            refused = []
            for conversation in (full, everywhere):
                try:
                    await connection.execute(
                        "INSERT INTO gateway_conversations (conversation_id, token_id) VALUES ($1, $2)", conversation, token)
                    refused.append(False)
                except asyncpg.CheckViolationError:
                    refused.append(True)
            missing_refused = False
            try:  # conversa inexistente: quem recusa é a chave estrangeira
                await connection.execute(
                    "INSERT INTO gateway_conversations (conversation_id, token_id) VALUES (999999999, $1)", token)
            except asyncpg.ForeignKeyViolationError:
                missing_refused = True
            await connection.execute(
                "INSERT INTO gateway_conversations (conversation_id, token_id) VALUES ($1, $2)", scoped, token)
            await connection.execute(
                "INSERT INTO gateway_token_projects (token_id, project_id) VALUES ($1, $2)", token, project)
            await connection.execute("DELETE FROM chat_conversations WHERE id = $1", scoped)
            after_conversation = await connection.fetchval("SELECT count(*) FROM gateway_conversations")
            await connection.execute("DELETE FROM projects WHERE id = $1", project)
            after_project = await connection.fetchval("SELECT count(*) FROM gateway_token_projects")
            token_kept = await connection.fetchval("SELECT count(*) FROM gateway_tokens WHERE id = $1", token)
            return refused, missing_refused, after_conversation, after_project, token_kept
        finally:
            await connection.close()

    refused, missing_refused, after_conversation, after_project, token_kept = asyncio.run(scenario())
    assert refused == [True, True] and missing_refused
    assert after_conversation == 0 and after_project == 0 and token_kept == 1  # cascatas não tocam o token


@requires_db
def test_access_record_checks_refuse_values_outside_the_closed_lists(migrated_database):
    insert = (
        "INSERT INTO gateway_access_records (method, route, status, outcome, source, occurrences) "
        "VALUES ($1, '/health', 200, $2, $3, $4)"
    )

    async def scenario():
        connection = await _connect(migrated_database)
        try:
            bad = [
                ("TRACE", "accepted", "api", 1),
                ("get", "accepted", "api", 1),
                ("GET", "unknown_outcome", "api", 1),
                ("GET", "accepted", "app", 1),
                ("GET", "accepted", "api", 0),
            ]
            refused = 0
            for row in bad:
                try:
                    await connection.execute(insert, *row)
                except asyncpg.CheckViolationError:
                    refused += 1
            for outcome in OUTCOMES:
                await connection.execute(insert, "OTHER", outcome, "gateway", 1)
            for method in METHODS:
                await connection.execute(insert, method, "accepted", "api", 3)
            total = await connection.fetchval("SELECT count(*) FROM gateway_access_records")
            origin = await connection.fetchval(
                "INSERT INTO gateway_access_records (method, route, status, outcome, origin, source) "
                "VALUES ('GET', 'unmatched', 404, 'route_not_found', '203.0.113.7', 'gateway') RETURNING origin::text")
            return len(bad), refused, total, origin
        finally:
            await connection.close()

    total_bad, refused, total, origin = asyncio.run(scenario())
    assert refused == total_bad and total == len(OUTCOMES) + len(METHODS)
    assert origin.startswith("203.0.113.7")
