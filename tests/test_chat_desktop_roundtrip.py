"""Roundtrip do app desktop (núcleo Rust) contra a API REAL em container (desktop-chat, tarefa 8.2; SC-006, SC-010).

Só roda com `ARTIGO2MD_STACK=1` (Docker, imagens do Postgres e do RabbitMQ locais e a imagem da API do código atual):

    ARTIGO2MD_STACK=1 uv run pytest tests/test_chat_desktop_roundtrip.py

Sobe o projeto Compose ISOLADO `artigo2md-it-<hex>` (mesma `rig` de `test_chat_stack_integration.py`: guarda de
`tests/stack_isolation.py`, imagem de tag própria, servidor Ollama falso no host) e roda, em `desktop/src-tauri`, o teste
`cargo test --locked --test chat_roundtrip` com o ambiente da stack isolada. Nunca toca a stack do operador, a imagem
`artigo2md-api:local`, `stack/up.sh`/`down.sh` nem as portas 5432, 5672, 8778 e 15672. Depois confere, no Postgres isolado,
que as confirmações repetidas deixaram no máximo um job. Os exemplos reais recebidos pelo Rust ficam em
`desktop/src-tauri/target/chat-roundtrip-samples.json`, conferidos por `desktop/tests/contract.test.ts`.
"""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest
from fake_llm import ollama_chunk, ollama_done, ollama_tool_chunk
from test_chat_stack_integration import MODEL, rig, search_then_answer, seeded  # noqa: F401  (fixtures)

from artigo2md.store.repository import Store

pytestmark = pytest.mark.skipif(not os.environ.get("ARTIGO2MD_STACK"), reason="usa Docker: defina ARTIGO2MD_STACK=1")

TAURI = Path(__file__).resolve().parent.parent / "desktop" / "src-tauri"
SAMPLES = TAURI / "target" / "chat-roundtrip-samples.json"


def test_8_2_the_desktop_core_roundtrips_against_the_isolated_api(rig, seeded):  # noqa: F811
    assert rig.http.put("/v1/assistant/settings", json={"provider": "ollama", "remote_model": "claude-haiku-4-5",
                                                       "local_model": MODEL}).status_code == 200
    assert rig.http.get("/v1/assistant/availability").json()["state"] == "ready"
    project, document = seeded["project"], seeded["document"]

    # Uma proposta pendente, criada pelo modelo falso (a confirmação é o que o Rust repete).
    created = rig.http.post("/v1/conversations", json={"project_id": project.id, "title": "Propostas"})
    assert created.status_code == 201
    conversation_id = created.json()["id"]
    rig.ollama.scripts[:] = [
        [ollama_tool_chunk("propose_action", {"kind": "reprocess", "document_id": document.id, "reason": "Texto incompleto."},
                           model=MODEL), ollama_done(model=MODEL)],
        [ollama_chunk("Proposta criada.", model=MODEL), ollama_done(model=MODEL)],
    ]
    rig.ask(conversation_id, "Reprocesse o contrato.")
    listed = rig.http.get(f"/v1/conversations/{conversation_id}/messages").json()["messages"]
    proposals = [p for m in listed for p in m.get("proposals", [])]
    assert len(proposals) == 1 and proposals[0]["status"] == "pending", listed
    proposal_id = proposals[0]["id"]

    # Roteiro da pergunta do teste Rust (busca + resposta).
    rig.ollama.scripts[:] = search_then_answer()
    cargo = shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / "cargo")
    SAMPLES.unlink(missing_ok=True)
    env = {
        **os.environ,
        "PATH": f"{Path.home() / '.cargo' / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "ARTIGO2MD_STACK": "1",
        "ARTIGO2MD_CHAT_ROUNDTRIP_PORT": str(rig.st.ports["ARTIGO2MD_API_PORT"]),
        "ARTIGO2MD_CHAT_ROUNDTRIP_TOKEN": rig.token,
        "ARTIGO2MD_CHAT_ROUNDTRIP_PROJECT_ID": str(project.id),
        "ARTIGO2MD_CHAT_ROUNDTRIP_PROPOSAL": f"{conversation_id}:{proposal_id}",
        "ARTIGO2MD_CHAT_ROUNDTRIP_SAMPLES": str(SAMPLES),
    }
    done = subprocess.run([cargo, "test", "--locked", "--test", "chat_roundtrip", "--", "--test-threads=1", "--nocapture"],
                          cwd=TAURI, env=env, capture_output=True, text=True, timeout=900)
    assert done.returncode == 0, (done.stdout + done.stderr)[-4000:]
    assert "test result: ok. 2 passed" in done.stdout, done.stdout[-2000:]

    # SC-010: no Postgres isolado, a proposta confirmada cinco vezes deixou no máximo um job aberto para o documento.
    async def open_jobs() -> int:
        async with await Store.open(rig.db_settings()) as store:
            return len([j for j in await store.list_open_jobs(project.id) if j.document_id == document.id])

    assert asyncio.run(open_jobs()) <= 1

    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    assert {"conversation", "userMessage", "assistantMessage", "proposal"} <= set(samples)
