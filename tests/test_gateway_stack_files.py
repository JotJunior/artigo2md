"""Arquivos da stack do gateway externo (chat-gateway, tarefas 7.1.4 e 7.2.4): leitura estática do compose e do `up.sh`, sem Docker.

O `up.sh` roda só como CÓPIA dentro de uma pasta temporária, com `docker` e `nc` falsos (o `Stack` de `test_stack_scripts`):
nunca o `stack/up.sh` do repositório contra um Docker real.
"""
from __future__ import annotations

import re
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


def test_only_the_gateway_joins_the_edge_network_and_the_internal_services_stay_out_of_it(compose):
    assert set(compose["networks"]) == {"edge"}
    for name, service in compose["services"].items():
        networks = service.get("networks")
        if name == "gateway":
            assert networks == ["default", "edge"]
        else:
            assert networks is None, f"{name}: `edge` é só do gateway (e do túnel, perfil `tunnel`)"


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
