"""Lançador da API isolada das medições de `document-index` (tarefas 12.2 a 12.5): só as guardas puras, sem Docker, sem
modelo e sem rede. O script vive em `tools/` (fora do pacote instalado)."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parent.parent / "tools" / "isolated_api.py"


@pytest.fixture(scope="module")
def tool():
    spec = importlib.util.spec_from_file_location("isolated_api_under_test", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _values(**over):
    base = {"ARTIGO2MD_POSTGRES_PORT": "55441", "ARTIGO2MD_RABBITMQ_PORT": "55442", "ARTIGO2MD_API_PORT": "55443",
            "ARTIGO2MD_DATA_DIR": "/x/data"}
    base.update(over)
    return base


def test_isolated_values_are_accepted(tool):
    tool.check_isolation(_values(), 55443)


@pytest.mark.parametrize("var,port", [("ARTIGO2MD_POSTGRES_PORT", "5432"), ("ARTIGO2MD_RABBITMQ_PORT", "5672"),
                                      ("ARTIGO2MD_API_PORT", "8778")])
def test_operator_ports_in_the_env_file_are_refused(tool, var, port):
    with pytest.raises(SystemExit):
        tool.check_isolation(_values(**{var: port}), 55443)


@pytest.mark.parametrize("port", [5432, 5672, 8778])
def test_operator_ports_as_the_listen_port_are_refused(tool, port):
    with pytest.raises(SystemExit):
        tool.check_isolation(_values(), port)


def test_missing_variables_are_refused(tool):
    with pytest.raises(SystemExit):
        tool.check_isolation(_values(ARTIGO2MD_DATA_DIR=""), 55443)
    values = _values()
    del values["ARTIGO2MD_API_PORT"]
    with pytest.raises(SystemExit):
        tool.check_isolation(values, 55443)


def test_clean_environment_drops_inherited_stack_variables_but_keeps_the_env_file_pointer(tool):
    env = {"PATH": "/bin", "ARTIGO2MD_STACK_ENV": "/x/stack.env", "POSTGRES_PASSWORD": "p", "RABBITMQ_DEFAULT_PASS": "p",
           "ARTIGO2MD_API_PORT": "8778"}
    assert tool.clean_environment(env) == {"PATH": "/bin", "ARTIGO2MD_STACK_ENV": "/x/stack.env"}
