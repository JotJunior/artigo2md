"""Ciclo de vida do acervo pela API (document-index, FASE 11; FR-009, FR-032, FR-035, US7 cenário 1).

Sem banco, sem rede e sem modelo: `FakeStore` + corretor AMQP falso (harness `World` de test_index_service.py). A busca
roda só pela parte de palavra exata (sem cliente RPC, a parte por sentido degrada com aviso).
"""
from __future__ import annotations

import asyncio

import pytest
from index_support import QUALITY
from test_api_index_actions import confirm_sample
from test_api_index_sample import add_documents, client_for, finish_runs, states
from test_index_service import World


@pytest.fixture
def world(tmp_path):
    instance = World(tmp_path)
    yield instance
    instance.close()


async def new_conversion(world: World, document) -> None:
    """Reprocessa o documento com o mesmo Markdown e mapa de páginas: o resultado vigente passa a ser o do job novo."""
    state = world.store._state
    last = max(j.id for j in state.jobs.values() if j.document_id == document.id and j.id in state.results)
    previous = state.results[last]
    job = await world.store.create_job(document.id, "auto")
    await world.store.start_job(job.id)
    await world.store.complete_job(job.id, previous.markdown_path, "docling", QUALITY, "ok", page_map=previous.page_map)


def mine(client, world: World, document) -> list[dict]:
    reply = client.post(f"/v1/projects/{world.project.id}/search", json={"query": "redes"})
    assert reply.status_code == 200, reply.text
    return [r for r in reply.json()["results"] if r["document_id"] == document.id]


def test_reprocessing_marks_outdated_keeps_old_text_searchable_until_the_swap_and_never_asks_confirmation(world):
    docs = add_documents(world, 3)
    target = docs[0]
    with client_for(world) as client:
        confirm_sample(world, client)
        before = mine(client, world, target)
        assert before and all(r["outdated"] is False for r in before)
        asyncio.run(new_conversion(world, target))
        assert states(world, world.project.id)[target.id] == "outdated"
        flagged = mine(client, world, target)
        assert {r["chunk_id"] for r in flagged} == {r["chunk_id"] for r in before}
        assert all(r["outdated"] is True for r in flagged)

        reply = client.post(f"/v1/documents/{target.id}/index")  # reindexa só este documento: não aciona a trava (FR-032)
        assert reply.status_code == 202
        assert states(world, world.project.id)[target.id] == "in_progress"
        during = mine(client, world, target)  # trechos antigos seguem pesquisáveis e marcados até a troca atômica
        assert {r["chunk_id"] for r in during} == {r["chunk_id"] for r in before}
        assert all(r["outdated"] is True for r in during)
        finish_runs(world, reply.json()["request_id"])

        assert states(world, world.project.id)[target.id] == "indexed"
        after = mine(client, world, target)
        assert after and all(r["outdated"] is False for r in after)
        assert {r["chunk_id"] for r in after}.isdisjoint({r["chunk_id"] for r in before})
    # sem confirmação, sem remoção registrada, sem recusa: a troca de um documento não passa pela trava
    state = world.store._state
    assert state.removal_confirmations == {} and state.index_removals == {}


def test_archiving_cancels_open_runs_refuses_search_and_indexing_in_portuguese_and_unarchive_restores_the_index(world):
    docs = add_documents(world, 3)
    target = docs[0]
    with client_for(world) as client:
        confirm_sample(world, client)
        before = {d.id: {r["chunk_id"] for r in mine(client, world, d)} for d in docs}
        assert all(before.values())
        asyncio.run(new_conversion(world, target))
        reply = client.post(f"/v1/documents/{target.id}/index")  # run aberta (o worker não a conclui neste teste)
        assert reply.status_code == 202
        run_id = reply.json()["run_id"]
        state = world.store._state
        assert state.index_runs[run_id].status in ("pending", "running")
        pointer = state.index_documents[target.id].active_run_id
        chunks_before = {k for k, v in state.chunks.items()}

        archived = client.post(f"/v1/projects/{world.project.id}/archive")
        assert archived.status_code == 200

        # as runs abertas viram `cancelled`; o índice (ponteiro e trechos ativos) não muda
        assert state.index_runs[run_id].status == "cancelled"
        assert not [r for r in state.index_runs.values() if r.project_id == world.project.id
                    and r.status in ("pending", "running")]
        assert state.index_documents[target.id].active_run_id == pointer
        assert {k for k, v in state.chunks.items()} <= chunks_before and \
            {c.chunk.run_id for c in state.chunks.values() if c.chunk.document_id == target.id} == {pointer}

        # busca e indexação recusadas com a mensagem em português; a leitura do status continua
        search = client.post(f"/v1/projects/{world.project.id}/search", json={"query": "redes"})
        index = client.post(f"/v1/documents/{target.id}/index")
        sample = client.post(f"/v1/projects/{world.project.id}/index/sample")
        for refused in (search, index, sample):
            assert refused.status_code == 409 and refused.json()["error"]["code"] == "project_archived"
            assert "arquivado" in refused.json()["error"]["message"]
        assert client.get(f"/v1/projects/{world.project.id}/index").status_code == 200

        assert client.post(f"/v1/projects/{world.project.id}/unarchive").status_code == 200
        after = {d.id: {r["chunk_id"] for r in mine(client, world, d)} for d in docs}
        assert after == before  # índice como estava (trechos antigos do alvo seguem; ele continua desatualizado)
        assert states(world, world.project.id) == {docs[0].id: "outdated", docs[1].id: "indexed", docs[2].id: "indexed"}
