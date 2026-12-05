"""Busca vetorial filtrada por projeto e modelo com índice HNSW (feature document-index, tarefa 4.2, FR-001).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack local (a isolada do worktree, nunca a do operador); cada teste usa
um banco temporário `artigo2md_test_<16 hex>`. Fonte do comportamento: README do pgvector v0.8.7
(https://github.com/pgvector/pgvector/blob/v0.8.7/README.md): "With approximate indexes, filtering is applied
*after* the index is scanned" e, desde a 0.8.0, `hnsw.iterative_scan` (`strict_order`/`relaxed_order`). O teste não
mede custo (SC-003 fica para a tarefa 12.5); só afirma isolamento e a contagem de candidatos.

O DDL repete o desenho de `chunks` da migração 0005 (data-model.md §Chunk): `embedding vector(768)`, índice HNSW com
`vector_cosine_ops` e filtro por `project_id` e `embedding_model_id` na consulta.
"""
from __future__ import annotations

import asyncio

import asyncpg
from store_db import requires_db

pytestmark = requires_db

BIG_PROJECT_ROWS = 5000
SMALL_PROJECT_ROWS = 30
OTHER_MODEL_ROWS = 20
CANDIDATES = 50  # número de candidatos por parte da busca (research.md Decision 8)

# Candidatos de um projeto e de um modelo; o `ORDER BY` externo reordena porque `relaxed_order` pode
# devolver resultados levemente fora de ordem (README do pgvector, seção de varredura iterativa).
SEARCH_SQL = """
SELECT id, project_id, embedding_model_id, distance FROM (
    SELECT id, project_id, embedding_model_id, embedding <=> $1::vector AS distance
    FROM chunk_vec
    WHERE project_id = $2 AND embedding_model_id = $3
    ORDER BY embedding <=> $1::vector
    LIMIT $4
) AS candidates
ORDER BY distance, id
"""


async def _open(settings) -> asyncpg.Connection:
    return await asyncpg.connect(
        host=settings.resolve_connect_host(),
        port=settings.port,
        user=settings.user,
        password=settings.password,
        database=settings.database,
        timeout=10,
    )


async def _seed(connection) -> str:
    """Cria a tabela com dados aleatórios determinísticos e devolve o vetor de consulta como texto `[x,...]`."""
    await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
    await connection.execute(
        "CREATE TABLE chunk_vec (id integer PRIMARY KEY, project_id integer NOT NULL, "
        "embedding_model_id integer NOT NULL, embedding vector(768) NOT NULL)"
    )
    await connection.execute("SELECT setseed(0.42)")
    await connection.execute(
        """
        INSERT INTO chunk_vec (id, project_id, embedding_model_id, embedding)
        SELECT g,
               CASE WHEN g <= $1::int THEN 1 ELSE 2 END,
               1,
               (SELECT array_agg(random()::real - 0.5) FROM generate_series(1, 768) WHERE g > 0)::vector(768)
        FROM generate_series(1, $1::int + $2::int) AS g
        """,
        BIG_PROJECT_ROWS,
        SMALL_PROJECT_ROWS,
    )
    first_other_model = BIG_PROJECT_ROWS + SMALL_PROJECT_ROWS
    await connection.execute(
        """
        INSERT INTO chunk_vec (id, project_id, embedding_model_id, embedding)
        SELECT g, 2, 2, (SELECT array_agg(random()::real - 0.5) FROM generate_series(1, 768) WHERE g > 0)::vector(768)
        FROM generate_series($1::int + 1, $1::int + $2::int) AS g
        """,
        first_other_model,
        OTHER_MODEL_ROWS,
    )
    await connection.execute("CREATE INDEX chunk_vec_hnsw ON chunk_vec USING hnsw (embedding vector_cosine_ops)")
    await connection.execute("ANALYZE chunk_vec")
    query_vector = await connection.fetchval("SELECT embedding::text FROM chunk_vec WHERE id = $1", first_other_model - 5)
    return query_vector


async def _search(connection, query_vector: str, project_id: int, model_id: int, iterative: str | None):
    """Roda a consulta no índice HNSW (varredura sequencial desligada só para forçar o índice no teste)."""
    async with connection.transaction():
        await connection.execute("SET LOCAL enable_seqscan = off")
        if iterative is not None:
            # SET LOCAL não aceita parâmetro: o valor vem de uma lista fixa do teste, nunca de entrada externa.
            assert iterative in {"off", "relaxed_order", "strict_order"}
            await connection.execute(f"SET LOCAL hnsw.iterative_scan = {iterative}")
        plan = "\n".join(
            row[0]
            for row in await connection.fetch(
                "EXPLAIN (COSTS OFF) " + SEARCH_SQL, query_vector, project_id, model_id, CANDIDATES
            )
        )
        rows = await connection.fetch(SEARCH_SQL, query_vector, project_id, model_id, CANDIDATES)
    return plan, rows


def _run(settings, scenario):
    async def main():
        connection = await _open(settings)
        try:
            query_vector = await _seed(connection)
            return await scenario(connection, query_vector)
        finally:
            await connection.close()

    return asyncio.run(main())


def test_search_never_returns_chunks_of_another_project_or_model(empty_database):
    async def scenario(connection, query_vector):
        small = await _search(connection, query_vector, 2, 1, "relaxed_order")
        big = await _search(connection, query_vector, 1, 1, "relaxed_order")
        other_model = await _search(connection, query_vector, 2, 2, "relaxed_order")
        return small, big, other_model

    small, big, other_model = _run(empty_database, scenario)
    assert {row["project_id"] for row in small[1]} == {2}
    assert {row["embedding_model_id"] for row in small[1]} == {1}
    assert {row["project_id"] for row in big[1]} == {1}
    assert {row["embedding_model_id"] for row in other_model[1]} == {2}
    assert len(other_model[1]) == OTHER_MODEL_ROWS


def test_iterative_scan_fills_the_candidates_of_a_small_project_next_to_a_large_one(empty_database):
    async def scenario(connection, query_vector):
        without = await _search(connection, query_vector, 2, 1, None)
        relaxed = await _search(connection, query_vector, 2, 1, "relaxed_order")
        return without, relaxed

    without, relaxed = _run(empty_database, scenario)
    assert "hnsw" in relaxed[0]  # o teste está de fato exercitando o índice HNSW
    # Com o padrão (hnsw.ef_search = 40) o filtro corta o resultado depois da varredura do índice: devolve menos
    # do que existe. Com a varredura iterativa, todos os trechos do projeto pequeno chegam como candidatos.
    assert len(without[1]) < SMALL_PROJECT_ROWS
    assert len(relaxed[1]) == SMALL_PROJECT_ROWS
    distances = [row["distance"] for row in relaxed[1]]
    assert distances == sorted(distances)  # o ORDER BY externo corrige a ordem levemente trocada do relaxed_order
