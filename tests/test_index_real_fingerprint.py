"""O índice "real" não muda com a suíte de integração (feature document-index, tarefa 7.4.2; SC-007, FR-033).

Só roda com `ARTIGO2MD_DB_TESTS=1` e a stack ISOLADA no ar. O "índice real" aqui é SIMULADO: um banco criado e apagado
pelo próprio teste (`artigo2md_realsim_<16 hex>`, fora do prefixo de teste), migrado — a migração o marca `real` — e
populado com dados conhecidos. O teste calcula a impressão digital, roda a suíte de integração do índice num processo
filho (que usa bancos `artigo2md_test_*` marcados como teste) e confere que contagens e hash são os mesmos depois.
O banco real configurado na stack NUNCA é lido nem escrito por este teste (a conexão administrativa só cria/apaga bancos).
"""
from __future__ import annotations

import asyncio
import dataclasses
import os
import re
import secrets
import subprocess
import sys
from pathlib import Path

import index_fingerprint
import pytest
import store_db

from artigo2md.store import Store, apply_migrations

pytestmark = store_db.requires_db

ROOT = Path(__file__).resolve().parent.parent
CHILD_FLAG = "ARTIGO2MD_FINGERPRINT_CHILD"  # impede que o processo filho rode este teste de novo (recursão)
SIM_PATTERN = re.compile(r"^artigo2md_realsim_[0-9a-f]{16}$")
# Suíte de integração de banco do índice e do repositório. Fora dela, de propósito: os testes de stack/broker (outro
# flag), este arquivo (recursão) e os dois testes de armazenamento que já falham na `main` (fora do escopo da FASE 7).
SUITE = (
    "tests/test_index_scope_integration.py",
    "tests/test_index_store_integration.py",
    "tests/test_index_text_search_integration.py",
    "tests/test_index_vector_filter_integration.py",
    "tests/test_store_migration_0005_integration.py",
    "tests/test_store_extensions_integration.py",
    "tests/test_store_integration.py",
)
SUITE_TIMEOUT_SECONDS = 540


def _run(coro):
    return asyncio.run(coro)


async def _admin(base, statement: str) -> None:
    connection = await store_db._connect(base, base.database)
    try:
        await connection.execute(statement)
    finally:
        await connection.close()


async def _scope(settings) -> str:
    async with await Store.open(settings) as store:
        return (await store.get_index_scope()).scope


@pytest.fixture
def simulated_real_index(db_base_settings):
    """Banco `artigo2md_realsim_*` migrado (marca `real`) e populado com dados conhecidos; apagado no fim."""
    if os.environ.get(CHILD_FLAG):
        pytest.skip("processo filho da própria verificação: não roda de novo")
    name = f"artigo2md_realsim_{secrets.token_hex(8)}"
    assert SIM_PATTERN.fullmatch(name) and name != db_base_settings.database
    settings = dataclasses.replace(db_base_settings, database=name)
    _run(_admin(db_base_settings, f"CREATE DATABASE {store_db.quote_ident(name)}"))
    try:
        _run(apply_migrations(settings))
        _run(index_fingerprint.populate_known_index(settings))
        yield settings
    finally:
        assert SIM_PATTERN.fullmatch(name)  # só se apaga o que este teste criou
        _run(_admin(db_base_settings, f"DROP DATABASE IF EXISTS {store_db.quote_ident(name)} WITH (FORCE)"))


def _passed(output: str) -> int:
    match = re.search(r"(\d+) passed", output)
    return int(match.group(1)) if match else 0


def test_integration_suite_leaves_the_real_index_fingerprint_unchanged(simulated_real_index):
    settings = simulated_real_index
    before = _run(index_fingerprint.compute_for(settings))
    assert before.counts["chunks"] == 6 and before.counts["projects"] == 2  # o índice "real" está populado
    assert _run(_scope(settings)) == "real"

    env = {**os.environ, CHILD_FLAG: "1", "ARTIGO2MD_DB_TESTS": "1"}
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *SUITE],
        cwd=ROOT, env=env, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=SUITE_TIMEOUT_SECONDS,
    )
    tail = done.stdout[-1500:]
    assert done.returncode == 0, f"a suíte de integração falhou:\n{tail}\n{done.stderr[-500:]}"
    assert _passed(done.stdout) >= 50, f"a suíte quase não rodou (flag de banco ausente?):\n{tail}"

    after = _run(index_fingerprint.compute_for(settings))
    assert after.counts == before.counts  # mesmas contagens, tabela a tabela
    assert after.per_project == before.per_project  # mesmo conteúdo por projeto
    assert after.overall == before.overall  # mesma impressão digital
    assert _run(_scope(settings)) == "real"  # a marca também não mudou


def test_fingerprint_detects_any_change_to_the_index_content(simulated_real_index):
    """Controle positivo: a impressão digital MUDA quando o conteúdo muda (senão a igualdade acima não provaria nada)."""
    settings = simulated_real_index
    base = _run(index_fingerprint.compute_for(settings))

    async def sql(statement: str) -> None:
        connection = await store_db._connect(settings, settings.database)
        try:
            await connection.execute(statement)
        finally:
            await connection.close()

    _run(sql("UPDATE chunks SET text = text || ' alterado' WHERE id = (SELECT min(id) FROM chunks)"))
    edited = _run(index_fingerprint.compute_for(settings))
    assert edited.counts == base.counts and edited.overall != base.overall  # mesmas contagens, conteúdo diferente
    assert edited.per_project != base.per_project

    _run(sql("DELETE FROM chunks WHERE id = (SELECT max(id) FROM chunks)"))
    removed = _run(index_fingerprint.compute_for(settings))
    assert removed.counts["chunks"] == base.counts["chunks"] - 1 and removed.overall != edited.overall
