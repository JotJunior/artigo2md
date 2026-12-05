"""Migração `0005_document_index.sql` contra o Postgres real (document-index, tarefa 4.3.7; FR-037, FR-009, FR-010).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a isolada do worktree, nunca a do operador). Usa os bancos
temporários `artigo2md_test_<16 hex>` de tests/conftest.py. Os dados inseridos aqui são fictícios e só existem no
banco temporário, que é apagado no fim.
"""
from __future__ import annotations

import asyncio
import dataclasses
import secrets

import asyncpg
import pytest
from store_db import requires_db

from artigo2md.store import errors, migrator

pytestmark = requires_db

ZERO_VECTOR = "[" + ",".join(["0"] * 768) + "]"


async def _open(settings) -> asyncpg.Connection:
    return await asyncpg.connect(
        host=settings.resolve_connect_host(),
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
        timeout=10,
    )


def _run(settings, scenario):
    async def main():
        connection = await _open(settings)
        try:
            return await scenario(connection)
        finally:
            await connection.close()

    return asyncio.run(main())


async def _make_run(connection, *, status: str = "pending", model_id: int | None = None) -> dict:
    """Projeto, fonte, documento, job, modelo, pedido e run, todos fictícios e únicos."""
    tag = secrets.token_hex(6)
    project_id = await connection.fetchval(
        "INSERT INTO projects (name, name_key) VALUES ($1, $1) RETURNING id", f"p-{tag}"
    )
    source_id = await connection.fetchval(
        "INSERT INTO sources (project_id, kind, mode, path) VALUES ($1, 'folder', 'in_place', $2) RETURNING id",
        project_id,
        f"/fictitious/{tag}",
    )
    document_id = await connection.fetchval(
        "INSERT INTO documents (project_id, source_id, path) VALUES ($1, $2, $3) RETURNING id",
        project_id,
        source_id,
        f"doc-{tag}.pdf",
    )
    job_id = await connection.fetchval(
        "INSERT INTO jobs (project_id, document_id, requested_engine) VALUES ($1, $2, 'auto') RETURNING id",
        project_id,
        document_id,
    )
    if model_id is None:
        model_id = await connection.fetchval(
            "INSERT INTO embedding_models (name, revision, dimension) VALUES ($1, $2, 768) RETURNING id",
            f"model-{tag}",
            f"rev-{tag}",
        )
    request_id = await connection.fetchval(
        "INSERT INTO index_requests (project_id, kind, document_count) VALUES ($1, 'document', 1) RETURNING id",
        project_id,
    )
    run_id = await connection.fetchval(
        "INSERT INTO index_runs (project_id, document_id, request_id, job_id, embedding_model_id, run_nonce, status, started_at) "
        "VALUES ($1, $2, $3, $4, $5, $6, 'pending', NULL) RETURNING id",
        project_id,
        document_id,
        request_id,
        job_id,
        model_id,
        secrets.token_urlsafe(16),
    )
    if status != "pending":
        await connection.execute("UPDATE index_runs SET status='running', started_at=now() WHERE id=$1", run_id)
    return {
        "project_id": project_id,
        "source_id": source_id,
        "document_id": document_id,
        "job_id": job_id,
        "model_id": model_id,
        "request_id": request_id,
        "run_id": run_id,
    }


async def _add_chunk(connection, ids: dict, ordinal: int, *, embedded: bool) -> None:
    await connection.execute(
        "INSERT INTO chunks (run_id, project_id, document_id, embedding_model_id, ordinal, page_kind, page_start, "
        "page_end, char_start, char_end, text, search_text, embedding) "
        "VALUES ($1, $2, $3, $4, $5, 'page', 1, 1, 0, 10, 'texto', 'texto', $6::vector)",
        ids["run_id"],
        ids["project_id"],
        ids["document_id"],
        ids["model_id"],
        ordinal,
        ZERO_VECTOR if embedded else None,
    )


# --- aplicação do zero e atomicidade (FR-037) -----------------------------------------------------------


def test_migration_applies_from_scratch_and_marks_the_index_as_real(migrated_database):
    async def scenario(connection):
        extension = await connection.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        scope = await connection.fetchval("SELECT scope FROM index_scope")
        versions = [r["version"] for r in await connection.fetch("SELECT version FROM schema_migrations ORDER BY 1")]
        tables = {
            r["tablename"] for r in await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        }
        return extension, scope, versions, tables

    extension, scope, versions, tables = _run(migrated_database, scenario)
    assert extension  # extensão presente (versão devolvida pelo servidor)
    assert scope == "real"
    assert versions == [m.version for m in migrator.known_migrations()]
    assert {
        "index_scope", "embedding_models", "project_index_settings", "index_requests", "index_runs", "chunks",
        "index_documents", "index_removal_confirmations", "index_removals", "project_deletion_audit",
    } <= tables


@pytest.mark.parametrize(
    "mutation",
    [
        ("CREATE EXTENSION IF NOT EXISTS vector", "CREATE EXTENSION IF NOT EXISTS vector_inexistente_0005"),
        ("\nALTER TABLE history_events ADD CONSTRAINT", "\nSELECT 1/0;\nALTER TABLE history_events ADD CONSTRAINT"),
    ],
    ids=["extension-missing", "failure-at-the-end"],
)
def test_failure_in_the_middle_leaves_nothing_of_0005_applied(empty_database, mutation):
    old, new = mutation

    async def scenario():
        connection = await _open(empty_database)
        try:
            known = list(migrator.known_migrations())
            fifth = known[4]
            assert old in fifth.sql
            broken = dataclasses.replace(fifth, sql=fifth.sql.replace(old, new, 1))
            with pytest.raises(errors.MigrationFailedError) as caught:
                await migrator.apply_migrations_on(connection, known[:4] + [broken])
            tables = {
                r["tablename"]
                for r in await connection.fetch("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
            }
            versions = [r["version"] for r in await connection.fetch("SELECT version FROM schema_migrations ORDER BY 1")]
            extension = await connection.fetchval("SELECT count(*) FROM pg_extension WHERE extname = 'vector'")
            event_check = await connection.fetchval(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'history_events_event_type_check'"
            )
            return str(caught.value), tables, versions, extension, event_check
        finally:
            await connection.close()

    text, tables, versions, extension, event_check = asyncio.run(scenario())
    assert "0005_document_index.sql" in text and "foi desfeita" in text
    assert versions == [1, 2, 3, 4]  # a 0005 não foi registrada
    assert not tables & {"chunks", "index_runs", "index_scope", "project_deletion_audit", "embedding_models"}
    assert extension == 0  # a própria extensão volta atrás junto (mesma transação)
    assert "index_requested" not in event_check  # a CHECK de eventos continua a da 0002


# --- run: estado final imutável, uma ativa por documento, sucesso só com vetores ----------------------------


def test_final_state_of_a_run_is_immutable_and_transitions_follow_the_diagram(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection)
        with pytest.raises(asyncpg.CheckViolationError):  # pending não vai direto a succeeded
            await connection.execute(
                "UPDATE index_runs SET status='succeeded', finished_at=now() WHERE id=$1", ids["run_id"]
            )
        await connection.execute("UPDATE index_runs SET status='running', started_at=now() WHERE id=$1", ids["run_id"])
        await connection.execute("UPDATE index_runs SET status='succeeded', finished_at=now() WHERE id=$1", ids["run_id"])
        outcomes = []
        for sql in (
            "UPDATE index_runs SET status='running', finished_at=NULL WHERE id=$1",
            "UPDATE index_runs SET attempts=attempts+1 WHERE id=$1",
            "UPDATE index_runs SET run_nonce='outro' WHERE id=$1",
        ):
            with pytest.raises(asyncpg.CheckViolationError) as caught:
                await connection.execute(sql, ids["run_id"])
            outcomes.append(str(caught.value))
        return outcomes

    outcomes = _run(migrated_database, scenario)
    assert all("alterad" in o or "não permitida" in o for o in outcomes), outcomes


def test_second_active_run_of_the_same_document_is_refused_by_the_database(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection)
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(
                "INSERT INTO index_runs (project_id, document_id, request_id, job_id, embedding_model_id, run_nonce) "
                "VALUES ($1, $2, $3, $4, $5, 'outro-nonce')",
                ids["project_id"], ids["document_id"], ids["request_id"], ids["job_id"], ids["model_id"],
            )
        # Com a run em estado final, a nova tentativa é aceita (FR-023).
        await connection.execute(
            "UPDATE index_runs SET status='failed', error_code='batch_timeout', finished_at=now() WHERE id=$1",
            ids["run_id"],
        )
        await connection.execute(
            "INSERT INTO index_runs (project_id, document_id, request_id, job_id, embedding_model_id, run_nonce) "
            "VALUES ($1, $2, $3, $4, $5, 'nova-tentativa')",
            ids["project_id"], ids["document_id"], ids["request_id"], ids["job_id"], ids["model_id"],
        )

    _run(migrated_database, scenario)


def test_run_only_succeeds_when_every_chunk_has_its_vector(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection, status="running")
        await _add_chunk(connection, ids, 0, embedded=True)
        await _add_chunk(connection, ids, 1, embedded=False)
        with pytest.raises(asyncpg.CheckViolationError) as caught:
            await connection.execute("UPDATE index_runs SET status='succeeded', finished_at=now() WHERE id=$1", ids["run_id"])
        await connection.execute(
            "UPDATE chunks SET embedding = $1::vector WHERE run_id = $2 AND ordinal = 1", ZERO_VECTOR, ids["run_id"]
        )
        await connection.execute("UPDATE index_runs SET status='succeeded', finished_at=now() WHERE id=$1", ids["run_id"])
        return str(caught.value)

    assert "todos os trechos vetorizados" in _run(migrated_database, scenario)


def test_chunk_constraints_pages_ordinal_and_run_scope(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection)
        other = await _make_run(connection)
        await _add_chunk(connection, ids, 0, embedded=False)
        with pytest.raises(asyncpg.UniqueViolationError):  # idempotência por (run, ordinal)
            await _add_chunk(connection, ids, 0, embedded=False)
        insert = (
            "INSERT INTO chunks (run_id, project_id, document_id, embedding_model_id, ordinal, page_kind, page_start, "
            "page_end, char_start, char_end, text, search_text) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,'t','t')"
        )
        base = (ids["run_id"], ids["project_id"], ids["document_id"], ids["model_id"])
        bad_pages = [(1, "page", 1, 2, 0, 5), (2, "range", 3, 3, 0, 5), (3, "unknown", 1, None, 0, 5), (4, "page", None, None, 0, 5)]
        for ordinal, kind, start, end, c0, c1 in bad_pages:
            with pytest.raises(asyncpg.CheckViolationError):
                await connection.execute(insert, *base, ordinal, kind, start, end, c0, c1)
        with pytest.raises(asyncpg.CheckViolationError):  # char_start < char_end
            await connection.execute(insert, *base, 9, "unknown", None, None, 5, 5)
        await connection.execute(insert, *base, 10, "range", 2, 4, 0, 5)
        await connection.execute(insert, *base, 11, "unknown", None, None, 0, 5)
        with pytest.raises(asyncpg.ForeignKeyViolationError):  # trecho de um projeto na run de outro
            await connection.execute(
                insert, ids["run_id"], other["project_id"], other["document_id"], ids["model_id"], 20, "unknown", None, None, 0, 5
            )

    _run(migrated_database, scenario)


def test_deleting_a_project_cascades_to_the_index_but_not_to_the_audit_table(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection)
        await _add_chunk(connection, ids, 0, embedded=False)
        await connection.execute(
            "INSERT INTO index_documents (document_id, project_id, active_run_id) VALUES ($1, $2, NULL)",
            ids["document_id"], ids["project_id"],
        )
        audit_id = await connection.fetchval(
            "INSERT INTO project_deletion_audit (project_id, documents_count, chunks_count, origin) "
            "VALUES ($1, 1, 1, 'api') RETURNING id",
            ids["project_id"],
        )
        await connection.execute(
            "INSERT INTO history_events (project_id, event_type, message) VALUES ($1, 'index_requested', 'pedido')",
            ids["project_id"],
        )
        await connection.execute("DELETE FROM projects WHERE id = $1", ids["project_id"])
        left = {
            table: await connection.fetchval(f"SELECT count(*) FROM {table} WHERE project_id = $1", ids["project_id"])
            for table in ("index_requests", "index_runs", "chunks", "index_documents", "history_events")
        }
        audit_rows = await connection.fetchval("SELECT count(*) FROM project_deletion_audit WHERE id = $1", audit_id)
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute("UPDATE project_deletion_audit SET chunks_count = 0 WHERE id = $1", audit_id)
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute("DELETE FROM project_deletion_audit WHERE id = $1", audit_id)
        return left, audit_rows

    left, audit_rows = _run(migrated_database, scenario)
    assert set(left.values()) == {0}
    assert audit_rows == 1


def test_removal_confirmation_allows_one_live_token_per_project_and_operation(migrated_database):
    async def scenario(connection):
        ids = await _make_run(connection)
        insert = (
            "INSERT INTO index_removal_confirmations (project_id, operation, token_sha256, documents_count, chunks_count, expires_at) "
            "VALUES ($1, $2, $3, 1, 1, now() + interval '10 minutes')"
        )
        await connection.execute(insert, ids["project_id"], "delete_index", secrets.token_bytes(32))
        with pytest.raises(asyncpg.UniqueViolationError):
            await connection.execute(insert, ids["project_id"], "delete_index", secrets.token_bytes(32))
        await connection.execute(insert, ids["project_id"], "rebuild_index", secrets.token_bytes(32))
        with pytest.raises(asyncpg.CheckViolationError):
            await connection.execute(insert, ids["project_id"], "operacao_invalida", secrets.token_bytes(32))
        await connection.execute(
            "UPDATE index_removal_confirmations SET used_at = now() WHERE project_id = $1 AND operation = 'delete_index'",
            ids["project_id"],
        )
        await connection.execute(insert, ids["project_id"], "delete_index", secrets.token_bytes(32))  # o usado libera o vivo

    _run(migrated_database, scenario)
