"""Configuração do gateway, lida só do ambiente (`ARTIGO2MD_GATEWAY_*`).

O gateway recebe só dois segredos de ambiente: a credencial interna e a URL da API (research D1). NUNCA o token do app, a
chave do LLM nem credenciais de banco. Valores numéricos marcados **PROPOSTA — a aceitar** em research D10 são padrões
configuráveis, não política do operador. Falta de credencial interna é erro claro em português na partida (nunca um
padrão): sem ela o gateway não consegue falar com a API.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Mapping
from urllib.parse import urlsplit

ENGINE_KEY_VAR = "ARTIGO2MD_GATEWAY_ENGINE_KEY"
API_URL_VAR = "ARTIGO2MD_GATEWAY_API_URL"  # [PROPOSTA — nome a validar; research D1 só diz "a URL da API na rede do compose"]
ALLOWED_ORIGINS_VAR = "ARTIGO2MD_GATEWAY_ALLOWED_ORIGINS"
CONNECT_TIMEOUT_VAR = "ARTIGO2MD_GATEWAY_UPSTREAM_CONNECT_TIMEOUT"
READ_TIMEOUT_VAR = "ARTIGO2MD_GATEWAY_UPSTREAM_READ_TIMEOUT"
STREAM_IDLE_TIMEOUT_VAR = "ARTIGO2MD_GATEWAY_UPSTREAM_STREAM_IDLE_TIMEOUT"
REPORT_QUEUE_SIZE_VAR = "ARTIGO2MD_GATEWAY_REPORT_QUEUE_SIZE"
REPORT_BATCH_SIZE_VAR = "ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE"
REPORT_FLUSH_SECONDS_VAR = "ARTIGO2MD_GATEWAY_REPORT_FLUSH_SECONDS"
# [PROPOSTA — nomes a validar; research D7 só diz "configuráveis por variável de ambiente com prefixo ARTIGO2MD_GATEWAY_"]
ORIGIN_LIMIT_VAR = "ARTIGO2MD_GATEWAY_ORIGIN_LIMIT"
ORIGIN_WINDOW_SECONDS_VAR = "ARTIGO2MD_GATEWAY_ORIGIN_WINDOW_SECONDS"
MAX_TRACKED_ORIGINS_VAR = "ARTIGO2MD_GATEWAY_MAX_TRACKED_ORIGINS"

MIN_ENGINE_KEY_CHARS = 16  # mesmo mínimo do token do app (stack/up.sh:137; research D10)
# Padrões de research D10 (todos **PROPOSTA — a aceitar**, exceto o ocioso, derivado de 3 x keep-alive de 15 s).
DEFAULT_CONNECT_TIMEOUT = 5.0
DEFAULT_READ_TIMEOUT = 10.0
DEFAULT_STREAM_IDLE_TIMEOUT = 45.0
DEFAULT_REPORT_QUEUE_SIZE = 1000
DEFAULT_REPORT_BATCH_SIZE = 100
DEFAULT_REPORT_FLUSH_SECONDS = 5.0
# [POLÍTICA — operador, dec-024] (research D7/D10): 10 recusas por origem em 60 s; M = 10 000 origens rastreadas.
DEFAULT_ORIGIN_LIMIT = 10
DEFAULT_ORIGIN_WINDOW_SECONDS = 60.0
DEFAULT_MAX_TRACKED_ORIGINS = 10_000

_ORIGIN_RE = re.compile(r"^https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?$|^https?://\[[0-9A-Fa-f:.]+\](?::[0-9]{1,5})?$")


class EdgeConfigError(ValueError):
    """Configuração do gateway ausente ou inválida; a mensagem (em português) cita só o NOME da variável, nunca o valor."""


@dataclass(frozen=True)
class EdgeConfig:
    engine_key: str = field(repr=False)
    api_url: str
    allowed_origins: frozenset[str] = frozenset()
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT
    read_timeout: float = DEFAULT_READ_TIMEOUT
    stream_idle_timeout: float = DEFAULT_STREAM_IDLE_TIMEOUT
    report_queue_size: int = DEFAULT_REPORT_QUEUE_SIZE
    report_batch_size: int = DEFAULT_REPORT_BATCH_SIZE
    report_flush_seconds: float = DEFAULT_REPORT_FLUSH_SECONDS
    origin_limit: int = DEFAULT_ORIGIN_LIMIT
    origin_window_seconds: float = DEFAULT_ORIGIN_WINDOW_SECONDS
    max_tracked_origins: int = DEFAULT_MAX_TRACKED_ORIGINS

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "EdgeConfig":
        return cls(
            engine_key=_engine_key(env),
            api_url=_api_url(env),
            allowed_origins=_origins(env),
            connect_timeout=_positive_float(env, CONNECT_TIMEOUT_VAR, DEFAULT_CONNECT_TIMEOUT),
            read_timeout=_positive_float(env, READ_TIMEOUT_VAR, DEFAULT_READ_TIMEOUT),
            stream_idle_timeout=_positive_float(env, STREAM_IDLE_TIMEOUT_VAR, DEFAULT_STREAM_IDLE_TIMEOUT),
            report_queue_size=_positive_int(env, REPORT_QUEUE_SIZE_VAR, DEFAULT_REPORT_QUEUE_SIZE),
            report_batch_size=_positive_int(env, REPORT_BATCH_SIZE_VAR, DEFAULT_REPORT_BATCH_SIZE),
            report_flush_seconds=_positive_float(env, REPORT_FLUSH_SECONDS_VAR, DEFAULT_REPORT_FLUSH_SECONDS),
            origin_limit=_positive_int(env, ORIGIN_LIMIT_VAR, DEFAULT_ORIGIN_LIMIT),
            origin_window_seconds=_positive_float(env, ORIGIN_WINDOW_SECONDS_VAR, DEFAULT_ORIGIN_WINDOW_SECONDS),
            max_tracked_origins=_positive_int(env, MAX_TRACKED_ORIGINS_VAR, DEFAULT_MAX_TRACKED_ORIGINS),
        )


def _engine_key(env: Mapping[str, str]) -> str:
    value = env.get(ENGINE_KEY_VAR, "")
    if not value.strip():
        raise EdgeConfigError(f"Defina {ENGINE_KEY_VAR}: o gateway precisa da credencial interna para falar com a API.")
    if len(value) < MIN_ENGINE_KEY_CHARS or any(ch.isspace() or ord(ch) < 0x20 or ord(ch) == 0x7F for ch in value):
        raise EdgeConfigError(
            f"{ENGINE_KEY_VAR} precisa ter ao menos {MIN_ENGINE_KEY_CHARS} caracteres, sem espaço nem caractere de controle.")
    return value


def _api_url(env: Mapping[str, str]) -> str:
    value = env.get(API_URL_VAR, "").strip()
    if not value:
        raise EdgeConfigError(f"Defina {API_URL_VAR}: o gateway precisa da URL fixa da API na rede do compose.")
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise EdgeConfigError(f"{API_URL_VAR} não é uma URL válida.") from None
    if (
        parts.scheme not in ("http", "https") or not parts.hostname or parts.username or parts.password
        or parts.query or parts.fragment or parts.path not in ("", "/") or (port is not None and port == 0)
    ):
        raise EdgeConfigError(f"{API_URL_VAR} precisa ser só http(s)://servidor[:porta], sem caminho, usuário nem parâmetros.")
    return value.rstrip("/")


def _origins(env: Mapping[str, str]) -> frozenset[str]:
    raw = env.get(ALLOWED_ORIGINS_VAR, "")
    found: set[str] = set()
    for item in raw.split(","):
        origin = item.strip()
        if not origin:
            continue
        if not _ORIGIN_RE.fullmatch(origin):  # sem `*`, sem barra final, sem caminho: só origens exatas
            raise EdgeConfigError(f"{ALLOWED_ORIGINS_VAR} precisa listar origens exatas, como https://exemplo.test, separadas por vírgula.")
        found.add(origin)
    return frozenset(found)


def _positive_float(env: Mapping[str, str], name: str, default: float) -> float:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = float(raw)
    except ValueError:
        raise EdgeConfigError(f"{name} precisa ser um número maior que zero.") from None
    if not 0 < value < float("inf"):
        raise EdgeConfigError(f"{name} precisa ser um número maior que zero.")
    return value


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    if not raw.strip().isascii() or not raw.strip().isdigit() or int(raw) < 1:
        raise EdgeConfigError(f"{name} precisa ser um inteiro maior ou igual a 1.")
    return int(raw)
