"""Conferência das suposições do worker contra as bibliotecas REAIS instaladas (tarefa 6.8.2 de `document-index`, parte da conferência com a biblioteca real).

Não precisa dos pesos dos modelos nem de rede: roda quando o extra `embeddings` está instalado e é pulado sem ele. Tudo
roda num interpretador novo (`python -I`), para que `torch`/`sentence_transformers` nunca entrem no processo do pytest.

Cobre o que a onda-015 só tinha conferido contra um dublê:

- os argumentos que o adaptador usa existem em `SentenceTransformer`, `CrossEncoder`, `encode` e `predict`;
- a recusa de código remoto: uma pasta de modelo (criada aqui, sem baixar nada) cujo `config.json` aponta código
  customizado em `auto_map` faz a biblioteca real levantar `ValueError` que cita `trust_remote_code` com
  `trust_remote_code=False`, `_is_remote_code_refusal` a reconhece e o código da pasta NÃO é executado.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent

pytestmark = pytest.mark.skipif(
    importlib.util.find_spec("sentence_transformers") is None,
    reason="extra `embeddings` não instalado (uv sync --extra embeddings)",
)

SIGNATURES = """
import inspect, json
from artigo2md.embedding import model_process as mp
mp.prepare_environment()
import sentence_transformers as st
params = lambda fn: set(inspect.signature(fn).parameters)
print("RESULT:" + json.dumps({
    "st_init": sorted(params(st.SentenceTransformer.__init__) & {"device", "trust_remote_code"}),
    "ce_init": sorted(params(st.CrossEncoder.__init__) & {"device", "trust_remote_code"}),
    "encode": sorted(params(st.SentenceTransformer.encode) & {"normalize_embeddings", "show_progress_bar", "convert_to_numpy"}),
    "predict": sorted(params(st.CrossEncoder.predict) & {"show_progress_bar"}),
}))
"""

REMOTE_CODE = """
import json, sys
from pathlib import Path
from artigo2md.embedding import model_process as mp
mp.prepare_environment()
import sentence_transformers as st
folder = Path(sys.argv[1])
result = {}
for name, factory in (("embedder", st.SentenceTransformer), ("reranker", st.CrossEncoder)):
    try:
        factory(str(folder), device="cpu", trust_remote_code=False)
        result[name] = "loaded"
    except BaseException as exc:  # noqa: BLE001
        result[name] = {"value_error": isinstance(exc, ValueError), "detected": mp._is_remote_code_refusal(exc)}
result["executed"] = (folder / "executed.marker").exists()
print("RESULT:" + json.dumps(result))
"""


def _run(code: str, *args: str) -> dict:
    done = subprocess.run([sys.executable, "-I", "-c", code, *args], capture_output=True, text=True, cwd=ROOT,
                          timeout=600, check=False)
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("RESULT:")), None)
    assert line is not None, f"a sonda não terminou (saída {done.returncode}): {done.stderr[-800:]}"
    return json.loads(line[len("RESULT:"):])


def test_the_arguments_the_adapter_uses_exist_in_the_installed_libraries():
    found = _run(SIGNATURES)
    assert found["st_init"] == ["device", "trust_remote_code"]
    assert found["ce_init"] == ["device", "trust_remote_code"]
    assert found["encode"] == ["convert_to_numpy", "normalize_embeddings", "show_progress_bar"]
    assert found["predict"] == ["show_progress_bar"]


def test_a_model_folder_with_custom_code_is_refused_without_executing_it(tmp_path):
    folder = tmp_path / "remote-model"
    folder.mkdir()
    (folder / "config.json").write_text(json.dumps({
        "model_type": "customx",
        "auto_map": {"AutoConfig": "configuration_x.XConfig", "AutoModel": "modeling_x.XModel"},
    }), encoding="utf-8")
    marker = folder / "executed.marker"
    body = f"from pathlib import Path\nPath({str(marker)!r}).write_text('executado')\n"
    (folder / "configuration_x.py").write_text(body, encoding="utf-8")
    (folder / "modeling_x.py").write_text(body, encoding="utf-8")
    result = _run(REMOTE_CODE, str(folder))
    assert result["embedder"] == {"value_error": True, "detected": True}
    assert result["reranker"] == {"value_error": True, "detected": True}
    assert result["executed"] is False
