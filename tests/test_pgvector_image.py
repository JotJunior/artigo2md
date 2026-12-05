"""Imagem do banco com a extensão de vetores (document-index, tarefa 3.1.7; FR-037).

Só roda com `ARTIGO2MD_STACK=1` e um Postgres no ar com a imagem do `stack/compose.yaml`; os parâmetros de conexão vêm
do ambiente (`ARTIGO2MD_POSTGRES_PORT`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`) ou do arquivo apontado por
`ARTIGO2MD_STACK_ENV`, como nos demais testes de integração. O banco real da stack é usado só para o `CREATE DATABASE`;
a extensão é criada num banco temporário `artigo2md_test_<16 hex>`, que é apagado no fim (inclusive após falha).
"""
from __future__ import annotations

import asyncio
import os
import re
from pathlib import Path

import pytest

import store_db

pytestmark = pytest.mark.skipif(
    os.environ.get("ARTIGO2MD_STACK") != "1", reason="usa o Postgres da stack: defina ARTIGO2MD_STACK=1"
)

COMPOSE = Path(__file__).resolve().parent.parent / "stack" / "compose.yaml"
IMAGE_PATTERN = re.compile(r"image:\s*pgvector/pgvector:(\d+\.\d+\.\d+)-pg(\d+)-trixie@sha256:[0-9a-f]{64}")


def _expected_from_compose() -> tuple[str, int]:
    """Versão da extensão e versão maior do Postgres declaradas na imagem do `compose.yaml` (não repetidas aqui)."""
    match = IMAGE_PATTERN.search(COMPOSE.read_text(encoding="utf-8"))
    assert match, "A imagem do serviço postgres em stack/compose.yaml não é a do pgvector com digest fixado."
    return match.group(1), int(match.group(2))


async def _probe(settings, database: str) -> dict:
    import asyncpg

    connection = await asyncpg.connect(
        host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
        password=settings.password, database=database, timeout=10,
    )
    try:
        await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        await connection.execute("CREATE EXTENSION IF NOT EXISTS vector")  # idempotente (a migração 0005 usará isto)
        return {
            "server_version_num": int(await connection.fetchval("SHOW server_version_num")),
            "extversion": await connection.fetchval("SELECT extversion FROM pg_extension WHERE extname = 'vector'"),
            "regtype": await connection.fetchval("SELECT format_type(to_regtype('vector')::oid, 768)"),
            "cosine_same": await connection.fetchval("SELECT '[1,2,3]'::vector(3) <=> '[1,2,3]'::vector(3)"),
            "cosine_orthogonal": await connection.fetchval("SELECT '[1,0]'::vector(2) <=> '[0,1]'::vector(2)"),
        }
    finally:
        await connection.close()


def test_create_extension_vector_in_temporary_database() -> None:
    from artigo2md.store import DbSettings, StoreConfigError

    try:
        base = DbSettings.from_env()
    except StoreConfigError as exc:
        pytest.fail(f"O teste precisa da stack configurada: {exc}", pytrace=False)
    expected_extension, expected_major = _expected_from_compose()
    name = store_db.new_test_db_name()
    asyncio.run(store_db.create_database(base, name))
    try:
        facts = asyncio.run(_probe(store_db.settings_for(base, name), name))
    finally:
        asyncio.run(store_db.drop_database(base, name))
    assert facts["server_version_num"] // 10000 == expected_major
    assert facts["extversion"] == expected_extension
    assert facts["regtype"] == "vector(768)"
    assert facts["cosine_same"] == pytest.approx(0.0, abs=1e-6)
    assert facts["cosine_orthogonal"] == pytest.approx(1.0, abs=1e-6)
