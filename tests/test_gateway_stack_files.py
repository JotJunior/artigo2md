"""Arquivos da stack do gateway externo (chat-gateway, tarefas 7.1.4 e 7.2.4): leitura estática do compose e do `up.sh`, sem Docker.

O `up.sh` roda só como CÓPIA dentro de uma pasta temporária, com `docker` e `nc` falsos (o `Stack` de `test_stack_scripts`):
nunca o `stack/up.sh` do repositório contra um Docker real.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from test_stack_scripts import Stack

ROOT = Path(__file__).resolve().parent.parent
COMPOSE = ROOT / "stack" / "compose.yaml"
ENV_EXAMPLE = ROOT / "stack" / ".env.example"
FORBIDDEN_ENV_FRAGMENTS = ("APP_TOKEN", "LLM", "OLLAMA", "POSTGRES", "RABBITMQ", "DATA_DIR", "API_PORT")


@pytest.fixture(scope="module")
def compose() -> dict:
    return yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))


@pytest.fixture
def stack(tmp_path) -> Stack:
    return Stack(tmp_path)


# ── 7.1 serviço `gateway` ───────────────────────────────────────────────────────
def test_the_gateway_publishes_no_port_and_no_service_publishes_outside_loopback(compose):
    assert "ports" not in compose["services"]["gateway"] and "expose" not in compose["services"]["gateway"]
    for name, service in compose["services"].items():
        for entry in service.get("ports", []):
            assert isinstance(entry, str) and entry.startswith("127.0.0.1:"), name


def test_the_gateway_is_hardened_like_the_api_and_runs_the_gateway_app(compose):
    gateway = compose["services"]["gateway"]
    assert gateway["user"] == "10001:10001" and gateway["read_only"] is True
    assert gateway["cap_drop"] == ["ALL"] and gateway["security_opt"] == ["no-new-privileges:true"]
    assert gateway["command"][:2] == ["uvicorn", "artigo2md.gateway.app:app"]
    assert not {"privileged", "network_mode", "cap_add", "restart", "extra_hosts", "env_file", "volumes", "tmpfs"} & set(gateway)
    assert gateway["depends_on"] == {"api": {"condition": "service_healthy"}}
    assert gateway["healthcheck"]["test"]
    api = compose["services"]["api"]
    assert gateway["image"] == api["image"] == "artigo2md-api:local" and gateway["build"] == api["build"]


def test_the_gateway_environment_has_only_the_internal_credential_and_the_api_url(compose):
    environment = compose["services"]["gateway"]["environment"]
    assert set(environment) == {"ARTIGO2MD_GATEWAY_ENGINE_KEY", "ARTIGO2MD_GATEWAY_API_URL"}
    assert environment["ARTIGO2MD_GATEWAY_API_URL"] == "http://api:8000"  # porta INTERNA da API na rede do Compose
    assert environment["ARTIGO2MD_GATEWAY_ENGINE_KEY"].startswith("${ARTIGO2MD_GATEWAY_ENGINE_KEY:?")  # obrigatória
    for name in environment:
        assert not any(fragment in name for fragment in FORBIDDEN_ENV_FRAGMENTS), name


def test_the_api_receives_the_same_credential_with_an_empty_default_and_the_others_do_not(compose):
    assert compose["services"]["api"]["environment"]["ARTIGO2MD_GATEWAY_ENGINE_KEY"] == "${ARTIGO2MD_GATEWAY_ENGINE_KEY:-}"
    for name in ("postgres", "rabbitmq"):
        assert "ENGINE_KEY" not in str(compose["services"][name].get("environment", {}))


def test_only_the_gateway_and_the_tunnel_join_the_edge_network_and_the_internal_services_stay_out_of_it(compose):
    assert set(compose["networks"]) == {"edge"}
    for name, service in compose["services"].items():
        networks = service.get("networks")
        if name == "gateway":
            assert networks == ["default", "edge"]
        elif name == "cloudflared":
            assert networks == ["edge"]
        else:
            assert networks is None, f"{name}: `edge` é só do gateway e do túnel (perfil `tunnel`)"


def test_existing_published_ports_stay_on_loopback_with_required_variables(compose):
    pattern = re.compile(r"127\.0\.0\.1:\$\{ARTIGO2MD_[A-Z_]+_PORT:\?[^}]+\}:\d+")
    for name in ("postgres", "rabbitmq", "api"):
        for entry in compose["services"][name]["ports"]:
            assert pattern.fullmatch(entry), entry


def test_no_secret_value_is_versioned_for_the_internal_credential():
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True)
    if listed.returncode != 0:
        pytest.skip("git indisponível")
    pattern = re.compile(r"ARTIGO2MD_GATEWAY_ENGINE_KEY\s*[=:]\s*[\"']?[A-Za-z0-9_\-]{12,}")
    offenders = []
    for name in listed.stdout.splitlines():
        path = ROOT / name
        if not path.is_file() or path.suffix in {".png", ".icns", ".ico", ".lock", ".pdf", ".zip", ".dmg"}:
            continue
        if path.name == "test_gateway_stack_files.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if pattern.search(text):
            offenders.append(name)
    assert offenders == []


def test_env_example_documents_the_internal_credential_commented_out_and_without_a_value():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "# ARTIGO2MD_GATEWAY_ENGINE_KEY=\n" in text
    for fragment in ("up.sh", "0600", "16 ou mais caracteres", "rotacionar", "Nunca versione", "DIFERENTE do token do app"):
        assert fragment in text, fragment
    pairs = [line.partition("=")[0] for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert "ARTIGO2MD_GATEWAY_ENGINE_KEY" not in pairs  # o up.sh a gera; não é parâmetro obrigatório
    assert (ROOT / ".gitignore").read_text(encoding="utf-8").count("stack/.env\n") >= 1


# ── 7.2 `up.sh` gera a credencial interna ───────────────────────────────────────
def env_text(stack: Stack) -> str:
    return (stack.stack / ".env").read_text()


def engine_lines(stack: Stack) -> list[str]:
    return [line for line in env_text(stack).splitlines() if line.startswith("ARTIGO2MD_GATEWAY_ENGINE_KEY=")]


def test_up_generates_a_distinct_64_hex_credential_with_0600_and_never_prints_it(stack):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=None)
    (stack.stack / ".env").chmod(0o644)
    proc = stack.run("up.sh")
    assert proc.returncode == 0, proc.stderr
    assert len(engine_lines(stack)) == 1
    key = engine_lines(stack)[0].split("=", 1)[1]
    assert len(key) == 64 and all(c in "0123456789abcdef" for c in key) and key != stack.app_token
    assert key not in proc.stdout and key not in proc.stderr and key not in stack.log.read_text()
    assert oct((stack.stack / ".env").stat().st_mode & 0o777) == "0o600"
    assert "Credencial interna do gateway gerada" in proc.stdout and "ARTIGO2MD_GATEWAY_ENGINE_KEY" in proc.stdout


def test_up_never_overwrites_an_existing_credential_and_does_not_touch_the_env_file(stack):
    stack.write_env()
    (stack.stack / ".env").chmod(0o644)
    before = env_text(stack)
    proc = stack.run("up.sh")
    assert proc.returncode == 0
    assert env_text(stack) == before and "Credencial interna do gateway gerada" not in proc.stdout
    assert oct((stack.stack / ".env").stat().st_mode & 0o777) == "0o644"  # só a geração restringe a permissão


def test_the_generated_credential_is_stable_across_runs_and_unique_across_installations(stack, tmp_path):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=None)
    stack.run("up.sh")
    first = env_text(stack)
    stack.run("up.sh")
    assert env_text(stack) == first
    other = Stack(tmp_path / "outra")
    other.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=None)
    other.run("up.sh")
    assert engine_lines(stack) != engine_lines(other)


def test_up_adds_a_newline_before_the_credential_when_the_env_file_lacks_one(stack):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=None)
    path = stack.stack / ".env"
    path.write_text(path.read_text().rstrip("\n"))
    assert stack.run("up.sh").returncode == 0
    pairs = dict(line.split("=", 1) for line in env_text(stack).splitlines() if "=" in line)
    assert len(pairs["ARTIGO2MD_GATEWAY_ENGINE_KEY"]) == 64 and pairs["ARTIGO2MD_API_APP_TOKEN"] == stack.app_token


@pytest.mark.parametrize("value", ["", "curto-demais"])
def test_up_rejects_an_empty_or_short_credential_naming_only_the_variable(stack, value):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=value)
    proc = stack.run("up.sh")
    assert proc.returncode == 2 and "ARTIGO2MD_GATEWAY_ENGINE_KEY" in proc.stderr
    assert "curto-demais" not in proc.stderr and stack.calls() == []


def test_up_rejects_a_credential_equal_to_the_app_token(stack):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=stack.app_token)
    proc = stack.run("up.sh")
    assert proc.returncode == 2 and "ARTIGO2MD_GATEWAY_ENGINE_KEY" in proc.stderr and stack.app_token not in proc.stderr
    assert stack.calls() == []


def test_a_freshly_generated_credential_forces_the_services_to_be_recreated_even_when_everything_runs(stack):
    stack.write_env(ARTIGO2MD_GATEWAY_ENGINE_KEY=None)
    proc = stack.run("up.sh", env={"FAKE_RUNNING": "postgres rabbitmq api gateway"})
    assert proc.returncode == 0 and "A infraestrutura já estava no ar." not in proc.stdout
    assert any(" up " in call for call in stack.calls())


def test_up_waits_for_the_gateway_service_too(stack):
    stack.write_env()
    proc = stack.run("up.sh")
    assert proc.returncode == 0 and "gateway: saudável" in proc.stdout


def test_a_credential_in_the_stack_env_never_reaches_the_script_output(stack):
    stack.write_env()
    proc = stack.run("up.sh")
    assert stack.engine_key not in proc.stdout + proc.stderr
    assert stack.engine_key not in stack.log.read_text()


# ── 7.3 perfil `tunnel` com `cloudflared` ───────────────────────────────────────
# Subir o túnel REAL (conta Cloudflare do usuário, token do usuário, rede externa) é conferência MANUAL do operador (tarefa 7.3.6,
# quickstart 7.5) e não faz parte de `uv run pytest`: aqui só se lê o arquivo do compose e se interpola com `docker compose config`.
# Tag, digest do índice multi-arquitetura e data da conferência: resposta do operador ao block-004 (dec-064), conferida em
# 2026-12-09 no Docker Hub e no cabeçalho `docker-content-digest` do registro (não foram redigitados de outra fonte).
TUNNEL_IMAGE = (
    "cloudflare/cloudflared:2026.12.0@sha256:cfe98613e211b393c5dd7dfd7adc4d302a16d87d7601b5f193edf343cc1e0254"
)
TUNNEL_TOKEN_MOUNT = "/run/secrets/tunnel_token"
LICENSES = ROOT / "stack" / "THIRD_PARTY_LICENSES.md"


def docker_compose_config(*args: str, **extra_env: str) -> dict | None:
    """`docker compose config` (só interpola o arquivo; não fala com o daemon nem sobe nada) ou None se não houver Compose."""
    if shutil.which("docker") is None or subprocess.run(["docker", "compose", "version"], capture_output=True).returncode != 0:
        return None
    env = {k: v for k, v in os.environ.items() if not k.startswith(("ARTIGO2MD_", "POSTGRES_", "RABBITMQ_"))}
    env.update(
        POSTGRES_USER="u", POSTGRES_PASSWORD="p", POSTGRES_DB="d", RABBITMQ_DEFAULT_USER="u", RABBITMQ_DEFAULT_PASS="p",
        ARTIGO2MD_DATA_DIR="/var/empty", ARTIGO2MD_POSTGRES_PORT="1", ARTIGO2MD_RABBITMQ_PORT="2", ARTIGO2MD_API_PORT="3",
        ARTIGO2MD_GATEWAY_ENGINE_KEY="chave-interna-de-teste", **extra_env,
    )
    done = subprocess.run(
        ["docker", "compose", "-p", f"artigo2md-it-{secrets.token_hex(4)}", "-f", str(COMPOSE), *args, "config", "--format", "json"],
        capture_output=True, text=True, env=env,
    )
    assert done.returncode == 0, "docker compose config falhou"  # a saída não é exibida (traz valores interpolados)
    return json.loads(done.stdout)


def test_the_tunnel_service_is_only_in_the_tunnel_profile_so_nothing_starts_by_default(compose):
    tunnel = compose["services"]["cloudflared"]
    assert tunnel["profiles"] == ["tunnel"]
    for name, service in compose["services"].items():
        if name != "cloudflared":
            assert "profiles" not in service, f"{name}: só o túnel é opcional"
    assert "ports" not in tunnel and "expose" not in tunnel  # SC-009: nenhuma porta publicada
    assert not {"restart", "privileged", "network_mode", "cap_add", "extra_hosts", "env_file"} & set(tunnel)


def test_the_tunnel_image_is_pinned_by_digest_and_its_tag_is_not_latest(compose):
    image = compose["services"]["cloudflared"]["image"]
    assert image == TUNNEL_IMAGE
    name, _, rest = image.partition(":")
    tag, _, digest = rest.partition("@")
    assert name == "cloudflare/cloudflared" and tag not in {"", "latest"} and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
    version = tuple(int(part) for part in tag.split("."))
    assert version >= (2025, 4, 0)  # mínimo do `token-file` na documentação lida (research D11)


def test_the_tunnel_is_only_on_the_edge_network_and_has_no_route_to_the_internal_services(compose):
    tunnel = compose["services"]["cloudflared"]
    assert tunnel["networks"] == ["edge"]  # sem `default`: não alcança `api`, `postgres` nem `rabbitmq`
    on_edge = {n for n, s in compose["services"].items() if "edge" in (s.get("networks") or [])}
    assert on_edge == {"gateway", "cloudflared"}
    for internal in ("api", "postgres", "rabbitmq"):
        assert "edge" not in (compose["services"][internal].get("networks") or [])
    assert tunnel["depends_on"] == {"gateway": {"condition": "service_healthy"}}  # o único destino é o gateway


def test_the_tunnel_command_has_no_token_and_the_destination_is_not_wired_in_the_compose_file(compose):
    tunnel = compose["services"]["cloudflared"]
    assert tunnel["command"] == ["tunnel", "--no-autoupdate", "run"]
    assert not any("token" in str(part).lower() or "http" in str(part) for part in tunnel["command"])  # nunca `--token`
    assert "ingress" not in json.dumps(tunnel) and "TUNNEL_URL" not in tunnel["environment"]


def test_the_tunnel_token_is_read_from_a_user_file_mounted_read_only_and_never_from_the_environment(compose):
    tunnel = compose["services"]["cloudflared"]
    assert tunnel["environment"] == {"TUNNEL_TOKEN_FILE": TUNNEL_TOKEN_MOUNT}  # caminho no contêiner, nunca o valor
    assert "TUNNEL_TOKEN" not in tunnel["environment"]
    (mount,) = tunnel["volumes"]
    assert mount["type"] == "bind" and mount["target"] == TUNNEL_TOKEN_MOUNT and mount["read_only"] is True
    assert mount["bind"] == {"create_host_path": False}  # sem o arquivo do usuário o Docker recusa, não cria nada
    assert mount["source"].startswith("${ARTIGO2MD_TUNNEL_TOKEN_FILE:-")  # nunca `:?`: quebraria a subida sem túnel
    assert ":?" not in mount["source"]


def test_the_tunnel_is_hardened_like_the_gateway_where_the_image_is_not_assumed(compose):
    tunnel = compose["services"]["cloudflared"]
    assert tunnel["cap_drop"] == ["ALL"] and tunnel["security_opt"] == ["no-new-privileges:true"]


def test_the_tunnel_is_off_without_the_profile_and_publishes_no_port_outside_loopback():
    config = docker_compose_config()
    if config is None:
        pytest.skip("docker compose indisponível (a leitura estática acima cobre o mesmo)")
    assert "cloudflared" not in config["services"] and "gateway" in config["services"]
    assert "ports" not in config["services"]["gateway"]
    for name, service in config["services"].items():
        for port in service.get("ports", []):
            assert port["host_ip"] == "127.0.0.1", name


def test_the_tunnel_profile_resolves_with_only_the_edge_network_and_a_read_only_token_file():
    config = docker_compose_config("--profile", "tunnel")
    if config is None:
        pytest.skip("docker compose indisponível (a leitura estática acima cobre o mesmo)")
    tunnel = config["services"]["cloudflared"]
    assert set(tunnel["networks"]) == {"edge"} and "ports" not in tunnel
    assert "ARTIGO2MD_GATEWAY_ENGINE_KEY" not in tunnel["environment"] and set(tunnel["environment"]) == {"TUNNEL_TOKEN_FILE"}
    (mount,) = tunnel["volumes"]
    assert mount["read_only"] is True and mount["target"] == TUNNEL_TOKEN_MOUNT
    assert mount["bind"]["create_host_path"] is False
    assert set(config["services"]["gateway"]["networks"]) == {"default", "edge"}
    for name, service in config["services"].items():
        if name not in {"gateway", "cloudflared"}:
            assert "edge" not in (service.get("networks") or {}), name
        for port in service.get("ports", []):
            assert port["host_ip"] == "127.0.0.1", name


def test_the_tunnel_token_file_comes_from_the_user_variable_and_its_default_never_exists(tmp_path):
    token = tmp_path / "token-do-usuario"
    config = docker_compose_config("--profile", "tunnel", ARTIGO2MD_TUNNEL_TOKEN_FILE=str(token))
    if config is None:
        pytest.skip("docker compose indisponível")
    (mount,) = config["services"]["cloudflared"]["volumes"]
    assert mount["source"] == str(token) and mount["read_only"] is True
    default = docker_compose_config("--profile", "tunnel")["services"]["cloudflared"]["volumes"][0]["source"]
    assert not Path(default).exists()  # o padrão aponta para um caminho ausente: a subida sem credencial falha, não cria


def test_the_env_example_documents_the_tunnel_token_file_commented_out_and_without_a_value():
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    assert "# ARTIGO2MD_TUNNEL_TOKEN_FILE=\n" in text
    pairs = [line.partition("=")[0] for line in text.splitlines() if line.strip() and not line.startswith("#")]
    assert "ARTIGO2MD_TUNNEL_TOKEN_FILE" not in pairs and "TUNNEL_TOKEN" not in pairs
    for fragment in ("SOMENTE LEITURA", "fora do git", "nunca o gera", "Nunca versione"):
        assert fragment in text, fragment


def test_no_tunnel_token_value_is_versioned_and_the_up_script_never_generates_one():
    assert "TUNNEL_TOKEN" not in (ROOT / "stack" / "up.sh").read_text(encoding="utf-8")  # o token vem do usuário (FR-022)
    listed = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-co", "--exclude-standard"], capture_output=True, text=True)
    if listed.returncode != 0:
        pytest.skip("git indisponível")
    # `--token <valor>`, `TUNNEL_TOKEN=<valor>` ou um token do túnel (JWT em base64 começa por `eyJ`) em qualquer arquivo versionado.
    pattern = re.compile(r"(--token[ =]+[\"']?[A-Za-z0-9_\-]{20,}|\bTUNNEL_TOKEN\s*[=:]\s*[\"']?[A-Za-z0-9_\-]{20,}|\beyJ[A-Za-z0-9_\-]{40,})")
    offenders = []
    for name in listed.stdout.splitlines():
        path = ROOT / name
        if not path.is_file() or path.suffix in {".png", ".icns", ".ico", ".lock", ".pdf", ".zip", ".dmg", ".svg"}:
            continue
        if path.name == "test_gateway_stack_files.py":
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        if pattern.search(text):
            offenders.append(name)
    assert offenders == []


def test_the_cloudflared_license_is_registered_with_apache_2_0_the_pinned_image_and_its_source():
    text = LICENSES.read_text(encoding="utf-8")
    (row,) = [line for line in text.splitlines() if line.startswith("| cloudflared")]
    assert TUNNEL_IMAGE in row and "Apache License 2.0" in row and "permissiva" in row
    assert "https://github.com/cloudflare/cloudflared/blob/master/LICENSE" in row and "2026-12-08" in row
    assert "dec-064" in text and "2026-12-09" in text  # tag e digest conferidos pela coordenadora (block-004)
    for digest in (
        "sha256:a6be94f4f1c8099e26560097c16155037e23764ac60c1bfb1274a1bf3a01a096",
        "sha256:9279d09c5f587cdbab2ae8caceb5ea6a9b887e003973d8af2056177e51ff5640",
    ):
        assert digest in text
