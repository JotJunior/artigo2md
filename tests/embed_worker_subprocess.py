"""Worker de embeddings FALSO em processo próprio, para os testes que o MATAM de verdade (document-index, 13.2.3).

Roda o `EmbedService` real (fila, nova tentativa, eventos) com o filho de inferência falso de `tests/fake_embedder.py`;
nada de modelo, torch nem rede fora do broker. Lê tudo do AMBIENTE (a senha nunca vai em argumento de linha de comando):
`ARTIGO2MD_RABBITMQ_PORT`, `RABBITMQ_DEFAULT_USER`, `RABBITMQ_DEFAULT_PASS`, `EMBED_TEST_SCOPE` (token do escopo de teste,
obrigatório: o worker nunca toca as filas reais), `EMBED_MODEL_NAME`/`EMBED_MODEL_REVISION`, `EMBED_RERANKER_NAME`/
`EMBED_RERANKER_REVISION` e, opcionalmente, `EMBED_BATCH_DELAY` (segundos de lentidão injetada por lote).

    python tests/embed_worker_subprocess.py
"""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_embedder import FakeChild, FakeEmbedder  # noqa: E402

from artigo2md.embedding import service as embed_service  # noqa: E402
from artigo2md.embedding.contract import ModelRef  # noqa: E402
from artigo2md.embedding.settings import EmbedSettings  # noqa: E402
from artigo2md.jobqueue.memory import MemoryGate  # noqa: E402
from artigo2md.jobqueue.settings import Credentials  # noqa: E402


def main() -> int:
    scope = os.environ.get("EMBED_TEST_SCOPE", "").strip()
    if not scope:
        print("Recusado: defina EMBED_TEST_SCOPE (este worker nunca usa as filas reais).", file=sys.stderr)
        return 2
    embedder = FakeEmbedder(
        model=ModelRef(os.environ["EMBED_MODEL_NAME"], os.environ["EMBED_MODEL_REVISION"], 768),
        reranker=ModelRef(os.environ["EMBED_RERANKER_NAME"], os.environ["EMBED_RERANKER_REVISION"]),
        sleep=time.sleep,
    )
    delay = float(os.environ.get("EMBED_BATCH_DELAY", "0") or 0)
    if delay > 0:
        embedder.fail("slow", times=None, delay=delay, ops=("batch",))
    settings = EmbedSettings(
        port=int(os.environ["ARTIGO2MD_RABBITMQ_PORT"]),
        credentials=Credentials(os.environ["RABBITMQ_DEFAULT_USER"], os.environ["RABBITMQ_DEFAULT_PASS"], "ambiente"),
        min_free_memory_mb=0, retry_delay=0.3, max_attempts=3, test_scope=scope,
    )
    service = embed_service.EmbedService(settings, FakeChild(embedder), gate=MemoryGate(0), log=lambda message: None,
                                         poll_interval=0.05)
    print("pronto", flush=True)
    return service.run(install_signals=True)


if __name__ == "__main__":
    sys.exit(main())
