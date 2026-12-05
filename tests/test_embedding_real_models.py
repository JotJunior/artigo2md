"""Teste REAL dos dois modelos de embeddings e reordenação (tarefa 6.8 de `document-index`; SC-001, FR-005, FR-038).

Lento e dependente de pesos baixados: só roda com `ARTIGO2MD_SLOW=1` (mesmo padrão de `tests/test_engines.py`) e
pressupõe que `artigo2md embed-worker --download-models` já foi executado (os testes NUNCA baixam nada). Sem os pesos
no cache local, a sonda falha com a mensagem em português do próprio worker.

A sonda roda num interpretador novo (`python -I`), com o guarda de rede de `tests/network_guard.py` ativo DENTRO dele e
com o mesmo caminho do filho do worker: `prepare_environment` (offline, telemetria desligada, endpoint padrão) antes de
qualquer import pesado, `load_real_backend` (pesos do cache local, `verify_snapshot`, `trust_remote_code=False`) e
`ModelRuntime`. Um único carregamento serve às três verificações.

NÃO há aqui nenhum número de desempenho nem de memória: só o que os modelos reais devolvem.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not os.environ.get("ARTIGO2MD_SLOW"), reason="lento: defina ARTIGO2MD_SLOW=1")

ROOT = Path(__file__).resolve().parent.parent
LOOPBACK = {"127.0.0.1", "localhost", "::1"}

QUERY = "Como o tratamento diminuiu os sintomas dos participantes do estudo?"
RELEVANT = "O tratamento reduziu os sintomas nos participantes do ensaio clínico em comparação com o placebo."
FOREIGN = "A vila foi fundada no século dezesseis, às margens de um rio, por comerciantes de sal."

PROBE = f"""
import json, math, sys
sys.path.insert(0, {str(ROOT / 'tests')!r})
from network_guard import network_guard
from artigo2md.embedding import model_process as mp

logs = []
result = {{"logs": logs}}
with network_guard() as guard:
    try:
        mp.prepare_environment()  # antes de qualquer import pesado, como no filho do worker
        runtime = mp.build_runtime(mp.ChildConfig(), logs.append)
        emb = mp.ChildConfig().embedding_ref
        rr = mp.ChildConfig().reranker_ref
        ref = (emb.name, emb.revision, emb.dimension)
        rref = (rr.name, rr.revision, None)
        _m, batch, _s = runtime.batch([(0, {RELEVANT!r}), (1, {FOREIGN!r})], ref)
        _m, query = runtime.query({QUERY!r}, ref)
        _m, scores = runtime.rerank({QUERY!r}, [(10, {RELEVANT!r}), (11, {FOREIGN!r})], rref)
        dot = lambda a, b: sum(x * y for x, y in zip(a, b))
        result.update(
            device=runtime.backend.device,
            dimensions=[len(v) for _o, v in batch] + [len(query)],
            norms=[math.sqrt(dot(v, v)) for _o, v in batch] + [math.sqrt(dot(query, query))],
            finite=all(math.isfinite(x) for _o, v in batch for x in v) and all(math.isfinite(x) for x in query),
            cosine_relevant=dot(query, batch[0][1]),
            cosine_foreign=dot(query, batch[1][1]),
            rerank=dict(scores),
        )
    except mp.StartupRefused as exc:
        result["startup_refused"] = [exc.code, exc.reason]
    result["network_attempts"] = guard.attempts
print("RESULT:" + json.dumps(result))
"""


@pytest.fixture(scope="module")
def real() -> dict:
    env = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "SYSTEMROOT", "LANG", "HF_HOME",
                                                       "HF_HUB_CACHE", "XDG_CACHE_HOME"}}
    done = subprocess.run([sys.executable, "-I", "-c", PROBE], capture_output=True, text=True, cwd=ROOT, env=env,
                          timeout=1800, check=False)
    line = next((ln for ln in done.stdout.splitlines() if ln.startswith("RESULT:")), None)
    assert line is not None, f"a sonda não terminou (saída {done.returncode}): {done.stderr[-800:]}"
    result = json.loads(line[len("RESULT:"):])
    assert "startup_refused" not in result, (
        f"os modelos reais não puderam ser carregados do cache local: {result['startup_refused']}")
    return result


def test_vectors_have_768_normalized_finite_floats(real):
    assert real["dimensions"] == [768, 768, 768]
    # Os pesos são float16 (dtype do checkpoint): a norma sai ~1 com desvio de precisão. Observado na onda-016 em 120
    # trechos: |norma - 1| <= 4,6e-4; a distância de cosseno do banco não depende de norma exatamente 1.
    assert all(abs(norm - 1.0) < 1e-3 for norm in real["norms"])
    assert real["finite"] is True
    assert real["device"] in {"mps", "cpu"}


def test_paraphrased_query_is_closer_to_the_right_passage_than_to_a_foreign_one(real):
    assert real["cosine_relevant"] > real["cosine_foreign"]


def test_reranker_scores_the_relevant_passage_above_the_irrelevant_one(real):
    scores = {int(k): v for k, v in real["rerank"].items()}
    assert scores[10] > scores[11]


def test_no_connection_leaves_loopback_when_download_models_is_not_used(real):
    """FR-038: com o guarda de rede ativo e sem `--download-models`, nenhuma conexão fora de 127.0.0.1."""
    attempts = real["network_attempts"]
    outside = {a.split(":")[0] for a in attempts} - LOOPBACK
    assert outside == set(), f"conexões fora do loopback: {sorted(outside)}"
    assert attempts == [], f"tentativas de conexão (até no loopback): {attempts}"
