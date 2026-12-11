"""Roundtrip do núcleo Rust do app desktop contra a API do ÍNDICE em container (desktop-index, tarefas 5.4.1 a 5.4.4).

Só roda com `ARTIGO2MD_STACK=1` (Docker, imagens do Postgres e do RabbitMQ locais e a imagem da API do código atual):

    ARTIGO2MD_STACK=1 uv run pytest tests/test_index_desktop_roundtrip.py

Sobe o projeto Compose ISOLADO `artigo2md-it-<hex>` pela mesma `rig` de `test_chat_stack_integration.py` (guarda de
`tests/stack_isolation.py`, imagem de tag própria; nunca `stack/up.sh`/`down.sh`, a imagem `artigo2md-api:local` nem as
portas 5432, 5672, 8778 e 15672), grava um projeto com dois documentos aptos e sem amostra no Postgres isolado e roda, em
`desktop/src-tauri`, `cargo test --locked --test index_roundtrip` com o ambiente da stack isolada. O teste Rust lê as
rotas do índice e PEDE UMA AMOSTRA sem corpo (por isso a stack isolada: o pedido altera o estado do índice). Sem o
`embed-worker` no ar as runs ficam pendentes, o que basta para conferir o formato. Os exemplos reais recebidos pelo Rust
ficam em `desktop/src-tauri/target/index-roundtrip-samples.json`, conferidos por `desktop/tests/contract.test.ts`.

Fonte única do contrato: `docs/specs/document-index/contracts/http-index.md` e `src/artigo2md/api/routes/index.py`.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from index_support import eligible_document, project_with_source
from test_chat_stack_integration import rig  # noqa: F401  (fixture)

from artigo2md.store.repository import Store

pytestmark = pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="usa Docker: defina ARTIGO2MD_STACK=1")

TAURI = Path(__file__).resolve().parent.parent / "desktop" / "src-tauri"
SAMPLES = TAURI / "target" / "index-roundtrip-samples.json"


def test_5_4_the_desktop_core_roundtrips_the_index_routes_against_the_isolated_api(rig):  # noqa: F811
    async def seed():
        async with await Store.open(rig.db_settings()) as store:
            project, source = await project_with_source(store, "Acervo do índice")
            await eligible_document(store, project.id, source.id, "/pdfs/contrato.pdf")
            await eligible_document(store, project.id, source.id, "/pdfs/anexo.pdf")
            return project

    project = asyncio.run(seed())
    status = rig.http.get(f"/v1/projects/{project.id}/index")
    assert status.status_code == 200, status.text
    assert status.json()["counts"]["eligible"] == 2 and status.json()["current_request"] is None
    assert rig.http.get(f"/v1/projects/{project.id}/index/sample").status_code == 404  # nenhuma amostra pedida

    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    SAMPLES.unlink(missing_ok=True)
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.cargo' / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "ARTIGO2MD_STACK": "1",
        "ARTIGO2MD_INDEX_ROUNDTRIP_PORT": str(rig.st.ports["ARTIGO2MD_API_PORT"]),
        "ARTIGO2MD_INDEX_ROUNDTRIP_PROJECT_ID": str(project.id),
        "ARTIGO2MD_INDEX_ROUNDTRIP_SAMPLES": str(SAMPLES),
    }
    done = subprocess.run([cargo, "test", "--locked", "--test", "index_roundtrip", "--", "--test-threads=1", "--nocapture"],
                          cwd=TAURI, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
    assert "test result: ok. 1 passed" in done.stdout, done.stdout[-2000:]

    # Depois do teste Rust a amostra existe no projeto isolado e o status mostra o pedido do tipo `sample`.
    after = rig.http.get(f"/v1/projects/{project.id}/index").json()
    assert after["counts"]["total"] == 2
    assert rig.http.get(f"/v1/projects/{project.id}/index/sample").status_code == 200

    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    assert {"indexStatus", "indexStatusAfterSample", "indexDocumentPage", "sampleProposal", "sampleRequested",
            "sampleResult"} <= set(samples)
