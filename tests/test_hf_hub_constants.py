"""Opções offline e de telemetria do `huggingface_hub` (feature document-index, FR-038, tarefa 3.3).

O hub lê `HF_HUB_OFFLINE`, `HF_HUB_DISABLE_TELEMETRY` e `HF_ENDPOINT` UMA vez, ao ser importado
(`huggingface_hub/constants.py`). Por isso o processo filho `spawn` do worker de embeddings tem de definir as variáveis
ANTES do import. Os testes rodam um interpretador novo, sem rede, e afirmam os valores efetivos.
"""
from __future__ import annotations

import importlib.util
import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("huggingface_hub") is None, reason="huggingface_hub não instalado"
)

_PROBE = (
    "import json\n"
    "{pre}"
    "from huggingface_hub import constants\n"
    "{post}"
    "print(json.dumps({{'offline': constants.HF_HUB_OFFLINE, 'telemetry_off': constants.HF_HUB_DISABLE_TELEMETRY, "
    "'endpoint': constants.ENDPOINT}}))\n"
)


def _run(pre: str, post: str = "", env_extra: dict[str, str] | None = None) -> dict:
    import json

    # Ambiente mínimo: nenhuma variável HF/TRANSFORMERS/proxy do operador vaza para a sonda.
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "SYSTEMROOT", "LANG"}}
    env.update(env_extra or {})
    code = _PROBE.format(pre=pre, post=post)
    proc = subprocess.run(
        [sys.executable, "-I", "-c", code], env=env, capture_output=True, text=True, timeout=120, check=False
    )
    assert proc.returncode == 0, proc.stderr[-400:]
    return json.loads(proc.stdout.strip().splitlines()[-1])


def test_variables_set_before_import_are_effective_like_the_embedding_worker_child() -> None:
    pre = (
        "import os\n"
        "os.environ['HF_HUB_OFFLINE'] = '1'\n"
        "os.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'\n"
    )
    result = _run(pre)
    assert result["offline"] is True
    assert result["telemetry_off"] is True
    assert result["endpoint"] == "https://huggingface.co"


def test_variables_set_after_import_do_not_change_the_effective_values() -> None:
    # Prova de que a leitura é feita no import: definir depois NÃO vale (por isso o filho define antes).
    post = "import os\nos.environ['HF_HUB_OFFLINE'] = '1'\nos.environ['HF_HUB_DISABLE_TELEMETRY'] = '1'\n"
    result = _run("", post)
    assert result["offline"] is False
    assert result["telemetry_off"] is False


def test_endpoint_variable_is_read_at_import() -> None:
    # Fato do código instalado: o endpoint vem de `HF_ENDPOINT`; a recusa de valor fora do padrão é da tarefa 6.6.
    result = _run("", env_extra={"HF_ENDPOINT": "https://example.invalid"})
    assert result["endpoint"] == "https://example.invalid"
