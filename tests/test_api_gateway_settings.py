"""Configuração do gateway na API (chat-gateway, tarefa 4.1.1): credencial interna e variáveis `ARTIGO2MD_GATEWAY_*`."""
from __future__ import annotations

from decimal import Decimal

from artigo2md.api import settings as s

KEY = "k" * 32


def load(**env: str) -> tuple[s.GatewayConfig, list[str]]:
    result = s.ApiSettings.from_env(env)
    return result.gateway, [w for w in result.warnings if "GATEWAY" in w]


def test_defaults_are_the_policy_values_and_the_gateway_is_off_without_a_key():
    config, warnings = load()
    assert not config.configured and warnings == []
    assert (config.unpriced_limit, config.max_validity_days, config.max_cost_cap_usd) == (3, 90, Decimal("10"))
    assert (config.rate_limit, config.rate_window_seconds, config.max_concurrent_generations) == (30, 60.0, 1)
    assert config.access_records_cap == 10_000 and config.report_batch_size == 100


def test_a_valid_key_configures_the_gateway_and_never_appears_in_repr():
    config, warnings = load(ARTIGO2MD_GATEWAY_ENGINE_KEY=f"  {KEY}  ")
    assert config.configured and config.engine_key == KEY and warnings == []
    assert KEY not in repr(config) and KEY not in str(config)


def test_short_control_long_or_app_token_keys_leave_the_gateway_off_with_a_warning_without_the_value():
    app = "a" * 40
    cases = {"short": "x" * 15, "control": "x" * 20 + "\x01", "long": "x" * 513, "same_as_app": app}
    for name, key in cases.items():
        result = s.ApiSettings.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": key, s.APP_TOKEN_VAR: app})
        assert not result.gateway.configured, name
        warnings = [w for w in result.warnings if "ARTIGO2MD_GATEWAY_ENGINE_KEY" in w]
        assert len(warnings) == 1 and key not in warnings[0], name
    assert load(ARTIGO2MD_GATEWAY_ENGINE_KEY="x" * 16)[0].configured  # o mínimo passa


def test_numeric_variables_are_read_and_invalid_values_fall_back_with_a_warning_naming_the_variable():
    config, warnings = load(
        ARTIGO2MD_GATEWAY_UNPRICED_LIMIT="5", ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS="30",
        ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD="2.5", ARTIGO2MD_GATEWAY_RATE_LIMIT="10",
        ARTIGO2MD_GATEWAY_RATE_WINDOW_SECONDS="30", ARTIGO2MD_GATEWAY_MAX_CONCURRENT_GENERATIONS="2",
        ARTIGO2MD_GATEWAY_ACCESS_RECORDS_CAP="500", ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE="20")
    assert warnings == [] and (config.unpriced_limit, config.max_validity_days, config.max_cost_cap_usd) == (
        5, 30, Decimal("2.5"))
    assert (config.rate_limit, config.rate_window_seconds, config.max_concurrent_generations) == (10, 30.0, 2)
    assert (config.access_records_cap, config.report_batch_size) == (500, 20)

    for var in ("UNPRICED_LIMIT", "MAX_VALIDITY_DAYS", "RATE_LIMIT", "MAX_CONCURRENT_GENERATIONS", "ACCESS_RECORDS_CAP"):
        for bad in ("0", "-1", "abc", "1.5", "nan"):
            config, warnings = load(**{f"ARTIGO2MD_GATEWAY_{var}": bad})
            assert len(warnings) == 1 and f"ARTIGO2MD_GATEWAY_{var}" in warnings[0]
            assert "abc" not in warnings[0]
    for bad in ("0", "-5", "abc", "1e2", "NaN", "Infinity"):
        config, warnings = load(ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD=bad)
        assert config.max_cost_cap_usd == Decimal("10") and len(warnings) == 1
