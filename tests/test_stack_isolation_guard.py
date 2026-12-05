"""Guarda de isolamento dos testes de stack anteriores à feature (document-index, tarefa 13.6; block-014, dec-091).

SEM Docker (roda sempre). Prova, para cada um dos cinco arquivos adaptados, que o alvo é recusado ANTES de qualquer
comando docker quando for o do operador (projeto `artigo2md`, volumes `artigo2md_*`, rede `artigo2md_default`, imagem
`artigo2md-api:local`, portas 5432/5672/8778/15672, `stack/up.sh`/`stack/down.sh` do repositório). Todo teste que poderia
chegar ao Docker troca `subprocess.run` por uma função que FALHA se for chamada.
"""
from __future__ import annotations

import ast
import secrets
import subprocess
from pathlib import Path

import pytest
from stack_isolation import (
    OPERATOR_IMAGE,
    PROCESS_IMAGE,
    IsolatedCompose,
    IsolationRefused,
    assert_isolated_image,
    assert_no_operator_ports,
    assert_safe_docker_argv,
    assert_script_copy,
    confirm_env_resolution,
    ensure_process_image,
    pin_copy_to_test_image,
)

ROOT = Path(__file__).resolve().parent.parent
TESTS = Path(__file__).resolve().parent
FILES = ("test_api_assistant", "test_stack_integration", "test_api_integration", "test_desktop_stack_integration",
         "test_jobqueue_integration")


@pytest.fixture
def no_docker(monkeypatch):
    """Qualquer chamada a subprocess durante o teste é um defeito: a recusa tem de vir antes."""
    calls: list = []

    def boom(*args, **kwargs):
        calls.append(args)
        raise AssertionError(f"subprocess chamado numa recusa: {args[:1]}")

    monkeypatch.setattr(subprocess, "run", boom)
    monkeypatch.setattr(subprocess, "Popen", boom)
    return calls


def code_of(name: str) -> str:
    """Código do arquivo sem comentários nem docstrings (o que realmente executa)."""
    tree = ast.parse((TESTS / f"{name}.py").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(getattr(body[0], "value", None), ast.Constant) \
                    and isinstance(body[0].value.value, str):
                node.body = body[1:] or [ast.Pass()]
    return ast.unparse(tree)


# ── 13.6.1: as guardas novas ────────────────────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("tag", [OPERATOR_IMAGE, "artigo2md-api:latest", "artigo2md-api:it-", "artigo2md-api:it-AB",
                                 "postgres:18-trixie", "", "artigo2md-api:it-abc def"])
def test_image_guard_refuses_the_operator_tag_and_anything_outside_the_pattern(tag):
    with pytest.raises(IsolationRefused):
        assert_isolated_image(tag)


def test_image_guard_accepts_only_the_process_tag():
    assert assert_isolated_image(PROCESS_IMAGE) == PROCESS_IMAGE
    assert PROCESS_IMAGE != OPERATOR_IMAGE and PROCESS_IMAGE.startswith("artigo2md-api:it-")


@pytest.mark.parametrize("port", [5432, 5672, 8778, 15672])
def test_port_guard_refuses_each_operator_port(port):
    with pytest.raises(IsolationRefused):
        assert_no_operator_ports([54000, port])
    assert_no_operator_ports([54000, 54001])


@pytest.mark.parametrize("argv", [
    ("docker", "image", "rm", PROCESS_IMAGE), ("docker", "image", "prune", "-f"), ("docker", "rmi", "x"),
    ("docker", "volume", "rm", "x"), ("docker", "volume", "prune"), ("docker", "system", "prune", "-a"),
    ("docker", "network", "prune"), ("docker", "inspect", OPERATOR_IMAGE), ("docker", "volume", "inspect", "artigo2md_pgdata"),
    ("docker", "ps", "--filter", "label=com.docker.compose.project=artigo2md"), ("docker", "inspect", "artigo2md-api-1"),
    ("docker", "image", "inspect", OPERATOR_IMAGE),
])
def test_raw_docker_guard_refuses_destructive_and_operator_commands(argv):
    with pytest.raises(IsolationRefused):
        assert_safe_docker_argv(argv)


def test_raw_docker_guard_allows_reads_of_the_isolated_project():
    assert_safe_docker_argv(("docker", "volume", "ls", "--quiet", "--filter", "label=com.docker.compose.project=artigo2md-it-ab12cd34"))
    assert_safe_docker_argv(("docker", "inspect", "--format", "{{.State.StartedAt}}", "0123abcd"))


def test_script_guard_refuses_the_repository_scripts_and_anything_outside_the_test_folder(tmp_path):
    for script in ("up.sh", "down.sh"):
        with pytest.raises(IsolationRefused):
            assert_script_copy(tmp_path, ROOT / "stack" / script, ROOT)  # o do repositório
    with pytest.raises(IsolationRefused):
        assert_script_copy(ROOT, ROOT / "stack" / "up.sh", ROOT)  # pasta de trabalho = repositório
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "up.sh").write_text("#!/bin/sh\n")
    work = tmp_path / "work"
    (work / "stack").mkdir(parents=True)
    with pytest.raises(IsolationRefused):
        assert_script_copy(work, outside / "up.sh", ROOT)  # fora da pasta do teste
    with pytest.raises(IsolationRefused):
        assert_script_copy(work, work / "stack" / "up.sh", ROOT)  # a cópia não existe
    (work / "stack" / "up.sh").write_text("#!/bin/sh\n")
    assert_script_copy(work, work / "stack" / "up.sh", ROOT)  # a cópia da pasta do teste é aceita
    (work / "stack" / "other.sh").write_text("#!/bin/sh\n")
    with pytest.raises(IsolationRefused):
        assert_script_copy(work, work / "stack" / "other.sh", ROOT)  # só up.sh/down.sh


def test_copy_is_pinned_to_the_test_image_and_never_keeps_the_operator_tag(tmp_path):
    import shutil

    shutil.copytree(ROOT / "stack", tmp_path / "stack", ignore=shutil.ignore_patterns(".env"))
    original = (ROOT / "stack" / "compose.yaml").read_text(encoding="utf-8")
    pin_copy_to_test_image(tmp_path / "stack", PROCESS_IMAGE)
    for name in ("compose.yaml", "up.sh"):
        text = (tmp_path / "stack" / name).read_text(encoding="utf-8")
        assert PROCESS_IMAGE in text
        assert not any(OPERATOR_IMAGE in ln for ln in text.splitlines() if not ln.lstrip().startswith("#")), name
    assert (ROOT / "stack" / "compose.yaml").read_text(encoding="utf-8") == original  # o repositório não mudou
    assert OPERATOR_IMAGE in original
    with pytest.raises(IsolationRefused):
        pin_copy_to_test_image(tmp_path / "stack", OPERATOR_IMAGE)


def test_env_resolution_refuses_before_docker_when_the_environment_does_not_pin_the_isolated_project(tmp_path, no_docker):
    project = f"artigo2md-it-{secrets.token_hex(4)}"
    compose = tmp_path / "compose.yaml"
    for env in ({}, {"COMPOSE_PROJECT_NAME": "artigo2md"}, {"COMPOSE_PROJECT_NAME": f"{project}x"}):
        with pytest.raises(IsolationRefused):
            confirm_env_resolution(project, tmp_path / ".env", (compose,), env, tmp_path, PROCESS_IMAGE)
    with pytest.raises(IsolationRefused):
        confirm_env_resolution("artigo2md", tmp_path / ".env", (compose,), {"COMPOSE_PROJECT_NAME": "artigo2md"}, tmp_path)
    assert no_docker == []


def test_the_process_image_is_never_built_for_a_wrapper_that_targets_the_operator(tmp_path, no_docker):
    with pytest.raises(IsolationRefused):
        ensure_process_image(IsolatedCompose("artigo2md", tmp_path / "e", (ROOT / "stack" / "compose.yaml",)))
    assert no_docker == []


def test_compose_wrapper_refuses_the_operator_image_in_the_arguments(tmp_path, no_docker):
    compose = IsolatedCompose(f"artigo2md-it-{secrets.token_hex(4)}", tmp_path / "e", (ROOT / "stack" / "compose.yaml",))
    with pytest.raises(IsolationRefused):
        compose.command("run", OPERATOR_IMAGE)
    assert no_docker == [] and compose.log == []


# ── por arquivo adaptado: recusa antes de qualquer comando docker ───────────────────────────────────────────────
def _stack_class():
    import test_stack_integration as module

    return module


def _stack(module, **overrides):
    from pathlib import Path as P

    base = dict(work=P("/nonexistent-stack-work"), project=f"artigo2md-it-{secrets.token_hex(4)}",
                env={"COMPOSE_PROJECT_NAME": "x"}, ports={"ARTIGO2MD_API_PORT": 54321}, user="u", password="p", db="d")
    base.update(overrides)
    return module.Stack(**base)


def test_stack_integration_refuses_the_operator_project_image_and_ports_before_any_docker_command(no_docker):
    module = _stack_class()
    for bad in ("artigo2md", "artigo2md_pgdata", "artigo2md-postgres-1", "artigo2md-qit-abcd1234"):
        with pytest.raises(IsolationRefused):
            _stack(module, project=bad)
    for port in (5432, 5672, 8778, 15672):
        with pytest.raises(IsolationRefused):
            _stack(module, ports={"ARTIGO2MD_API_PORT": port})
    with pytest.raises(IsolationRefused):
        _stack(module, image=OPERATOR_IMAGE)
    stack = _stack(module)
    assert stack.image == PROCESS_IMAGE and module.API_IMAGE == PROCESS_IMAGE != OPERATOR_IMAGE
    for cmd in (("docker", "image", "rm", OPERATOR_IMAGE), ("docker", "volume", "rm", "artigo2md_pgdata"),
                ("docker", "image", "inspect", OPERATOR_IMAGE), ("docker", "system", "prune", "-f")):
        with pytest.raises(IsolationRefused):
            stack.run(*cmd)
    stack.project = "artigo2md"  # mesmo trocando o nome depois, nada chega ao Docker
    with pytest.raises(IsolationRefused):
        stack.dc("down", "--volumes")
    with pytest.raises(IsolationRefused):
        stack.run("docker", "ps")
    assert no_docker == []


def test_stack_integration_scripts_refuse_the_repository_copy_and_an_environment_without_the_isolated_project(tmp_path, no_docker):
    module = _stack_class()
    stack = _stack(module, work=ROOT)  # pasta de trabalho = repositório: o up.sh/down.sh REAIS
    for name in ("up.sh", "down.sh"):
        with pytest.raises(IsolationRefused):
            stack.script(name)
    (tmp_path / "stack").mkdir()
    for name in ("up.sh", "down.sh"):
        (tmp_path / "stack" / name).write_text("#!/bin/sh\nexit 0\n")
    no_pin = _stack(module, work=tmp_path, env={})  # o ambiente não fixa COMPOSE_PROJECT_NAME
    with pytest.raises(IsolationRefused):
        no_pin.script("down.sh", "--apagar-dados", "--sim")
    assert no_docker == []


def test_api_integration_runs_on_the_guarded_launcher_and_refuses_the_operator_target(no_docker):
    import test_api_integration as api_module
    import test_stack_integration as stack_module

    assert api_module.launch_stack is stack_module.launch_stack and api_module.Stack is stack_module.Stack
    stack = _stack(stack_module)
    stack.project = "artigo2md"
    with pytest.raises(IsolationRefused):
        api_module.queue_info(stack, "artigo2md.jobs.convert")  # consulta ao broker pelo wrapper: recusada
    with pytest.raises(IsolationRefused):
        api_module.api_logs(stack)
    assert no_docker == []
    code = code_of("test_api_integration")
    assert OPERATOR_IMAGE not in code and '"8778"' not in code


def test_desktop_stack_integration_runs_on_the_guarded_launcher_and_refuses_the_operator_target(no_docker):
    import test_desktop_stack_integration as desktop_module
    import test_stack_integration as stack_module

    assert desktop_module.launch_stack is stack_module.launch_stack and desktop_module.Stack is stack_module.Stack
    stack = _stack(stack_module)
    stack.project = "artigo2md"
    with pytest.raises(IsolationRefused):
        desktop_module._consumers(stack, "artigo2md.jobs.convert")
    with pytest.raises(IsolationRefused):
        stack.script("down.sh")  # o down.sh do desktop nunca roda contra o projeto do operador
    assert no_docker == []
    assert OPERATOR_IMAGE not in code_of("test_desktop_stack_integration")


def test_jobqueue_integration_refuses_the_operator_project_ports_and_volumes_before_any_docker_command(tmp_path, no_docker):
    pytest.importorskip("pika")
    pytest.importorskip("psutil")
    pytest.importorskip("fpdf")
    import test_jobqueue_integration as module

    ports = {"ARTIGO2MD_RABBITMQ_PORT": 54322, "ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT": 54323}
    for bad in ("artigo2md", "artigo2md-qit-abcd1234", "artigo2md_default"):
        with pytest.raises(IsolationRefused):
            module.Rabbit(tmp_path, bad, {}, ports, "u", "p")
    for port in (5672, 15672):
        with pytest.raises(IsolationRefused):
            module.Rabbit(tmp_path, f"artigo2md-it-{secrets.token_hex(4)}", {},
                          {"ARTIGO2MD_RABBITMQ_PORT": port, "ARTIGO2MD_RABBITMQ_MANAGEMENT_PORT": 54323}, "u", "p")
    rabbit = module.Rabbit(tmp_path, f"artigo2md-it-{secrets.token_hex(4)}", {}, ports, "u", "p")
    command = rabbit.compose().command("up", "-d", "rabbitmq")
    assert command[:4] == ["docker", "compose", "-p", rabbit.project] and "-p" not in command[4:]
    rabbit.project = "artigo2md"
    with pytest.raises(IsolationRefused):
        rabbit.dc("down", "--volumes")
    with pytest.raises(IsolationRefused):
        rabbit.compose().teardown()
    assert no_docker == []
    assert OPERATOR_IMAGE not in code_of("test_jobqueue_integration")


def test_api_assistant_roundtrip_refuses_the_operator_api_port_and_never_reads_the_operator_credentials(no_docker):
    import test_api_assistant as module

    for port in (5432, 5672, 8778, 15672):
        with pytest.raises(IsolationRefused):
            module.roundtrip_base_url({"ARTIGO2MD_API_PORT": port})
    assert module.roundtrip_base_url({"ARTIGO2MD_API_PORT": 54324}) == "http://127.0.0.1:54324/v1/assistant"
    code = code_of("test_api_assistant")
    assert 'os.environ.get("ARTIGO2MD_API_APP_TOKEN"' not in code and "os.environ.get('ARTIGO2MD_API_APP_TOKEN'" not in code
    assert "'8778'" not in code and '"8778"' not in code and OPERATOR_IMAGE not in code
    assert "'docker', 'compose', '-f'" not in code  # nenhum `docker compose` sem `-p` (o logs do projeto do operador)
    assert no_docker == []


@pytest.mark.parametrize("name", FILES)
def test_none_of_the_five_files_names_the_operator_project_or_calls_the_repository_scripts(name):
    code = code_of(name)
    assert OPERATOR_IMAGE not in code
    assert "'-p', 'artigo2md'" not in code and "--project-name" not in code
    assert "COMPOSE_PROJECT_NAME': 'artigo2md'" not in code
    flat = code.replace('"', "'")
    assert "ROOT / 'stack' / 'up.sh'" not in flat and "ROOT / 'stack' / 'down.sh'" not in flat
    assert "'stack' / 'compose.yaml'" not in flat or name in ("test_stack_integration", "test_jobqueue_integration")
