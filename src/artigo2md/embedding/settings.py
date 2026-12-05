"""Configuração do `embed-worker`: porta, credenciais e limites (FR-006, FR-038, FR-043).

Só biblioteca padrão mais `infra` e `jobqueue.settings` (as credenciais, a porta e os erros são resolvidos pelo
MESMO código do worker de conversão, nada é duplicado). O host do broker é sempre o loopback da stack
(`infra.HOST`): não existe opção para mudá-lo. As credenciais ficam só em `EmbedSettings` (`repr` mascarado) e as
variáveis `RABBITMQ_DEFAULT_USER`/`RABBITMQ_DEFAULT_PASS` saem de `os.environ` assim que são lidas, antes de qualquer
processo filho `spawn`. O worker NÃO tem pasta de dados: ele nunca lê o acervo nem abre conexão com o banco (FR-006).

Valores `[PROPOSTA — a validar na implementação]` (research.md, Decision 8): 3 tentativas e 30 s de atraso, iguais
aos da conversão, mas definidos AQUI (mudar a conversão não muda a indexação).

`DEFAULT_MIN_FREE_MEMORY_MB = 3238` vem da medição da tarefa 12.1 (FR-043): pico do filho com os dois modelos em MPS
= 3083 MB (pegada física) × margem 1,05 (dispersão entre 3 repetições), arredondado para cima. Fonte e derivação em
`docs/specs/document-index/embed-worker-ram-measurement.md` (bruto `.raw.json`, relatório gerado por
`tools/measure_embed_worker_ram.py`). O padrão da conversão (4822 MB, medido para o Docling) NÃO se aplica a este
processo, e `jobqueue.settings.DEFAULT_WORKERS` / `DEFAULT_MIN_FREE_MEMORY_MB` não mudam. O portão só é consultado
quando o filho precisa ser (re)carregado; `--min-free-memory 0` o desliga.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Mapping, MutableMapping

from .. import infra
from ..jobqueue.settings import (  # noqa: F401 - reexportados: o worker de indexação usa as mesmas regras
    CREDENTIAL_VARS,
    EXIT_CREDENTIALS,
    EXIT_EXTRA_MISSING,
    EXIT_FAILURE,
    EXIT_OK,
    EXIT_TOPOLOGY,
    EXIT_USAGE,
    ConfigError,
    Credentials,
    _check,
    resolve_credentials,
    resolve_port,
    scrub_environment,
)
from .topology import REAL, ScopeError, Topology, scoped_test_topology

DEFAULT_MIN_FREE_MEMORY_MB = 3238  # medido na tarefa 12.1: ceil(3083 MB de pico do filho × 1,05) — ver o docstring
DEFAULT_RETRY_DELAY = 30.0  # [PROPOSTA] research.md, Decision 8
DEFAULT_MAX_ATTEMPTS = 3  # [PROPOSTA] research.md, Decision 8


@dataclass(frozen=True)
class EmbedSettings:
    port: int
    credentials: Credentials
    min_free_memory_mb: int = DEFAULT_MIN_FREE_MEMORY_MB
    retry_delay: float = DEFAULT_RETRY_DELAY
    max_attempts: int = DEFAULT_MAX_ATTEMPTS
    test_scope: str | None = None  # token do escopo de teste do broker; `None` = topologia real

    @property
    def host(self) -> str:
        """Sempre o loopback da stack; sem opção para alterar."""
        return infra.HOST

    @property
    def topology(self) -> Topology:
        return REAL if self.test_scope is None else scoped_test_topology(self.test_scope)


def validate_limits(min_free_memory_mb: int, retry_delay: float, max_attempts: int) -> None:
    """Intervalos das opções do `embed-worker` (mensagens em português, sem valores secretos)."""
    for name, value in (("--min-free-memory", min_free_memory_mb), ("--max-attempts", max_attempts)):
        if isinstance(value, bool) or not isinstance(value, int):
            raise ConfigError(f"{name} inválido ({value!r}): deve ser um número inteiro.")
    _check(min_free_memory_mb, "--min-free-memory", min_free_memory_mb >= 0, "use 0 ou mais (MB; 0 = sem portão)")
    _check(retry_delay, "--retry-delay", retry_delay > 0, "use um valor maior que zero (segundos)")
    _check(max_attempts, "--max-attempts", max_attempts >= 1, "use 1 ou mais (1 = sem nova tentativa)")


def validate_test_scope(token: str | None) -> str | None:
    """`None` (escopo real) ou um token válido de escopo de teste do broker (FR-033)."""
    if token is None:
        return None
    try:
        scoped_test_topology(token)
    except ScopeError as exc:
        raise ConfigError(f"--test-scope inválido: {exc}") from None
    return token


def load_settings(
    *,
    min_free_memory_mb: int = DEFAULT_MIN_FREE_MEMORY_MB,
    retry_delay: float = DEFAULT_RETRY_DELAY,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    test_scope: str | None = None,
    environ: Mapping[str, str] | None = None,
    cwd: Path | None = None,
) -> EmbedSettings:
    """Valida tudo, resolve porta e credenciais e remove as credenciais do ambiente do processo."""
    validate_limits(min_free_memory_mb, retry_delay, max_attempts)
    scope = validate_test_scope(test_scope)
    port = resolve_port(environ, cwd)
    try:
        credentials = resolve_credentials(environ, cwd)
    finally:
        mutable = environ if isinstance(environ, MutableMapping) else None
        scrub_environment(mutable)
    return EmbedSettings(
        port=port,
        credentials=credentials,
        min_free_memory_mb=min_free_memory_mb,
        retry_delay=retry_delay,
        max_attempts=max_attempts,
        test_scope=scope,
    )
