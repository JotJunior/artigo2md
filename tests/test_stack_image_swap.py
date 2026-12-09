"""Troca da imagem do banco preservando os dados (document-index, tarefa 11.4; FR-037, SC-010, US7 cenário 3).

Guarda de isolamento (tests/stack_isolation.py): estes testes NUNCA chamam `stack/up.sh` nem `stack/down.sh` e nunca
usam o projeto Compose `artigo2md` (a stack real do operador). Eles sobem SÓ o Postgres, num projeto descartável
`artigo2md-it-<hex>` fixado com `docker compose -p`, com volume próprio (`<projeto>_pgdata`), porta livre em
127.0.0.1 e credenciais geradas na hora (arquivo de ambiente temporário, modo 600; nada vai a log nem ao repositório).
Antes do primeiro comando que cria algo, o Compose é consultado só para LER o nome e os volumes que ele resolve, e o
teste falha fechado se não forem os do projeto isolado. Ao final, `down --volumes` do projeto isolado e conferência de
que nada sobrou. Nenhuma imagem é baixada nem removida (`--pull never`): se faltar uma das imagens locais, o teste é
pulado com a razão.

Os testes da guarda (sem Docker) rodam sempre; os do Docker só com `ARTIGO2MD_STACK=1`.
"""
from __future__ import annotations

import asyncio
import os
import re
import secrets
import shutil
import socket
import subprocess
from pathlib import Path

import pytest
from index_support import eligible_document, project_with_source
from stack_isolation import (
    IsolatedCompose,
    IsolationRefused,
    assert_isolated_project,
    assert_resources_isolated,
    assert_safe_args,
)

from artigo2md.store import DbSettings, Store
from artigo2md.store import errors as store_errors
from artigo2md.store.migrator import apply_migrations_on, known_migrations

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "stack" / "compose.yaml"
OLD_IMAGE = "postgres:18-trixie"  # a que o operador usa hoje (sem pgvector)
MISSING_IMAGE = "artigo2md-it-ausente:0"  # nunca existe: simula imagem indisponível
BASELINE_VERSION = 4  # schema antes do document-index
needs_docker = pytest.mark.skipif(
    not os.environ.get("ARTIGO2MD_STACK"), reason="usa Docker: defina ARTIGO2MD_STACK=1"
)


# ── a guarda (sem Docker; sempre roda) ──────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("project", [
    "artigo2md", "artigo2md_pgdata", "artigo2md-postgres-1", "", " artigo2md-it-abcdef12", "artigo2md-it-",
    "outro-projeto", "ARTIGO2MD-IT-ABCDEF12", "artigo2md-it-abc def",
])
def test_guard_refuses_the_operator_project_and_any_name_outside_the_isolated_pattern(project):
    with pytest.raises(IsolationRefused):
        assert_isolated_project(project)


def test_guard_accepts_only_the_throwaway_pattern_and_its_own_resources():
    project = f"artigo2md-it-{secrets.token_hex(4)}"
    assert assert_isolated_project(project) == project
    assert_resources_isolated(project, [f"{project}_pgdata", f"{project}_rabbitmqdata"])
    for foreign in ("artigo2md_pgdata", "artigo2md_rabbitmqdata", "artigo2md_default", "outro_pgdata"):
        with pytest.raises(IsolationRefused):
            assert_resources_isolated(project, [foreign])


def test_guard_refuses_the_start_and_stop_scripts_and_a_project_override_in_the_arguments():
    for args in (("sh", "stack/up.sh"), ("stack/down.sh",), ("--atualizar-imagens", "/x/up.sh")):
        with pytest.raises(IsolationRefused):
            assert_safe_args(args)
    for args in (("-p", "artigo2md"), ("--project-name", "artigo2md")):
        with pytest.raises(IsolationRefused):
            assert_safe_args(args)
    assert_safe_args(("up", "--detach", "--no-deps", "postgres"))


def test_wrapper_refuses_before_building_any_command_and_always_pins_the_isolated_project(tmp_path):
    for bad in ("artigo2md", "artigo2md-it-ab"):
        with pytest.raises(IsolationRefused):
            IsolatedCompose(bad, tmp_path / "e.env", (COMPOSE,))
    project = f"artigo2md-it-{secrets.token_hex(4)}"
    compose = IsolatedCompose(project, tmp_path / "e.env", (COMPOSE,))
    command = compose.command("up", "--detach", "postgres")
    assert command[:4] == ["docker", "compose", "-p", project]
    assert command.count("-p") == 1 and "artigo2md" not in command[3:4]
    with pytest.raises(IsolationRefused):
        compose.command("-p", "artigo2md", "down")
    with pytest.raises(IsolationRefused):
        compose.command("exec", "sh", "stack/down.sh")
    assert compose.log == []  # nenhum comando chegou a ser executado
    compose.project = "artigo2md"  # mesmo que algo troque o nome depois da criação, o comando nem é montado
    with pytest.raises(IsolationRefused):
        compose.command("down", "--volumes")
    with pytest.raises(IsolationRefused):
        compose.teardown()
    assert compose.log == []


# ── infraestrutura do Docker ────────────────────────────────────────────────────────────────────────────────────
def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _image_present(image: str) -> bool:
    return subprocess.run(["docker", "image", "inspect", image], capture_output=True,
                          stdin=subprocess.DEVNULL).returncode == 0


class Harness:
    def __init__(self, compose: IsolatedCompose, settings: DbSettings, work: Path) -> None:
        self.compose = compose
        self.settings = settings
        self.work = work

    def up(self, *, image_override: Path | None, deadline: int = 120) -> subprocess.CompletedProcess[str]:
        files = (COMPOSE,) + ((image_override,) if image_override else ())
        self.compose.compose_files = files
        self.compose.confirm_resolution()  # lê o nome e os volumes resolvidos; falha fechado se não forem os isolados
        return self.compose.run("up", "--detach", "--wait", "--wait-timeout", str(deadline), "--no-deps",
                                "--pull", "never", "postgres", timeout=deadline + 60)

    def stop(self) -> None:  # derruba o container e MANTÉM o volume (sem --volumes): é a "troca de imagem"
        result = self.compose.run("down", "--remove-orphans")
        assert result.returncode == 0, self.compose.show(result)
        assert self.compose.labelled("containers") == []
        assert self.compose.labelled("volumes") == [f"{self.compose.project}_pgdata"]

    def override(self, name: str, image: str) -> Path:
        path = self.work / name
        path.write_text(f"services:\n  postgres:\n    image: {image}\n")
        return path


@pytest.fixture
def harness(tmp_path):
    if not os.environ.get("ARTIGO2MD_STACK"):
        pytest.skip("usa Docker: defina ARTIGO2MD_STACK=1")
    if shutil.which("docker") is None or subprocess.run(["docker", "info"], capture_output=True,
                                                         stdin=subprocess.DEVNULL).returncode != 0:
        pytest.fail("ARTIGO2MD_STACK=1 exige o Docker instalado e em execução")
    missing = [i for i in (OLD_IMAGE,) if not _image_present(i)]
    if missing:
        pytest.skip(f"imagem local ausente ({', '.join(missing)}); este teste não baixa imagens")
    new_image = next(
        (line.split()[1] for line in COMPOSE.read_text().splitlines() if line.strip().startswith("image: pgvector")),
        None,
    )
    if new_image is None or not _image_present(new_image):
        pytest.skip("imagem local do pgvector ausente; este teste não baixa imagens")
    work = tmp_path.resolve()
    data_dir = work / "data"
    data_dir.mkdir()
    password = secrets.token_urlsafe(24)
    port = _free_port()
    env = {
        "POSTGRES_USER": "it_user", "POSTGRES_PASSWORD": password, "POSTGRES_DB": "it_db",
        "ARTIGO2MD_POSTGRES_PORT": str(port), "ARTIGO2MD_RABBITMQ_PORT": str(_free_port()),
        "ARTIGO2MD_API_PORT": str(_free_port()), "ARTIGO2MD_DATA_DIR": str(data_dir),
        "RABBITMQ_DEFAULT_USER": "it_user", "RABBITMQ_DEFAULT_PASS": secrets.token_urlsafe(24),
        "ARTIGO2MD_GATEWAY_ENGINE_KEY": secrets.token_hex(32),  # o compose a exige para interpolar o arquivo inteiro
    }
    env_file = work / "isolated.env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in env.items()))
    env_file.chmod(0o600)
    project = f"artigo2md-it-{secrets.token_hex(4)}"
    compose = IsolatedCompose(project, env_file, (COMPOSE,), secrets=(password, env["RABBITMQ_DEFAULT_PASS"]))
    settings = DbSettings.from_env({k: v for k, v in env.items()}, work)
    instance = Harness(compose, settings, work)
    try:
        yield instance
    finally:
        compose.teardown()


# ── dados e impressão digital ───────────────────────────────────────────────────────────────────────────────────
_IDENT = re.compile(r"^[a-z_][a-z0-9_]*$")


async def _connect(settings: DbSettings):
    import asyncpg

    return await asyncpg.connect(host=settings.resolve_connect_host(), port=settings.port, user=settings.user,
                                 password=settings.password, database=settings.database, timeout=10)


async def fingerprint(settings: DbSettings, only: set[str] | None = None) -> dict[str, tuple[int, str]]:
    """{tabela: (linhas, md5 das linhas ordenadas)} das tabelas de `public` (menos o controle de migrações)."""
    connection = await _connect(settings)
    try:
        names = [r["tablename"] for r in await connection.fetch(
            "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename")]
        result = {}
        for name in names:
            if name == "schema_migrations" or (only is not None and name not in only) or not _IDENT.match(name):
                continue
            row = await connection.fetchrow(
                f'SELECT count(*) AS n, md5(coalesce(string_agg(t::text, \'|\' ORDER BY t::text), \'\')) AS h '
                f'FROM "{name}" t')
            result[name] = (int(row["n"]), str(row["h"]))
        return result
    finally:
        await connection.close()


async def schema_state(settings: DbSettings) -> tuple[int, bool]:
    connection = await _connect(settings)
    try:
        version = await connection.fetchval("SELECT coalesce(max(version), 0) FROM schema_migrations")
        has_scope = await connection.fetchval("SELECT to_regclass('public.index_scope') IS NOT NULL")
        return int(version), bool(has_scope)
    finally:
        await connection.close()


async def migrate_to_baseline(settings: DbSettings) -> None:
    connection = await _connect(settings)
    try:
        await apply_migrations_on(connection, known_migrations()[:BASELINE_VERSION])
    finally:
        await connection.close()


async def migrate_all(settings: DbSettings):
    connection = await _connect(settings)
    try:
        return await apply_migrations_on(connection)
    finally:
        await connection.close()


async def seed(settings: DbSettings) -> dict[str, int]:
    """Projetos, fontes, documentos, resultados e mapas de páginas (presente, indisponível e sem mapa)."""
    store = await Store.open(settings)
    try:
        for name, count in (("Acervo A", 3), ("Acervo B", 2)):
            project, source = await project_with_source(store, name)
            for number in range(count):
                kind = ("present", "unavailable", "none")[number % 3]
                await eligible_document(store, project.id, source.id, f"/pdfs/{name[-1]}{number}.pdf", page_map=kind)
        return {"projects": 2, "documents": 5}
    finally:
        await store.close()


# ── 11.4.1: troca de imagem preserva as contagens (e o conteúdo) ────────────────────────────────────────────────
@needs_docker
def test_swapping_the_database_image_keeps_every_row_and_enables_the_extension(harness):
    old = harness.override("old-image.yaml", OLD_IMAGE)
    started = harness.up(image_override=old)
    assert started.returncode == 0, harness.compose.show(started)
    asyncio.run(migrate_to_baseline(harness.settings))
    assert asyncio.run(schema_state(harness.settings)) == (BASELINE_VERSION, False)
    asyncio.run(seed(harness.settings))
    before = asyncio.run(fingerprint(harness.settings))
    assert before["projects"][0] == 2 and before["sources"][0] == 2 and before["documents"][0] == 5
    assert before["job_results"][0] == 5 and before["job_page_maps"][0] >= 1  # nomes conferidos nas migrações 0001 a 0003

    harness.stop()  # troca a imagem sobre o MESMO volume
    started = harness.up(image_override=None)  # a imagem nova (com pgvector) é a do compose.yaml
    assert started.returncode == 0, harness.compose.show(started)
    report = asyncio.run(migrate_all(harness.settings))
    assert report.applied == (5,) and report.current_version == 5
    version, has_scope = asyncio.run(schema_state(harness.settings))
    assert (version, has_scope) == (5, True)
    after = asyncio.run(fingerprint(harness.settings, only=set(before)))
    assert after == before  # contagem e conteúdo iguais, tabela a tabela (SC-010)

    async def extension() -> bool:
        connection = await _connect(harness.settings)
        try:
            return bool(await connection.fetchval("SELECT count(*) FROM pg_extension WHERE extname = 'vector'"))
        finally:
            await connection.close()

    assert asyncio.run(extension())


# ── 11.4.2: falhas não deixam dado parcialmente migrado nem destroem o original ─────────────────────────────────
@needs_docker
def test_image_without_the_extension_fails_the_migration_atomically_and_keeps_the_original_data(harness):
    old = harness.override("old-image.yaml", OLD_IMAGE)
    started = harness.up(image_override=old)
    assert started.returncode == 0, harness.compose.show(started)
    asyncio.run(migrate_to_baseline(harness.settings))
    asyncio.run(seed(harness.settings))
    before = asyncio.run(fingerprint(harness.settings))

    with pytest.raises(store_errors.MigrationFailedError) as caught:  # a imagem antiga não tem a extensão
        asyncio.run(migrate_all(harness.settings))
    message = str(caught.value)
    assert "0005_document_index.sql" in message and "foi desfeita" in message
    assert "stack/compose.yaml" in message and "stack/up.sh" in message  # diz o que fazer, em português
    assert harness.compose.mask(message) == message  # nenhuma credencial na mensagem
    assert asyncio.run(schema_state(harness.settings)) == (BASELINE_VERSION, False)  # nada da 0005 ficou aplicado
    assert asyncio.run(fingerprint(harness.settings)) == before  # dados originais intactos


@needs_docker
def test_unavailable_image_never_starts_a_container_and_the_volume_keeps_the_data(harness):
    old = harness.override("old-image.yaml", OLD_IMAGE)
    assert harness.up(image_override=old).returncode == 0
    asyncio.run(migrate_to_baseline(harness.settings))
    asyncio.run(seed(harness.settings))
    before = asyncio.run(fingerprint(harness.settings))
    harness.stop()

    broken = harness.override("missing-image.yaml", MISSING_IMAGE)
    failed = harness.up(image_override=broken, deadline=30)
    assert failed.returncode != 0  # a stack não sobe
    running = harness.compose.run("ps", "--status", "running", "--quiet")
    assert running.stdout.strip() == ""
    assert harness.compose.labelled("volumes") == [f"{harness.compose.project}_pgdata"]  # o volume segue

    assert harness.up(image_override=old).returncode == 0  # com a imagem de volta, os dados são os mesmos
    assert asyncio.run(schema_state(harness.settings)) == (BASELINE_VERSION, False)
    assert asyncio.run(fingerprint(harness.settings)) == before
