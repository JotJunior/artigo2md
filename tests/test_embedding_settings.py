"""Configuração do `embed-worker` (tarefa 6.2 de `document-index`)."""
from __future__ import annotations

import dataclasses
import inspect
import os
from pathlib import Path

import pytest

from artigo2md import infra
from artigo2md.embedding import settings
from artigo2md.embedding.settings import ConfigError
from artigo2md.jobqueue import settings as conversion_settings

SECRET = "senha-so-de-teste-9f3"
USER = "usuario-teste"
ENV = {"RABBITMQ_DEFAULT_USER": USER, "RABBITMQ_DEFAULT_PASS": SECRET}


@pytest.fixture
def clean_env(monkeypatch):
    for var in (*settings.CREDENTIAL_VARS, infra.STACK_ENV_VAR, "ARTIGO2MD_RABBITMQ_PORT"):
        monkeypatch.delenv(var, raising=False)


def _load(tmp_path: Path, **kwargs):
    kwargs.setdefault("environ", dict(ENV))
    return settings.load_settings(cwd=tmp_path, **kwargs)


def test_defaults_are_the_documented_proposals(tmp_path, clean_env):
    loaded = _load(tmp_path)
    assert loaded.max_attempts == 3 and loaded.retry_delay == 30.0
    assert loaded.min_free_memory_mb == settings.DEFAULT_MIN_FREE_MEMORY_MB and loaded.test_scope is None
    assert loaded.port == infra.resolve_ports({}, tmp_path)["rabbitmq"].port
    assert loaded.topology.scope == "real"


def test_memory_default_is_not_copied_from_the_conversion_worker():
    assert conversion_settings.DEFAULT_MIN_FREE_MEMORY_MB == 4822  # o padrão medido da conversão não muda
    assert settings.DEFAULT_MIN_FREE_MEMORY_MB != conversion_settings.DEFAULT_MIN_FREE_MEMORY_MB
    assert settings.DEFAULT_MIN_FREE_MEMORY_MB == 3238  # medido na tarefa 12.1: ceil(3083 × 1,05)


def test_credentials_resolution_is_the_same_code_as_the_conversion_worker():
    assert settings.resolve_credentials is conversion_settings.resolve_credentials
    assert settings.resolve_port is conversion_settings.resolve_port
    assert settings.ConfigError is conversion_settings.ConfigError


def test_credentials_come_from_file_with_the_same_order(tmp_path, clean_env):
    (tmp_path / "stack").mkdir()
    (tmp_path / "stack" / ".env").write_text(
        f"RABBITMQ_DEFAULT_USER={USER}\nRABBITMQ_DEFAULT_PASS={SECRET}\nARTIGO2MD_RABBITMQ_PORT=15673\n",
        encoding="utf-8")
    loaded = settings.load_settings(environ={}, cwd=tmp_path)
    assert (loaded.credentials.user, loaded.credentials.password, loaded.credentials.origin) == (
        USER, SECRET, "arquivo")
    assert loaded.port == 15673


def test_missing_credentials_are_a_usage_error_naming_only_the_variables(tmp_path, clean_env):
    with pytest.raises(ConfigError) as info:
        settings.load_settings(environ={}, cwd=tmp_path)
    assert info.value.exit_code == settings.EXIT_CREDENTIALS
    assert "RABBITMQ_DEFAULT_USER" in info.value.message


def test_repr_and_str_never_show_the_password(tmp_path, clean_env):
    loaded = _load(tmp_path)
    for text in (repr(loaded), str(loaded), f"{loaded}", repr(loaded.credentials)):
        assert SECRET not in text
    assert "***" in repr(loaded.credentials)


def test_environment_is_scrubbed_after_loading_and_when_loading_fails(tmp_path, clean_env, monkeypatch):
    monkeypatch.setenv("RABBITMQ_DEFAULT_USER", USER)
    monkeypatch.setenv("RABBITMQ_DEFAULT_PASS", SECRET)
    settings.load_settings(cwd=tmp_path)
    assert not any(v in os.environ for v in settings.CREDENTIAL_VARS)
    monkeypatch.setenv("RABBITMQ_DEFAULT_USER", USER)
    with pytest.raises(ConfigError):
        settings.load_settings(cwd=tmp_path)
    assert "RABBITMQ_DEFAULT_USER" not in os.environ


def test_host_is_fixed_and_there_is_no_data_dir_option(tmp_path, clean_env):
    loaded = _load(tmp_path, environ={**ENV, "ARTIGO2MD_RABBITMQ_HOST": "10.0.0.5", "RABBITMQ_HOST": "10.0.0.5"})
    assert loaded.host == infra.HOST == "127.0.0.1"
    fields = {f.name for f in dataclasses.fields(settings.EmbedSettings)}
    assert "host" not in fields and "data_dir" not in fields  # o worker nunca lê o acervo (FR-006)
    assert "host" not in inspect.signature(settings.load_settings).parameters
    with pytest.raises(dataclasses.FrozenInstanceError):
        loaded.port = 1  # type: ignore[misc]


def test_invalid_port_is_a_usage_error_naming_the_variable(tmp_path, clean_env):
    with pytest.raises(ConfigError) as info:
        _load(tmp_path, environ={**ENV, "ARTIGO2MD_RABBITMQ_PORT": "abc"})
    assert "ARTIGO2MD_RABBITMQ_PORT" in info.value.message and info.value.exit_code == settings.EXIT_USAGE


@pytest.mark.parametrize("override,flag", [
    ({"min_free_memory_mb": -1}, "--min-free-memory"), ({"min_free_memory_mb": 1.5}, "--min-free-memory"),
    ({"min_free_memory_mb": True}, "--min-free-memory"),
    ({"retry_delay": 0}, "--retry-delay"), ({"retry_delay": -1}, "--retry-delay"),
    ({"retry_delay": float("nan")}, "--retry-delay"), ({"retry_delay": float("inf")}, "--retry-delay"),
    ({"max_attempts": 0}, "--max-attempts"), ({"max_attempts": 2.5}, "--max-attempts"),
    ({"max_attempts": True}, "--max-attempts"),
    ({"test_scope": "ABC"}, "--test-scope"), ({"test_scope": ""}, "--test-scope"),
])
def test_invalid_options_are_refused_in_portuguese_naming_the_option(tmp_path, clean_env, override, flag):
    with pytest.raises(ConfigError) as info:
        _load(tmp_path, **override)
    assert flag in info.value.message and info.value.exit_code == settings.EXIT_USAGE
    assert SECRET not in info.value.message


def test_boundary_values_are_accepted(tmp_path, clean_env):
    loaded = _load(tmp_path, min_free_memory_mb=0, retry_delay=0.001, max_attempts=1)
    assert (loaded.min_free_memory_mb, loaded.retry_delay, loaded.max_attempts) == (0, 0.001, 1)
    assert _load(tmp_path, min_free_memory_mb=8192).min_free_memory_mb == 8192


def test_test_scope_selects_the_scoped_topology(tmp_path, clean_env):
    loaded = _load(tmp_path, test_scope="abc123")
    assert loaded.test_scope == "abc123"
    assert loaded.topology.scope == "test"
    assert loaded.topology.queue_embed.startswith("artigo2md.test.abc123.")
