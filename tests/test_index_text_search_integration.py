"""Busca textual do índice no Postgres real (feature document-index, tarefa 4.1; research Decision 6, FR-019).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a isolada do worktree, nunca a do operador). Cada teste usa um
banco temporário `artigo2md_test_<16 hex>` (tests/store_db.py). Confere, no banco de fato, o que a documentação do
Postgres 18 diz de `websearch_to_tsquery` e de coluna gerada com `to_tsvector('simple', ...)`:
https://www.postgresql.org/docs/18/textsearch-controls.html e https://www.postgresql.org/docs/18/ddl-generated-columns.html.
O DDL abaixo repete a definição de `chunks.search_vector` da migração 0005 (data-model.md §Chunk); o teste
`test_migration_0005_*` de tests/test_store_migrations.py confere que o texto da migração é o mesmo.
"""
from __future__ import annotations

import asyncio

import asyncpg
import pytest
from store_db import requires_db

pytestmark = requires_db

GENERATED_COLUMN = "search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple', search_text)) STORED"

ROWS = {
    1: "a rede neural profunda aprende",
    2: "a profunda rede neural",
    3: "drop table users; --",
    4: "iso-27001 e a sigla xyz",
    5: 'foo "bar" baz \\ qux',
}


async def _open(settings) -> asyncpg.Connection:
    return await asyncpg.connect(
        host=settings.resolve_connect_host(),
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
        timeout=10,
    )


async def _with_table(settings, scenario):
    connection = await _open(settings)
    try:
        await connection.execute(
            f"CREATE TABLE chunk_probe (id integer PRIMARY KEY, search_text text NOT NULL, {GENERATED_COLUMN})"
        )
        for row_id, text in ROWS.items():
            await connection.execute("INSERT INTO chunk_probe (id, search_text) VALUES ($1, $2)", row_id, text)
        return await scenario(connection)
    finally:
        await connection.close()


async def _matches(connection, query: str) -> list[int]:
    rows = await connection.fetch(
        "SELECT id FROM chunk_probe WHERE search_vector @@ websearch_to_tsquery('simple', $1) ORDER BY id", query
    )
    return [row["id"] for row in rows]


def _run(settings, scenario):
    return asyncio.run(_with_table(settings, scenario))


def test_generated_column_with_two_argument_to_tsvector_is_accepted(empty_database):
    async def scenario(connection):
        kind = await connection.fetchval(
            "SELECT attgenerated FROM pg_attribute WHERE attrelid = 'chunk_probe'::regclass AND attname = 'search_vector'"
        )
        await connection.execute("UPDATE chunk_probe SET search_text = 'texto novo sobre embeddings' WHERE id = 1")
        return kind, await _matches(connection, "embeddings")

    kind, updated = _run(empty_database, scenario)
    assert kind in ("s", b"s")  # 's' = STORED (o asyncpg devolve o tipo "char" como bytes)
    assert updated == [1]  # a coluna acompanha o texto sem trabalho da aplicação


def test_one_argument_to_tsvector_is_refused_in_a_generated_column(empty_database):
    async def scenario(connection):
        with pytest.raises(asyncpg.PostgresError):
            await connection.execute(
                "CREATE TABLE chunk_probe_default (search_text text, v tsvector GENERATED ALWAYS AS (to_tsvector(search_text)) STORED)"
            )

    _run(empty_database, scenario)


def test_quoted_phrase_only_matches_in_the_given_order(empty_database):
    async def scenario(connection):
        return {
            "ordem": await _matches(connection, '"rede neural profunda"'),
            "invertida": await _matches(connection, '"profunda rede"'),
            "sem_aspas": await _matches(connection, "neural profunda"),
        }

    found = _run(empty_database, scenario)
    assert found["ordem"] == [1]
    assert found["invertida"] == [2]
    assert found["sem_aspas"] == [1, 2]


def test_quotes_slashes_and_database_commands_are_plain_text_and_never_raise(empty_database):
    hostile = [
        '"frase sem fechar',
        'drop table users; -- \\ "',
        '"" )( dummy \\\\ query <->',
        "'; DROP TABLE chunk_probe; --",
        "",
        "   ",
    ]

    async def scenario(connection):
        results = {query: await _matches(connection, query) for query in hostile}
        still_there = await connection.fetchval("SELECT count(*) FROM chunk_probe")
        return results, still_there

    results, still_there = _run(empty_database, scenario)
    assert still_there == len(ROWS)  # nenhum comando embutido na consulta foi executado
    assert results['drop table users; -- \\ "'] == [3]  # os termos viram texto e casam como palavras
    assert results[""] == [] and results["   "] == []  # consulta vazia não casa nada e não levanta erro


def test_hyphenated_terms_and_acronyms_stay_searchable_as_exact_terms(empty_database):
    async def scenario(connection):
        return await _matches(connection, "iso-27001"), await _matches(connection, "xyz")

    hyphen, acronym = _run(empty_database, scenario)
    assert hyphen == [4]
    assert acronym == [4]
