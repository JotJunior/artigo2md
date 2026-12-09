"""Testes SEM banco do SQL, do runner de migrações e da guarda do banco temporário (tarefas 3.1.6, 3.2.6, 3.3.4).

O comportamento contra um Postgres de verdade está em `test_store_integration.py` (ARTIGO2MD_DB_TESTS=1).
Aqui o runner roda sobre uma conexão de mentira, só para conferir a ordem das chamadas e que nenhuma
mensagem de erro carrega texto bruto do servidor.
"""
from __future__ import annotations

import ast
import asyncio
import hashlib
import re
from pathlib import Path

import asyncpg
import pytest
import store_db

from artigo2md import router
from artigo2md.store import errors, migrator, models

MIGRATIONS_DIR = Path(migrator.__file__).parent / "migrations"
SQL_0001 = (MIGRATIONS_DIR / "0001_initial.sql").read_text(encoding="utf-8")
SQL_0002 = (MIGRATIONS_DIR / "0002_project_api.sql").read_text(encoding="utf-8")
SQL_0004 = (MIGRATIONS_DIR / "0004_assistant.sql").read_text(encoding="utf-8")
SQL_0005 = (MIGRATIONS_DIR / "0005_document_index.sql").read_text(encoding="utf-8")
SQL_0006 = (MIGRATIONS_DIR / "0006_chat.sql").read_text(encoding="utf-8")
SQL_0007 = (MIGRATIONS_DIR / "0007_gateway.sql").read_text(encoding="utf-8")


def _current_check_lists() -> dict[str, tuple[str, ...]]:
    """Listas dos CHECK vigentes depois de todas as migrações: uma redefinição (0002+) substitui a anterior."""
    current: dict[str, tuple[str, ...]] = {}
    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        current.update(_check_lists(path.read_text(encoding="utf-8")))
    return current


# --- known_migrations (3.2.6) -------------------------------------------------------------------------


def test_known_migrations_are_contiguous_from_0001():
    migrations = migrator.known_migrations()
    assert [m.version for m in migrations] == list(range(1, len(migrations) + 1))
    assert migrations[0].name == "0001_initial.sql"


def test_known_migrations_checksum_is_sha256_of_file_bytes_and_stable():
    first = migrator.known_migrations()
    second = migrator.known_migrations()
    assert first == second
    for migration in first:
        raw = (MIGRATIONS_DIR / migration.name).read_bytes()
        assert migration.checksum == hashlib.sha256(raw).hexdigest()
        assert migration.sql == raw.decode("utf-8")


def test_migration_file_names_follow_the_pattern():
    names = sorted(path.name for path in MIGRATIONS_DIR.glob("*.sql"))
    assert names, "nenhum arquivo de migração empacotado"
    for name in names:
        assert re.fullmatch(r"\d{4}_[a-z0-9_]+\.sql", name), name


# --- SQL x constantes (3.1.6) -------------------------------------------------------------------------


def _check_lists(sql: str) -> dict[str, tuple[str, ...]]:
    """Mapeia `CONSTRAINT <nome> CHECK (<col> IN (...))` para a tupla de valores literais."""
    found: dict[str, tuple[str, ...]] = {}
    for match in re.finditer(r"CONSTRAINT (\w+)\s+CHECK \((\w+) IN \(([^)]*)\)\)", sql):
        found[match.group(1)] = tuple(re.findall(r"'([^']*)'", match.group(3)))
    return found


def test_sql_enumerated_values_match_constants_and_router_engines():
    lists = _current_check_lists()
    assert lists["projects_status_check"] == models.PROJECT_STATUSES
    assert lists["sources_kind_check"] == models.SOURCE_KINDS
    assert lists["sources_mode_check"] == models.SOURCE_MODES
    assert lists["jobs_status_check"] == models.JOB_STATUSES
    assert lists["history_events_event_type_check"] == models.EVENT_TYPES  # CHECK vigente (0001 + 0002)
    assert "project_renamed" in models.EVENT_TYPES
    assert "project_renamed" not in _check_lists(SQL_0001)["history_events_event_type_check"]
    assert lists["assistant_settings_provider_check"] == models.ASSISTANT_PROVIDERS  # 0004
    assert lists["jobs_requested_engine_check"] == tuple(router.ENGINES)
    assert tuple(router.ENGINES) == models.REQUESTED_ENGINES


def test_sql_final_states_and_active_index_agree_with_constants():
    assert set(models.FINAL_JOB_STATUSES) == {"succeeded", "failed", "cancelled"}
    assert "WHERE status IN ('pending', 'running')" in SQL_0001  # índice de job ativo por documento
    for status in models.FINAL_JOB_STATUSES:
        assert f"'{status}'" in SQL_0001


def test_sql_declares_the_documented_objects():
    for name in (
        "projects_active_name_key",
        "jobs_one_active_per_document",
        "jobs_document_recent_idx",
        "jobs_project_idx",
        "sources_project_idx",
        "documents_source_idx",
        "history_events_job_idx",
        "jobs_guard_transition",
        "job_results_require_succeeded_job",
        "jobs_succeeded_requires_result",
        "history_events_append_only",
    ):
        assert name in SQL_0001, name
    assert "DEFERRABLE INITIALLY DEFERRED" in SQL_0001
    assert "DEFAULT clock_timestamp()" in SQL_0001
    assert "lower(name)" not in SQL_0001  # a regra de nome não depende da localidade do banco


def test_sql_identifiers_are_ascii_snake_case_english_shape():
    """Quickstart, cenário 14.4 (FR-020): todo identificador declarado é ASCII `snake_case`."""
    names: list[str] = []
    for sql in (SQL_0001, SQL_0002, SQL_0004, SQL_0005, SQL_0006, SQL_0007):
        names += re.findall(
            r"CREATE (?:OR REPLACE )?(?:UNIQUE )?(?:TABLE|INDEX|FUNCTION|TRIGGER|CONSTRAINT TRIGGER) (\w+)", sql
        )
        names += re.findall(r"CONSTRAINT (?!TRIGGER)(\w+)", sql)
        names += re.findall(r"ADD COLUMN (\w+)", sql)
    assert names
    for name in names:
        assert re.fullmatch(r"[a-z][a-z0-9_]*", name), name


def test_migration_0002_declares_the_project_api_objects():
    """Contrato store-extensions.md: coluna, índice parcial, CHECK de eventos e função do gatilho."""
    assert "ALTER TABLE jobs ADD COLUMN published_at timestamptz;" in SQL_0002
    assert (
        "CREATE INDEX jobs_unpublished_idx ON jobs (id) WHERE status = 'pending' AND published_at IS NULL;"
        in SQL_0002
    )
    assert "DROP CONSTRAINT history_events_event_type_check" in SQL_0002
    assert "CREATE OR REPLACE FUNCTION jobs_guard_transition()" in SQL_0002
    assert "OLD.status = 'pending' AND NEW.status IN ('running', 'cancelled', 'failed')" in SQL_0002
    assert "published_at" not in SQL_0001  # a 0001 não é alterada


def test_migration_0004_declares_the_assistant_objects_and_never_stores_the_api_key():
    assert "CREATE TABLE assistant_settings" in SQL_0004
    assert "CREATE TABLE assistant_notice_acceptances" in SQL_0004
    assert "CHECK (id = 1)" in SQL_0004  # linha única
    assert "CHECK (btrim(remote_model) <> '')" in SQL_0004
    assert "CHECK (notice_version > 0)" in SQL_0004
    assert "CREATE UNIQUE INDEX assistant_notice_acceptances_version_key" in SQL_0004
    assert models.DEFAULT_REMOTE_MODEL == "claude-haiku-5-5"
    for forbidden in ("api_key", "credential", "secret", "token"):
        assert not re.search(rf"(?m)^[^-\n]*\b{forbidden}\b", SQL_0004.lower()), forbidden  # fora de comentários
    assert "ALTER TABLE" not in SQL_0004  # nenhuma tabela anterior é alterada


def test_migration_0004_follows_0003_contiguously():
    names = [m.name for m in migrator.known_migrations()]
    assert names[:4] == ["0001_initial.sql", "0002_project_api.sql", "0003_page_maps.sql", "0004_assistant.sql"]


def test_migration_0002_trigger_function_keeps_every_other_rule_of_0001():
    """A função nova difere da antiga só pela origem `pending` aceitar `failed`."""

    def body(sql: str, marker: str) -> str:
        start = sql.index(marker)
        return sql[start : sql.index("$$;", sql.index("AS $$", start))]

    old = body(SQL_0001, "CREATE FUNCTION jobs_guard_transition()")
    new = body(SQL_0002, "CREATE OR REPLACE FUNCTION jobs_guard_transition()")
    old_rule = "(OLD.status = 'pending' AND NEW.status IN ('running', 'cancelled'))"
    new_rule = "(OLD.status = 'pending' AND NEW.status IN ('running', 'cancelled', 'failed'))"
    assert old_rule in old and new_rule in new
    assert new.replace("CREATE OR REPLACE", "CREATE").replace(new_rule, old_rule) == old


STORE_DIR = Path(migrator.__file__).parent
_SNAKE_CASE = re.compile(r"_{0,2}[a-z][a-z0-9]*(?:_[a-z0-9]+)*_{0,2}")  # aceita prefixo `_` e dunders (`__init__`)
_PASCAL_CASE = re.compile(r"_?[A-Z][A-Za-z0-9]*")


def test_python_files_modules_classes_and_functions_have_the_expected_shape():
    """FR-020 / US5-8 (quickstart 14.4): arquivos e módulos `snake_case`, classes `PascalCase`, funções `snake_case`, tudo ASCII.

    Só confere a forma; que os nomes estejam em inglês segue na revisão humana.
    """
    sources = sorted(STORE_DIR.rglob("*.py"))
    assert sources, "nenhum módulo Python encontrado em src/artigo2md/store/"
    problems: list[str] = []
    for path in sources:
        relative = path.relative_to(STORE_DIR)
        for part in relative.parts[:-1]:  # diretórios do pacote
            if part != "__pycache__" and not re.fullmatch(r"[a-z][a-z0-9_]*", part):
                problems.append(f"diretório {relative.parent}")
        if not path.stem.isascii() or not _SNAKE_CASE.fullmatch(path.stem):
            problems.append(f"arquivo {relative}")
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
            if isinstance(node, ast.ClassDef) and not (node.name.isascii() and _PASCAL_CASE.fullmatch(node.name)):
                problems.append(f"classe {node.name} em {relative}")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not (
                node.name.isascii() and _SNAKE_CASE.fullmatch(node.name)
            ):
                problems.append(f"função {node.name} em {relative}")
    assert not problems, "nomes fora da forma esperada: " + "; ".join(problems)


# --- guarda de nome do banco temporário (3.3.4) --------------------------------------------------------


def test_valid_temporary_names_pass_the_guard():
    for _ in range(5):
        name = store_db.new_test_db_name()
        store_db.assert_droppable(name, "artigo2md")
    store_db.assert_droppable("artigo2md_test_0123456789abcdef", "artigo2md")


@pytest.mark.parametrize(
    "name",
    [
        "artigo2md",  # banco real típico
        "postgres",
        "artigo2md_test_",
        "artigo2md_test_0123456789abcde",  # 15 hex
        "artigo2md_test_0123456789abcdef0",  # 17 hex
        "artigo2md_test_0123456789ABCDEF",  # maiúsculas
        "artigo2md_test_0123456789abcdeg",  # não-hex
        'artigo2md_test_0123456789abcdef"; DROP DATABASE artigo2md; --',
        "artigo2md_test_0123456789abcdef\n",
        " artigo2md_test_0123456789abcdef",
        "",
    ],
)
def test_guard_refuses_unsafe_names_without_touching_anything(name):
    with pytest.raises(store_db.UnsafeDropError):
        store_db.assert_droppable(name, "artigo2md")


def test_guard_refuses_the_real_database_even_if_it_matches_the_pattern():
    name = "artigo2md_test_0123456789abcdef"
    with pytest.raises(store_db.UnsafeDropError):
        store_db.assert_droppable(name, name)


def test_drop_and_create_run_the_guard_before_any_connection(monkeypatch):
    """Nome fora do padrão aborta antes de qualquer tentativa de conexão (nada é executado)."""

    async def _boom(*_args, **_kwargs):
        raise AssertionError("tentou conectar")

    monkeypatch.setattr(store_db, "_connect", _boom)

    class _Settings:
        database = "artigo2md"

    with pytest.raises(store_db.UnsafeDropError):
        asyncio.run(store_db.drop_database(_Settings(), "artigo2md"))
    with pytest.raises(store_db.UnsafeDropError):
        asyncio.run(store_db.create_database(_Settings(), 'x"; DROP DATABASE artigo2md; --'))


def test_quote_ident_doubles_quotes():
    assert store_db.quote_ident("abc") == '"abc"'
    assert store_db.quote_ident('a"b') == '"a""b"'


# --- runner sobre conexão de mentira ------------------------------------------------------------------


class _Tx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *_exc):
        return False


class FakeConnection:
    """Registra as chamadas; `history` simula as linhas de `schema_migrations`."""

    def __init__(self, history=(), lock=True, fail_on: str | None = None, fail_with=None):
        self.history = [{"version": v, "checksum": c} for v, c in history]
        self.lock = lock
        self.fail_on = fail_on
        self.fail_with = fail_with
        self.statements: list[str] = []

    async def fetchval(self, query, *args):
        return self.lock

    async def fetch(self, query, *args):
        return self.history

    def transaction(self):
        return _Tx()

    async def execute(self, query, *args):
        self.statements.append(query)
        if self.fail_on is not None and self.fail_on in query:
            raise self.fail_with


def _migration(version: int, sql: str = "SELECT 1") -> migrator.Migration:
    name = f"{version:04d}_test.sql"
    return migrator.Migration(version, name, hashlib.sha256(sql.encode()).hexdigest(), sql)


def test_runner_applies_pending_in_order_and_reports():
    connection = FakeConnection()
    report = asyncio.run(migrator.apply_migrations_on(connection, [_migration(1), _migration(2)]))
    assert report.applied == (1, 2)
    assert report.current_version == 2
    inserts = [s for s in connection.statements if s.startswith("INSERT INTO schema_migrations")]
    assert len(inserts) == 2
    assert connection.statements[-1].startswith("SELECT pg_advisory_unlock")


def test_runner_is_a_noop_when_everything_is_applied():
    migrations = [_migration(1), _migration(2)]
    connection = FakeConnection(history=[(m.version, m.checksum) for m in migrations])
    report = asyncio.run(migrator.apply_migrations_on(connection, migrations))
    assert report.applied == ()
    assert report.current_version == 2
    assert "já está atualizado (versão 2)" in report.summary
    assert not any(s.startswith("INSERT") for s in connection.statements)


def test_runner_applies_only_pending_when_partially_applied():
    migrations = [_migration(1), _migration(2), _migration(3)]
    connection = FakeConnection(history=[(1, migrations[0].checksum)])
    report = asyncio.run(migrator.apply_migrations_on(connection, migrations))
    assert report.applied == (2, 3)
    assert report.current_version == 3


def test_runner_refuses_newer_schema_before_applying_anything():
    migrations = [_migration(1)]
    connection = FakeConnection(history=[(1, migrations[0].checksum), (9999, "0" * 64)])
    with pytest.raises(errors.SchemaTooNewError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, migrations))
    assert "versão 9999" in str(caught.value)
    assert not any("SELECT 1" == s for s in connection.statements)


def test_runner_refuses_changed_checksum_before_applying_anything():
    migrations = [_migration(1), _migration(2)]
    connection = FakeConnection(history=[(1, "f" * 64)])
    with pytest.raises(errors.MigrationChecksumError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, migrations))
    assert "0001_test.sql foi alterada depois de aplicada" in str(caught.value)
    assert not any(s.startswith("INSERT") for s in connection.statements)


def test_runner_refuses_diverging_history():
    """Versão aplicada abaixo da maior conhecida, mas sem arquivo: histórico divergente."""
    migrations = [_migration(2)]  # simula o arquivo 0001 que sumiu do código (a verificação é por versão)
    connection = FakeConnection(history=[(1, "a" * 64)])
    with pytest.raises(errors.MigrationChecksumError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, migrations))
    assert "a migração 0001 foi aplicada mas não existe mais" in str(caught.value)


def test_runner_times_out_waiting_for_the_lock_and_never_runs_anything():
    connection = FakeConnection(lock=False)
    with pytest.raises(errors.MigrationLockTimeoutError) as caught:
        asyncio.run(
            migrator.apply_migrations_on(
                connection, [_migration(1)], lock_wait_seconds=0.05, lock_poll_seconds=0.01
            )
        )
    assert "há mais de" in str(caught.value)
    assert connection.statements == []  # nem criou a tabela de controle, nem tentou liberar o lock


def test_failed_migration_names_the_file_and_never_leaks_server_text():
    secret = "detalhe-bruto-do-servidor password=segredo-123"
    connection = FakeConnection(fail_on="BAD SQL", fail_with=asyncpg.PostgresError(secret))
    migrations = [_migration(1), _migration(2, "BAD SQL")]
    with pytest.raises(errors.MigrationFailedError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, migrations))
    text = str(caught.value)
    assert "0002_test.sql" in text and "foi desfeita" in text
    assert secret not in text and "segredo-123" not in text
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


def test_connection_loss_becomes_database_unavailable_without_raw_text():
    connection = FakeConnection(fail_on="BAD SQL", fail_with=OSError("host=10.0.0.9 senha=xyz"))
    with pytest.raises(errors.DatabaseUnavailableError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, [_migration(1, "BAD SQL")]))
    assert "10.0.0.9" not in str(caught.value) and "xyz" not in str(caught.value)
    assert caught.value.__cause__ is None


def test_apply_migrations_connect_failure_is_generic_and_hides_the_password(monkeypatch):
    from artigo2md.store import DbSettings

    settings = DbSettings(host="127.0.0.1", port=5432, user="u", database="d", password="senha-super-secreta")

    async def _refuse(*_args, **kwargs):
        raise OSError(f"falha com password={kwargs.get('password')}")

    monkeypatch.setattr(asyncpg, "connect", _refuse)
    with pytest.raises(errors.DatabaseUnavailableError) as caught:
        asyncio.run(migrator.apply_migrations(settings))
    assert "senha-super-secreta" not in str(caught.value)
    assert caught.value.__cause__ is None and caught.value.__suppress_context__


# --- migração 0005 (document-index, tarefa 4.3.6) ----------------------------------------------------

# SHA-256 dos arquivos 0001 a 0004 conferido em 2026-12-04 (`shasum -a 256`), com os quatro arquivos sem
# alteração no git (`git status`): a 0005 é aditiva e nenhuma migração publicada pode mudar (FR-042).
PUBLISHED_CHECKSUMS = {
    1: "0d3ef8d8d8a4bb2116cb2d37bf0b9f7c2dcd105cd40c1549eb13ebb48fdd3561",
    2: "97d7bce0d0fb9027d751add7a2cb4a4a5efc9730c4fdbb3fefda0ce4fde90280",
    3: "308053a26d338838ca9226022046071344c2ec7e472ed25f080f11ae36444474",
    4: "55dd0425738645a9796a253164513a631dd7bc243c99940bb89e0b9bd3b52651",
}


def _statements(sql: str) -> list[str]:
    """Instruções do arquivo sem comentários de linha (as migrações não usam `;` dentro de literais)."""
    without_comments = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    return [part.strip() for part in re.split(r";\s*(?:\n|$)", without_comments) if part.strip()]


def test_published_migrations_0001_to_0004_keep_their_checksums():
    by_version = {m.version: m.checksum for m in migrator.known_migrations()}
    for version, checksum in PUBLISHED_CHECKSUMS.items():
        assert by_version[version] == checksum, version


def test_migration_0005_follows_0004_contiguously_and_starts_with_the_extension():
    names = [m.name for m in migrator.known_migrations()]
    assert names[4] == "0005_document_index.sql"
    assert _statements(SQL_0005)[0] == "CREATE EXTENSION IF NOT EXISTS vector"


def test_migration_0005_declares_the_documented_objects():
    for table in (
        "index_scope", "embedding_models", "index_requests", "project_index_settings", "index_runs", "chunks",
        "index_documents", "index_removal_confirmations", "index_removals", "project_deletion_audit",
    ):
        assert f"CREATE TABLE {table} (" in SQL_0005, table
    # Mesma definição de tests/test_index_text_search_integration.py (coluna gerada confirmada no banco real).
    assert "search_vector       tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED" in SQL_0005
    assert "embedding           vector(768)" in SQL_0005
    assert "USING hnsw (embedding vector_cosine_ops)" in SQL_0005
    assert "USING gin (search_vector)" in SQL_0005
    assert "CREATE UNIQUE INDEX index_runs_one_active_per_document" in SQL_0005
    assert "CONSTRAINT chunks_run_ordinal_key UNIQUE (run_id, ordinal)" in SQL_0005
    assert "'rebuild'" in SQL_0005  # kind de index_requests (block-009)


def test_migration_0005_audit_table_has_no_foreign_key_and_no_identifying_columns():
    block = SQL_0005[SQL_0005.index("CREATE TABLE project_deletion_audit ("):]
    block = block[: block.index(");")]
    assert "REFERENCES" not in block  # fora da cascata (block-008)
    for forbidden in ("name", "path", "text", "token", "content"):
        assert not re.search(rf"(?m)^\s+\w*{forbidden}\w*\s", block), forbidden
    assert "BEFORE UPDATE OR DELETE ON project_deletion_audit" in SQL_0005  # só acréscimo


def test_migration_0005_event_types_keep_the_0002_set_plus_the_seven_index_events():
    lists = _check_lists(SQL_0005)["history_events_event_type_check"]
    previous = _check_lists(SQL_0002)["history_events_event_type_check"]
    assert lists[: len(previous)] == previous
    assert lists[len(previous):] == (
        "index_requested", "index_started", "index_succeeded", "index_failed",
        "index_full_load_confirmed", "index_removal_refused", "index_removed",
    )
    assert lists == models.EVENT_TYPES


def test_migration_0005_only_adds_and_never_touches_other_tables_but_the_event_check():
    altered = re.findall(r"(?m)^ALTER TABLE (\w+)", SQL_0005)
    assert altered == ["history_events", "history_events"]  # DROP + ADD da CHECK de tipos de evento
    assert not re.search(r"(?m)^(DROP TABLE|TRUNCATE|DELETE FROM|UPDATE )", SQL_0005)


def test_runner_applies_0005_in_one_migration_with_the_extension_first():
    migration = next(m for m in migrator.known_migrations() if m.version == 5)
    connection = FakeConnection(history=[(m.version, m.checksum) for m in migrator.known_migrations() if m.version < 5])
    # Só até a 0005: as migrações seguintes têm testes próprios.
    report = asyncio.run(migrator.apply_migrations_on(connection, list(migrator.known_migrations())[:5]))
    assert report.applied == (5,)
    executed = [s for s in connection.statements if s == migration.sql]
    assert len(executed) == 1  # o arquivo inteiro roda numa só chamada, dentro da transação do runner


def test_missing_extension_never_leaks_the_raw_server_text():
    raw = 'extension "vector" is not available password=segredo-0005'
    connection = FakeConnection(
        history=[(m.version, m.checksum) for m in migrator.known_migrations() if m.version < 5],
        fail_on="CREATE EXTENSION IF NOT EXISTS vector",
        fail_with=asyncpg.PostgresError(raw),
    )
    with pytest.raises(errors.MigrationFailedError) as caught:
        asyncio.run(migrator.apply_migrations_on(connection, list(migrator.known_migrations())))
    text = str(caught.value)
    assert "0005_document_index.sql" in text and "foi desfeita" in text
    assert "segredo-0005" not in text and "vector" not in text.replace("0005_document_index", "")
    assert "stack/compose.yaml" in text and "stack/up.sh --atualizar-imagens" in text  # diz o que fazer (11.4.2)
    assert "Os dados existentes não foram alterados." in text
