"""`ApiSettings` (`api/settings.py`): validação de cada variável, falha sem derrubar o processo e sem vazar senha (3.3)."""
from __future__ import annotations

import logging
import subprocess
import sys

import pytest

from artigo2md.api import settings as api_settings
from artigo2md.api.settings import (
    ALLOW_DEV_ORIGIN_VAR,
    APP_ORIGIN,
    DATA_DIR_HOST_VAR,
    DATA_DIR_MOUNT_VAR,
    DEV_ORIGIN,
    RABBITMQ_HOST_VAR,
    ApiSettings,
    BrokerSettings,
)
from artigo2md.jobqueue.settings import Credentials

SECRET_DB = "pg-segredo-XYZ"
SECRET_MQ = "mq-segredo-XYZ"


@pytest.fixture
def env(tmp_path):
    mount = tmp_path / "mount"
    mount.mkdir()
    return {
        DATA_DIR_HOST_VAR: "/Users/alguem/dados",
        DATA_DIR_MOUNT_VAR: str(mount),
        "ARTIGO2MD_RABBITMQ_HOST": "rabbitmq",
        "ARTIGO2MD_RABBITMQ_PORT": "5672",
        "RABBITMQ_DEFAULT_USER": "mq-user",
        "RABBITMQ_DEFAULT_PASS": SECRET_MQ,
        "ARTIGO2MD_POSTGRES_HOST": "postgres",
        "ARTIGO2MD_POSTGRES_PORT": "5432",
        "POSTGRES_USER": "pg-user",
        "POSTGRES_PASSWORD": SECRET_DB,
        "POSTGRES_DB": "artigo2md",
    }


def load(env, tmp_path):
    return ApiSettings.from_env(env, tmp_path)


def test_full_valid_configuration(env, tmp_path):
    s = load(env, tmp_path)
    assert s.data_dir_host == "/Users/alguem/dados"
    assert s.data_dir_mount == env[DATA_DIR_MOUNT_VAR]
    assert s.allowed_origins == ("tauri://localhost",)
    assert s.allow_dev_origin is False
    assert (s.broker.host, s.broker.port) == ("rabbitmq", 5672)
    assert (s.broker.credentials.user, s.broker.credentials.password) == ("mq-user", SECRET_MQ)
    assert (s.db.host, s.db.port, s.db.user, s.db.database) == ("postgres", 5432, "pg-user", "artigo2md")
    assert (s.data_dir_error, s.broker_error, s.db_error, s.warnings) == (None, None, None, ())


# ── pasta de dados ──────────────────────────────────────────────────────────────
@pytest.mark.parametrize("value", [
    "relativo/dados", "/dados/../etc", "/dados/./x", "/dados/", "/", "/dados\0x", "/dados//x", "   ",
])
def test_invalid_data_dir_host_is_reported_by_variable_name_only(env, tmp_path, value):
    env[DATA_DIR_HOST_VAR] = value
    s = load(env, tmp_path)
    assert (s.data_dir_host, s.data_dir_mount) == (None, None)
    assert DATA_DIR_HOST_VAR in s.data_dir_error
    assert len(value.strip()) < 4 or value not in s.data_dir_error


@pytest.mark.parametrize("value", ["relativo", "/data/../x", "/data/"])
def test_invalid_data_dir_mount_is_reported(env, tmp_path, value):
    env[DATA_DIR_MOUNT_VAR] = value
    s = load(env, tmp_path)
    assert s.data_dir_mount is None and DATA_DIR_MOUNT_VAR in s.data_dir_error


def test_mount_must_be_an_existing_directory(env, tmp_path):
    env[DATA_DIR_MOUNT_VAR] = str(tmp_path / "nao-existe")
    s = load(env, tmp_path)
    assert s.data_dir_mount is None and DATA_DIR_MOUNT_VAR in s.data_dir_error
    (tmp_path / "arquivo").write_text("x")
    env[DATA_DIR_MOUNT_VAR] = str(tmp_path / "arquivo")
    assert load(env, tmp_path).data_dir_error


@pytest.mark.parametrize("missing", [DATA_DIR_HOST_VAR, DATA_DIR_MOUNT_VAR])
def test_missing_data_dir_variable(env, tmp_path, missing):
    del env[missing]
    s = load(env, tmp_path)
    assert (s.data_dir_host, s.data_dir_mount) == (None, None)
    assert missing in s.data_dir_error


# ── origens ─────────────────────────────────────────────────────────────────────
def test_origin_list_is_fixed_to_the_app_origin_by_default(env, tmp_path):
    s = load(env, tmp_path)
    assert s.allowed_origins == (APP_ORIGIN,) == ("tauri://localhost",) and s.warnings == ()


@pytest.mark.parametrize("raw", ["*", "https://app.exemplo.com", "http://localhost:1420", ""])
def test_removed_origins_variable_is_ignored(env, tmp_path, raw):
    """`ARTIGO2MD_API_ALLOWED_ORIGINS` foi removida (decisão do operador, 13.9): defini-la não muda a lista."""
    env["ARTIGO2MD_API_ALLOWED_ORIGINS"] = raw
    s = load(env, tmp_path)
    assert s.allowed_origins == (APP_ORIGIN,) and s.warnings == ()
    assert not hasattr(api_settings, "ALLOWED_ORIGINS_VAR") and not hasattr(api_settings, "parse_origins")


@pytest.mark.parametrize("raw", ["1", "true", "TRUE", "True", " 1 "])
def test_dev_origin_only_with_explicit_variable(env, tmp_path, raw):
    assert DEV_ORIGIN not in load(env, tmp_path).allowed_origins
    env[ALLOW_DEV_ORIGIN_VAR] = raw
    s = load(env, tmp_path)
    assert s.allow_dev_origin is True
    assert s.allowed_origins == ("tauri://localhost", DEV_ORIGIN)


@pytest.mark.parametrize("raw", ["0", "false", "yes", "sim", "2"])
def test_dev_origin_stays_off_for_any_other_value(env, tmp_path, raw):
    env[ALLOW_DEV_ORIGIN_VAR] = raw
    s = load(env, tmp_path)
    assert s.allow_dev_origin is False and DEV_ORIGIN not in s.allowed_origins
    assert (raw == "0" or raw == "false" or any(ALLOW_DEV_ORIGIN_VAR in w for w in s.warnings))


@pytest.mark.parametrize("raw", [None, ""])
def test_dev_origin_absent_or_empty_is_off_without_warning(env, tmp_path, raw):
    if raw is not None:
        env[ALLOW_DEV_ORIGIN_VAR] = raw
    s = load(env, tmp_path)
    assert s.allow_dev_origin is False and s.warnings == ()


# ── broker ──────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("host", ["127.0.0.1", "::1", "localhost", "rabbitmq"])
def test_allowed_broker_hosts(env, tmp_path, host):
    env[RABBITMQ_HOST_VAR] = host
    assert load(env, tmp_path).broker.host == host


def test_broker_host_defaults_to_loopback(env, tmp_path):
    del env[RABBITMQ_HOST_VAR]
    assert load(env, tmp_path).broker.host == "127.0.0.1"


@pytest.mark.parametrize("host", ["10.0.0.5", "broker.exemplo.com", "rabbitmq.exemplo.com", "0.0.0.0"])
def test_disallowed_broker_host_is_refused_without_echo(env, tmp_path, host):
    env[RABBITMQ_HOST_VAR] = host
    s = load(env, tmp_path)
    assert s.broker is None and RABBITMQ_HOST_VAR in s.broker_error and host not in s.broker_error


@pytest.mark.parametrize("port", ["0", "65536", "abc", "-1"])
def test_invalid_broker_port(env, tmp_path, port):
    env["ARTIGO2MD_RABBITMQ_PORT"] = port
    s = load(env, tmp_path)
    assert s.broker is None and "ARTIGO2MD_RABBITMQ_PORT" in s.broker_error


@pytest.mark.parametrize("missing", ["RABBITMQ_DEFAULT_USER", "RABBITMQ_DEFAULT_PASS"])
def test_missing_broker_credentials_cite_variable_names(env, tmp_path, missing):
    del env[missing]
    s = load(env, tmp_path)
    assert s.broker is None and "RABBITMQ_DEFAULT_USER" in s.broker_error
    assert "mq-user" not in s.broker_error and SECRET_MQ not in s.broker_error


def test_broker_rabbitmq_name_must_resolve_to_local_addresses(monkeypatch):
    broker = BrokerSettings("rabbitmq", 5672, Credentials("u", "p", "ambiente"))

    def fake(addresses):
        return lambda *a, **k: [(2, 1, 6, "", (address, 0)) for address in addresses]

    monkeypatch.setattr(api_settings.socket, "getaddrinfo", fake(["172.18.0.3"]))
    assert broker.resolve_connect_host() == "172.18.0.3"
    assert broker.with_resolved_host().host == "172.18.0.3"
    monkeypatch.setattr(api_settings.socket, "getaddrinfo", fake(["172.18.0.3", "8.8.8.8"]))
    with pytest.raises(api_settings.ConfigError):
        broker.resolve_connect_host()
    monkeypatch.setattr(api_settings.socket, "getaddrinfo", fake([]))
    with pytest.raises(api_settings.ConfigError):
        broker.resolve_connect_host()

    def boom(*a, **k):
        raise OSError("sem dns")

    monkeypatch.setattr(api_settings.socket, "getaddrinfo", boom)
    with pytest.raises(api_settings.ConfigError):
        broker.resolve_connect_host()


def test_loopback_broker_host_is_not_resolved(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("não deve resolver nome")

    monkeypatch.setattr(api_settings.socket, "getaddrinfo", boom)
    assert BrokerSettings("localhost", 5672, Credentials("u", "p", "ambiente")).resolve_connect_host() == "localhost"


# ── banco ───────────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("missing", ["POSTGRES_USER", "POSTGRES_PASSWORD", "POSTGRES_DB", "ARTIGO2MD_POSTGRES_PORT"])
def test_missing_db_variable_is_reported_by_name(env, tmp_path, missing):
    del env[missing]
    s = load(env, tmp_path)
    assert s.db is None and missing in s.db_error and SECRET_DB not in s.db_error


def test_disallowed_db_host(env, tmp_path):
    env["ARTIGO2MD_POSTGRES_HOST"] = "db.exemplo.com"
    s = load(env, tmp_path)
    assert s.db is None and "db.exemplo.com" not in s.db_error


# ── falha nunca derruba; senha nunca vaza ───────────────────────────────────────
def test_empty_environment_never_raises_and_reports_every_area(tmp_path):
    s = ApiSettings.from_env({}, tmp_path)
    assert (s.data_dir_host, s.broker, s.db) == (None, None, None)
    assert s.data_dir_error and s.broker_error and s.db_error
    assert s.allowed_origins == ("tauri://localhost",)


def test_garbage_environment_never_raises(tmp_path):
    garbage = {k: "\0\x01lixo" for k in (
        DATA_DIR_HOST_VAR, DATA_DIR_MOUNT_VAR, ALLOW_DEV_ORIGIN_VAR, RABBITMQ_HOST_VAR,
        "ARTIGO2MD_RABBITMQ_PORT", "RABBITMQ_DEFAULT_USER", "ARTIGO2MD_POSTGRES_PORT", "POSTGRES_USER")}
    s = ApiSettings.from_env(garbage, tmp_path)
    assert s.allowed_origins == (APP_ORIGIN,) and s.broker is None and s.db is None


def test_passwords_never_appear_in_repr_str_warnings_or_log(env, tmp_path, caplog):
    env[ALLOW_DEV_ORIGIN_VAR] = "talvez"
    del env[DATA_DIR_HOST_VAR]
    with caplog.at_level(logging.DEBUG):
        s = load(env, tmp_path)
    blob = " ".join([repr(s), str(s), repr(s.broker), str(s.broker), repr(s.db), str(s.db), *s.warnings,
                     *(r.getMessage() for r in caplog.records)])
    assert SECRET_MQ not in blob and SECRET_DB not in blob
    assert "mq-user" in repr(s.broker)  # só a senha é mascarada


def test_stack_env_file_is_a_source_for_broker_and_db(tmp_path):
    stack = tmp_path / "stack"
    stack.mkdir()
    (stack / ".env").write_text(
        f"RABBITMQ_DEFAULT_USER=u\nRABBITMQ_DEFAULT_PASS={SECRET_MQ}\nARTIGO2MD_RABBITMQ_PORT=5673\n"
        f"ARTIGO2MD_POSTGRES_PORT=5433\nPOSTGRES_USER=pu\nPOSTGRES_PASSWORD={SECRET_DB}\nPOSTGRES_DB=d\n",
        encoding="utf-8")
    s = ApiSettings.from_env({}, tmp_path)
    assert s.broker.port == 5673 and s.db.port == 5433
    assert SECRET_MQ not in repr(s) and SECRET_DB not in repr(s)


def test_importing_settings_does_not_load_conversion_or_driver_modules():
    code = (
        "import sys, artigo2md.api.settings\n"
        "bad=[m for m in ('docling','pymupdf4llm','pypdfium2','artigo2md.router','artigo2md.pdfscan','pika','asyncpg')"
        " if m in sys.modules]\nprint(','.join(bad))\n")
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ""


# ── assistente (llm-providers 4.2.1) ───────────────────────────────────────────────────────────────────────────
APP_TOKEN = "tok-segredo-do-app-ZZZ"


def test_assistant_defaults_without_variables(env, tmp_path):
    a = load(env, tmp_path).assistant
    assert (a.app_token, a.configured) == (None, False)
    assert (a.connect_timeout_s, a.read_timeout_s, a.max_request_chars, a.max_tokens_cap, a.debug) == (
        10.0, 60.0, 200_000, 16_384, False
    )


def test_assistant_reads_every_variable(env, tmp_path):
    env.update({
        "ARTIGO2MD_API_APP_TOKEN": f"  {APP_TOKEN}  ", "ARTIGO2MD_LLM_CONNECT_TIMEOUT_S": "3.5",
        "ARTIGO2MD_LLM_READ_TIMEOUT_S": "30", "ARTIGO2MD_LLM_MAX_REQUEST_CHARS": "1000",
        "ARTIGO2MD_LLM_MAX_TOKENS_CAP": "8192", "ARTIGO2MD_LLM_DEBUG": "1",
    })
    s = load(env, tmp_path)
    a = s.assistant
    assert (a.app_token, a.configured, a.connect_timeout_s, a.read_timeout_s) == (APP_TOKEN, True, 3.5, 30.0)
    assert (a.max_request_chars, a.max_tokens_cap, a.default_max_tokens, a.debug) == (1000, 8192, 4096, True)
    assert s.warnings == ()


@pytest.mark.parametrize("raw", ["", "   "])
def test_empty_token_means_not_configured(env, tmp_path, raw):
    env["ARTIGO2MD_API_APP_TOKEN"] = raw
    a = load(env, tmp_path).assistant
    assert a.app_token is None and a.configured is False


@pytest.mark.parametrize("raw", ["com\x01controle", "x" * 513, "com\ntoken"])
def test_invalid_token_is_dropped_with_a_warning_that_does_not_echo_it(env, tmp_path, raw):
    env["ARTIGO2MD_API_APP_TOKEN"] = raw
    s = load(env, tmp_path)
    assert s.assistant.configured is False
    assert any("ARTIGO2MD_API_APP_TOKEN" in w for w in s.warnings)
    assert raw not in " ".join(s.warnings)


@pytest.mark.parametrize("var,raw", [
    ("ARTIGO2MD_LLM_CONNECT_TIMEOUT_S", "0"), ("ARTIGO2MD_LLM_CONNECT_TIMEOUT_S", "-1"),
    ("ARTIGO2MD_LLM_READ_TIMEOUT_S", "abc"), ("ARTIGO2MD_LLM_READ_TIMEOUT_S", "nan"),
    ("ARTIGO2MD_LLM_READ_TIMEOUT_S", "inf"), ("ARTIGO2MD_LLM_MAX_REQUEST_CHARS", "1.5"),
    ("ARTIGO2MD_LLM_MAX_TOKENS_CAP", "0"), ("ARTIGO2MD_LLM_MAX_TOKENS_CAP", "16385"),
])
def test_invalid_limits_fall_back_to_the_default_and_warn_by_name(env, tmp_path, var, raw):
    env[var] = raw
    s = load(env, tmp_path)
    defaults = {"CONNECT": 10.0, "READ": 60.0, "REQUEST": 200_000, "TOKENS": 16_384}
    key = next(k for k in defaults if k in var)
    value = {"CONNECT": s.assistant.connect_timeout_s, "READ": s.assistant.read_timeout_s,
             "REQUEST": s.assistant.max_request_chars, "TOKENS": s.assistant.max_tokens_cap}[key]
    assert value == defaults[key]
    assert any(var in w for w in s.warnings)


def test_max_tokens_cap_is_at_most_16384_and_a_lower_cap_lowers_the_default_too(env, tmp_path):
    env["ARTIGO2MD_LLM_MAX_TOKENS_CAP"] = "16384"
    assert load(env, tmp_path).assistant.max_tokens_cap == 16_384 == api_settings.LLM_MAX_TOKENS_CEILING
    env["ARTIGO2MD_LLM_MAX_TOKENS_CAP"] = "2048"
    a = load(env, tmp_path).assistant
    assert (a.max_tokens_cap, a.default_max_tokens) == (2048, 2048)


@pytest.mark.parametrize("raw,expected", [("1", True), ("0", False), ("true", False), ("", False)])
def test_llm_debug_only_with_exactly_one(env, tmp_path, raw, expected):
    env["ARTIGO2MD_LLM_DEBUG"] = raw
    assert load(env, tmp_path).assistant.debug is expected


def test_app_token_never_appears_in_repr_str_warnings_or_log(env, tmp_path, caplog):
    env["ARTIGO2MD_API_APP_TOKEN"] = APP_TOKEN
    env["ARTIGO2MD_LLM_MAX_TOKENS_CAP"] = "999999"  # gera aviso, com o token configurado ao lado
    with caplog.at_level(logging.DEBUG):
        s = load(env, tmp_path)
    blob = " ".join([repr(s), str(s), repr(s.assistant), str(s.assistant), *s.warnings,
                     *(r.getMessage() for r in caplog.records)])
    assert APP_TOKEN not in blob
    assert "configurado" in repr(s.assistant)
    import dataclasses

    assert APP_TOKEN not in repr(dataclasses.replace(s.assistant, debug=True))


# ── diagnóstico do LLM: uma única fonte (AssistantConfig.debug), tarefa 8.2.1 ─────────────────────────────────
@pytest.fixture
def clean_llm_debug_logger():
    from artigo2md.llm._base import configure_debug_logging, debug_log

    configure_debug_logging(False)
    yield debug_log
    configure_debug_logging(False)


@pytest.mark.parametrize("raw,expected", [("1", True), ("", False)])
def test_llm_debug_reaches_limits_and_the_debug_logger_only_when_on(env, tmp_path, clean_llm_debug_logger, raw, expected):
    from artigo2md.api.deps import Services

    env["ARTIGO2MD_LLM_DEBUG"] = raw
    limits = Services(load(env, tmp_path)).llm_limits()
    log = clean_llm_debug_logger
    assert limits.debug is expected
    assert log.isEnabledFor(logging.DEBUG) is expected  # sem nível próprio, o logger herdaria o WARNING da raiz
    assert any(getattr(h, "_artigo2md_llm_debug", False) for h in log.handlers) is expected
    assert log.propagate is (not expected)


def test_llm_debug_logger_setup_is_idempotent_and_reversible(clean_llm_debug_logger):
    from artigo2md.llm._base import configure_debug_logging

    log = clean_llm_debug_logger
    configure_debug_logging(True)
    configure_debug_logging(True)
    assert sum(getattr(h, "_artigo2md_llm_debug", False) for h in log.handlers) == 1
    configure_debug_logging(False)
    assert not log.handlers and log.propagate and not log.isEnabledFor(logging.DEBUG)


def test_llm_layer_no_longer_reads_the_debug_variable_from_the_environment():
    from pathlib import Path

    import artigo2md.llm._base as base

    source = Path(base.__file__).read_text(encoding="utf-8")
    assert "os.environ" not in source and "getenv" not in source


# ── porta do Ollama (llm-providers 8.4.1, dec-047) ───────────────────────────────────────────────────────────────
def test_ollama_port_defaults_to_11434_when_absent_or_empty(env, tmp_path):
    assert load(env, tmp_path).assistant.ollama_port == 11434 == api_settings.DEFAULT_OLLAMA_PORT
    env["ARTIGO2MD_OLLAMA_PORT"] = "  "
    s = load(env, tmp_path)
    assert s.assistant.ollama_port == 11434 and s.warnings == ()


@pytest.mark.parametrize("raw,expected", [("11434", 11434), ("1", 1), ("65535", 65535), (" 12345 ", 12345)])
def test_ollama_port_accepts_an_integer_from_1_to_65535(env, tmp_path, raw, expected):
    env["ARTIGO2MD_OLLAMA_PORT"] = raw
    s = load(env, tmp_path)
    assert s.assistant.ollama_port == expected and s.warnings == ()


@pytest.mark.parametrize("raw", [
    "0", "65536", "-1", "abc", "11.5", "11434x", "127.0.0.1:11434", "http://host:11434", "host.docker.internal", "0.0.0.0",
])
def test_ollama_port_invalid_falls_back_to_the_default_and_warns_by_name_without_echoing_the_value(env, tmp_path, raw):
    env["ARTIGO2MD_OLLAMA_PORT"] = raw
    s = load(env, tmp_path)
    assert s.assistant.ollama_port == 11434
    assert any("ARTIGO2MD_OLLAMA_PORT" in w for w in s.warnings)
    assert raw not in " ".join(s.warnings)


def test_ollama_port_appears_in_the_assistant_repr(env, tmp_path):
    env["ARTIGO2MD_OLLAMA_PORT"] = "12345"
    assert "ollama_port=12345" in repr(load(env, tmp_path).assistant)


# ── índice de busca (document-index, tarefa 8.1.2) ──────────────────────────────
INDEX_VARS = (
    "ARTIGO2MD_EMBEDDING_MODEL", "ARTIGO2MD_EMBEDDING_REVISION", "ARTIGO2MD_RERANKER_MODEL",
    "ARTIGO2MD_RERANKER_REVISION", "ARTIGO2MD_SEARCH_RPC_TIMEOUT", "ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT",
    "ARTIGO2MD_SEARCH_MAX_CONCURRENT", "ARTIGO2MD_SEARCH_QUEUE_WAIT", "ARTIGO2MD_INDEX_BATCH_TIMEOUT",
)


def test_index_defaults_equal_the_contract_and_the_worker_registry(env, tmp_path):
    from artigo2md.embedding import model_registry

    index = load(env, tmp_path).index
    assert (index.embedding_model, index.embedding_revision) == (
        model_registry.EMBEDDING_MODEL.repo_id, model_registry.EMBEDDING_MODEL.revision
    )
    assert (index.reranker_model, index.reranker_revision) == (
        model_registry.RERANKER_MODEL.repo_id, model_registry.RERANKER_MODEL.revision
    )
    assert (index.search_rpc_timeout_s, index.search_statement_timeout_ms, index.search_max_concurrent) == (3.0, 1000, 2)
    assert (index.search_queue_wait_ms, index.batch_timeout_s) == (1000, 600.0)
    assert load(env, tmp_path).warnings == ()


def test_index_valid_overrides_are_applied(env, tmp_path):
    env.update({
        "ARTIGO2MD_EMBEDDING_MODEL": "dono/modelo-x", "ARTIGO2MD_EMBEDDING_REVISION": "b" * 40,
        "ARTIGO2MD_SEARCH_RPC_TIMEOUT": "5", "ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT": "2500",
        "ARTIGO2MD_SEARCH_MAX_CONCURRENT": "4", "ARTIGO2MD_SEARCH_QUEUE_WAIT": "300", "ARTIGO2MD_INDEX_BATCH_TIMEOUT": "90",
    })
    index = load(env, tmp_path).index
    assert (index.embedding_model, index.embedding_revision) == ("dono/modelo-x", "b" * 40)
    assert (index.search_rpc_timeout_s, index.search_statement_timeout_ms, index.search_max_concurrent) == (5.0, 2500, 4)
    assert (index.search_queue_wait_ms, index.batch_timeout_s) == (300, 90.0)


@pytest.mark.parametrize("var", [
    "ARTIGO2MD_SEARCH_RPC_TIMEOUT", "ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT", "ARTIGO2MD_SEARCH_MAX_CONCURRENT",
    "ARTIGO2MD_SEARCH_QUEUE_WAIT", "ARTIGO2MD_INDEX_BATCH_TIMEOUT",
])
@pytest.mark.parametrize("value", ["0", "-1", "abc", "nan", "inf"])
def test_index_invalid_numbers_keep_the_default_and_warn_with_the_variable_name_only(env, tmp_path, var, value):
    default = load(env, tmp_path).index
    env[var] = value
    settings = load(env, tmp_path)
    assert settings.index == default
    assert any(var in warning for warning in settings.warnings)
    assert all(f"={value}" not in warning for warning in settings.warnings)


@pytest.mark.parametrize("model", ["sem-barra", "dono/", "/modelo", "dono/modelo/extra", "dono/mo delo", "dono/../x"])
def test_index_invalid_model_name_keeps_the_default_pair(env, tmp_path, model):
    default = load(env, tmp_path).index
    env.update({"ARTIGO2MD_EMBEDDING_MODEL": model, "ARTIGO2MD_EMBEDDING_REVISION": "c" * 40})
    settings = load(env, tmp_path)
    assert settings.index == default
    assert any("ARTIGO2MD_EMBEDDING_MODEL" in warning for warning in settings.warnings)


@pytest.mark.parametrize("revision", ["main", "abc", "C" * 40, "g" * 40, "a" * 39, "a" * 41])
def test_index_invalid_revision_keeps_the_default_pair(env, tmp_path, revision):
    default = load(env, tmp_path).index
    env.update({"ARTIGO2MD_RERANKER_MODEL": "dono/reordenador", "ARTIGO2MD_RERANKER_REVISION": revision})
    settings = load(env, tmp_path)
    assert settings.index == default
    assert any("ARTIGO2MD_RERANKER_REVISION" in warning for warning in settings.warnings)


def test_index_model_without_revision_is_refused_as_a_pair(env, tmp_path):
    default = load(env, tmp_path).index
    env["ARTIGO2MD_EMBEDDING_MODEL"] = "dono/modelo-x"
    settings = load(env, tmp_path)
    assert settings.index == default
    assert any("juntos" in warning for warning in settings.warnings)
