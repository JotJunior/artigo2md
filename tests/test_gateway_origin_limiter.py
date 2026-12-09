"""Limite de recusas por origem e proteção contra adivinhação (chat-gateway, tarefas 6.5.1 a 6.5.4) com relógio injetável."""
from __future__ import annotations

import pytest

from artigo2md.gateway.config import EdgeConfig
from artigo2md.gateway.origin_limiter import OriginLimiter, client_origin, token_digest

TOKEN = "a2m_gw_" + "A" * 43
OTHER = "a2m_gw_" + "B" * 43


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make(limit=3, window=60.0, max_origins=100):
    clock = Clock()
    return OriginLimiter(limit, window, max_origins, clock), clock


def guess(limiter: OriginLimiter, origin: str | None, times: int, token: str | None = None) -> None:
    for _ in range(times):
        limiter.record_refusal(origin, token)


# ── 6.5.1 balde por origem, janela deslizante ───────────────────────────────────
def test_an_origin_inside_the_limit_is_never_refused_and_the_excess_is_with_retry_after():
    limiter, clock = make(limit=3)
    for _ in range(3):
        assert limiter.check("203.0.113.1").allowed
        limiter.record_refusal("203.0.113.1")
    refused = limiter.check("203.0.113.1")
    assert refused.allowed is False and refused.retry_after == 60
    clock.now += 20
    assert limiter.check("203.0.113.1").retry_after == 40  # ceil(inst_mais_antigo + W - agora)
    clock.now += 0.4
    assert limiter.check("203.0.113.1").retry_after == 40  # sempre inteiro, para cima
    clock.now += 39.6
    assert limiter.check("203.0.113.1").allowed  # o mais antigo saiu da janela


def test_the_sliding_window_has_no_burst_at_the_boundary():
    limiter, clock = make(limit=3, window=60)
    guess(limiter, "203.0.113.1", 2)
    clock.now += 59
    guess(limiter, "203.0.113.1", 1)  # 3 recusas dentro de 60 s
    assert limiter.check("203.0.113.1").allowed is False
    clock.now += 1.5  # as duas primeiras saíram; resta 1 dentro da janela
    assert limiter.check("203.0.113.1").allowed
    guess(limiter, "203.0.113.1", 2)
    assert limiter.check("203.0.113.1").allowed is False  # nunca mais de 3 em qualquer intervalo de 60 s


def test_origins_are_independent_and_the_refusal_by_limit_does_not_extend_the_window():
    limiter, clock = make(limit=2)
    guess(limiter, "203.0.113.1", 2)
    assert limiter.check("203.0.113.1").allowed is False
    assert limiter.check("203.0.113.2").allowed
    for _ in range(50):  # insistir contra o limite (429) não prolonga o bloqueio
        limiter.check("203.0.113.1")
    clock.now += 60
    assert limiter.check("203.0.113.1").allowed


def test_the_bucket_keeps_at_most_limit_instants_and_a_checked_clean_origin_takes_no_slot():
    limiter, _ = make(limit=3)
    guess(limiter, "203.0.113.1", 500)
    assert len(limiter._origins["203.0.113.1"]) == 3 and len(limiter._global) == 30
    for index in range(50):
        limiter.check(f"198.51.100.{index}")  # só consultar nunca cria entrada
    assert limiter.tracked_origins() == 1


# ── 6.5.4 LRU de M origens ──────────────────────────────────────────────────────
def test_the_lru_drops_the_oldest_origin_and_never_grows_past_m():
    limiter, clock = make(limit=1, max_origins=3)
    for index in range(1, 4):
        limiter.record_refusal(f"203.0.113.{index}")
        clock.now += 1
    limiter.check("203.0.113.1")  # consultar não renova (só recusa renova)
    limiter.record_refusal("203.0.113.4")  # estoura M: sai a mais antiga (.1)
    assert limiter.tracked_origins() == 3
    assert limiter.check("203.0.113.1").allowed  # esquecida: sem recusa recente
    assert limiter.check("203.0.113.2").allowed is False and limiter.check("203.0.113.4").allowed is False
    for index in range(10, 400):
        limiter.record_refusal(f"192.0.2.{index % 250}-{index}")
    assert limiter.tracked_origins() == 3


def test_a_recent_refusal_renews_the_position_in_the_lru():
    limiter, clock = make(limit=5, max_origins=2)
    limiter.record_refusal("203.0.113.1")
    clock.now += 1
    limiter.record_refusal("203.0.113.2")
    clock.now += 1
    limiter.record_refusal("203.0.113.1")  # .1 volta a ser a mais recente
    limiter.record_refusal("203.0.113.3")  # sai a .2
    assert set(limiter._origins) == {"203.0.113.1", "203.0.113.3"}


def test_expired_buckets_free_their_slot_when_consulted():
    limiter, clock = make(limit=2)
    guess(limiter, "203.0.113.1", 2)
    clock.now += 61
    assert limiter.check("203.0.113.1").allowed and limiter.tracked_origins() == 0


# ── 6.5.4 balde global e regra de não-bloqueio ──────────────────────────────────
def test_the_global_bucket_only_brakes_origins_that_already_have_a_recent_refusal():
    limiter, clock = make(limit=2)  # global = 20
    for index in range(20):
        limiter.record_refusal(f"203.0.113.{index}")  # 20 origens, 1 recusa cada: balde global esgotado
    assert len(limiter._global) == 20
    brake = limiter.check("203.0.113.5")  # já tem 1 recusa recente: o global a freia
    assert brake.allowed is False and brake.retry_after == 60
    assert limiter.check("198.51.100.77").allowed  # sem recusa recente: nunca barrada pelo global
    assert limiter.check(None).allowed
    clock.now += 61
    assert limiter.check("203.0.113.5").allowed  # a janela passou


def test_the_global_bucket_is_ten_times_the_origin_limit_and_does_not_depend_on_the_ip():
    limiter, _ = make(limit=3)
    for index in range(29):
        limiter.record_refusal(f"203.0.113.{index}")
    assert limiter.check("203.0.113.1").allowed  # 29 < 30
    limiter.record_refusal("203.0.113.200")
    assert limiter.check("203.0.113.1").allowed is False  # 30 recusas na janela: global cheio, a origem tem 1 recente
    assert len(limiter._global) == 30


def test_the_global_bucket_is_bounded():
    limiter, _ = make(limit=2)
    for index in range(500):
        limiter.record_refusal(f"203.0.113.{index % 200}")
    assert len(limiter._global) == 20


# ── 6.5.2 / 6.5.4 token válido nunca é bloqueado ────────────────────────────────
def test_a_token_validated_inside_the_window_is_never_blocked_by_any_bucket():
    limiter, clock = make(limit=2)
    limiter.mark_validated(TOKEN)
    guess(limiter, "203.0.113.1", 2)  # atacante na mesma origem esgota o balde da origem
    for index in range(40):
        limiter.record_refusal(f"198.51.100.{index}")  # e o global
    assert limiter.check("203.0.113.1").allowed is False  # quem não tem token validado é barrado
    assert limiter.check("203.0.113.1", TOKEN).allowed  # token validado: passa
    assert limiter.check("203.0.113.1", OTHER).allowed is False  # outro token, nunca validado
    clock.now += 61
    assert limiter.check("203.0.113.1", TOKEN).allowed  # a janela passou: sem recusa recente vale para todos
    assert limiter.tracked_validated() == 0  # a entrada vencida foi removida


def test_a_token_the_api_refuses_stops_being_trusted_on_the_first_refusal():
    limiter, _ = make(limit=1)
    limiter.mark_validated(TOKEN)
    limiter.record_refusal("203.0.113.1", TOKEN)  # revogado: a API devolveu 401
    assert limiter.tracked_validated() == 0
    assert limiter.check("203.0.113.1", TOKEN).allowed is False


def test_validated_tokens_are_kept_only_as_digests_and_bounded():
    limiter, _ = make(max_origins=3)
    for index in range(10):
        limiter.mark_validated(f"a2m_gw_{index:043d}")
    assert limiter.tracked_validated() == 3
    assert TOKEN not in limiter._validated and all(len(key) == 64 for key in limiter._validated)
    assert token_digest(TOKEN) != TOKEN


def test_unknown_origin_shares_one_bucket():
    limiter, _ = make(limit=2)
    guess(limiter, None, 2)
    assert limiter.check(None).allowed is False
    assert limiter.check("203.0.113.1").allowed


# ── 6.5.3 GET /health ───────────────────────────────────────────────────────────
@pytest.mark.parametrize(("method", "path", "applies"), [
    ("GET", "/health", False), ("get", "/health", False), ("GET", "/v1/conversations/1", True),
    ("POST", "/health", True), ("GET", "/health/", True),
])
def test_health_is_outside_the_origin_limit(method, path, applies):
    assert OriginLimiter.applies_to(method, path) is applies


# ── origem do pedido ────────────────────────────────────────────────────────────
def scope(client=None, *headers):
    return {"type": "http", "client": client, "headers": list(headers)}


def test_the_origin_is_cf_connecting_ip_when_valid_else_the_peer_address():
    assert client_origin(scope(("10.0.0.5", 1234), (b"cf-connecting-ip", b"203.0.113.9"))) == "203.0.113.9"
    assert client_origin(scope(("10.0.0.5", 1234))) == "10.0.0.5"
    assert client_origin(scope(("10.0.0.5", 1234), (b"cf-connecting-ip", b"nao-e-ip"))) == "10.0.0.5"
    assert client_origin(scope(("10.0.0.5", 1234), (b"cf-connecting-ip", b"1.1.1.1"), (b"cf-connecting-ip", b"2.2.2.2"))) == "10.0.0.5"
    assert client_origin(scope(("10.0.0.5", 1234), (b"cf-connecting-ip", b"2001:DB8::0001"))) == "2001:db8::1"


def test_a_value_that_is_not_an_ip_is_never_used_as_a_key():
    assert client_origin(scope(None, (b"cf-connecting-ip", b"<script>alert(1)</script>"))) is None
    assert client_origin(scope(("unix-socket", 0))) is None
    assert client_origin(scope(None)) is None


# ── configuração ────────────────────────────────────────────────────────────────
def test_the_defaults_are_the_policy_values_and_invalid_arguments_are_refused():
    config = EdgeConfig.from_env({"ARTIGO2MD_GATEWAY_ENGINE_KEY": "k" * 20, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000"})
    assert (config.origin_limit, config.origin_window_seconds, config.max_tracked_origins) == (10, 60.0, 10_000)
    limiter = OriginLimiter(config.origin_limit, config.origin_window_seconds, config.max_tracked_origins)
    assert limiter._global_limit == 100
    for bad in [{"limit": 0}, {"limit": True}, {"max_origins": 0}, {"window_seconds": 0}, {"window_seconds": float("inf")}]:
        with pytest.raises(ValueError):
            OriginLimiter(**bad)


def test_the_limiter_variables_come_from_the_environment():
    env = {
        "ARTIGO2MD_GATEWAY_ENGINE_KEY": "k" * 20, "ARTIGO2MD_GATEWAY_API_URL": "http://api:8000",
        "ARTIGO2MD_GATEWAY_ORIGIN_LIMIT": "4", "ARTIGO2MD_GATEWAY_ORIGIN_WINDOW_SECONDS": "30",
        "ARTIGO2MD_GATEWAY_MAX_TRACKED_ORIGINS": "50",
    }
    config = EdgeConfig.from_env(env)
    assert (config.origin_limit, config.origin_window_seconds, config.max_tracked_origins) == (4, 30.0, 50)
    for name, value in [("ORIGIN_LIMIT", "0"), ("ORIGIN_WINDOW_SECONDS", "-1"), ("MAX_TRACKED_ORIGINS", "x")]:
        from artigo2md.gateway.config import EdgeConfigError

        with pytest.raises(EdgeConfigError):
            EdgeConfig.from_env({**env, f"ARTIGO2MD_GATEWAY_{name}": value})


def test_importing_the_limiter_pulls_no_api_store_llm_or_database_package():
    import subprocess
    import sys

    code = (
        "import sys, artigo2md.gateway.origin_limiter;"
        "bad = [n for n in sys.modules if n.split('.')[0] in {'asyncpg','torch','sentence_transformers','transformers',"
        "'docling','pymupdf4llm','pika'} or n.startswith(('artigo2md.store','artigo2md.llm','artigo2md.api','artigo2md.embedding',"
        "'artigo2md.indexing','artigo2md.jobqueue'))];"
        "print(','.join(sorted(bad)))"
    )
    result = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == ""
