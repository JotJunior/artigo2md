"""Roundtrip do compartilhamento do app desktop (núcleo Rust) contra a API REAL em container (desktop-sharing, tarefa 8.3; FR-040).

Só roda com `ARTIGO2MD_STACK=1` E `ARTIGO2MD_DB_TESTS=1` (Docker, imagens do Postgres e do RabbitMQ locais e a imagem da API do
código atual):

    ARTIGO2MD_STACK=1 ARTIGO2MD_DB_TESTS=1 uv run pytest tests/test_sharing_desktop_roundtrip.py

Sobe o projeto Compose ISOLADO `artigo2md-it-<hex>` (mesma `rig` de `test_gateway_stack_integration.py`: guarda de
`tests/stack_isolation.py`, imagem de tag própria, servidor Ollama falso no host) SEM o perfil `tunnel`, e roda, em
`desktop/src-tauri`, o teste `cargo test --locked --test sharing_roundtrip` com o ambiente da stack isolada. Nunca toca a stack
do operador, a imagem `artigo2md-api:local`, `stack/up.sh`/`down.sh` nem as portas 5432, 5672, 8778 e 15672.

Depois, com a cópia do `.env` isolado em que o app gravou um caminho com espaço, confere com `--profile tunnel config` (que só
interpola o arquivo; não sobe nada) que o `source` do bind do `cloudflared` sai igual ao caminho gravado (R2, research D6) e, com
uma linha `COMPOSE_PROFILES=tunnel` numa cópia de teste, que o `cloudflared` entra nos serviços (R7, FR-043).
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from stack_isolation import IsolatedCompose
from test_gateway_stack_integration import gateway_call, issued, rig, seeded  # noqa: F401  (fixtures e cliente do gateway)

pytestmark = pytest.mark.skipif(
    not (os.environ.get("ARTIGO2MD_STACK") and os.environ.get("ARTIGO2MD_DB_TESTS")),
    reason="usa Docker e o banco da stack isolada: defina ARTIGO2MD_STACK=1 e ARTIGO2MD_DB_TESTS=1",
)

TAURI = Path(__file__).resolve().parent.parent / "desktop" / "src-tauri"
TOKEN_FILE_MARKER = "conteudo-ficticio-do-token-do-tunel-que-nunca-deve-ser-lido"


def _compose_for(st, env_file: Path) -> IsolatedCompose:
    """O mesmo `IsolatedCompose` da stack, mas com outra cópia do `.env` (a guarda continua valendo)."""
    return IsolatedCompose(st.project, env_file, st.compose_files(), secrets=(st.password,), env=st.env, cwd=st.work)


def test_8_3_the_desktop_core_roundtrips_the_gateway_admin_api_and_the_spaced_token_path(rig, seeded, issued):  # noqa: F811
    st = rig.st
    assert not st.dc("ps", "--all", "-q", "cloudflared").stdout.strip(), "o perfil tunnel nunca sobe neste teste"

    # Acesso real ao gateway com o token emitido: cria os registros que o Rust lê e apaga.
    call = gateway_call(rig, "POST", "/v1/conversations", token=issued["token"],
                        body={"project_id": seeded["project"].id, "title": "Acesso do roundtrip"})
    assert call["status"] == 201, call["text"]
    records = rig.http.get(f"/v1/gateway/tokens/{issued['id']}/access-records").json()["access_records"]
    assert records, "a chamada real ao gateway deve deixar ao menos um registro"

    # Arquivo de teste com espaço no caminho (0600) e cópia do `.env` isolado: nada do usuário é tocado.
    spaced_dir = st.work / "pasta com espaço"
    spaced_dir.mkdir()
    token_file = spaced_dir / "meu token"
    token_file.write_text(TOKEN_FILE_MARKER)
    token_file.chmod(0o600)
    env_dir = st.work / "tunnel-env"
    env_dir.mkdir()
    env_copy = env_dir / ".env"
    shutil.copy2(st.work / "stack" / ".env", env_copy)
    env_copy.chmod(0o600)

    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.cargo' / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "ARTIGO2MD_STACK": "1",
        "ARTIGO2MD_DB_TESTS": "1",
        "ARTIGO2MD_SHARING_ROUNDTRIP_PORT": str(st.ports["ARTIGO2MD_API_PORT"]),
        "ARTIGO2MD_SHARING_ROUNDTRIP_TOKEN": rig.token,
        "ARTIGO2MD_SHARING_ROUNDTRIP_PROJECT_ID": str(seeded["project"].id),
        "ARTIGO2MD_SHARING_ROUNDTRIP_RECORDS_TOKEN_ID": str(issued["id"]),
        "ARTIGO2MD_SHARING_ROUNDTRIP_EXPIRES_AT": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
        "ARTIGO2MD_SHARING_ROUNDTRIP_ENV_COPY": str(env_copy),
        "ARTIGO2MD_SHARING_ROUNDTRIP_SPACED_PATH": str(token_file),
    }
    done = subprocess.run([cargo, "test", "--locked", "--test", "sharing_roundtrip", "--", "--test-threads=1", "--nocapture"],
                          cwd=TAURI, env=env, capture_output=True, text=True, timeout=900)
    output = done.stdout + done.stderr
    assert done.returncode == 0, st._scrub(output[-4000:])
    assert "test result: ok. 2 passed" in done.stdout, done.stdout[-2000:]
    # SC-004: nem o valor do token emitido nem o conteúdo do arquivo do túnel aparecem na saída do teste.
    assert issued["token"] not in output and TOKEN_FILE_MARKER not in output

    # R2: o `source` do bind do `cloudflared` sai igual ao caminho com espaço que o app gravou (só interpola; nada sobe).
    config = _compose_for(st, env_copy).run("--profile", "tunnel", "config", "--format", "json")
    assert config.returncode == 0, st.show(config)
    (mount,) = json.loads(config.stdout)["services"]["cloudflared"]["volumes"]
    assert mount["source"] == str(token_file) and mount["read_only"] is True, mount["source"]
    assert " " in mount["source"]

    # R7 (FR-043): `COMPOSE_PROFILES=tunnel` num `.env` de teste faz o `cloudflared` entrar nos serviços sem `--profile`.
    profiles_env = env_dir / "profiles.env"
    shutil.copy2(env_copy, profiles_env)
    profiles_env.chmod(0o600)
    with profiles_env.open("a") as handle:
        handle.write("COMPOSE_PROFILES=tunnel\n")
    services = _compose_for(st, profiles_env).run("config", "--services")
    assert services.returncode == 0, st.show(services)
    assert "cloudflared" in services.stdout.split(), services.stdout
    plain = _compose_for(st, env_copy).run("config", "--services")
    assert plain.returncode == 0 and "cloudflared" not in plain.stdout.split(), plain.stdout

    # Nada do túnel subiu e a stack do operador não foi tocada (a guarda do IsolatedCompose recusaria).
    assert not st.dc("ps", "--all", "-q", "cloudflared").stdout.strip()
