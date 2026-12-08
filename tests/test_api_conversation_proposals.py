"""Cancelamento e propostas em `/v1/conversations` (chat-engine, tarefa 6.4; contracts/chat-http.md; FR-006, FR-023 a
FR-026, FR-029; quickstart 7 e 10; SC-003).

Sem banco nem rede: `FakeStore`, publicadora falsa e `FakeProvider`. Nenhuma proposta executa antes da confirmação.
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from pathlib import Path

import pytest
from fake_llm import FakeProvider, Pause
from fake_store import FakeStore
from fastapi.testclient import TestClient
from llm_support import KEY
from test_chat_read_tools import World

from artigo2md.api.app import create_app
from artigo2md.api.settings import ApiSettings
from artigo2md.llm.notice import NOTICE_VERSION
from artigo2md.llm.types import TextDelta, ToolCall

TOKEN = "tok-do-app-ABCDEF0123456789"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PROPOSAL_FIELDS = {"id", "conversation_id", "message_id", "kind", "document_id", "document_name", "project_id", "engine",
                   "reason", "status", "failure", "job", "created_at", "decided_at"}


class RecordingPublisher:
    def __init__(self) -> None:
        self.messages: list[dict] = []

    async def publish(self, message: dict) -> None:
        self.messages.append(message)


def run(coro):
    return asyncio.run(coro)


def code(response):
    return response.json()["error"]["code"]


class Rig:
    """App com `FakeStore`, publicadora e um projeto com dois documentos sem conversão."""

    def __init__(self, store=None, provider=None):
        self.store = store or FakeStore()
        self.broker = RecordingPublisher()
        settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
        self.client = TestClient(create_app(settings, store=self.store, broker=self.broker),
                                 base_url="http://127.0.0.1")
        self.client.__enter__()
        if provider is not None:
            self.client.app.state.services.build_llm_provider = lambda _settings: provider
            self.client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
            self.client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        self.project, self.documents = run(self._seed())

    async def _seed(self):
        project = await self.store.create_project("Acervo")
        source = await self.store.add_source(project.id, "folder", "in_place", "/pdfs")
        return project, [(await self.store.add_document(project.id, source.id, f"/pdfs/d{i}.pdf"))[0] for i in range(2)]

    def conversation(self, mode="full", project_id="own"):
        pid = self.project.id if project_id == "own" else project_id
        return self.client.post("/v1/conversations", json={"project_id": pid, "mode": mode}, headers=AUTH).json()["id"]

    def propose(self, cid, document=None, kind="convert", engine="auto"):
        """Proposta `pending` gravada como a ferramenta `propose_action` a grava (sem job)."""
        document = document or self.documents[0]

        async def go():
            await self.store.add_user_message(cid, "converta")
            answer = await self.store.start_assistant_message(cid)
            proposal = await self.store.create_proposal(cid, answer.id, kind, document.id, "d.pdf", document.project_id,
                                                        "motivo do modelo", engine)
            await self.store.finish_assistant_message(answer.id, status="completed", content="Proposta feita.")
            return proposal

        return run(go())

    def post(self, cid, pid, action):
        return self.client.post(f"/v1/conversations/{cid}/proposals/{pid}/{action}", headers=AUTH)

    def open_jobs(self):
        return run(self.store.list_open_jobs(self.project.id))

    def close(self):
        self.client.__exit__(None, None, None)


@pytest.fixture()
def rig():
    r = Rig()
    yield r
    r.close()


# -- confirmar (6.4.2, 6.4.5) -------------------------------------------------------------------------------


def test_nothing_runs_before_the_confirmation_and_the_first_confirmation_creates_exactly_one_job(rig):
    cid = rig.conversation()
    proposal = rig.propose(cid)
    assert rig.open_jobs() == [] and rig.broker.messages == []
    response = rig.post(cid, proposal.id, "confirm")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == PROPOSAL_FIELDS and body["status"] == "confirmed" and body["failure"] is None
    assert body["job"]["document_id"] == rig.documents[0].id and body["job"]["status"] == "pending"
    assert len(rig.open_jobs()) == 1 and len(rig.broker.messages) == 1
    assert body["decided_at"] is not None


def test_the_second_confirmation_returns_the_same_proposal_and_job_without_a_new_job(rig):
    cid = rig.conversation()
    proposal = rig.propose(cid)
    first = rig.post(cid, proposal.id, "confirm").json()
    second = rig.post(cid, proposal.id, "confirm")
    assert second.status_code == 200 and second.json()["job"]["id"] == first["job"]["id"]
    assert second.json()["status"] == "confirmed" and len(rig.open_jobs()) == 1 and len(rig.broker.messages) == 1


def test_a_declined_proposal_cannot_be_confirmed_and_creates_no_job(rig):
    cid = rig.conversation()
    proposal = rig.propose(cid)
    assert rig.post(cid, proposal.id, "decline").json()["status"] == "declined"
    response = rig.post(cid, proposal.id, "confirm")
    assert response.status_code == 409 and code(response) == "invalid_transition"
    assert rig.open_jobs() == [] and rig.broker.messages == []


def test_a_read_only_conversation_never_executes_anything(rig):
    cid = rig.conversation(mode="read_only")
    proposal = rig.propose(cid)  # só para provar que a rota recusa mesmo com uma proposta gravada
    response = rig.post(cid, proposal.id, "confirm")
    assert response.status_code == 409 and code(response) == "invalid_transition"
    assert rig.open_jobs() == [] and rig.broker.messages == []


def test_revalidation_refused_is_200_with_the_proposal_failed_and_no_job(rig):
    cid = rig.conversation()
    proposal = rig.propose(cid)
    assert rig.client.post(f"/v1/projects/{rig.project.id}/archive").status_code == 200
    response = rig.post(cid, proposal.id, "confirm")
    body = response.json()
    assert response.status_code == 200 and body["status"] == "failed" and body["job"] is None
    assert body["failure"]["code"] == "project_archived" and body["failure"]["message"]
    assert rig.open_jobs() == [] and rig.broker.messages == []
    assert code(rig.post(cid, proposal.id, "confirm")) == "invalid_transition"  # `failed` não confirma de novo


def test_an_active_job_on_the_document_fails_the_proposal_instead_of_a_second_job(rig):
    cid = rig.conversation()
    proposal = rig.propose(cid)
    assert rig.client.post(f"/v1/documents/{rig.documents[0].id}/jobs", json={}, headers=AUTH).status_code in (200, 201, 202)
    before = len(rig.open_jobs())
    body = rig.post(cid, proposal.id, "confirm").json()
    assert body["status"] == "failed" and body["failure"]["code"] == "active_job_exists" and body["job"] is None
    assert len(rig.open_jobs()) == before


def test_missing_or_foreign_proposal_and_missing_conversation_are_404(rig):
    cid, other = rig.conversation(), rig.conversation()
    proposal = rig.propose(other)
    for action in ("confirm", "decline"):
        assert rig.post(cid, proposal.id, action).status_code == 404  # proposta de outra conversa
        assert rig.post(cid, 9999, action).status_code == 404
    assert rig.post(9999, proposal.id, "confirm").status_code == 404
    assert rig.open_jobs() == []


def test_confirmation_on_a_test_index_database_is_503_index_test_scope_and_runs_nothing():
    rig = Rig(store=FakeStore(index_scope="test"))
    cid = rig.conversation()
    proposal = rig.propose(cid)
    response = rig.post(cid, proposal.id, "confirm")
    assert response.status_code == 503 and code(response) == "index_test_scope"
    assert rig.open_jobs() == [] and rig.broker.messages == []
    assert rig.post(cid, proposal.id, "decline").status_code == 200  # recusar não toca o índice
    rig.close()


def test_confirmed_with_the_queue_down_keeps_the_proposal_confirmed_and_the_job_failed():
    rig = Rig()
    rig.client.app.state.services.broker = None  # fila fora do ar: o job existe e falha na publicação
    cid = rig.conversation()
    proposal = rig.propose(cid)
    body = rig.post(cid, proposal.id, "confirm").json()
    assert body["status"] == "confirmed" and body["job"]["status"] == "failed" and body["job"]["error_summary"]
    rig.close()


# -- recusar (6.4.3) ----------------------------------------------------------------------------------------


def test_decline_is_idempotent_and_refused_after_confirmed_or_failed(rig):
    cid = rig.conversation()
    pending, to_confirm = rig.propose(cid), rig.propose(cid, rig.documents[1])
    first = rig.post(cid, pending.id, "decline")
    assert first.status_code == 200 and set(first.json()) == PROPOSAL_FIELDS and first.json()["status"] == "declined"
    again = rig.post(cid, pending.id, "decline")
    assert again.status_code == 200 and again.json() == first.json()
    rig.post(cid, to_confirm.id, "confirm")
    response = rig.post(cid, to_confirm.id, "decline")
    assert response.status_code == 409 and code(response) == "invalid_transition"
    failed = rig.propose(cid, rig.documents[0])
    rig.client.post(f"/v1/projects/{rig.project.id}/archive")
    rig.post(cid, failed.id, "confirm")
    assert code(rig.post(cid, failed.id, "decline")) == "invalid_transition"


# -- cancelar (6.4.1) ---------------------------------------------------------------------------------------


def test_cancel_without_a_generation_is_200_false_and_idempotent(rig):
    cid = rig.conversation()
    for _ in range(2):
        response = rig.client.post(f"/v1/conversations/{cid}/cancel", headers=AUTH)
        assert response.status_code == 200 and response.json() == {"cancelled": False, "message_id": None}
    assert rig.client.post("/v1/conversations/9999/cancel", headers=AUTH).status_code == 404


def test_cancel_stops_an_active_generation_and_the_stream_ends_interrupted():
    provider = FakeProvider([[TextDelta("parte "), Pause(0.6), TextDelta("nunca")]])
    rig = Rig(provider=provider)
    cid = rig.conversation()
    result: dict = {}

    def ask():
        result["response"] = rig.client.post(f"/v1/conversations/{cid}/messages", json={"content": "pergunta"},
                                             headers=AUTH)

    thread = threading.Thread(target=ask)
    thread.start()
    deadline = time.monotonic() + 5
    while not rig.client.app.state.services.chat.is_active(cid) and time.monotonic() < deadline:
        time.sleep(0.01)
    first = rig.client.post(f"/v1/conversations/{cid}/cancel", headers=AUTH).json()
    thread.join(10)
    assert first["cancelled"] is True and isinstance(first["message_id"], int)
    blocks = [b for b in result["response"].text.split("\n\n") if b.startswith("event: message_final")]
    final = json.loads(blocks[0].split("data: ", 1)[1])["message"]
    assert final["id"] == first["message_id"] and final["status"] == "interrupted"
    assert final["status_reason"] == "cancelled" and final["content"] == "parte " and final["cost"]["status"] == "unavailable"
    again = rig.client.post(f"/v1/conversations/{cid}/cancel", headers=AUTH).json()
    assert again == {"cancelled": False, "message_id": None}
    assert rig.client.get(f"/v1/conversations/{cid}", headers=AUTH).json()["generating"] is False
    rig.close()


# -- do pedido ao job, pelo fluxo SSE (quickstart 7 e 10) ---------------------------------------------------


def test_the_assistant_proposes_over_sse_nothing_runs_until_the_user_confirms():
    world = World()
    document = world.contrato
    call = ToolCall("p1", "propose_action", {"kind": "reprocess", "document_id": document.id, "reason": "Pedido."})
    provider = FakeProvider([[call], [TextDelta("Proposta feita; confirme no app.")]])
    broker = RecordingPublisher()
    settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
    with TestClient(create_app(settings, store=world.store, broker=broker, rpc_client=world.rpc),
                    base_url="http://127.0.0.1") as client:
        client.app.state.services.build_llm_provider = lambda _settings: provider
        client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
        client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        cid = client.post("/v1/conversations", json={"project_id": world.a.id}, headers=AUTH).json()["id"]
        text = client.post(f"/v1/conversations/{cid}/messages", json={"content": "Reprocesse o contrato."},
                           headers=AUTH).text
        frames = [(b.split("\n")[0][7:], json.loads(b.split("\n")[1][6:])) for b in text.split("\n\n") if b.startswith("event:")]
        created = [d["proposal"] for n, d in frames if n == "proposal_created"]
        assert len(created) == 1 and set(created[0]) == PROPOSAL_FIELDS
        assert created[0]["status"] == "pending" and created[0]["job"] is None
        assert frames[-1][1]["message"]["proposals"][0]["id"] == created[0]["id"]  # também no quadro final
        listed = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"]
        assert listed[1]["proposals"][0]["status"] == "pending"
        assert run(world.store.list_open_jobs(world.a.id)) == [] and broker.messages == []
        confirmed = client.post(f"/v1/conversations/{cid}/proposals/{created[0]['id']}/confirm", headers=AUTH).json()
        assert confirmed["status"] == "confirmed" and confirmed["job"]["document_id"] == document.id
        assert len(broker.messages) == 1
        after = client.get(f"/v1/conversations/{cid}/messages", headers=AUTH).json()["messages"][1]["proposals"][0]
        assert after["status"] == "confirmed" and after["job"]["id"] == confirmed["job"]["id"]


def test_in_a_read_only_conversation_the_cycle_creates_no_proposal_at_all():
    world = World()
    call = ToolCall("p1", "propose_action", {"kind": "reprocess", "document_id": world.contrato.id, "reason": "Pedido."})
    provider = FakeProvider([[call], [TextDelta("Não posso executar ações.")]])
    settings = ApiSettings.from_env({"ARTIGO2MD_API_APP_TOKEN": TOKEN}, Path("/nonexistent-cwd-for-tests"))
    with TestClient(create_app(settings, store=world.store, rpc_client=world.rpc), base_url="http://127.0.0.1") as client:
        client.app.state.services.build_llm_provider = lambda _settings: provider
        client.put("/v1/assistant/credential", json={"api_key": KEY}, headers=AUTH)
        client.put("/v1/assistant/notice-acceptance", json={"version": NOTICE_VERSION}, headers=AUTH)
        cid = client.post("/v1/conversations", json={"project_id": world.a.id, "mode": "read_only"},
                          headers=AUTH).json()["id"]
        text = client.post(f"/v1/conversations/{cid}/messages", json={"content": "Reprocesse."}, headers=AUTH).text
    assert "event: proposal_created" not in text
    assert run(world.store.list_proposals(cid)) == []
