"""`artigo2md embed-worker --download-models`: o ÚNICO caminho do worker de embeddings que acessa a rede (FR-038).

No uso normal o worker só lê o cache local e o filho de inferência roda em modo offline (`model_process.py`). Este
comando é pedido pelo operador (instalação ou atualização), baixa os dois modelos NA REVISÃO FIXADA e só os arquivos do
registro (`model_registry.py`, tarefa 3.4) e confere tamanho e resumo de cada um logo em seguida. Depois sai: não sobe o
worker.

Regras (research.md, Decision 7; tarefa 3.3):

- `HF_ENDPOINT` diferente do padrão (`https://huggingface.co`) é RECUSADO (código de saída 2), e o endpoint padrão é
  passado de forma explícita ao hub; o hub lê a variável no import, então o valor efetivo (`constants.ENDPOINT`) também
  é conferido depois do import.
- Modo offline ligado (`HF_HUB_OFFLINE`/`TRANSFORMERS_OFFLINE`) é recusado: o download não teria como acontecer.
- Telemetria do hub desligada ANTES do import (mesmo padrão de `modelcache.py`); nenhum token é enviado (`token=False`).
- Só módulos da biblioteca padrão e `modelcache` (que só importa o hub sob demanda) são importados no nível do módulo.
- Mensagens fixas, em português; nenhum texto bruto de exceção.
"""
from __future__ import annotations

import importlib
import os
import sys
from pathlib import Path
from typing import Any, Callable, Mapping, MutableMapping, TextIO

from .. import modelcache
from .model_registry import MODELS, ModelIntegrityError, RegisteredModel, verify_snapshot
from .model_process import DEFAULT_HF_ENDPOINT

EXIT_OK = 0
EXIT_FAILURE = 1
EXIT_USAGE = 2
EXIT_INTERRUPTED = modelcache.EXIT_INTERRUPTED

_TRUE = {"1", "true", "yes", "on"}
MSG_ENDPOINT = (
    "HF_ENDPOINT aponta para um endereço diferente do padrão ({default}); por segurança o download dos modelos "
    "só aceita o endereço padrão. Remova a variável HF_ENDPOINT e tente de novo."
)
MSG_OFFLINE = (
    "O modo offline do Hugging Face (HF_HUB_OFFLINE/TRANSFORMERS_OFFLINE) está ativo. "
    "Desative-o para baixar os modelos de embeddings."
)
MSG_STARTING = "Baixando {repo} (revisão {revision}); só os arquivos registrados serão transferidos."
MSG_VERIFIED = "{repo}: {count} arquivos conferidos contra o registro de integridade."
MSG_DONE = "Os modelos de embeddings estão no cache local e conferidos."
MSG_INTEGRITY = "Os arquivos baixados de {repo} não conferem com o registro de integridade: {detail}"
MSG_FAILURES = {
    "no_network": "Sem acesso à internet: não foi possível baixar os modelos de embeddings. Conecte-se e tente de novo.",
    "disk_full": "Espaço em disco insuficiente para baixar os modelos de embeddings. Libere espaço e tente de novo.",
    "interrupted": "O download dos modelos foi interrompido. Tente de novo; o que já foi baixado é reaproveitado.",
    "other": "Não foi possível baixar os modelos de embeddings. Tente de novo.",
}


class DownloadRefused(Exception):
    """Configuração que impede o download (endereço do hub alterado, modo offline). Mensagem em português."""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


def check_environment(environ: Mapping[str, str]) -> None:
    """Recusa `HF_ENDPOINT` não padrão e modo offline ligado, ANTES de importar o hub."""
    endpoint = environ.get("HF_ENDPOINT", "").strip()
    if endpoint and endpoint.rstrip("/") != DEFAULT_HF_ENDPOINT:
        raise DownloadRefused(MSG_ENDPOINT.format(default=DEFAULT_HF_ENDPOINT))
    if any(environ.get(name, "").strip().lower() in _TRUE for name in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")):
        raise DownloadRefused(MSG_OFFLINE)


def download_models(
    *,
    environ: MutableMapping[str, str] | None = None,
    import_module: Callable[[str], Any] = importlib.import_module,
    models: tuple[RegisteredModel, ...] = MODELS,
    cache_dir: str | None = None,
    out: TextIO | None = None,
    err: TextIO | None = None,
) -> int:
    """Baixa e confere os modelos; devolve o código de saída. Todo acesso à rede passa por `snapshot_download`."""
    environ = os.environ if environ is None else environ
    out = out or sys.stdout
    err = err or sys.stderr

    def say(message: str, stream: TextIO = out) -> None:
        print(message, file=stream, flush=True)

    try:
        check_environment(environ)
    except DownloadRefused as exc:
        say(exc.message, err)
        return EXIT_USAGE
    environ["HF_HUB_DISABLE_TELEMETRY"] = "1"  # o hub lê a variável no import
    hub = import_module("huggingface_hub")
    effective = getattr(getattr(hub, "constants", None), "ENDPOINT", DEFAULT_HF_ENDPOINT)
    if str(effective).rstrip("/") != DEFAULT_HF_ENDPOINT:  # defesa em profundidade: o valor que o hub realmente usa
        say(MSG_ENDPOINT.format(default=DEFAULT_HF_ENDPOINT), err)
        return EXIT_USAGE
    for model in models:
        say(MSG_STARTING.format(repo=model.repo_id, revision=model.revision[:12]))
        try:
            folder = hub.snapshot_download(
                model.repo_id,
                revision=model.revision,
                cache_dir=cache_dir,
                allow_patterns=[entry.name for entry in model.files],
                endpoint=DEFAULT_HF_ENDPOINT,
                token=False,  # modelos públicos: nenhuma credencial do operador vai ao hub
            )
        except BaseException as exc:  # noqa: BLE001 - classificado; o texto bruto nunca é impresso
            if isinstance(exc, SystemExit):
                raise
            reason = modelcache.classify_failure(exc)
            say(MSG_FAILURES[reason], err)
            return EXIT_INTERRUPTED if reason == "interrupted" else EXIT_FAILURE
        try:
            verify_snapshot(model, Path(folder))
        except ModelIntegrityError as exc:
            say(MSG_INTEGRITY.format(repo=model.repo_id, detail=str(exc)), err)
            return EXIT_FAILURE
        say(MSG_VERIFIED.format(repo=model.repo_id, count=len(model.files)))
    say(MSG_DONE)
    return EXIT_OK
