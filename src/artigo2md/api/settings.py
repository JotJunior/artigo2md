"""Configuração da API por variáveis de ambiente (`contracts/configuration.md`, research Decision 5).

Nenhuma falha de configuração derruba o processo (FR-032: `/health` responde sempre). Cada área (pasta de dados,
broker, banco) guarda o seu próprio erro, em português, citando só o NOME da variável — nunca o valor. A senha do
banco e a do broker nunca aparecem em `repr`, mensagem nem log.

Só biblioteca padrão, `artigo2md.infra`, `artigo2md.store.config` e `artigo2md.jobqueue.settings` (que não importam
`pika`, `asyncpg`, `docling` nem `pymupdf4llm`).
"""
from __future__ import annotations

import dataclasses
import ipaddress
import logging
import os
import re
import socket
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..jobqueue import settings as queue_settings
from ..jobqueue.settings import ConfigError, Credentials
from ..store.config import DbSettings
from ..store.errors import StoreConfigError

logger = logging.getLogger("artigo2md.api")

DATA_DIR_HOST_VAR = "ARTIGO2MD_DATA_DIR_HOST"
DATA_DIR_MOUNT_VAR = "ARTIGO2MD_DATA_DIR_MOUNT"
ALLOW_DEV_ORIGIN_VAR = "ARTIGO2MD_API_ALLOW_DEV_ORIGIN"
RABBITMQ_HOST_VAR = "ARTIGO2MD_RABBITMQ_HOST"

# Assistente (feature llm-providers). O token do app autoriza as rotas `/v1/assistant`; sem ele, elas ficam em 503.
APP_TOKEN_VAR = "ARTIGO2MD_API_APP_TOKEN"
LLM_CONNECT_TIMEOUT_VAR = "ARTIGO2MD_LLM_CONNECT_TIMEOUT_S"
LLM_READ_TIMEOUT_VAR = "ARTIGO2MD_LLM_READ_TIMEOUT_S"
LLM_MAX_REQUEST_CHARS_VAR = "ARTIGO2MD_LLM_MAX_REQUEST_CHARS"
LLM_MAX_TOKENS_CAP_VAR = "ARTIGO2MD_LLM_MAX_TOKENS_CAP"
LLM_DEBUG_VAR = "ARTIGO2MD_LLM_DEBUG"
# Porta do Ollama no Mac (llm-providers, dec-047): só a porta é configurável; o host é fixo (`host.docker.internal`).
OLLAMA_PORT_VAR = "ARTIGO2MD_OLLAMA_PORT"
DEFAULT_OLLAMA_PORT = 11434  # S11: "Ollama binds 127.0.0.1 port 11434 by default."
DEFAULT_LLM_CONNECT_TIMEOUT_S = 10.0
DEFAULT_LLM_READ_TIMEOUT_S = 60.0
DEFAULT_LLM_MAX_REQUEST_CHARS = 200_000
DEFAULT_LLM_MAX_TOKENS = 4096  # `max_tokens` padrão do pedido (research D2; escolha de design, não configurável)
LLM_MAX_TOKENS_CEILING = 16_384  # teto de `max_tokens` (plan SEC-04); a variável só pode baixá-lo, nunca ultrapassá-lo
MAX_APP_TOKEN_CHARS = 512

# Conversas do assistente (feature chat-engine, research Decision 13). Valores [PROPOSTA — a validar na implementação].
CHAT_MAX_TOOL_ROUNDS_VAR = "ARTIGO2MD_CHAT_MAX_TOOL_ROUNDS"
CHAT_MAX_TOOL_RESULT_CHARS_VAR = "ARTIGO2MD_CHAT_MAX_TOOL_RESULT_CHARS"
DEFAULT_CHAT_MAX_TOOL_ROUNDS = 5
CHAT_MAX_TOOL_ROUNDS_RANGE = (1, 10)
DEFAULT_CHAT_MAX_TOOL_RESULT_CHARS = 20_000
CHAT_MAX_TOOL_RESULT_CHARS_RANGE = (1_000, 100_000)

# Gateway externo do chat (feature chat-gateway, research D2 e D10). Nomes marcados [PROPOSTA — a validar] e padrões
# [POLÍTICA — operador, dec-024/dec-035] (nenhuma fonte externa para os números); só `ENGINE_KEY`, `UNPRICED_LIMIT`,
# `MAX_VALIDITY_DAYS`, `MAX_COST_CAP_USD` e `REPORT_BATCH_SIZE` já eram citados nos documentos da feature.
GATEWAY_ENGINE_KEY_VAR = "ARTIGO2MD_GATEWAY_ENGINE_KEY"
GATEWAY_UNPRICED_LIMIT_VAR = "ARTIGO2MD_GATEWAY_UNPRICED_LIMIT"
GATEWAY_MAX_VALIDITY_DAYS_VAR = "ARTIGO2MD_GATEWAY_MAX_VALIDITY_DAYS"
GATEWAY_MAX_COST_CAP_USD_VAR = "ARTIGO2MD_GATEWAY_MAX_COST_CAP_USD"
GATEWAY_REPORT_BATCH_SIZE_VAR = "ARTIGO2MD_GATEWAY_REPORT_BATCH_SIZE"
GATEWAY_RATE_LIMIT_VAR = "ARTIGO2MD_GATEWAY_RATE_LIMIT"  # [PROPOSTA — nome a validar]
GATEWAY_RATE_WINDOW_VAR = "ARTIGO2MD_GATEWAY_RATE_WINDOW_SECONDS"  # [PROPOSTA — nome a validar]
GATEWAY_MAX_GENERATIONS_VAR = "ARTIGO2MD_GATEWAY_MAX_CONCURRENT_GENERATIONS"  # [PROPOSTA — nome a validar]
GATEWAY_ACCESS_CAP_VAR = "ARTIGO2MD_GATEWAY_ACCESS_RECORDS_CAP"  # `R` [PROPOSTA — nome a validar]
MIN_GATEWAY_ENGINE_KEY_CHARS = 16  # `stack/up.sh:137` (mínimo do token do app)
MAX_GATEWAY_ENGINE_KEY_CHARS = 512
DEFAULT_GATEWAY_UNPRICED_LIMIT = 3
DEFAULT_GATEWAY_MAX_VALIDITY_DAYS = 90
DEFAULT_GATEWAY_MAX_COST_CAP_USD = "10"
DEFAULT_GATEWAY_REPORT_BATCH_SIZE = 100
DEFAULT_GATEWAY_RATE_LIMIT = 30
DEFAULT_GATEWAY_RATE_WINDOW_SECONDS = 60.0
DEFAULT_GATEWAY_MAX_GENERATIONS = 1
DEFAULT_GATEWAY_ACCESS_CAP = 10_000

# Índice de busca (feature document-index, contracts/http-index.md §Configuração). Os padrões dos modelos repetem os de
# `embedding/model_registry.py` (a API NÃO importa esse módulo: ele é do worker); `tests/test_api_index_settings.py`
# confere que os dois lados continuam iguais.
EMBEDDING_MODEL_VAR = "ARTIGO2MD_EMBEDDING_MODEL"
EMBEDDING_REVISION_VAR = "ARTIGO2MD_EMBEDDING_REVISION"
RERANKER_MODEL_VAR = "ARTIGO2MD_RERANKER_MODEL"
RERANKER_REVISION_VAR = "ARTIGO2MD_RERANKER_REVISION"
SEARCH_RPC_TIMEOUT_VAR = "ARTIGO2MD_SEARCH_RPC_TIMEOUT"
SEARCH_STATEMENT_TIMEOUT_VAR = "ARTIGO2MD_SEARCH_STATEMENT_TIMEOUT"
SEARCH_MAX_CONCURRENT_VAR = "ARTIGO2MD_SEARCH_MAX_CONCURRENT"
SEARCH_QUEUE_WAIT_VAR = "ARTIGO2MD_SEARCH_QUEUE_WAIT"
INDEX_BATCH_TIMEOUT_VAR = "ARTIGO2MD_INDEX_BATCH_TIMEOUT"
DEFAULT_EMBEDDING_MODEL = "Alibaba-NLP/gte-multilingual-base"
DEFAULT_EMBEDDING_REVISION = "6dde5e2ebcac02a5459a3cf310346901fa1dc8ff"
DEFAULT_RERANKER_MODEL = "Alibaba-NLP/gte-multilingual-reranker-base"
DEFAULT_RERANKER_REVISION = "9ba3cad4568fc0c9299265c963d1eb11df23840d"
DEFAULT_SEARCH_RPC_TIMEOUT_S = 3.0
# Valores mantidos após as medições 12.1/12.2 de `document-index` (dec-083, research.md Decision 8): tetos de proteção,
# não derivados da medição (SQL máximo 9,77 ms; 0 `search_busy` com 4 clientes; lote de 32 trechos até 0,21 s).
DEFAULT_SEARCH_STATEMENT_TIMEOUT_MS = 1000
DEFAULT_SEARCH_MAX_CONCURRENT = 2
DEFAULT_SEARCH_QUEUE_WAIT_MS = 1000
DEFAULT_INDEX_BATCH_TIMEOUT_S = 600.0
_MODEL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,99}/[A-Za-z0-9][A-Za-z0-9._-]{0,99}$")
_REVISION_RE = re.compile(r"^[0-9a-f]{40}$")

# Lista de origens FIXA (decisão do operador sobre a tarefa 13.9): a de produção do app desktop (confirmada em
# block-001/dec-023) e, só com `ARTIGO2MD_API_ALLOW_DEV_ORIGIN`, a de desenvolvimento (FR-028). Não há variável
# que troque a lista.
APP_ORIGIN = "tauri://localhost"
DEV_ORIGIN = "http://localhost:1420"

# Lista fechada de destinos do broker (Princípio I): loopback ou o nome do serviço do RabbitMQ na rede da stack.
DEFAULT_BROKER_HOST = "127.0.0.1"
BROKER_LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
BROKER_SERVICE_HOST = "rabbitmq"
BROKER_ALLOWED_HOSTS = BROKER_LOOPBACK_HOSTS + (BROKER_SERVICE_HOST,)

_TRUE_VALUES = frozenset({"1", "true"})


# ── validações ──────────────────────────────────────────────────────────────────
def is_valid_absolute_path(value: str) -> bool:
    """Caminho POSIX absoluto, sem `\\0`, sem componente `.`/`..`/vazio e sem `/` final."""
    if not value or "\0" in value or not value.startswith("/") or value.endswith("/"):
        return False
    return all(part not in ("", ".", "..") for part in value[1:].split("/"))


def parse_dev_origin_flag(raw: str | None) -> tuple[bool, str | None]:
    """`1`/`true` (sem diferenciar maiúsculas) liga; ausente ou vazio desliga; outro valor desliga com aviso."""
    if raw is None or raw.strip() == "":
        return False, None
    if raw.strip().lower() in _TRUE_VALUES:
        return True, None
    return False, (
        f"Valor inválido em {ALLOW_DEV_ORIGIN_VAR}: use 1 ou true para liberar a origem de desenvolvimento. "
        "A origem de desenvolvimento permanece desligada."
    )


def _parse_port(raw: str) -> int | None:
    text = raw.strip()
    if not (text.isascii() and text.isdigit()):
        return None
    port = int(text)
    return port if 1 <= port <= 65535 else None


# ── assistente ──────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class AssistantConfig:
    """Configuração do assistente na API. O token do app nunca aparece em `repr`, mensagem nem log."""

    app_token: str | None = field(default=None, repr=False)
    connect_timeout_s: float = DEFAULT_LLM_CONNECT_TIMEOUT_S
    read_timeout_s: float = DEFAULT_LLM_READ_TIMEOUT_S
    max_request_chars: int = DEFAULT_LLM_MAX_REQUEST_CHARS
    max_tokens_cap: int = LLM_MAX_TOKENS_CEILING
    debug: bool = False
    ollama_port: int = DEFAULT_OLLAMA_PORT

    @property
    def default_max_tokens(self) -> int:
        """`max_tokens` padrão do pedido: 4 096, ou o teto, se o operador o baixou para menos que isso."""
        return min(DEFAULT_LLM_MAX_TOKENS, self.max_tokens_cap)

    @property
    def configured(self) -> bool:
        """`True` quando há token: sem ele, toda rota de `/v1/assistant` responde 503 (FR-024)."""
        return bool(self.app_token)

    def __repr__(self) -> str:
        state = "configurado" if self.configured else "ausente"
        return (
            f"AssistantConfig(token={state}, connect_timeout_s={self.connect_timeout_s}, "
            f"read_timeout_s={self.read_timeout_s}, max_request_chars={self.max_request_chars}, "
            f"max_tokens_cap={self.max_tokens_cap}, debug={self.debug}, ollama_port={self.ollama_port})"
        )


def _positive_number(
    env: Mapping[str, str], var: str, default: float, *, integer: bool, ceiling: float | None, warnings: list[str]
) -> float | int:
    """Número positivo da variável; ausente = padrão; inválido ou acima do teto = padrão, com aviso que cita só o nome."""
    raw = env.get(var, "").strip()
    if raw == "":
        return default
    try:
        value: float = int(raw) if integer else float(raw)
    except ValueError:
        value = float("nan")
    if not (value == value and 0 < value < float("inf")) or (ceiling is not None and value > ceiling):
        limit = f" e no máximo {ceiling:g}" if ceiling is not None else ""
        warnings.append(f"Valor inválido em {var}: use um número maior que zero{limit}. Vale o padrão {default:g}.")
        return default
    return value


def _bounded_int(
    env: Mapping[str, str], var: str, default: int, bounds: tuple[int, int], warnings: list[str]
) -> int:
    """Inteiro dentro de `bounds` (inclusive); ausente = padrão; inválido ou fora da faixa = padrão, com aviso que cita
    só o nome da variável e a faixa."""
    raw = env.get(var, "").strip()
    if raw == "":
        return default
    low, high = bounds
    try:
        value = int(raw)
    except ValueError:
        value = low - 1
    if not low <= value <= high:
        warnings.append(f"Valor inválido em {var}: use um número inteiro de {low} a {high}. Vale o padrão {default}.")
        return default
    return value


def _ollama_port(env: Mapping[str, str], warnings: list[str]) -> int:
    """Porta do Ollama: inteiro de 1 a 65535; ausente ou vazia = padrão; inválida = padrão, com aviso que cita só o
    nome da variável. Host nunca é aceito: a variável carrega só a porta."""
    raw = env.get(OLLAMA_PORT_VAR, "").strip()
    if raw == "":
        return DEFAULT_OLLAMA_PORT
    port = _parse_port(raw)
    if port is None:
        warnings.append(
            f"Valor inválido em {OLLAMA_PORT_VAR}: use um número inteiro de 1 a 65535 (só a porta, sem endereço). "
            f"Vale o padrão {DEFAULT_OLLAMA_PORT}."
        )
        return DEFAULT_OLLAMA_PORT
    return port


def _load_assistant(env: Mapping[str, str], warnings: list[str]) -> AssistantConfig:
    raw_token = env.get(APP_TOKEN_VAR, "").strip()
    token: str | None = raw_token or None
    if token is not None and (len(token) > MAX_APP_TOKEN_CHARS or any(ord(ch) < 32 or ord(ch) == 127 for ch in token)):
        warnings.append(f"Valor inválido em {APP_TOKEN_VAR}: as rotas do assistente ficam desligadas até corrigir.")
        token = None
    return AssistantConfig(
        app_token=token,
        connect_timeout_s=float(_positive_number(
            env, LLM_CONNECT_TIMEOUT_VAR, DEFAULT_LLM_CONNECT_TIMEOUT_S, integer=False, ceiling=None, warnings=warnings
        )),
        read_timeout_s=float(_positive_number(
            env, LLM_READ_TIMEOUT_VAR, DEFAULT_LLM_READ_TIMEOUT_S, integer=False, ceiling=None, warnings=warnings
        )),
        max_request_chars=int(_positive_number(
            env, LLM_MAX_REQUEST_CHARS_VAR, DEFAULT_LLM_MAX_REQUEST_CHARS, integer=True, ceiling=None, warnings=warnings
        )),
        max_tokens_cap=int(_positive_number(
            env, LLM_MAX_TOKENS_CAP_VAR, LLM_MAX_TOKENS_CEILING, integer=True, ceiling=LLM_MAX_TOKENS_CEILING,
            warnings=warnings,
        )),
        debug=env.get(LLM_DEBUG_VAR, "").strip() == "1",
        ollama_port=_ollama_port(env, warnings),
    )


# ── conversas do assistente ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class ChatConfig:
    """Limites das respostas do assistente: rodadas de ferramenta por resposta e caracteres por resultado de ferramenta."""

    max_tool_rounds: int = DEFAULT_CHAT_MAX_TOOL_ROUNDS
    max_tool_result_chars: int = DEFAULT_CHAT_MAX_TOOL_RESULT_CHARS


def _load_chat(env: Mapping[str, str], warnings: list[str]) -> ChatConfig:
    return ChatConfig(
        max_tool_rounds=_bounded_int(
            env, CHAT_MAX_TOOL_ROUNDS_VAR, DEFAULT_CHAT_MAX_TOOL_ROUNDS, CHAT_MAX_TOOL_ROUNDS_RANGE, warnings
        ),
        max_tool_result_chars=_bounded_int(
            env, CHAT_MAX_TOOL_RESULT_CHARS_VAR, DEFAULT_CHAT_MAX_TOOL_RESULT_CHARS, CHAT_MAX_TOOL_RESULT_CHARS_RANGE,
            warnings,
        ),
    )


# ── gateway externo do chat ─────────────────────────────────────────────────────
@dataclass(frozen=True)
class GatewayConfig:
    """Configuração do plano de controle do gateway na API. A credencial interna nunca aparece em `repr`, mensagem nem
    log. Sem credencial válida (ausente, curta, igual ao token do app ou com caractere de controle) as rotas
    `/v1/gateway-engine` ficam em 503 `gateway_not_configured` e o resto da API segue normal."""

    engine_key: str | None = field(default=None, repr=False)
    unpriced_limit: int = DEFAULT_GATEWAY_UNPRICED_LIMIT
    max_validity_days: int = DEFAULT_GATEWAY_MAX_VALIDITY_DAYS
    max_cost_cap_usd: Decimal = Decimal(DEFAULT_GATEWAY_MAX_COST_CAP_USD)
    report_batch_size: int = DEFAULT_GATEWAY_REPORT_BATCH_SIZE
    rate_limit: int = DEFAULT_GATEWAY_RATE_LIMIT
    rate_window_seconds: float = DEFAULT_GATEWAY_RATE_WINDOW_SECONDS
    max_concurrent_generations: int = DEFAULT_GATEWAY_MAX_GENERATIONS
    access_records_cap: int = DEFAULT_GATEWAY_ACCESS_CAP

    @property
    def configured(self) -> bool:
        return bool(self.engine_key)

    def __repr__(self) -> str:
        state = "configurada" if self.configured else "ausente"
        return (
            f"GatewayConfig(credencial={state}, unpriced_limit={self.unpriced_limit}, "
            f"max_validity_days={self.max_validity_days}, max_cost_cap_usd={self.max_cost_cap_usd}, "
            f"report_batch_size={self.report_batch_size}, rate_limit={self.rate_limit}, "
            f"rate_window_seconds={self.rate_window_seconds}, "
            f"max_concurrent_generations={self.max_concurrent_generations}, access_records_cap={self.access_records_cap})"
        )


def _gateway_cost_cap(env: Mapping[str, str], warnings: list[str]) -> Decimal:
    default = Decimal(DEFAULT_GATEWAY_MAX_COST_CAP_USD)
    raw = env.get(GATEWAY_MAX_COST_CAP_USD_VAR, "").strip()
    if raw == "":
        return default
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = Decimal(-1)
    if not (value.is_finite() and value > 0) or "e" in raw.lower() or not raw.isascii():
        warnings.append(
            f"Valor inválido em {GATEWAY_MAX_COST_CAP_USD_VAR}: use um decimal maior que zero, sem expoente. "
            f"Vale o padrão {DEFAULT_GATEWAY_MAX_COST_CAP_USD}."
        )
        return default
    return value


def _load_gateway(env: Mapping[str, str], app_token: str | None, warnings: list[str]) -> GatewayConfig:
    raw_key = env.get(GATEWAY_ENGINE_KEY_VAR, "").strip()
    key: str | None = raw_key or None
    if key is not None:
        problem = None
        if len(key) < MIN_GATEWAY_ENGINE_KEY_CHARS:
            problem = f"use ao menos {MIN_GATEWAY_ENGINE_KEY_CHARS} caracteres"
        elif len(key) > MAX_GATEWAY_ENGINE_KEY_CHARS or any(ord(ch) < 32 or ord(ch) == 127 for ch in key):
            problem = "use texto sem caracteres de controle e de tamanho razoável"
        elif app_token is not None and key == app_token:
            problem = "use um valor diferente do token do app"
        if problem is not None:
            warnings.append(
                f"Valor inválido em {GATEWAY_ENGINE_KEY_VAR}: {problem}. O acesso externo ao chat fica desligado."
            )
            key = None

    def number(var: str, default: int | float, *, integer: bool) -> float | int:
        return _positive_number(env, var, default, integer=integer, ceiling=None, warnings=warnings)

    return GatewayConfig(
        engine_key=key,
        unpriced_limit=int(number(GATEWAY_UNPRICED_LIMIT_VAR, DEFAULT_GATEWAY_UNPRICED_LIMIT, integer=True)),
        max_validity_days=int(number(GATEWAY_MAX_VALIDITY_DAYS_VAR, DEFAULT_GATEWAY_MAX_VALIDITY_DAYS, integer=True)),
        max_cost_cap_usd=_gateway_cost_cap(env, warnings),
        report_batch_size=int(number(GATEWAY_REPORT_BATCH_SIZE_VAR, DEFAULT_GATEWAY_REPORT_BATCH_SIZE, integer=True)),
        rate_limit=int(number(GATEWAY_RATE_LIMIT_VAR, DEFAULT_GATEWAY_RATE_LIMIT, integer=True)),
        rate_window_seconds=float(number(GATEWAY_RATE_WINDOW_VAR, DEFAULT_GATEWAY_RATE_WINDOW_SECONDS, integer=False)),
        max_concurrent_generations=int(
            number(GATEWAY_MAX_GENERATIONS_VAR, DEFAULT_GATEWAY_MAX_GENERATIONS, integer=True)),
        access_records_cap=int(number(GATEWAY_ACCESS_CAP_VAR, DEFAULT_GATEWAY_ACCESS_CAP, integer=True)),
    )


# ── índice de busca ─────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class IndexConfig:
    """Configuração do índice na API: modelos vigentes (nome + commit fixado) e prazos."""

    embedding_model: str = DEFAULT_EMBEDDING_MODEL
    embedding_revision: str = DEFAULT_EMBEDDING_REVISION
    reranker_model: str = DEFAULT_RERANKER_MODEL
    reranker_revision: str = DEFAULT_RERANKER_REVISION
    search_rpc_timeout_s: float = DEFAULT_SEARCH_RPC_TIMEOUT_S
    search_statement_timeout_ms: int = DEFAULT_SEARCH_STATEMENT_TIMEOUT_MS
    search_max_concurrent: int = DEFAULT_SEARCH_MAX_CONCURRENT
    search_queue_wait_ms: int = DEFAULT_SEARCH_QUEUE_WAIT_MS
    batch_timeout_s: float = DEFAULT_INDEX_BATCH_TIMEOUT_S


def _model_pair(
    env: Mapping[str, str], model_var: str, revision_var: str, default_model: str, default_revision: str,
    warnings: list[str],
) -> tuple[str, str]:
    """Modelo e commit andam juntos: um commit só vale para o modelo a que pertence. Qualquer um inválido, ou um só
    dos dois informado, mantém o par padrão, com aviso que cita só os NOMES das variáveis."""
    raw_model = env.get(model_var, "").strip()
    raw_revision = env.get(revision_var, "").strip()
    if raw_model == "" and raw_revision == "":
        return default_model, default_revision
    if raw_model == "" or raw_revision == "":
        warnings.append(
            f"Informe {model_var} e {revision_var} juntos: um commit só vale para o modelo a que pertence. "
            "Valem os padrões."
        )
        return default_model, default_revision
    if not _MODEL_NAME_RE.match(raw_model) or not _REVISION_RE.match(raw_revision):
        warnings.append(
            f"Valor inválido em {model_var} ou {revision_var}: use o nome no formato dono/modelo e o commit "
            "completo (40 caracteres hexadecimais minúsculos). Valem os padrões."
        )
        return default_model, default_revision
    return raw_model, raw_revision


def _load_index(env: Mapping[str, str], warnings: list[str]) -> IndexConfig:
    embedding_model, embedding_revision = _model_pair(
        env, EMBEDDING_MODEL_VAR, EMBEDDING_REVISION_VAR, DEFAULT_EMBEDDING_MODEL, DEFAULT_EMBEDDING_REVISION, warnings
    )
    reranker_model, reranker_revision = _model_pair(
        env, RERANKER_MODEL_VAR, RERANKER_REVISION_VAR, DEFAULT_RERANKER_MODEL, DEFAULT_RERANKER_REVISION, warnings
    )

    def number(var: str, default: float, *, integer: bool) -> float | int:
        return _positive_number(env, var, default, integer=integer, ceiling=None, warnings=warnings)

    return IndexConfig(
        embedding_model=embedding_model,
        embedding_revision=embedding_revision,
        reranker_model=reranker_model,
        reranker_revision=reranker_revision,
        search_rpc_timeout_s=float(number(SEARCH_RPC_TIMEOUT_VAR, DEFAULT_SEARCH_RPC_TIMEOUT_S, integer=False)),
        search_statement_timeout_ms=int(
            number(SEARCH_STATEMENT_TIMEOUT_VAR, DEFAULT_SEARCH_STATEMENT_TIMEOUT_MS, integer=True)
        ),
        search_max_concurrent=int(number(SEARCH_MAX_CONCURRENT_VAR, DEFAULT_SEARCH_MAX_CONCURRENT, integer=True)),
        search_queue_wait_ms=int(number(SEARCH_QUEUE_WAIT_VAR, DEFAULT_SEARCH_QUEUE_WAIT_MS, integer=True)),
        batch_timeout_s=float(number(INDEX_BATCH_TIMEOUT_VAR, DEFAULT_INDEX_BATCH_TIMEOUT_S, integer=False)),
    )


# ── broker ──────────────────────────────────────────────────────────────────────
@dataclass(frozen=True)
class BrokerSettings:
    """Endereço e credenciais do RabbitMQ. Compatível com `jobqueue.amqp.open_connection` (`host`, `port`,
    `credentials.user`, `credentials.password`). `Credentials` mascara a senha no `repr`."""

    host: str
    port: int
    credentials: Credentials = field(repr=True)

    def resolve_connect_host(self) -> str:
        """Endereço a usar ao conectar. Para o nome `rabbitmq`, resolve uma vez e só aceita se TODOS os
        endereços forem de loopback ou privados; a conexão usa o primeiro, sem resolver de novo."""
        if self.host in BROKER_LOOPBACK_HOSTS:
            return self.host
        refused = ConfigError("O nome rabbitmq não resolveu para um endereço local; conexão recusada.")
        try:
            infos = socket.getaddrinfo(self.host, None, type=socket.SOCK_STREAM)
        except OSError:
            raise refused from None
        addresses: list[str] = []
        for info in infos:
            text = str(info[4][0])
            try:
                ip = ipaddress.ip_address(text.split("%", 1)[0])
            except ValueError:
                raise refused from None
            if not (ip.is_loopback or ip.is_private):
                raise refused from None
            addresses.append(text)
        if not addresses:
            raise refused from None
        return addresses[0]

    def with_resolved_host(self) -> "BrokerSettings":
        return dataclasses.replace(self, host=self.resolve_connect_host())


def _load_broker(env: Mapping[str, str], cwd: Path | None) -> tuple[BrokerSettings | None, str | None]:
    raw_host = env.get(RABBITMQ_HOST_VAR, "")
    host = DEFAULT_BROKER_HOST if raw_host.strip() == "" else raw_host.strip()
    if host not in BROKER_ALLOWED_HOSTS:
        return None, (
            f"Endereço do broker não permitido em {RABBITMQ_HOST_VAR}: use 127.0.0.1, ::1, localhost ou rabbitmq."
        )
    try:
        port = queue_settings.resolve_port(env, cwd)
        credentials = queue_settings.resolve_credentials(env, cwd)
    except ConfigError as exc:
        return None, exc.message  # já em português e sem valor de credencial
    return BrokerSettings(host=host, port=port, credentials=credentials), None


def _load_db(env: Mapping[str, str], cwd: Path | None) -> tuple[DbSettings | None, str | None]:
    try:
        return DbSettings.from_env(env, cwd), None
    except StoreConfigError as exc:
        return None, str(exc)


# ── pasta de dados ──────────────────────────────────────────────────────────────
def _load_data_dir(env: Mapping[str, str]) -> tuple[str | None, str | None, str | None]:
    """Devolve `(host, mount, erro)`. Qualquer problema deixa os dois caminhos em `None`."""
    raw_host = env.get(DATA_DIR_HOST_VAR, "").strip()
    raw_mount = env.get(DATA_DIR_MOUNT_VAR, "").strip()
    for var, raw in ((DATA_DIR_HOST_VAR, raw_host), (DATA_DIR_MOUNT_VAR, raw_mount)):
        if raw == "":
            return None, None, f"Pasta de dados não configurada: defina {var} (ARTIGO2MD_DATA_DIR em stack/.env)."
        if not is_valid_absolute_path(raw):
            return None, None, (
                f"Valor inválido em {var}: use um caminho absoluto, sem '..', sem '.', sem '/' final."
            )
    if not os.path.isdir(raw_mount):
        return None, None, f"A pasta indicada em {DATA_DIR_MOUNT_VAR} não existe no container."
    return raw_host, raw_mount, None


# ── configuração agregada ───────────────────────────────────────────────────────
@dataclass(frozen=True)
class ApiSettings:
    """Configuração em memória da API. Cada área com erro fica `None` e o erro vai no campo `*_error`."""

    data_dir_host: str | None
    data_dir_mount: str | None
    allowed_origins: tuple[str, ...]
    allow_dev_origin: bool
    broker: BrokerSettings | None
    db: DbSettings | None
    data_dir_error: str | None = None
    broker_error: str | None = None
    db_error: str | None = None
    warnings: tuple[str, ...] = ()
    assistant: AssistantConfig = field(default_factory=AssistantConfig)
    index: IndexConfig = field(default_factory=IndexConfig)
    chat: ChatConfig = field(default_factory=ChatConfig)
    gateway: GatewayConfig = field(default_factory=GatewayConfig)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, cwd: Path | None = None) -> "ApiSettings":
        """Lê o ambiente (e, para banco e broker, `ARTIGO2MD_STACK_ENV`/`./stack/.env`). Nunca levanta exceção."""
        env = os.environ if environ is None else environ
        warnings: list[str] = []

        allow_dev, dev_warning = parse_dev_origin_flag(env.get(ALLOW_DEV_ORIGIN_VAR))
        if dev_warning:
            warnings.append(dev_warning)
        origins = (APP_ORIGIN, DEV_ORIGIN) if allow_dev else (APP_ORIGIN,)

        data_host, data_mount, data_error = _load_data_dir(env)
        broker, broker_error = _load_broker(env, cwd)
        db, db_error = _load_db(env, cwd)
        assistant = _load_assistant(env, warnings)
        index = _load_index(env, warnings)
        chat = _load_chat(env, warnings)
        gateway = _load_gateway(env, assistant.app_token, warnings)
        for message in (data_error, broker_error, db_error):
            if message:
                warnings.append(message)
        for message in warnings:
            logger.warning(message)
        return cls(
            data_dir_host=data_host,
            data_dir_mount=data_mount,
            allowed_origins=origins,
            allow_dev_origin=allow_dev,
            broker=broker,
            db=db,
            data_dir_error=data_error,
            broker_error=broker_error,
            db_error=db_error,
            warnings=tuple(warnings),
            assistant=assistant,
            index=index,
            chat=chat,
            gateway=gateway,
        )
